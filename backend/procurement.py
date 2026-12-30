"""Public Procurement Service: contract price observations, not retail prices."""
import os
import re
import time
import logging
from collections import Counter
import threading
from datetime import datetime, timedelta, timezone
from statistics import median
from urllib.parse import unquote
import httpx
from market import allowed, normalized, make_query

BASE = "https://apis.data.go.kr/1230000/at/ShoppingMallPrdctInfoService"
PORTAL = "https://shopping.g2b.go.kr/"
ENDPOINT = "getMASCntrctPrdctInfoList"
_CACHE = {}
_LOCK = threading.Lock()
KST = timezone(timedelta(hours=9))

def classification(item):
    if item.get("category") != "제품":
        return None
    n = normalized(item.get("name",""))
    if "실외기" in n: return "열펌프"
    if "냉방전용" in n and "실내기" not in n: return "냉방기"
    if "냉난방" in n or "실내기" in n or "천장형" in n: return "냉난방기"
    return None

def rows_from_payload(payload):
    response = payload.get("response", {})
    header = response.get("header", {})
    if str(header.get("resultCode","")) not in ("00","0","0000"):
        error = RuntimeError("나라장터 조회 오류")
        code = str(header.get("resultCode",""))
        error.result_code = code if re.fullmatch(r"\d{1,4}", code) else None
        raise error
    body = response.get("body", {})
    records = body.get("items") or []
    if isinstance(records, dict): records=records.get("item", [])
    if isinstance(records, dict): records=[records]
    if not isinstance(records,list): raise ValueError("나라장터 응답 형식 오류")
    return [x for x in records if isinstance(x,dict)], int(body.get("totalCount") or 0)

def catalog(name):
    """Bounded class-based scan; shared within process by class, not by each quote line."""
    today=datetime.now(KST)
    key=(name,today.date().isoformat())
    with _LOCK:
        hit=_CACHE.get(key)
        if hit and time.time()-hit[0]<3600: return hit[1]
        records=[]
        for page in range(1,6):
            if not allowed("g2b"): raise RuntimeError("나라장터 조회 한도")
            params={"serviceKey":unquote(os.environ["G2B_SERVICE_KEY"]),"pageNo":page,"numOfRows":100,
                    "type":"json","inqryDiv":"1","prdctClsfcNoNm":name,
                    "rgstDtBgnDt":(today-timedelta(days=364)).strftime("%Y%m%d")+"0000",
                    "rgstDtEndDt":today.strftime("%Y%m%d")+"2359"}
            r=httpx.get(BASE+"/"+ENDPOINT,params=params,timeout=30)
            r.raise_for_status()
            batch,total=rows_from_payload(r.json())
            records.extend(batch)
            if not batch or page*100>=total: break
        _CACHE.clear() if len(_CACHE)>12 else None
        _CACHE[key]=(time.time(),records)
        return records

def dimensions(s):
    s=str(s).lower()
    result=set()
    for num,u in re.findall(r"(\d+(?:\.\d+)?)\s*(평|마력|hp|kw|웨이|way|방향)",s):
        unit={"hp":"hp","마력":"hp","웨이":"way","way":"way","방향":"way"}.get(u,u)
        result.add((float(num),unit))
    return result

def exact_model(model, text):
    # Exact model token, avoiding prefix collisions such as ...H1 vs ...H10.
    model = re.sub(r"[-\s]","",str(model)).upper()
    if not re.fullmatch(r"[A-Z0-9]{5,40}",model): return False
    return any(re.sub(r"[-\s]","",t).upper()==model for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9-]{4,}",str(text)))

def row_candidate(item,r,diagnostics=None):
    def no(reason):
        if diagnostics is not None: diagnostics.append(reason)
        return None
    spec=str(r.get("prdctSpecNm",""))
    brand=str(r.get("prdctMakrNm",""))
    n=normalized(item["name"])
    sub=str(r.get("dtilPrdctClsfcNo",""))
    # Separate indoor units, outdoor units and standalone sets.
    if "실외기" in n and sub!="4010180601": return no("품목 분류 불일치")
    if "실내기" in n and sub!="4010178701": return no("품목 분류 불일치")
    if "실외기" not in n and "실내기" not in n and sub not in ("4010178702","4010170101"): return no("품목 분류 불일치")
    if "냉방전용" in n and "실내기" in n:
        if "난방" in spec or "냉난방" in spec or "냉방전용" not in spec: return no("냉난방 구분 불일치")
    model=item.get("model","")
    if model:
        if not exact_model(model,spec): return no("동일 모델 확인 불가")
    else:
        required=dimensions(item["name"]+" "+item.get("spec",""))
        if not required or not any(u in ("평","hp","kw") for _,u in required): return no("용량 정보 부족")
        if not required.issubset(dimensions(spec)): return no("용량 또는 규격 확인 불가")
        if item.get("brand") and normalized(item["brand"]) not in normalized(brand+" "+spec): return no("제조사 확인 불가")
        # A ceiling/standing configuration is not interchangeable.
        if "천장" in n and not any(x in spec for x in ("천장","천정")): return no("설치 형태 불일치")
        if "스탠드" in n and not any(x in spec for x in ("스탠드","바닥","상치")): return no("설치 형태 불일치")
    try:
        price=int(str(r["cntrctPrceAmt"]).replace(",",""))
    except (ValueError,KeyError,TypeError): return no("계약 단가 없음")
    if not 100<=price<=100_000_000: return no("계약 단가 범위 밖")
    end=str(r.get("cntrctEndDate","")).replace("-","")[:8]
    if not re.fullmatch(r"\d{8}",end) or end<datetime.now(KST).strftime("%Y%m%d"): return no("계약 기간 만료")
    unit=str(r.get("prdctUnit","")).strip()
    if not unit:return no("단위 불일치")
    # Only the same count-unit, never package or full-project prices.
    u=str(item.get("unit","")).lower()
    if u!=unit.lower() and not (u in ("대","개","ea") and unit.lower() in ("대","개","ea")):return no("단위 불일치")
    ident=str(r.get("prdctIdntNo",""))
    if not re.fullmatch(r"\d{8}",ident):return no("물품식별번호 없음")
    return {"price":price,"title":"나라장터 "+str(r.get("cntrctCorpNm") or brand or "계약품목"),"url":PORTAL,
        "item_id":ident,"model_match":bool(model),"unit":unit,
        "excerpt":" · ".join(filter(None,[spec,"물품식별번호 "+ident,"단위 "+unit,
          str(r.get("prdctDlvryCndtnNm","")),str(r.get("vatAplDivNm","")),"계약 종료 "+end]))[:500]}

def estimate_procurement(item,records):
    seen=set(); evidence=[]; why=[]
    for r in records:
        candidate=row_candidate(item,r,why)
        if not candidate or candidate["item_id"] in seen:continue
        seen.add(candidate["item_id"]); evidence.append(candidate)
    reasons=",".join(f"{k}:{v}" for k,v in Counter(why).most_common())
    logging.getLogger("uvicorn.error").info("market_filter provider=g2b raw=%d passed=%d rejected=%d reasons=%s",len(records),len(records)-len(why),len(why),reasons or "-")
    if not evidence:return None
    # No pooling different declared units. Keep the dominant exact unit group.
    groups={}
    for e in evidence:groups.setdefault(e["unit"],[]).append(e)
    evidence=max(groups.values(),key=len)
    vals=[e["price"] for e in evidence]
    return {"status":"benchmark","kind":"procurement","reference":round(median(vals)),
        "min":min(vals),"max":max(vals),"count":len(vals),"evidence":evidence[:20],
        "basis_unit":evidence[0]["unit"],"same_unit":True,"close":bool(item.get("model")),
        "historic":False,"checked_at":datetime.now(KST).date().isoformat(),"query":make_query(item),
        "reason":"나라장터 다수공급자 계약가격("+("동일 모델" if item.get("model") else "공개 유사 규격")+")입니다. 납품·설치·부가세 조건에 따라 민간 판매가와 다르며 직접 비교하지 않습니다.","leads":[]}

def lookup(item):
    name=classification(item)
    if not os.getenv("G2B_SERVICE_KEY"):return None
    skipped="분류 대상 아님" if not name else "용량 정보 부족" if not item.get("model") and not dimensions(item.get("name","")+" "+item.get("spec","")) else None
    if skipped:
        logging.getLogger("uvicorn.error").info("market_filter provider=g2b skipped=%s",skipped)
        return None
    return estimate_procurement(item,catalog(name))
