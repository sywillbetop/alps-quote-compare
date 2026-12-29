import os
import unittest
from io import BytesIO
from unittest.mock import patch
from openpyxl import Workbook
from fastapi.testclient import TestClient
from main import app
from market import extract_krw

class MVPTest(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app)

    def test_excel(self):
        wb=Workbook()
        ws=wb.active
        ws.append(["합계금액(세액별도)", 100000])
        ws.append(["품명","규격","수량",None,"자재비","노무비","합계",None,"비고"])
        ws.append([None,None,"수량","단위",None,None,"단가","공급가액"])
        ws.append(["배관공사","주배관",2,"m",None,None,50000,100000])
        ws.append([None,None,None,None,None,None,None,100000,"단위절삭"])
        hidden=wb.create_sheet("가격표")
        hidden.sheet_state="hidden"
        hidden.append(["99999999994"])
        f=BytesIO(); wb.save(f)
        res=self.client.post("/api/quotes/analyze",files={"file":("test.xlsx",f.getvalue())})
        self.assertEqual(res.status_code,200)
        result=res.json()
        self.assertEqual(result["summary"]["final_total"],100000)
        self.assertEqual(result["summary"]["before_rounding"],100000)
        self.assertEqual(result["items"][0]["unit_price"],50000)
        self.assertNotIn("99999999994",result["text"])

    def test_currency(self):
        self.assertEqual(extract_krw("₩ 15,000 / 30,000원 / 2026년 / AM300AXVGHH1"),[15000,30000])

    def test_absent_key(self):
        with patch.dict(os.environ,{"TAVILY_API_KEY":""}):
            res=self.client.post("/api/market/search",json={"query":"냉매 배관","provider":"tavily"})
            self.assertEqual(res.status_code,503)

    def test_search_response(self):
        with patch.dict(os.environ,{"TAVILY_API_KEY":"test-only"}), patch("market.httpx.post") as request:
            request.return_value.json.return_value={"results":[{"title":"테스트","url":"https://example.com/price","content":"판매가 50,000원"},{"title":"invalid","url":"javascript:alert(1)","content":"200원"}]}
            r=self.client.post("/api/market/search",json={"query":"테스트 품목", "provider":"tavily"})
            self.assertEqual(r.status_code,200)
            self.assertEqual(len(r.json()["results"]),1)
            self.assertEqual(r.json()["results"][0]["prices"],[50000])
