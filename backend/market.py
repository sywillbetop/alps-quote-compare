"""Market search returns evidence, never a fabricated or unverified market price."""
import os
import re
import time
import threading
from datetime import datetime, timezone
from urllib.parse import urlparse
import httpx

# Public, unauthenticated API: restrict outbound requests; no paid overage by default.
_lock = threading.Lock()
_usage = {}
_cache = {}
def allowed(provider):
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = day[:7]
    limit = int(os.getenv("MARKET_DAILY_LIMIT", "60"))
    monthly = int(os.getenv("MARKET_MONTHLY_LIMIT", "500"))
    with _lock:
        for k in list(_usage):
            if k[1] not in (day, month): del _usage[k]
        for period, cap in ((day, limit),(month,monthly)):
            if _usage.get((provider,period),0)>=cap: return False
        for period in (day,month): _usage[provider,period]=_usage.get((provider,period),0)+1
        return True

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
        if hit and now-hit[0]<300: return hit[1]
    if not allowed(provider):
        raise RuntimeError("검색 한도에 도달했습니다.")
    if provider=="tavily":
        r=httpx.post("https://api.tavily.com/search",headers={"Authorization":"Bearer "+os.environ["TAVILY_API_KEY"]},json={"query":query,"search_depth":"basic","max_results":6,"country":"south korea"},timeout=20)
        r.raise_for_status()
        records=[]
        for x in r.json().get("results",[]):
            if not url_ok(x.get("url")): continue
            content=str(x.get("content",""))[:1000]
            records.append({"title":str(x.get("title","")),"url":x["url"],"snippet":content,"prices":extract_krw(content),"source":"Tavily"})
    elif provider=="serpapi":
        r=httpx.get("https://serpapi.com/search.json",params={"engine":"google_shopping","q":query,"gl":"kr","hl":"ko","api_key":os.environ["SERPAPI_API_KEY"]},timeout=20)
        r.raise_for_status()
        payload=r.json()
        if payload.get("error"): raise RuntimeError("검색 제공자 오류")
        records=[]
        for x in payload.get("shopping_results",[])[:10]:
            url=x.get("link") or x.get("product_link")
            if not url_ok(url): continue
            price_text=str(x.get("price",""))
            prices=extract_krw(price_text)
            records.append({"title":str(x.get("title","")),"url":url,"snippet":" · ".join(str(x.get(k,"")) for k in ("source","price","delivery") if x.get(k)),"prices":prices,"source":"Google Shopping"})
    else:
        raise ValueError("지원하지 않는 검색 제공자")
    result={"query":query,"provider":provider,"searched_at":datetime.now(timezone.utc).isoformat(),"results":records,"notice":"검색 결과의 가격은 후보입니다. 동일 모델, 수량 단위, 세금, 설치·배송 조건을 확인한 뒤 비교하세요."}
    # In-memory temporary cache only; no persistent provider data storage.
    with _lock:
        if len(_cache)>=128: _cache.clear()
        _cache[key]=(now,result)
    return result

# The automatic estimate deliberately separates usable, like-for-like evidence from
# price leads. Never derive a value from unrelated tables, model digits or an installation fee.
from statistics import median
from urllib.parse import urlparse

_PRICE = re.compile(r"(?<![\d.,])(?:₩\s*(?P<won_sign>[\d,]+)|(?P<man>\d{1,4}(?:\.\d+)?)\s*만\s*원|(?P<won>[\d,]+)\s*원)(?![\d.,])")
_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(평|마력|HP|CMH|KW|웨이|mm)", re.I)
_BRANDS = ("삼성", "LG", "엘지", "캐리어", "위니아", "힘펠", "경동")
def normalized(s):
    return re.sub(r"[^가-힣a-z0-9.]","",str(s).lower().replace("천정","천장").replace("엘지","lg"))

def extract_price_mentions(s):
    values=[]
    for m in _PRICE.finditer(s):
        amount=round(float(m["man"])*10000) if m["man"] else int((m["won"] or m["won_sign"]).replace(",",""))
        if 100<=amount<=100_000_000:
            values.append((amount,m.start(),m.end()))
    return values

def brand_hint(note):
    return next(("LG" if b in ("LG","엘지") else b for b in _BRANDS if b.lower() in str(note).lower()),"")

def make_query(item):
    name = str(item.get("name","")).replace("천정","천장")
    name = re.sub(r"[()]", " ", name)
    name = re.sub(r"냉난방(?!기)", "냉난방기", name)
    name = re.sub(r"천장형(?=냉)", "천장형 ", name)
    parts=[item.get("brand",""),name,item.get("model",""),item.get("spec","")]
    if item["category"]=="시공":
        parts += [item.get("unit",""),"시공 단가"]
    elif item["category"]=="제품":
        parts += ["업소용 에어컨" if re.search(r"냉난방|냉방|실외기|실내기|컨버터블",name) else "", "판매 가격", "-중고", "-냉장고"]
    else:
        parts += ["자재 단가", "-중고"]
    return " ".join(str(p).strip() for p in parts if p).strip()[:150]

def compare_record(item, record):
    """Return a price only when one explicit price and matching context are visible.
    A single source still remains an indicative quote, not a verified market price."""
    title=str(record.get("title",""))
    snippet=str(record.get("snippet",""))
    full=title+" "+snippet
    name=normalized(item["name"])
    spec=normalized(item.get("spec",""))
    model=normalized(item.get("model",""))
    brand=normalized(item.get("brand",""))
    category=item["category"]
    nt=normalized(full)
    if not full.strip() or not url_ok(record.get("url")): return None
    # Brand and exact model, where present, must match; otherwise do not assume equivalence.
    if brand and brand not in nt: return None
    if model and model not in nt: return None
    sizes=_SIZE.findall(item["name"]+" "+item.get("spec",""))
    if any(normalized(n+u) not in nt for n,u in sizes): return None
    if not model:
        # Require a recognizable specific name rather than generic "air conditioner".
        names=[name]
        for word in ("공사","시공","시설","장비","냉난방","멀티형","멀티","시스템"):
            if word in name and len(name.replace(word,""))>=4: names.append(name.replace(word,""))
        names += [normalized(x) for x in re.findall(r"\(([^)]+)\)",item["name"]) if len(normalized(x))>=4]
        if not any(len(n)>=3 and n in nt for n in names): return None
        if spec and not sizes and len(spec)>=3 and spec not in nt: return None
        if category=="제품" and not sizes: return None
    if category=="제품":
        if any(x in nt for x in ("냉장고","냉동전용고","주방가전")): return None
        if "컨버터블" in name and "컨버터블" not in nt: return None
        if "실외기" in name and "실외기" not in nt: return None
        if "실내기" in name and "실내기" not in nt: return None
        if "냉난방" in name and not ("냉난방" in nt or "냉온풍" in nt or "온풍" in nt): return None
        if "스탠드" not in name and "스탠드" in normalized(title): return None
        if "천장" in name and "천장" not in nt and "컨버터블" not in nt: return None
        if any(x in nt for x in ("기본설치비","추가배관비","설치비포함","설치포함","중고","렌탈","월렌탈","실내외기세트","실내기실외기세트")): return None
    # Mixed table / long lists are not reliably attributable to one item.
    # Markdown tables often contain amounts without currency or a different row.
    if "|" in snippet or re.search(r"\d+\s*~\s*\d+",snippet): return None
    # Only a unique explicit KRW price; do not choose a random price from multiple offers.
    mentions=extract_price_mentions(full)
    values={p for p,_,_ in mentions}
    if len(values)!=1: return None
    value=next(iter(values))
    if category=="시공":
        unit=str(item.get("unit","")).strip().lower()
        unit_alias={"m":r"(?:/\s*m\b|m\s*당|미터\s*당|1\s*m\b|1\s*미터)","식":r"(?:1\s*식|건당|1\s*건|/\s*건)","대":r"(?:1\s*대|대당|/\s*대)","개":r"(?:1\s*개|개당|/\s*개)"}
        if unit not in unit_alias or not re.search(unit_alias[unit],full,re.I): return None
        if not re.search(r"시공|설치|공사|철거|배관|공임|시설",full): return None
    else:
        if re.search(r"월\s*\d|할부|(?:\d+\s*(?:개입|개\s*세트|묶음))",full): return None
        # Product/material price must be presented as a sale price, not an unrelated fee.
        if not re.search(r"가격|판매|판매가|상품|구매|정가|할인가|최저가|단가|₩|쇼핑",full): return None
    context=" ".join(snippet.split())
    return {"title":title or "검색 출처","url":record["url"],"price":value,"excerpt":context[:220],"model_match":bool(model)}

def estimate(item, payload):
    accepted=[]
    seen=set()
    leads=[]
    for record in payload.get("results",[]):
        if not url_ok(record.get("url")): continue
        leads.append({"title":record.get("title") or "검색 출처","url":record["url"]})
        candidate=compare_record(item,record)
        if not candidate: continue
        # At most one observation per independent domain.
        domain=urlparse(candidate["url"]).netloc.lower().removeprefix("www.")
        if domain in seen: continue
        seen.add(domain);accepted.append(candidate)
    vals=sorted(x["price"] for x in accepted)
    result={"status":"insufficient","query":payload.get("query",""),"searched_at":payload.get("searched_at"),"evidence":accepted,"leads":leads,"reference":None,"min":None,"max":None,"count":len(vals),"reason":"같은 품목·규격·단위의 가격 근거를 찾지 못했습니다."}
    if not vals: return result
    if len(vals)>1 and vals[-1]/vals[0]>2:
        result["status"]="inconsistent";result["reason"]="검색 가격 편차가 커서 대표 단가를 정하지 않았습니다.";return result
    result.update(status="reference",reference=round(median(vals)),min=vals[0],max=vals[-1],reason="검색 공개 가격의 참고값이며 부가세·설치·배송 조건은 확인되지 않았습니다." if len(vals)>1 else "일치하는 공개 가격 1건입니다. 시장 시세로 확정할 수 없습니다.")
    return result
