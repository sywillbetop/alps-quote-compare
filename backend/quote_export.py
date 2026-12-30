"""Create an editable quotation worksheet without storing customer data."""
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field

class ExportItem(BaseModel):
    name: str = Field(max_length=100)
    spec: str = Field(default="",max_length=150)
    unit: str = Field(default="",max_length=15)
    model: str = Field(default="",max_length=60)
    quantity: float | None = Field(default=None,gt=0,le=1_000_000,allow_inf_nan=False)
    unit_price: float | None = Field(default=None,ge=0,le=1_000_000_000,allow_inf_nan=False)
    note: str = Field(default="",max_length=300)
    fixed_amount: int | None = Field(default=None,ge=0,le=1_000_000_000_000_000)
    reuse: bool = False

class ExportMeta(BaseModel):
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
    indoor:int|None=Field(default=None,ge=0,le=10000)
    outdoor:int|None=Field(default=None,ge=0,le=10000)
    pipe:float|None=Field(default=None,ge=0,le=1_000_000,allow_inf_nan=False)
    excluded:list[str]=Field(default_factory=list,max_length=30)
    unknown:list[str]=Field(default_factory=list,max_length=30)

class ExportRequest(BaseModel):
    meta: ExportMeta
    items: list[ExportItem] = Field(min_length=1,max_length=400)
    vat: bool=True

def safe(s):
    if isinstance(s,str) and s.lstrip().startswith(("=","+","-","@")):return "'"+s
    return s

def render_workbook(req:ExportRequest):
    wb=Workbook();ws=wb.active;ws.title="견적서"
    ws.merge_cells("A1:G1");ws["A1"]="시스템 냉난방 견적 초안"
    ws["A1"].font=Font(size=21,bold=True,color="FFFFFF")
    ws["A1"].fill=PatternFill("solid",fgColor="153952")
    ws.row_dimensions[1].height=35
    m=req.meta
    ws.append(["현장명",safe(m.site),"공사 유형",safe(m.work),"제조사",safe(m.brand)])
    ws.append(["설치 면적(평)",m.area,"실내기(대)",m.indoor,"실외기(대)",m.outdoor])
    ws.append(["예상 배관(m)",m.pipe,"실외기 위치",safe(m.location),"부가세","포함" if req.vat else "별도"])
    ws.append(["품목","규격 / 모델","수량","단위","견적 단가","공급가액","비고"])
    for c in ws[5]:c.font=Font(bold=True,color="FFFFFF");c.fill=PatternFill("solid",fgColor="214969")
    for i,x in enumerate(req.items,start=6):
        ws.append([safe(x.name),safe(" · ".join(filter(None,[x.spec,x.model]))),x.quantity,safe(x.unit),x.unit_price,'재사용' if x.reuse else x.fixed_amount if x.fixed_amount is not None else f'=IF(OR(C{i}="",E{i}=""),"",ROUND(C{i}*E{i},0))',safe(x.note)])
        for col in ("E","F"):ws[f"{col}{i}"].number_format="#,##0"
        ws[f"A{i}"].alignment=Alignment(wrap_text=True)
        ws[f"B{i}"].alignment=Alignment(wrap_text=True)
    end=5+len(req.items); r=end+1
    ws.append(["입력된 공급가액",None,None,None,None,f"=SUM(F6:F{end})"])
    ws.append(["부가세" if req.vat else "부가세 별도",None,None,None,None,f"=ROUND(F{r}*0.1,0)" if req.vat else 0])
    ws.append(["포함 항목 견적 합계",None,None,None,None,f'=IF(COUNT(F6:F{end})+COUNTIF(F6:F{end},"재사용")<ROWS(F6:F{end}),"미확정",F{r}+F{r+1})'])
    for j in range(r,r+3):
        ws[f"F{j}"].number_format="#,##0";ws[f"A{j}"].font=Font(bold=True);ws[f"F{j}"].font=Font(bold=True)
    ws.append(["별도 공사",safe(", ".join(m.excluded))]);ws.append(["미정 (견적 미포함)",safe(", ".join(m.unknown))])
    ws.append(["설치 조건",safe(" · ".join(filter(None,[m.use,m.form,m.drain,m.ceiling,m.power,m.note])))])
    ws.append(["주의","모델 조합, 배관 경로, 현장 실측 및 미정 공사 확인 후 최종 확정."])
    for row in range(r+3,r+7):
        ws.merge_cells(start_row=row,start_column=2,end_row=row,end_column=7);ws[f"B{row}"].alignment=Alignment(wrap_text=True)
    for i,width in enumerate([26,36,11,9,17,17,30],1):ws.column_dimensions[get_column_letter(i)].width=width
    ws.freeze_panes="A6";ws.print_options.horizontalCentered=True;ws.sheet_properties.pageSetUpPr.fitToPage=True;ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0;ws.print_title_rows="1:5"
    buf=BytesIO();wb.save(buf);buf.seek(0);return buf
