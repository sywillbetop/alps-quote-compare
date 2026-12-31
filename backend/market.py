"""Market search returns evidence, never a fabricated or unverified market price."""
import json
from pathlib import Path
import model_code
import os
import re
import time
import threading
from datetime import datetime, timezone
from urllib.parse import urlparse
import httpx
from brands import makers_in
from synonyms import canonical, is_unit

# Public, unauthenticated API: restrict outbound requests; no paid overage by default.
_lock = threading.Lock()
_cache = {}
from usage_store import reserve, UsageLimitError

def allowed(provider):
    return reserve(provider)

def url_ok(url):
    return isinstance(url,str) and urlparse(url).scheme in ("http","https") and bool(urlparse(url).netloc)

def extract_krw(text):
    # Only currency-marked amounts, never a bare model number or date.
    return sorted({price for price,_,_ in extract_price_mentions(text)})

def configured():
    return [p for p,key in [("tavily","TAVILY_API_KEY"),("serpapi","SERPAPI_API_KEY")] if os.getenv(key)]

def search(query, provider):
    now=time.time()
    key=(provider,query)
    with _lock:
        hit=_cache.get(key)
        if hit and now-hit[0]<300: return {**hit[1],"cached":True}
    if not allowed(provider):
        raise UsageLimitError("검색 한도에 도달했습니다.")
    dropped={}
    def drop(reason):dropped[reason]=dropped.get(reason,0)+1
    if provider=="tavily":
        r=httpx.post("https://api.tavily.com/search",headers={"Authorization":"Bearer "+os.environ["TAVILY_API_KEY"]},json={"query":query,"search_depth":"basic","max_results":6,"country":"south korea"},timeout=20)
        r.raise_for_status()
        records=[]
        received=r.json().get("results",[])
        for x in received:
            if not url_ok(x.get("url")):
                drop("판매처 주소 없음"); continue
            content=str(x.get("content",""))[:1000]
            records.append({"title":str(x.get("title","")),"url":x["url"],"snippet":content,"prices":extract_krw(content),"source":"Tavily"})
    elif provider=="serpapi":
        r=httpx.get("https://serpapi.com/search.json",params={"engine":"google_shopping","q":query,"gl":"kr","hl":"ko","api_key":os.environ["SERPAPI_API_KEY"]},timeout=20)
        r.raise_for_status()
        payload=r.json()
        # An empty result is reported by the provider as an error; it is not an outage.
        if payload.get("error") and "hasn't returned any results" not in str(payload["error"]): raise RuntimeError("검색 제공자 오류")
        records=[]
        received=payload.get("shopping_results",[])[:20]
        for x in received:
            url=x.get("link") or x.get("product_link")
            skip="판매처 주소 없음" if not url_ok(url) else "중고 상품" if x.get("second_hand_condition") else "할부 상품" if x.get("installment") else None
            if skip:
                drop(skip); continue
            price_text=str(x.get("price",""))
            prices=extract_krw(price_text)
            if not prices:
                drop("가격 표시 없음"); continue
            records.append({"title":str(x.get("title","")),"url":url,"snippet":" · ".join([str(x.get("source","")), "판매가 "+price_text, str(x.get("delivery",""))]),"prices":prices,"source":"Google Shopping","merchant":str(x.get("source",""))})
    else:
        raise ValueError("지원하지 않는 검색 제공자")
    result={"raw_count":len(received),"dropped":dropped,"query":query,"provider":provider,"searched_at":datetime.now(timezone.utc).isoformat(),"results":records,"notice":"검색 결과의 가격은 후보입니다. 동일 모델, 수량 단위, 세금, 설치·배송 조건을 확인한 뒤 비교하세요."}
    # In-memory temporary cache only; no persistent provider data storage.
    with _lock:
        if len(_cache)>=128: _cache.clear()
        _cache[key]=(now,result)
    return result

# The automatic estimate deliberately separates usable, like-for-like evidence from
# price leads. Never derive a value from unrelated tables, model digits or an installation fee.
from statistics import median
from urllib.parse import urlparse

_PRICE = re.compile(r"(?<![\d.,])(?:₩\s*(?P<won_sign>\d[\d,]*)|(?P<man>\d{1,4}(?:\.\d+)?)\s*만\s*원|(?P<won>\d[\d,]*)\s*원)(?![\d.,])")
_SIZE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(평|마력|HP|CMH|KW|웨이|way|방향|mm)", re.I)
def normalized(s):
    return re.sub(r"[^가-힣a-z0-9.]","",str(s).lower().replace("천정","천장").replace("엘지","lg"))

def sizes_in(text):
    """Whole numbers with units, so that 8평 is not found inside 18평."""
    text = re.sub(r"(?<=\d),(?=\d{3})", "", str(text))
    alias = {"hp": "마력", "way": "웨이", "방향": "웨이"}
    return {(float(n), alias.get(u.lower(), u.lower())) for n, u in _SIZE.findall(text)}

# Confirmed by the owner and by model numbers in real quotes. There is no fixed ratio,
# so other sizes are not converted. The first value is the default for that size.
_KW_BY_PYEONG = {
    6: (2.3,), 8: (3.2,), 10: (4.0,), 12: (4.7,), 13: (5.2,),
    15: (6.0, 7.2), 17: (7.0,), 18: (7.2,), 20: (8.1,), 23: (8.3,),
    28: (10.0,), 30: (11.0,), 36: (13.0,), 40: (14.5,), 58: (21.0,), 63: (23.0,),
}
_KW_TOLERANCE = 0.03
ALTERNATE_KW_NOTICE = "15평을 7.2kW 상품으로 대조했습니다. 18평급일 수 있으니 모델명을 확인해 주세요."

def matches_by_kilowatt(required, found):
    """For a listing that states no 평: "default", "alternate" or None from its cooling kW."""
    missing = required - found
    kilowatts = [n for n, u in found if u == "kw"]
    if not kilowatts or any(u == "평" for _, u in found) or any(u != "평" for _, u in missing): return None
    cooling = min(kilowatts)
    # Ignore floating-point noise at midpoints such as 7.1 between 7.0 and 7.2.
    distances = {size: round(abs(cooling - values[0]), 10)
                 for size, values in _KW_BY_PYEONG.items()}
    nearest = min(distances, key=distances.get)
    distance = distances[nearest]
    if list(distances.values()).count(distance) != 1: return None
    default = _KW_BY_PYEONG[nearest][0]
    if distance > default * _KW_TOLERANCE: return None
    kind = "default"
    for n, _ in missing:
        if n == nearest: continue
        if default not in _KW_BY_PYEONG.get(n, ())[1:]: return None
        kind = "alternate"
    return kind

def extract_price_mentions(s):
    values=[]
    for m in _PRICE.finditer(s):
        amount=round(float(m["man"])*10000) if m["man"] else int((m["won"] or m["won_sign"]).replace(",",""))
        if 100<=amount<=100_000_000:
            values.append((amount,m.start(),m.end()))
    return values

# Query forms chosen by comparing live results: long tails and "컨버터블" pulled in
# unrelated goods, while a model number or product code found the exact listing.
_PART_CODES = {("lg", "유선리모컨"): "PREMTB001"}

def make_query(item):
    model = str(item.get("model","")).strip()
    if model: return model[:150]
    brand = str(item.get("brand","")).strip()
    spec = str(item.get("spec",""))
    name = str(item.get("name","")).replace("천정","천장")
    words = name+" "+spec
    if item["category"]=="시공":
        parts = [brand, re.sub(r"[()]"," ",name), spec, item.get("unit",""), "시공 단가"]
    elif item["category"]=="제품" and is_unit(name):
        size = re.search(r"(?<![\d.])\d+(?:\.\d+)?\s*(?:평|마력|HP)", words, re.I)
        way = re.search(r"([1-4])\s*(?:웨이|방향|way)", words, re.I)
        thermal = "냉난방" if "냉난방" in name else "냉방" if "냉방" in name else ""
        outdoor = "실외기" in name
        multi = outdoor or bool(way) or any(x in name for x in ("멀티","시스템","실내기"))
        if multi:
            series = "DVM" if brand=="삼성" and not outdoor else "시스템 에어컨"
            duct = "덕트" if "덕트" in words and not outdoor else ""
            kind = [series, "" if series=="DVM" else thermal, duct, "실외기" if outdoor else "실내기"]
        else:
            shape = next((x for x in ("스탠드","벽걸이","덕트") if x in name), "천장형" if "천장" in name else "")
            kind = [shape, thermal+"기" if thermal else "에어컨"]
        parts = [brand, *kind, way[1]+"way" if way else "", size[0] if size else ""]
    else:
        code = _PART_CODES.get((brand.lower(), canonical(normalized(name))))
        parts = [brand, re.sub(r"[()]"," ",name), code or "", spec]
    return " ".join(str(p).strip() for p in parts if p and str(p).strip())[:150]

_MODEL_MAP = json.loads(Path(__file__).with_name("model_map.json").read_text(encoding="utf8"))
_SETS = {model_code.strip_suffix(code): entry for code, entry in _MODEL_MAP.items()}
_TOKENS = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{4,}")


def mapped_set(code):
    return _SETS.get(model_code.strip_suffix(code.strip().upper()))


def mode_conflict(item, entry):
    words = normalized(item["name"] + item.get("spec", ""))
    return entry and entry.get("mode") == "cooling" and "냉난방" in words


def listing_models(full):
    for token in re.findall(r"(?<![A-Z0-9])(?:AC|AM)[A-Z0-9]+", full.upper()):
        parsed = model_code.parse(token)
        if parsed:
            yield parsed


def quote_series(item):
    parsed = model_code.parse(item.get("model"))
    return item.get("quote_series") or (parsed and parsed["series"])


def listing_conflict(item, full):
    series = quote_series(item)
    multi = not series and "멀티" in item["name"]
    for parsed in listing_models(full):
        if multi and parsed["series"] == "AC":
            return "멀티 견적과 다른 AC 단품 세트"
        if series and parsed["series"] != series:
            return "견적과 다른 삼성 모델 계열(AC/AM)"
        if mode_conflict(item, mapped_set(parsed["base"])):
            return "냉방전용 세트와 냉난방 견적 불일치"


def matches_model(item, title):
    def key(code):
        if item.get("match_level") == "suffix":
            code = model_code.strip_suffix(code.strip().upper())
        return normalized(code)
    return key(item["model"]) in map(key, _TOKENS.findall(title))


def compare_record(item, record, diagnostics=None):
    """Return a price only when one explicit price and matching context are visible.
    A single source still remains an indicative quote, not a verified market price."""
    def rejected(reason):
        if diagnostics is not None:diagnostics.append(reason)
        return None
    title=str(record.get("title",""))
    snippet=str(record.get("snippet",""))
    full=title+" "+snippet
    name=canonical(normalized(item["name"]))
    spec=normalized(item.get("spec",""))
    model=normalized(item.get("model",""))
    brand=normalized(item.get("brand",""))
    category=item["category"]
    nt=canonical(normalized(full))
    if not full.strip() or not url_ok(record.get("url")): return rejected("출처 또는 설명 없음")
    conflict = listing_conflict(item, full)
    if conflict: return rejected(conflict)
    # Brand and exact model, where present, must match; otherwise do not assume equivalence.
    if brand and not model and brand not in nt and not (makers_in(item.get("brand","")) & makers_in(full)): return rejected("제조사 확인 불가")
    if model and not matches_model(item, title): return rejected("동일 모델 확인 불가")
    sizes=_SIZE.findall(item["name"]+" "+item.get("spec",""))
    required, found = sizes_in(item["name"]+" "+item.get("spec","")), sizes_in(full)
    if not model and category == "제품":
        horsepower = {n for n, u in required if u == "마력"}
        area = {n for n, u in required if u == "평"}
        if len(horsepower) == len(area) == 1:
            listed_area = {n for n, u in found if u == "평"}
            if {n for n, u in found if u == "마력"} != horsepower or (listed_area and listed_area != area):
                return rejected("용량 또는 규격 확인 불가")
            required = {(n, u) for n, u in required if u != "평"}
    converted = False
    if not model and not required <= found:
        indoor_unit = category=="제품" and "실외기" not in name and ("실내기" in name or is_unit(name))
        converted = indoor_unit and matches_by_kilowatt(required, found)
        if not converted: return rejected("용량 또는 규격 확인 불가")
    # Sellers rarely repeat the quote's wording for indoor/outdoor units; the unit
    # type, size, brand and heating mode are checked instead.
    capacity = any(u.lower() in ("평","마력","hp") for _,u in sizes)
    unit_product = category=="제품" and capacity and is_unit(name)
    if unit_product and not model:
        if any(x in name for x in ("멀티","시스템")) and not any(x in nt for x in ("멀티","시스템","dvm")): return rejected("동일 품목명 확인 불가")
        if "냉방" in name and "냉난방" not in name and any(x in nt for x in ("냉난방","난방","온풍")): return rejected("제품 종류 또는 판매 조건 불일치")
    if not model:
        # Require a recognizable specific name rather than generic "air conditioner".
        names=[name]
        for word in ("공사","시공","시설","장비","냉난방","멀티형","멀티","시스템"):
            if word in name and len(name.replace(word,""))>=4: names.append(name.replace(word,""))
        names += [normalized(x) for x in re.findall(r"\(([^)]+)\)",item["name"]) if len(normalized(x))>=4]
        if not unit_product and not any(len(n)>=3 and n in nt for n in names): return rejected("동일 품목명 확인 불가")
        if spec and not sizes and len(spec)>=3 and spec not in nt: return rejected("동일 규격 확인 불가")
        if category=="제품" and not sizes: return rejected("견적 모델·용량 정보 부족")
    code = _PART_CODES.get((brand, name))
    if code and not model and code.lower() not in nt: return rejected("동일 모델 확인 불가")
    if "분지관" in name and "덕트" not in name and any(x in nt for x in ("덕트","배수","pvc","수도")): return rejected("제품 종류 또는 판매 조건 불일치")
    if category=="제품":
        if any(x in normalized(title) for x in ("호환","리모컨","필터","부품","수리","커버","패널단품")): return rejected("제품 종류 또는 판매 조건 불일치")
        if any(x in nt for x in ("냉장고","냉동전용고","주방가전")): return rejected("제품 종류 또는 판매 조건 불일치")
        if not model and "컨버터블" in name and "컨버터블" not in nt: return rejected("제품 종류 또는 판매 조건 불일치")
        outdoor_excluded=re.sub(r"실외기(?:설치비)?(?:별도|미포함|제외)","",normalized(title))
        if "실내기" in name and "실외기" in outdoor_excluded: return rejected("제품 종류 또는 판매 조건 불일치")
        if "실외기" in name and "실내기" in normalized(title): return rejected("제품 종류 또는 판매 조건 불일치")
        if not model and "실외기" in name and "실외기" not in nt: return rejected("제품 종류 또는 판매 조건 불일치")
        if not model and "실내기" in name and "실내기" not in nt: return rejected("제품 종류 또는 판매 조건 불일치")
        if not model and "냉난방" in name and not ("냉난방" in nt or "냉온풍" in nt or "온풍" in nt): return rejected("제품 종류 또는 판매 조건 불일치")
        if "스탠드" not in name and "스탠드" in normalized(title): return rejected("제품 종류 또는 판매 조건 불일치")
        if not model and "천장" in name and "천장" not in nt and "컨버터블" not in nt: return rejected("제품 종류 또는 판매 조건 불일치")
        if any(x in nt for x in ("추가배관비","설치비포함","설치포함","중고","렌탈","월렌탈","실내외기세트","실내기실외기세트")): return rejected("할부·묶음 판매 조건")
        if "기본설치비" in nt and "기본설치비별도" not in nt: return rejected("제품 종류 또는 판매 조건 불일치")
    # Mixed table / long lists are not reliably attributable to one item.
    # Markdown tables often contain amounts without currency or a different row.
    if "|" in snippet or re.search(r"\d+\s*~\s*\d+",snippet): return rejected("여러 품목 또는 가격 범위가 섞인 페이지")
    # Only a unique explicit KRW price; do not choose a random price from multiple offers.
    mentions=extract_price_mentions(full)
    values={p for p,_,_ in mentions}
    if len(values)!=1: return rejected("판매가 없음 또는 복수 가격")
    value=next(iter(values))
    if category=="제품" and is_unit(name) and (value < _UNIT_PRICE_FLOOR or re.search(r"약정|\d\s*년\s*/", full)):
        return rejected("할부·묶음 판매 조건")
    if category=="시공":
        unit=str(item.get("unit","")).strip().lower()
        unit_alias={"m":r"(?:/\s*m\b|m\s*당|미터\s*당|1\s*m\b|1\s*미터)","식":r"(?:1\s*식|건당|1\s*건|/\s*건)","대":r"(?:1\s*대|대당|/\s*대)","개":r"(?:1\s*개|개당|/\s*개)"}
        if unit not in unit_alias or not re.search(unit_alias[unit],full,re.I): return rejected("시공 단위 확인 불가")
        if not re.search(r"시공|설치|공사|철거|배관|공임|시설",full): return rejected("시공 조건 확인 불가")
    else:
        if re.search(r"월\s*\d|할부|약정|\d+\s*개월|(?:\d+\s*(?:개입|개\s*세트|묶음))",full): return rejected("할부·묶음 판매 조건")
        # Product/material price must be presented as a sale price, not an unrelated fee.
        if not re.search(r"가격|판매|판매가|상품|구매|정가|할인가|최저가|단가|₩|쇼핑",full): return rejected("판매 단가 확인 불가")
    context=("[kW 환산 일치] " if converted else "")+" ".join(snippet.split())
    return {"title":title or "검색 출처","url":record["url"],"price":value,"excerpt":context[:220],"model_match":bool(model),"alternate_kw":converted=="alternate"}

_PARTS = ("분지관","리모컨","유연호스","배수펌프","받침대","풍향가이드","전열교환기")
_NOT_FOR_SALE = r"중고|당근|번개장터|렌탈|약정|할부|월\d|\d+개월|호환|냉장고|세탁기|설치비포함|설치포함|rental"
# No ceiling or outdoor unit sells for less; a smaller figure is a monthly fee.
_UNIT_PRICE_FLOOR = 300_000
_MODEL = re.compile(r"(?<![A-Za-z0-9])(?=[A-Z0-9-]*\d)[A-Z]{2,}[A-Z0-9-]{4,}(?![A-Za-z0-9])")

def candidates(item, records):
    """Related sale listings for the user to pick from. They never enter a price by themselves."""
    if item["category"] == "시공": return []
    name = canonical(normalized(item["name"]))
    part = next((w for w in _PARTS if w in name), None)
    required = sizes_in(item["name"]+" "+item.get("spec",""))
    capacity = {s for s in required if s[1] in ("평","마력")}
    wanted = makers_in(item.get("brand",""))
    found, seen = [], set()
    for record in records:
        url, title = record.get("url"), str(record.get("title",""))
        full = title+" "+str(record.get("snippet",""))
        text, head = canonical(normalized(full)), canonical(normalized(title))
        if not url_ok(url) or url in seen or re.search(_NOT_FOR_SALE, text) or re.search(r"\d\s*년\s*/", full): continue
        if listing_conflict(item, full): continue
        makers = makers_in(full)
        if wanted and not wanted & makers: continue
        if part:
            if part not in head: continue
            if part=="리모컨" and (re.search(r"tv|티비|벽걸이|만능", head) or ("유선" in name and "유선" not in head)): continue
        elif is_unit(name):
            if not re.search(r"에어컨|냉난방|냉방|실내기|실외기", head) or re.search(r"리모컨|필터|커버|부품", head): continue
            if any(x in head and x not in name for x in ("벽걸이","스탠드","투인원","2in1","콤보")): continue
            if "실외기" in name and not re.search(r"실외기(?!설치|포함|별도|미포함)", head): continue
            ways = {n for n,u in required if u=="웨이"}
            listed = {n for n,u in sizes_in(title) if u=="웨이"}
            if ways and listed and not ways & listed: continue
        elif name not in head: continue
        prices = {p for p,_,_ in extract_price_mentions(full)}
        if len(prices) != 1 or (is_unit(name) and not part and min(prices) < _UNIT_PRICE_FLOOR): continue
        seen.add(url)
        model = _MODEL.search(title)
        found.append({"title":title,"url":url,"price":prices.pop(),"brand":next(iter(sorted(makers)),""),
                      "model":model[0] if model else "","size_match":bool(capacity) and capacity <= sizes_in(full)})
    return sorted(found, key=lambda c: not c["size_match"])[:5]

def estimate(item, payload):
    unknown_series = not quote_series(item) and "멀티" not in item["name"]
    accepted_series = set()
    accepted=[]
    seen=set()
    leads=[]
    reasons={}
    for record in payload.get("results",[]):
        if not url_ok(record.get("url")): continue
        why=[]
        candidate=compare_record(item,record,why)
        lead={"title":record.get("title") or "검색 출처","url":record["url"]}
        if not candidate:
            reason=why[0] if why else "같은 판매 조건 확인 불가"
            lead["reason"]=reason
            reasons[reason]=reasons.get(reason,0)+1
            # Only an unambiguous listing price for a related product is shown
            # separately, never used in the representative price or difference.
            text=str(record.get("title",""))+" "+str(record.get("snippet",""))
            component=next((x for x in ("실내기","실외기","전열교환기") if x in item["name"]),None)
            vals0=extract_krw(text)
            if (item["category"]=="제품" and component and component in text and
                reason in ("동일 모델 확인 불가","용량 또는 규격 확인 불가","동일 규격 확인 불가","동일 품목명 확인 불가","제조사 확인 불가")
                and len(vals0)==1 and not re.search(r"중고|렌탈|설치비|호환|리모컨|필터|부품|세트|할부",text)):
                lead["listing_price"]=vals0[0]
            leads.append(lead)
            continue
        leads.append(lead)
        # Check before merchant deduplication so ordering cannot hide a mixed series.
        if unknown_series:
            full = str(record.get("title", "")) + " " + str(record.get("snippet", ""))
            accepted_series.update(code["series"] for code in listing_models(full))
        # At most one observation per independent domain.
        domain=(str(record.get("merchant","")).strip().lower() or urlparse(candidate["url"]).netloc.lower().removeprefix("www."))
        if (domain,candidate["alternate_kw"]) in seen: continue
        seen.add((domain,candidate["alternate_kw"]));accepted.append(candidate)
    # The other capacity is used only when nothing matches the default one.
    preferred=[x for x in accepted if not x["alternate_kw"]]
    notice=None if preferred or not accepted else ALTERNATE_KW_NOTICE
    accepted=preferred or accepted
    vals=sorted(x["price"] for x in accepted)
    result={"status":"insufficient","query":payload.get("query",""),"searched_at":payload.get("searched_at"),"evidence":accepted,"leads":leads,"reference":None,"min":None,"max":None,"count":len(vals),"reason":"같은 품목·규격·단위의 가격 근거를 찾지 못했습니다."}
    result["candidates"]=candidates(item,payload.get("results",[]))
    result["diagnostics"]=[{"reason":k,"count":v} for k,v in sorted(reasons.items(),key=lambda x:-x[1])]
    if len(accepted_series) > 1:
        result.update(status="inconsistent", mixed_series=True,
                      reason="삼성 AC와 AM 상품이 섞여 있어 대표 가격을 산정할 수 없습니다.")
        return result
    if not vals:
        result["reason"]=("검색 결과 "+str(len(leads))+"건 중 "+", ".join(f"{k} {v}건" for k,v in sorted(reasons.items(),key=lambda x:-x[1])[:3])+"으로 비교 단가를 정하지 않았습니다.") if reasons else "검색 결과가 없거나 유효한 판매처 주소가 없습니다."
        return result
    if len(vals)>1 and vals[-1]/vals[0]>2:
        result["status"]="inconsistent";result["reason"]="검색 가격 편차가 커서 대표 단가를 정하지 않았습니다.";return result
    result.update(status="reference",reference=round(median(vals)),min=vals[0],max=vals[-1],reason="검색 공개 가격의 참고값이며 부가세·설치·배송 조건은 확인되지 않았습니다." if len(vals)>1 else "일치하는 공개 가격 1건입니다. 시장 시세로 확정할 수 없습니다.")
    if notice:result.update(notice=notice,reason=notice+" "+result["reason"])
    return result

# Publicly displayed benchmark prices checked 2026-12-29, not live search results.
# Related scopes/units are deliberately not treated as identical quote items.
BENCHMARK_DATE = "2026-12-29"
SAMSUNG = "https://www.samsung.com/sec/system-air-conditioners/package-ac130cs4fhh2st-d2c/AC130CS4FHH2ST/"
FOUR = "https://4aircon.co.kr/price/"
PARK = "https://www.airconpark.co.kr/m/product.html?GfDT=Zm53UA%3D%3D&branduid=173076&current_category=097001002&mcode=001&scode=002&search=&sort=price&type=X&xcode=097"
HAND = "https://www.handman.co.kr/product/lg-%ED%9C%98%EC%84%BC-%EC%83%81%EC%97%85%EC%9A%A9-%EC%B2%9C%EC%9E%A5%ED%98%95-%EB%83%89%EB%82%9C%EB%B0%A9%EA%B8%B0-23%ED%8F%8930hp-vw0830m2s-%EC%84%A4%EC%B9%98%EB%B9%84-%EB%B3%84%EB%8F%84/34479/category/48/display/1/"
GMARKET = "https://item.gmarket.co.kr/Item?goodsCode=1690820204"
KS = "https://www.ksaircon.com/m/product_detail.html?brand_uid=152507"
DSR = "https://www.dsrnc.co.kr/category/%EB%8F%99%EB%B6%80%EC%86%8D/166/"
LG2022 = "https://www.lge.co.kr/kr/ebook/2022/january/jo/catImage/34/20220101_catalogue_jo.pdf#page=24"

def benchmark(item):
    from statistics import median
    n=canonical(normalized(item["name"])); spec=normalized(item.get("spec","")); model=normalized(item.get("model","")); brand=normalized(item.get("brand",""))
    unit=str(item.get("unit","")).strip().lower()
    data=[]
    def add(price, title, url, excerpt):
        data.append(dict(price=price,title=title,url=url,excerpt=excerpt))
    ref_unit=""; scope=""; historic=False
    other_brand=None  # set when only another maker's part price is available
    if item["category"]=="제품" and ("천장" in n or "컨버터블" in n) and "냉난방" in n and "23평" in (n+spec) and brand in ("lg","") and model in ("","vw0830m2s"):
        ref_unit="대";scope="LG VW0830M2S 23평 노출천장형, 제품만(설치 별도). 견적 모델·배송·부가세 조건 확인 필요."
        add(1660000,"에어컨파크",PARK,"VW0830M2S 판매가격, 설치 공사비 및 동배관 자재 별도")
        add(1742000,"G마켓",GMARKET,"VW0830M2S 판매가, 기본설치 별도")
        add(2200000,"핸드맨",HAND,"VW0830M2S 판매가, 설치비 별도")
    elif model=="am300axvghh1" and item["category"]=="제품":
        ref_unit="대";scope="삼성 AM300AXVGHH1 실외기 공개 판매가 1건. 설치·배송·부가세 조건 확인 필요."
        add(10759000,"G마켓","https://item.gmarket.co.kr/Item?goodsCode=3718568882","동일 모델 실외기 판매가")
    elif "유연호스" in n:
        ref_unit="개";scope="에어컨 드레인 유연호스 자재가, 배송·시공 별도. 규격 및 호환 모델 확인."
        if brand in ("","lg"):add(8300,"난방킹","https://nbking.co.kr/product/detail.html?product_no=1347","LG 700L")
        if brand in ("","삼성"):add(10000,"난방킹","https://nbking.co.kr/product/detail.html?product_no=1348","삼성 4way L자 800L")
        if not data:return None
    elif "풍향가이드" in n or "바람막이" in n:
        ref_unit="개";scope="실외기 바람막이/가이드 공개 추가설치 단가. 규격과 제작 여부에 따라 다름."
        add(40000,"삼성 추가설치비",SAMSUNG,"바람막이")
        add(150000,"삼성 추가설치비",SAMSUNG,"맞춤형 에어가이드")
    elif "유선리모컨" in n:
        ref_unit="개";scope="LG PREMTB001 유선리모컨 공개 판매 가격(호환 모델 및 배송 조건 확인)."
        add(60000,"옥션 콘샵","https://stores.auction.co.kr/korn0213","PREMTB001")
        add(165800,"창고스토리","https://xn--299as6v12g0kkcxg.com/product/detail.html?product_no=16935","PREMTB001")
    elif "냉매배관" in n or ("배관공사" in n and not any(x in n for x in ("드레인","후렉시블","플렉시블","덕트"))):
        ref_unit="m";scope="추가 냉매 동배관 시공 단가. 관경·보온·전선 포함 범위 및 주배관/가지배관에 따라 다름."
        for v,s in [(20000,"6.35+9.52"),(26000,"9.52+15.88")]:add(v,"삼성 추가설치비",SAMSUNG,s+"mm 배관 1m")
        add(25000,"사계절에어컨",FOUR,"중대형 냉난방 40평 이하 배관 1m")
        add(30000,"경성에어컨",KS,"23평 천장형 추가 배관 1m")
    elif "드레인" in n and ("공사" in n or "배관" in n):
        ref_unit="m";scope="PVC 배수관/드레인호스 1m 기준. 현장 배수 전체 공사(식)와 직접 비교 불가."
        add(5000,"삼성 추가설치비",SAMSUNG,"PVC 드레인호스 1m")
        add(3000,"사계절에어컨",FOUR,"드레인호스 1m")
    elif "전원" in n or "전기공사" in n or "통신공사" in n:
        ref_unit="m";scope="전원 케이블/실외기 전기공사 1m 참고. 메인 차단기·통신·전체 배선 공사 제외 또는 별도."
        add(6000,"삼성 추가설치비",SAMSUNG,"2.5SQ 전원선 1m")
        add(12000,"삼성 추가설치비",SAMSUNG,"6SQ 전원선 1m")
        add(9000,"사계절에어컨",FOUR,"40평 이하 실외기 전기공사 1m")
    elif "냉매충전" in n or "가스충전" in n:
        ref_unit="회";scope="중대형 냉난방기 냉매 보충/완충 참고. 진공 및 멀티 실외기 전체 충전 공사와 다름."
        add(30000,"사계절에어컨",FOUR,"20평 이하 냉매 보충")
        add(50000,"사계절에어컨",FOUR,"20평 이하 냉매 완충")
    elif "실외기" in n and any(x in n for x in ("받침","앵글","방진")):
        ref_unit="세트";scope="실외기 받침/앵글 참고. 멀티 실외기의 중량·방진재·규격 및 시공 범위는 별도 확인."
        add(40000,"삼성 추가설치비",SAMSUNG,"플라스틱 받침대 1세트")
        add(50000,"삼성 추가설치비",SAMSUNG,"철제 앵글 단형")
        add(130000,"삼성 추가설치비",SAMSUNG,"철제 앵글 복형")
    elif "배수펌프" in n or "드레인펌프" in n:
        ref_unit="개";scope="추가 배수펌프, 양정과 호스 포함 여부에 따라 다름."
        add(70000,"삼성 추가설치비",SAMSUNG,"배수펌프 추가설치 최저 규격")
        add(130000,"삼성 추가설치비",SAMSUNG,"배수펌프 추가설치 상위 규격")
        add(100000,"사계절에어컨",FOUR,"6m 배수펌프(호스 포함)")
    elif ("분지관" in n or "분기관" in n) and "덕트" not in n:
        ref_unit="개";scope="LG Y분지관 자재 판매가. 호환 모델·관경별 가격 차이 및 배송비 별도."
        add(62000,"대성냉동부품",DSR,"PBL-1601H2")
        add(115000,"대성냉동부품",DSR,"PBL-7001H2")
    elif "유선리모컨" in n or "무선리모컨" in n:
        ref_unit="개"; historic=True;scope="LG 2022년 조달 카탈로그 단가(과거 자료). 현재 판매가 및 호환성을 확인해야 함."
        if "무선" in n:add(25000,"LG 2022년 조달 카탈로그",LG2022,"PWLSSA1PH")
        else:
            add(48500,"LG 2022년 조달 카탈로그",LG2022,"PREMTB0P1")
            add(70000,"LG 2022년 조달 카탈로그",LG2022,"PREMTB1P0")
    elif "설치공임" in n and "철거" not in n:
        ref_unit="대";scope="23평 천장형 기본 시공 패키지 참고(드레인·배송·진공·가스 포함, 배관 별도). 멀티/대형 현장 공임과 직접 비교 불가."
        add(400000,"경성에어컨",KS,"23평 천장형 기본 시공비")
    else:return None
    if brand not in ("","lg") and ("리모컨" in n or "분지관" in n):
        other_brand="LG"; scope="타사(LG) 참고 · "+scope
    vals=[x["price"] for x in data]
    same_unit=unit==ref_unit or (unit in ("대","개") and ref_unit in ("개","대")) or (unit in ("set","조","세트") and ref_unit=="세트")
    # Only the known product model is a close comparison. Other published price lists
    # are related benchmarks, never claims about actual bid competitiveness.
    close=bool(model in ("vw0830m2s","am300axvghh1") and same_unit and item["category"]=="제품")
    scope="고정 참고가(실시간 검색 결과 아님) · "+scope
    return dict(status="benchmark",fixed=True,reference=round(median(vals)),min=min(vals),max=max(vals),count=len({x["url"] for x in data}),evidence=data,leads=[],basis_unit=ref_unit,same_unit=same_unit,close=close,historic=historic,checked_at=BENCHMARK_DATE,reason=scope,query=make_query(item),other_brand=other_brand)

