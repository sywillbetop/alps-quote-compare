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
    limit = int(os.getenv("MARKET_DAILY_LIMIT", "20"))
    monthly = int(os.getenv("MARKET_MONTHLY_LIMIT", "200"))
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
    return sorted(set(int(x.replace(",","")) for x in re.findall(r"(?:₩\s*([\d,]+)|(?<![\d,.])([\d,]+)\s*원)",text) for x in x if x and int(x.replace(",",""))>=100))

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
