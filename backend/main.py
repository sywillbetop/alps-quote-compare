from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from pydantic import BaseModel, Field
import httpx
import logging
from quote_parser import parse_excel
from document_import import read_other
from quote_export import ExportRequest, render_workbook
from fastapi.responses import StreamingResponse
from synonyms import canonical, is_unit
from model_code import strip_suffix, parse as parse_model
from market import mapped_set, mode_conflict, quote_series
from market import configured, search, make_query, estimate, benchmark
from usage_store import snapshot, storage_mode, UsageStorageError, UsageLimitError
from ip_alert import AccessAuditMiddleware
from quote_store import router as quote_vault_router
from procurement import lookup as procurement_lookup
import os
from io import BytesIO
import re

app = FastAPI(title="Alps HVAC Quote Analyzer", version="0.7.0")
app.add_middleware(AccessAuditMiddleware)
app.include_router(quote_vault_router)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=False,
    allow_methods=["*"], allow_headers=["*"],
)

ALLOWED = {".xlsx", ".xls", ".xlsm", ".docx", ".pdf", ".pptx", ".ppt", ".csv", ".tsv", ".txt", ".rtf", ".odt", ".ods", ".odp", ".hwp", ".hwpx"}
MAX_BYTES = 20 * 1024 * 1024

def read_xlsx(data: bytes) -> str:
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(data), data_only=True, read_only=True)
    rows = []
    for ws in wb.worksheets:
        rows.append(f"[시트: {ws.title}]")
        for row in ws.iter_rows(values_only=True):
            values = [str(v).strip() for v in row if v is not None and str(v).strip()]
            if values:
                rows.append(" | ".join(values))
    return "\n".join(rows)

def read_xls(data: bytes) -> str:
    import xlrd
    book = xlrd.open_workbook(file_contents=data)
    rows = []
    for sheet in book.sheets():
        rows.append(f"[시트: {sheet.name}]")
        for r in range(sheet.nrows):
            values = [str(v).strip() for v in sheet.row_values(r) if str(v).strip()]
            if values:
                rows.append(" | ".join(values))
    return "\n".join(rows)

def read_docx(data: bytes) -> str:
    from docx import Document
    doc = Document(BytesIO(data))
    rows = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            values = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(values):
                rows.append(" | ".join(values))
    return "\n".join(rows)

def read_pdf(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data))
    return "\n".join((page.extract_text(extraction_mode="layout") or "") for page in reader.pages)

def extract_amounts(text: str):
    found = []
    pattern = re.compile(r"(?<!\d)(\d{1,3}(?:,\d{3})+|\d{4,})(?!\d)")
    for match in pattern.finditer(text):
        value = int(match.group(1).replace(",", ""))
        if value >= 1000:
            found.append({"raw": match.group(1), "amount": value})
    return found

@app.get("/health")
def health():
    return {"ok": True, "service": "alps-quote-analyzer"}

@app.post("/api/quotes/analyze")
async def analyze_quote(file: UploadFile = File(...)):
    filename = file.filename or "upload"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED:
        raise HTTPException(400, "지원하지 않는 형식입니다. 구형 DOC는 PDF, DOCX, JPG 등으로 변환해 주세요.")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "파일은 20MB 이하로 올려주세요.")
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    try:
        if suffix in {".xlsx", ".xls", ".xlsm"}:
            parsed = parse_excel(data, ".xlsx" if suffix == ".xlsm" else suffix)
            return {"filename": filename, "file_type": suffix, **parsed, "needs_review": True, "notice": "자동 분석 결과입니다. 원본 및 시장가격 조건을 확인하세요."}
        elif suffix == ".docx": text = read_docx(data)
        elif suffix == ".pdf": text = read_pdf(data)
        else: text = read_other(data,suffix)
    except Exception as exc:
        raise HTTPException(422, f"파일을 읽지 못했습니다: {type(exc).__name__}") from exc
    return {
        "filename": filename, "file_type": suffix, "text": text,
        "amount_candidates": extract_amounts(text), "needs_review": True,
        "notice": "자동 추출 결과입니다. 원본 견적서와 금액·단위를 꼭 대조해 주세요. 이미지 기반 PDF의 문자 인식은 브라우저에서 처리합니다."
    }


@app.get("/api/market/config")
def market_config():
    return {"providers": configured(), "procurement": bool(os.getenv("G2B_SERVICE_KEY")), "version": "0.7.0", "usage_storage": storage_mode()}

@app.get("/api/market/usage")
def market_usage():
    try:
        result = snapshot()
    except UsageStorageError:
        raise HTTPException(503, "사용량 DB 연결 실패") from None
    enabled = set(configured())
    if os.getenv("G2B_SERVICE_KEY"):
        enabled.add("g2b")
    for row in result["providers"]:
        row["configured"] = row["provider"] in enabled
    return result

def log_request(data, path, result):
    """One line per request, so a comparison that never searches is still visible."""
    logging.getLogger("uvicorn.error").info("market_compare category=%s path=%s status=%s", data["category"], path, result.get("status"))

def log_skipped(provider, reason):
    logging.getLogger("uvicorn.error").info("market_filter provider=%s skipped=%s", provider, reason)

def log_filter(provider, payload, outcome):
    """Counts and fixed reason labels only: never the query, titles or URLs."""
    usable=len(payload.get("results",[])); unmatched=sum(d["count"] for d in outcome.get("diagnostics",[]))
    dropped=payload.get("dropped",{}); rejected=unmatched+sum(dropped.values())
    reasons=",".join([f'{k}:{v}' for k,v in dropped.items()]+[f'{d["reason"]}:{d["count"]}' for d in outcome.get("diagnostics",[])])
    logging.getLogger("uvicorn.error").info("market_filter provider=%s raw=%s usable=%d passed=%d rejected=%d reasons=%s cached=%d",
        provider, payload.get("raw_count",usable), usable, usable-unmatched, rejected, reasons or "-", bool(payload.get("cached")))

def lump_sum(data):
    """'식' bundles a whole job, so no public unit price is comparable."""
    if data["unit"].strip() not in ("식","1식","일식"): return None
    name=canonical(data["name"].replace(" ",""))
    if data["category"]=="제품" and (is_unit(name) or "전열교환기" in name):
        status,reason="spec_check","장비가 '식'으로 적혀 있습니다. 모델·사양과 대수를 확인해 주세요."
    else:
        status,reason="site_check","'식' 항목은 공사 범위가 현장마다 달라 공개 가격과 비교하지 않습니다. 직접 작성한 과거 견적이나 현장 범위를 확인해 주세요."
    return {"status":status,"reason":reason,"reference":None,"min":None,"max":None,"count":0,"evidence":[],"leads":[],"query":"","procurement_state":"not_searched"}

def log_procurement_failure(exc):
    """Exception messages may contain the service key, so only fixed fields are logged."""
    code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
    logging.getLogger("uvicorn.error").warning("market_provider_failure provider=g2b type=%s status=%s result=%s", type(exc).__name__, code, getattr(exc, "result_code", None))

def provider_error(provider, exc):
    """Classify upstream failures without logging keys, queries, URLs or raw response bodies."""
    name = {"tavily":"Tavily", "serpapi":"SerpApi"}.get(provider,"검색 서비스")
    code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
    logging.getLogger("uvicorn.error").warning("market_provider_failure provider=%s type=%s status=%s", provider, type(exc).__name__, code)
    if code == 401:
        reason = "API 키 인증 실패"
    elif code == 403:
        reason = "접근 권한이 거부됨"
    elif code == 432 and provider == "tavily":
        reason = "서비스 이용 한도 또는 계정 제한"
    elif code == 429:
        reason = "검색 서비스 측 요청 한도 도달"
    elif code in (400, 422):
        reason = "검색 요청 형식이 거부됨"
    elif code is not None and code >= 500:
        reason = "검색 서비스 서버 장애"
    elif isinstance(exc, httpx.TimeoutException):
        reason = "검색 서비스 응답 시간 초과"
    elif isinstance(exc, httpx.RequestError):
        reason = "검색 서비스 연결 실패"
    else:
        reason = "검색 응답 처리 실패"
    return f"{name}: {reason}" + (f" (HTTP {code})" if code is not None else "")

class MarketRequest(BaseModel):
    query: str = Field(min_length=2, max_length=150)
    provider: str = Field(default="tavily", max_length=20)

@app.post("/api/market/search")
def market_search(request: MarketRequest):
    if request.provider not in configured():
        raise HTTPException(503, "검색 API 키가 아직 서버에 설정되지 않았습니다.")
    query = " ".join(request.query.split())
    if len(query) < 2:
        raise HTTPException(400, "검색어를 입력하세요.")
    try:
        return search(query, request.provider)
    except UsageStorageError:
        raise HTTPException(503, "API 사용량 DB 연결 실패") from None
    except UsageLimitError:
        raise HTTPException(429, "사이트 API 호출 한도에 도달했습니다.") from None
    except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as exc:
        raise HTTPException(502, provider_error(request.provider, exc)) from None

class CompareItem(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    model: str = Field(default="", max_length=60)
    spec: str = Field(default="", max_length=100)
    unit: str = Field(default="", max_length=15)
    category: str = Field(max_length=10)
    brand: str = Field(default="", max_length=15)

@app.post("/api/market/compare")
def compare_market(item: CompareItem):
    data = item.model_dump()
    if data["category"] not in ("제품", "자재", "시공"):
        raise HTTPException(400, "지원하지 않는 품목 분류입니다.")
    # A hose is a shared material: no maker is attached to it, whoever sent one.
    if "유연호스" in canonical(data["name"].replace(" ","")): data["brand"] = ""
    lump = lump_sum(data)
    if lump:
        log_request(data, "lump", lump)
        return lump
    fallback = benchmark(data)
    procurement = None
    procurement_state = "not_configured"
    if os.getenv("G2B_SERVICE_KEY") and data["category"] == "제품":
        try:
            procurement = procurement_lookup(data)
            procurement_state = "matched" if procurement else "no_match"
        except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as exc:
            log_procurement_failure(exc)
            procurement_state = "unavailable"
    # Shipping/installation contract prices must never enter the retail median.
    providers = configured()
    ordered = [p for p in ("serpapi","tavily") if p in providers] if data["category"] != "시공" else [p for p in ("tavily",) if p in providers]
    result = None
    provider_failures = []
    provider_details = []
    search_observations = []
    query = make_query(data)
    path = "search"
    attempts = 0
    exact_payloads = {}
    model = data.get("model", "").strip()
    entry = mapped_set(model)
    last_level = "keyword" if not model else "exact"

    def lookup(row, level):
        nonlocal attempts, last_level
        row = dict(row, match_level=level)
        stage_query = make_query(row)
        best = None
        for provider in ordered:
            q = stage_query + " 가격" if provider == "tavily" and data["category"] != "시공" else stage_query
            last_level = level
            try:
                if level == "suffix" and stage_query == query:
                    # A bare model needs only a second pass over the same listings.
                    if provider not in exact_payloads:
                        continue
                    payload = exact_payloads[provider]
                else:
                    if attempts >= 6:
                        break
                    attempts += 1
                    payload = search(q, provider)
                    if level == "exact":
                        exact_payloads[provider] = payload
                candidate = estimate(row, payload)
                candidate["match_level"] = level
                log_filter(provider, payload, candidate)
                if level != "components":
                    search_observations.append(candidate)
                if candidate["status"] == "reference":
                    # Keep looking for the preferred capacity within this stage.
                    if not candidate.get("notice"):
                        return candidate
                    if not best or best["status"] != "reference":
                        best = candidate
                elif best is None or (candidate.get("mixed_series") and best["status"] != "reference"):
                    best = candidate
            except UsageStorageError:
                log_skipped(provider, "storage")
                provider_failures.append("storage")
            except UsageLimitError:
                log_skipped(provider, "limit")
                provider_failures.append("limit")
            except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as exc:
                log_skipped(provider, "error")
                provider_failures.append("provider")
                provider_details.append(provider_error(provider, exc))
        return best

    def components():
        parts = []
        for key, name in (("indoor", "실내기"), ("outdoor", "실외기")):
            part = lookup(dict(data, name=name, model=entry[key]), "components")
            if not part or part["status"] != "reference":
                return None
            parts.append(part)
        evidence = [source for part in parts for source in part["evidence"]]
        return {"status": "reference", "match_level": "components", "query": query,
                "reference": sum(p["reference"] for p in parts),
                "min": sum(p["min"] for p in parts), "max": sum(p["max"] for p in parts),
                "count": len(evidence), "evidence": evidence, "leads": [],
                "reason": "실내기와 실외기 대표 가격의 합계입니다. 설치·배송 조건은 확인되지 않았습니다."}

    def retail():
        if model and not mode_conflict(data, entry):
            exact = lookup(data, "exact")
            if exact and exact["status"] == "reference":
                return exact
            base = strip_suffix(model.upper())
            if base != model.upper() or parse_model(model):
                suffix = lookup(dict(data, model=base), "suffix")
                if suffix and suffix["status"] == "reference":
                    return suffix
            if entry:
                total = components()
                if total:
                    return total
        keyword = lookup(dict(data, model="", quote_series=quote_series(data)), "keyword")
        return keyword or (search_observations[0] if search_observations else None)

    if fallback and not fallback["historic"] and data["category"] == "시공":
        result = fallback
        path = "fixed"
    else:
        result = retail()
        if fallback and (not result or (result["status"] != "reference" and not result.get("mixed_series"))):
            result = fallback
    if not result or result["status"] != "reference" and not fallback:
        if procurement and not result:
            result = procurement.copy()
        elif not result:
            status = "error" if "storage" in provider_failures else "limited" if "limit" in provider_failures else "error" if provider_failures else "insufficient"
            reason = "API 사용량 DB 연결 실패" if "storage" in provider_failures else "API 호출 한도 도달" if "limit" in provider_failures else " / ".join(provider_details) if provider_details else "연결된 검색 제공자가 없습니다."
            result = {"status":status,"match_level":last_level,"reference":None,"min":None,"max":None,"count":0,"evidence":[],"leads":[],"query":query,"reason":reason}
    # Preserve rejected search leads even when a fallback benchmark is shown.
    # They are never inserted into the price median or marked as matching.
    if search_observations:
        combined={}
        for observation in search_observations:
            for lead in observation.get("leads",[]):
                if lead.get("reason"):
                    combined.setdefault(lead["url"],lead)
        if combined:
            result["rejected_leads"]=list(combined.values())[:20]
            if not result.get("leads"):
                result["leads"]=list(combined.values())[:20]
    if search_observations:
        merged={}
        for observation in search_observations:
            for card in observation.get("candidates",[]):
                merged.setdefault(card["url"],card)
        result["candidates"]=sorted(merged.values(),key=lambda c:not c["size_match"])[:5]
    if provider_failures:
        labels={"storage":"API 사용량 DB 연결 실패","limit":"API 호출 한도 도달"}
        notices = list(dict.fromkeys([labels[x] for x in provider_failures if x in labels] + provider_details))
        result["provider_notices"] = [notice for notice in notices if notice not in result.get("reason", "")]
    result["procurement_state"] = procurement_state
    if procurement and result.get("kind") != "procurement":
        result["procurement"] = procurement
    log_request(data, path, result)
    return result

@app.post("/api/quotes/export")
def export_quote(request: ExportRequest):
    return StreamingResponse(render_workbook(request),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":'attachment; filename="alps-quote.xlsx"'})

@app.post("/api/quotes/image-preview")
async def image_preview(file: UploadFile = File(...)):
    """Convert formats not consistently decoded by web browsers into PNG."""
    from PIL import Image, ImageOps
    suffix=Path(file.filename or "").suffix.lower()
    if suffix not in {".tif", ".tiff", ".heic", ".heif"}:
        raise HTTPException(400,"지원하지 않는 변환 형식입니다.")
    data=await file.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES:raise HTTPException(413,"파일은 20MB 이하로 올려주세요.")
    try:
        if suffix in {".heic",".heif"}:
            from pillow_heif import register_heif_opener
            register_heif_opener()
        with Image.open(BytesIO(data)) as image:
            if image.width*image.height>50_000_000:raise ValueError("image too large")
            converted=ImageOps.exif_transpose(image).convert("RGB")
            converted.thumbnail((3800,3800))
            out=BytesIO();converted.save(out,"PNG");out.seek(0)
        return StreamingResponse(out,media_type="image/png")
    except Exception as exc:
        raise HTTPException(422,"사진을 변환하지 못했습니다. JPG 또는 PNG로 저장해 다시 시도하세요.") from exc

