"""Private, password-protected quote snapshots and like-for-like price history."""
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field, model_validator

router = APIRouter(prefix="/api/vault", tags=["private quotes"])
_lock = threading.Lock()
_initialized = False

SCHEMA_SQL = (
    """CREATE TABLE IF NOT EXISTS alps_quote (
        id uuid PRIMARY KEY, title varchar(160) NOT NULL,
        kind varchar(12) NOT NULL CHECK(kind IN ('estimate','comparison')),
        created_at timestamptz NOT NULL DEFAULT now(), item_count integer NOT NULL,
        total bigint, document jsonb NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS alps_quote_created ON alps_quote(created_at DESC)",
    """CREATE TABLE IF NOT EXISTS alps_quote_item (
        quote_id uuid NOT NULL REFERENCES alps_quote(id) ON DELETE CASCADE,
        row_number integer NOT NULL, match_key varchar(64) NOT NULL,
        unit_price bigint NOT NULL CHECK(unit_price>0),
        manual_price bigint CHECK(manual_price>0),
        manual_url text, PRIMARY KEY(quote_id,row_number)
    )""",
    "CREATE INDEX IF NOT EXISTS alps_quote_item_match ON alps_quote_item(match_key)",
    """CREATE TABLE IF NOT EXISTS alps_quote_login_attempt (
        attempted_at timestamptz NOT NULL DEFAULT now()
    )""",
    "CREATE INDEX IF NOT EXISTS alps_quote_login_attempt_time ON alps_quote_login_attempt(attempted_at)",
)

def _connect():
    import psycopg
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5)

def _schema():
    global _initialized
    with _lock:
        if _initialized:return
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '5s'")
            conn.execute("SELECT pg_advisory_xact_lock(294612,0)")
            for sql in SCHEMA_SQL:conn.execute(sql)
        _initialized=True

def _settings():
    password=os.getenv("QUOTE_STORAGE_PASSWORD","")
    secret=os.getenv("QUOTE_SESSION_SECRET","")
    if re.fullmatch(r"[0-9]{4}",password) is None or len(secret)<32 or not os.getenv("DATABASE_URL"):
        raise HTTPException(503,"견적 보관함의 숫자 4자리 비밀번호가 서버에 설정되지 않았습니다.")
    # Password changes also invalidate all existing sessions. The random secret
    # protects against offline guessing even if a signed session is captured.
    signing=hmac.digest(secret.encode(),password.encode(),"sha256")
    return password,signing

def _token(signing, now=None):
    expires=int(time.time() if now is None else now)+12*3600
    body=f"{expires}.{secrets.token_urlsafe(24)}"
    return body+"."+hmac.new(signing,body.encode(),"sha256").hexdigest()

def _valid(token, signing, now=None):
    try:
        expires,nonce,signature=token.split(".")
        if len(token)>200 or len(nonce)<20 or int(expires)<=int(time.time() if now is None else now):
            return False
        return hmac.compare_digest(signature,hmac.new(signing,f"{expires}.{nonce}".encode(),"sha256").hexdigest())
    except (ValueError,TypeError,AttributeError):return False

def authorize(response:Response,authorization: str=Header(default="")):
    response.headers["Cache-Control"]="no-store"
    _,signing=_settings()
    if not authorization.startswith("Bearer ") or not _valid(authorization[7:],signing):
        raise HTTPException(401,"견적 보관함 비밀번호를 다시 입력해 주세요.")

class Login(BaseModel):
    password: str=Field(max_length=256)

@router.post("/login")
def login(data:Login,response:Response):
    response.headers["Cache-Control"]="no-store"
    password,signing=_settings()
    try:
        _schema()
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '5s'")
            conn.execute("SELECT pg_advisory_xact_lock(294612,1)")
            conn.execute("DELETE FROM alps_quote_login_attempt WHERE attempted_at < now()-interval '1 day'")
            used=conn.execute("SELECT count(*) FROM alps_quote_login_attempt WHERE attempted_at >= now()-interval '10 minutes'").fetchone()[0]
            if used>=10:
                raise HTTPException(429,"비밀번호 입력 한도에 도달했습니다. 10분 뒤 다시 시도해 주세요.")
            ok=hmac.compare_digest(password.encode(),data.password.encode())
            if not ok:conn.execute("INSERT INTO alps_quote_login_attempt DEFAULT VALUES")
        if not ok:raise HTTPException(401,"비밀번호가 맞지 않습니다.")
        return {"token":_token(signing),"expires_in":43200}
    except HTTPException:raise
    except Exception:raise HTTPException(503,"견적 보관함에 연결할 수 없습니다.") from None

class Source(BaseModel):
    name:str=Field(default="",max_length=300)
    spec:str=Field(default="",max_length=300)
    quantity:str=Field(default="",max_length=60)
    unit:str=Field(default="",max_length=30)
    unit_price:str=Field(default="",max_length=80)
    amount:str=Field(default="",max_length=80)
    note:str=Field(default="",max_length=500)
    details:str=Field(default="",max_length=500)
    estimated:bool=False

class PriceIdentity(BaseModel):
    name:str=Field(max_length=100)
    spec:str=Field(default="",max_length=150)
    model:str=Field(default="",max_length=60)
    brand:str=Field(default="",max_length=60)
    category:Literal["제품","자재","시공"]="자재"
    unit:str=Field(max_length=15)

def norm(value):
    return re.sub(r"[^가-힣a-z0-9.]","",str(value).lower().replace("천정","천장").replace("엘지","lg"))

def match_key(item):
    # Exact normalized identity only. A model is sufficient for products;
    # otherwise require a spec, and always match category/unit and brand.
    unit=item.unit.strip().lower()
    if not unit or not norm(item.name):return None
    if item.category=="제품" and not norm(item.model) and not norm(item.brand):return None
    if item.category=="제품" and not (norm(item.model) or norm(item.spec)):return None
    if item.category=="제품" and norm(item.model):parts=[item.category,norm(item.brand),norm(item.model),unit]
    else:parts=[item.category,norm(item.brand),norm(item.name),norm(item.spec),unit]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()

class StoredItem(PriceIdentity):
    quantity:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    unit_price:float|None=Field(default=None,ge=0,le=1_000_000_000,allow_inf_nan=False)
    amount:int|None=Field(default=None,ge=0,le=10**15)
    fixed_amount:int|None=Field(default=None,ge=0,le=10**15)
    original_amount:int|None=Field(default=None,ge=0,le=10**15)
    originalAmount:int|None=Field(default=None,ge=0,le=10**15)
    originalQty:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    originalPrice:float|None=Field(default=None,ge=0,le=1_000_000_000,allow_inf_nan=False)
    enteredAmount:int|None=Field(default=None,ge=0,le=10**15)
    reuse:bool=False
    excluded:bool=False
    review:bool=False
    needsDecision:bool=False
    decision:Literal["original","entered","calculated","excluded"]|None=None
    autoUnit:bool=False
    note:str=Field(default="",max_length=300)
    sheet:str=Field(default="",max_length=100)
    row:int|None=Field(default=None,ge=1,le=1_000_000)
    source_file:str=Field(default="",max_length=200)
    source:Source|None=None
    manual_price:int|None=Field(default=None,gt=0,le=1_000_000_000)
    manual_url:str|None=Field(default=None,max_length=1000)

    @model_validator(mode="after")
    def check_manual(self):
        if self.manual_price is not None:
            try:
                u=urlsplit(self.manual_url or "")
                if u.scheme not in ("https","http") or not u.hostname or u.username or u.password:raise ValueError()
            except ValueError:raise ValueError("직접 확인한 가격은 올바른 출처 URL이 필요합니다.")
        else:self.manual_url=None
        return self

class QuoteMeta(BaseModel):
    site:str=Field(default="",max_length=120)
    use:str=Field(default="",max_length=60)
    work:str=Field(default="",max_length=60)
    brand:str=Field(default="",max_length=60)
    form:str=Field(default="",max_length=60)
    location:str=Field(default="",max_length=100)
    drain:str=Field(default="",max_length=150)
    ceiling:str=Field(default="",max_length=150)
    power:str=Field(default="",max_length=150)
    note:str=Field(default="",max_length=1000)
    area:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    indoor:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    outdoor:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    pipe:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    excluded:list[str]=Field(default_factory=list,max_length=30)
    unknown:list[str]=Field(default_factory=list,max_length=30)
    imported:bool=False

class QuoteSummary(BaseModel):
    final_total:int|None=Field(default=None,ge=0,le=10**15)
    before_rounding:int|None=Field(default=None,ge=0,le=10**15)
    item_sum:int|None=Field(default=None,ge=0,le=10**15)
    comparison_sum:int|None=Field(default=None,ge=0,le=10**15)
    vat:Literal["included","excluded","unknown",""]|None=None

class FloorGroup(BaseModel):
    capacity:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    count:int|None=Field(default=None,ge=0,le=10000)
    pipe:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    model:str=Field(default="",max_length=60)

class FloorConfig(BaseModel):
    name:str=Field(default="",max_length=80)
    area:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    hp:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    outdoorCount:int|None=Field(default=None,ge=0,le=10000)
    model:str=Field(default="",max_length=60)
    groups:list[FloorGroup]=Field(default_factory=list,max_length=100)

class SaveQuote(BaseModel):
    title:str=Field(min_length=1,max_length=160)
    kind:Literal["estimate","comparison"]
    meta:QuoteMeta=Field(default_factory=QuoteMeta)
    summary:QuoteSummary=Field(default_factory=QuoteSummary)
    items:list[StoredItem]=Field(min_length=1,max_length=400)
    vat:bool=True
    source_text:str=Field(default="",max_length=1000)
    floors:list[FloorConfig]=Field(default_factory=list,max_length=40)

def item_amount(item,kind):
    if item.reuse:return 0
    if kind=="comparison":
        if item.excluded:return item.originalAmount
        if item.decision=="original":return item.originalAmount
        if item.decision=="entered":return item.enteredAmount
        if item.decision!="calculated" and item.originalAmount is not None and item.quantity==item.originalQty and item.unit_price==item.originalPrice:
            return item.originalAmount
    elif item.fixed_amount is not None:return item.fixed_amount
    if item.quantity is None or item.quantity<=0 or item.unit_price is None:return None
    return int(item.quantity*item.unit_price+0.5)

def total_for(data):
    amounts=[item_amount(i,data.kind) for i in data.items]
    if any(a is None for a in amounts) or any(i.review or (i.needsDecision and not i.decision and not i.excluded) for i in data.items):return None
    subtotal=sum(amounts)
    # Imported comparison totals may include rounding and VAT separately.
    if data.kind=="comparison":return data.summary.final_total if data.summary.final_total is not None else subtotal
    return subtotal+int(subtotal*.1+.5) if data.vat else subtotal

def history_price(item):
    if item.excluded or item.reuse or item.review or (item.needsDecision and not item.decision):return None
    return round(item.unit_price) if item.quantity and item.unit_price and item.unit_price>0 else None


def _db_error():
    return HTTPException(503,"견적 보관함 DB에 연결할 수 없습니다.")

@router.post("/quotes",dependencies=[Depends(authorize)])
def save_quote(data:SaveQuote):
    import json
    from uuid import uuid4
    doc=data.model_dump(mode="json")
    raw=json.dumps(doc,ensure_ascii=False)
    if len(raw.encode())>600_000:raise HTTPException(413,"저장할 견적 정보가 너무 큽니다.")
    key=str(uuid4())
    try:
        _schema()
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '10s'")
            # Bound storage growth for the shared free DB.
            conn.execute("SELECT pg_advisory_xact_lock(294612,2)")
            if conn.execute("SELECT count(*) FROM alps_quote").fetchone()[0]>=2000:
                raise HTTPException(409,"견적 보관함 저장 한도 2,000건에 도달했습니다.")
            if conn.execute("SELECT pg_total_relation_size('alps_quote') + pg_total_relation_size('alps_quote_item')").fetchone()[0]>=200*1024*1024:
                raise HTTPException(409,"견적 보관함 용량 한도 200MB에 도달했습니다.")
            conn.execute("INSERT INTO alps_quote(id,title,kind,item_count,total,document) VALUES (%s::uuid,%s,%s,%s,%s,%s::jsonb)",(key,data.title.strip() or "견적",data.kind,len(data.items),total_for(data),raw))
            entries=[]
            for pos,item in enumerate(data.items):
                match,price=match_key(item),history_price(item)
                if match and price:entries.append((key,pos,match,price,item.manual_price,item.manual_url))
            if entries:
                with conn.cursor() as cur:
                    cur.executemany("INSERT INTO alps_quote_item(quote_id,row_number,match_key,unit_price,manual_price,manual_url) VALUES (%s::uuid,%s,%s,%s,%s,%s)",entries)
        return {"id":key,"title":data.title}
    except HTTPException:raise
    except Exception:raise _db_error() from None

@router.get("/quotes",dependencies=[Depends(authorize)])
def list_quotes(kind:Literal["estimate","comparison"]|None=None,limit:int=Query(30,ge=1,le=100),offset:int=Query(0,ge=0,le=2000)):
    try:
        _schema()
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '5s'")
            rows=conn.execute("SELECT id::text,title,kind,created_at,item_count,total FROM alps_quote WHERE (%s::text IS NULL OR kind=%s) ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s",(kind,kind,limit+1,offset)).fetchall()
        return {"quotes":[dict(zip(("id","title","kind","created_at","item_count","total"),r)) for r in rows[:limit]],"has_more":len(rows)>limit}
    except Exception:raise _db_error() from None

@router.get("/quotes/{quote_id}",dependencies=[Depends(authorize)])
def get_quote(quote_id:str):
    from uuid import UUID
    try:key=str(UUID(quote_id))
    except ValueError:raise HTTPException(404,"견적을 찾지 못했습니다.") from None
    try:
        _schema()
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '5s'")
            row=conn.execute("SELECT document FROM alps_quote WHERE id=%s::uuid",(key,)).fetchone()
        if row is None:raise HTTPException(404,"견적을 찾지 못했습니다.")
        return row[0]
    except HTTPException:raise
    except Exception:raise _db_error() from None

@router.post("/history",dependencies=[Depends(authorize)])
def history(identity:PriceIdentity,kind:Literal["estimate"]|None=None):
    key=match_key(identity)
    if not key:return {"quotes":[],"reason":"단위와 품목 규격 또는 모델을 확인해 주세요."}
    try:
        _schema()
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '5s'")
            rows=conn.execute("""SELECT q.title,q.created_at,i.unit_price,i.manual_price,i.manual_url
                    FROM alps_quote_item i JOIN alps_quote q ON q.id=i.quote_id
                    WHERE i.match_key=%s"""+(" AND q.kind=%s" if kind else "")+""" ORDER BY q.created_at DESC,i.row_number LIMIT 20""",(key,kind) if kind else (key,)).fetchall()
        result={"quotes":[dict(zip(("title","created_at","unit_price","manual_price","manual_url"),r)) for r in rows],"reason":"동일 모델 또는 동일 품목·규격·단위의 "+("직접 작성한" if kind else "저장된")+" 견적이며 실제 시장 시세가 아닙니다."}
        if kind:result["kind"]=kind
        return result
    except Exception:raise _db_error() from None
