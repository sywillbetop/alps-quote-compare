"""Cell-aware parsers for the two observed HVAC quote layouts."""
from io import BytesIO
from pathlib import Path
import re
from brands import makers_in
from synonyms import canonical, is_unit
import math

def txt(v):
    return "" if v is None else str(v).strip()

def compact(v):
    return re.sub(r"\s+", "", txt(v))

def money(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return round(v) if math.isfinite(v) and v >= 0 else None
    m = re.fullmatch(r"[₩\\]?\s*([\d,]+)(?:원)?", txt(v))
    return int(m[1].replace(",", "")) if m else None

def quantity(v, unit):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([^\d\s]*)", txt(v))
    if not m:
        return None, txt(unit)
    q = float(m[1])
    return int(q) if q.is_integer() else q, m[2] or txt(unit)

def sheets(data, suffix):
    if suffix == ".xlsx":
        from openpyxl import load_workbook
        with BytesIO(data) as buf:
            wb = load_workbook(buf, data_only=True, read_only=True)
            try:
                for ws in wb.worksheets:
                    if ws.sheet_state == "visible":
                        yield ws.title, list(ws.values)
            finally:
                wb.close()
    else:
        import xlrd
        wb = xlrd.open_workbook(file_contents=data)
        for ws in wb.sheets():
            if ws.visibility == 0:
                yield ws.name, [ws.row_values(i) for i in range(ws.nrows)]

MODEL = re.compile(r"\b[A-Z]{1,5}[0-9][A-Z0-9-]{5,}\b", re.I)


def classification(name, spec="", note="", unit="", model="", section=""):
    if re.search(r"공사|공임|철거|재설치|이전시설|충전|시공|덕트시설|임대|대여|타공|해체|설치비|양중|운반|시설$", compact(name + spec + note)):
        return "시공", "work"
    if re.search(r"받침|호스|가이드|리모컨|리모콘|분지관|분기관|배관|커버|트레이|자재|디퓨|그릴|펌프|전선", name):
        return "자재", "material"
    if is_unit(name) or re.search(r"실외기|실내기|냉난방|냉방전용|전열교환기|중앙제어기|천[장정]형|스탠드|벽걸이|에어컨", name):
        description = name + " " + spec
        if model or MODEL.search(description) or re.search(r"\d+(?:\.\d+)?\s*(?:평형?|kW|마력|HP|CMH|RT)", description, re.I):
            return "제품", "rated"
        if compact(unit) in ("식", "1식", "일식") or re.search("이전|철거", section):
            return "", "conflict"
        return "제품", "equipment"
    return "자재", "default"


def classify(*args, **kwargs):
    return classification(*args, **kwargs)[0]


# Makers are written in several places: the note column, the model number, a
# product line name, or only the summary sheet ("삼성 ... 제품대").
# Maker-specific parts. A flexible hose is shared material and gets no maker.
_PART = r"분지관|분기관|리모컨|리모콘"

def assign_brands(items, visible):
    own = [makers_in(" ".join([i["name"], i["spec"], i["model"], i["note"]])) for i in items]
    summary = set()
    for _, rows in visible:
        for row in rows:
            line = " ".join(txt(v) for v in row)
            if "제품대" in compact(line): summary |= makers_in(line)
    units = set()
    for i, found in zip(items, own):
        if is_unit(i["name"]): units |= found
    # Fall back to the other units only when the summary sheet says nothing.
    project = summary or units
    for i, found in zip(items, own):
        if "유연호스" in canonical(compact(i["name"])): continue
        if len(found) == 1:
            i["brand"] = next(iter(found))
        elif not found and len(project) == 1 and (is_unit(i["name"]) or re.search(_PART, i["name"])):
            i["brand"] = next(iter(project))

def parse_excel(data, suffix):
    visible = list(sheets(data, suffix))
    raw = "\n".join("[시트: "+name+"]\n"+"\n".join(" | ".join(txt(v) for v in row if txt(v)) for row in rows if any(txt(v) for v in row)) for name, rows in visible)
    final = before = None
    vat = "unknown"
    warnings = []
    items = []
    recognized = False
    for name, rows in visible:
        def cell(row, col):
            return row[col] if col < len(row) else None
        # Header totals and VAT: numeric value or a labelled text amount.
        for row in rows:
            a = compact(cell(row, 0))
            if a.startswith("합계금액") or a == "합계:":
                b = cell(row, 1)
                val = money(b)
                if val is None:
                    m = re.search(r"\d{1,3}(?:,\d{3})+", txt(b))
                    val = money(m[0]) if m else None
                if val is not None:
                    final = val
                if "포함" in a or "세포함" in txt(b):
                    vat = "included"
                elif "별도" in a:
                    vat = "excluded"
            if any("부가세별도" in compact(v) and ":" not in txt(v) for v in row):
                vat = "excluded"
        # Locate real item header, not the summary sheet.
        for idx, row in enumerate(rows):
            labels = [compact(v) for v in row]
            if "품명" not in labels or "규격" not in labels or "수량" not in labels:
                continue
            p, s, q = [labels.index(k) for k in ("품명", "규격", "수량")]
            if "단가" in labels and "금액" in labels:
                u, a, n = labels.index("단가"), labels.index("금액"), labels.index("비고") if "비고" in labels else labels.index("금액")+1
                start=idx+1
                # Observed legacy XLS has an English header directly below the
                # Korean header. A single-row XLSX header does not; keep its first item.
                if start<len(rows):
                    sub=[compact(v).upper() for v in rows[start]]
                    if "DESCRIPTION" in sub and ("QUANTITY" in sub or "UNITPRICE" in sub):
                        start+=1
            else:
                sub = [compact(v) for v in rows[idx+1]] if idx+1<len(rows) else []
                if "단가" not in sub or "공급가액" not in sub:
                    continue
                u, a, n, start = sub.index("단가"), sub.index("공급가액"), labels.index("비고") if "비고" in labels else sub.index("공급가액")+1, idx+2
            recognized = True
            section = previous = ""
            last = None
            for ri in range(start, len(rows)):
                r = rows[ri]
                if {"품명", "규격", "수량"}.issubset(map(compact, r)):
                    break
                left = txt(cell(r,p-1)) if p else ""
                numbered = bool(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", left))
                if left and not numbered and not (left.startswith("(") and all(
                        not txt(v) for j, v in enumerate(r) if j != p-1)):
                    section = left
                product, spec = txt(cell(r,p)), txt(cell(r,s))
                qty, unit = quantity(cell(r,q), cell(r,q+1))
                price, amount = money(cell(r,u)), money(cell(r,a))
                source = {"name": product, "spec": spec, "quantity": txt(cell(r,q)), "unit": txt(cell(r,q+1)), "unit_price": txt(cell(r,u)), "amount": txt(cell(r,a)), "note": txt(cell(r,n))}
                note = txt(cell(r,n))
                if "단위절삭" in compact(note):
                    if amount is not None: before = amount
                    break
                if "부가세" in compact(product):
                    if amount is not None: vat = "included"
                    continue
                if a > 0 and compact(cell(r,a-1)) in ("합계", "총합계"):
                    if amount is not None: before = amount
                    break
                # Continuation model number on the line below an item.
                models = MODEL.findall(product+" "+spec)
                if last and models and qty is None and amount is None and price is None and not any(source[k] for k in ("quantity", "unit_price", "amount")):
                    last["model"] = models[0].upper()
                    continue
                # A numeric row number does not count as another label.
                if (product and not product.startswith("(") and not models
                        and not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", product)
                        and not any(txt(v) for j, v in enumerate(r) if j not in (p-1, p))
                        and (not left or numbered)):
                    section = product
                    continue
                if not product and not spec and qty is None:
                    continue
                if amount is None and price is None and qty is None and not any(source[k] for k in ("quantity", "unit_price", "amount")):
                    continue
                if product:
                    previous=product
                elif not previous or (not spec and qty is None):
                    continue
                product=product or previous
                if not product: continue
                details = " ".join(txt(cell(r,j)) for j in range(q+1,u) if txt(cell(r,j)) and txt(cell(r,j)) != unit)
                model = (models[0].upper() if models else "")
                # Only infer a unit price when quantity AND amount exist; retain explicit mismatches.
                origin = "document" if price is not None else None
                if price is None and amount is not None and qty and qty > 0:
                    price = round(amount/qty)
                    origin = "derived"
                issues = []
                if price is not None and qty and amount is not None and abs(price*qty-amount)>max(1,qty/2):
                    issues.append("수량 × 단가와 공급가액 불일치")
                if amount is None:
                    issues.append("금액란: "+source["amount"] if source["amount"] else "금액 미기재")
                if price is None:
                    issues.append("단가 확인 필요")
                reuse=amount is None and price is None and any(compact(source[k])=="재사용" for k in ("amount","spec","note"))
                state="reuse" if reuse else "mismatch" if any("불일치" in issue for issue in issues) else "amount_only" if amount is not None and (price is None or qty is None or not unit) else "blank" if amount is None else "complete"
                item = {"id":len(items)+1,"sheet":name,"row":ri+1,"name":product,"spec":spec,"model":model,"quantity":qty,"unit":unit,"unit_price":price,"price_origin":origin,"amount":amount,"amount_state":state,"note":" ".join(x for x in [details,note] if x),"source":{**source, "details": details},"section":section,"issues":issues}
                items.append(item);last=item
    for item in items:
        item["category"], item["category_reason"] = classification(
            item["name"], item["spec"], item["note"], item["unit"], item["model"], item["section"])
    assign_brands(items, visible)
    if not recognized:
        warnings.append("지원하는 품목 헤더를 찾지 못했습니다. 원문으로 확인하세요.")
    if final is None:
        warnings.append("최종 견적 금액을 찾지 못했습니다.")
    if before is None:
        warnings.append("절삭 전 합계를 찾지 못했습니다.")
    candidates=[]
    for value in [final,before]+[v for i in items for v in (i["unit_price"],i["amount"])]:
        if value is not None: candidates.append({"raw":str(value),"amount":value})
    return {"text":raw,"items":items,"amount_candidates":candidates,"summary":{"final_total":final,"before_rounding":before,"vat":vat,"item_sum":sum(i["amount"] or 0 for i in items)},"warnings":warnings}

