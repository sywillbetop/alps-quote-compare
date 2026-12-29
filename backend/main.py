from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from io import BytesIO
import re

app = FastAPI(title="Alps HVAC Quote Analyzer", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

ALLOWED = {".xlsx", ".xls", ".docx", ".doc", ".pdf"}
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
    return "\n".join((page.extract_text() or "") for page in reader.pages)

def extract_amounts(text: str):
    found = []
    pattern = re.compile(r"(?<![\\d])([\\d]{1,3}(?:,[\\d]{3})+|[\\d]{4,})(?![\\d])")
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
        raise HTTPException(400, "지원하지 않는 파일입니다. xls, xlsx, docx, doc, pdf만 가능합니다.")
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "파일은 20MB 이하로 올려주세요.")
    if not data:
        raise HTTPException(400, "빈 파일입니다.")
    try:
        if suffix == ".xlsx":
            text = read_xlsx(data)
        elif suffix == ".xls":
            text = read_xls(data)
        elif suffix == ".docx":
            text = read_docx(data)
        elif suffix == ".pdf":
            text = read_pdf(data)
        else:
            raise HTTPException(415, "옛날 워드 .doc 파일은 .docx 또는 PDF로 저장해 올려주세요.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, f"파일을 읽지 못했습니다: {type(exc).__name__}") from exc

    return {
        "filename": filename,
        "file_type": suffix,
        "text": text,
        "amount_candidates": extract_amounts(text),
        "needs_review": True,
        "notice": "자동 추출 결과입니다. 원본 견적서와 금액·단위를 꼭 대조해 주세요. 이미지로만 된 PDF는 글자 인식 기능이 추가로 필요합니다."
    }
