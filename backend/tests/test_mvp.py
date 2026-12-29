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

class AutomaticCompareTest(unittest.TestCase):
    def setUp(self):
        self.item={"name":"천정형냉난방(컨버터블)","spec":"23평","model":"","unit":"대","category":"제품","brand":"LG"}
    def test_reject_unrelated_installation_table(self):
        from market import estimate
        d=estimate(self.item,{"results":[{"title":"스탠드 냉난방기 설치","url":"https://example.com","snippet":"23평 | 기본설치비 350,000원 | 추가배관비 25,000원"}]})
        self.assertEqual(d["status"],"insufficient")
        self.assertIsNone(d["reference"])
    def test_accept_same_product_reference(self):
        from market import estimate
        def rec(domain,price):
            return {"title":"LG 천장형 컨버터블 냉난방 23평 판매","url":"https://"+domain+"/product","snippet":f"제품 판매가 {price:,}원"}
        d=estimate(self.item,{"results":[rec("example.com",1500000),rec("example.org",1700000)]})
        self.assertEqual(d["reference"],1600000)
        self.assertEqual(d["count"],2)
    def test_reject_different_size(self):
        from market import estimate
        d=estimate(self.item,{"results":[{"title":"LG 천장형 컨버터블 냉난방 30평 판매","url":"https://example.com","snippet":"판매가 1,500,000원"}]})
        self.assertIsNone(d["reference"])
    def test_manwon(self):
        from market import extract_krw
        self.assertEqual(extract_krw("판매가 168만원"),[1680000])
    def test_compare_api(self):
        from main import app
        with patch.dict(os.environ,{"TAVILY_API_KEY":"test-only"}), patch("market.httpx.post") as req:
            req.return_value.json.return_value={"results":[{"title":"LG 천장형 컨버터블 냉난방 23평 판매","url":"https://example.com","content":"판매가 1,600,000원"}]}
            response=TestClient(app).post("/api/market/compare",json=self.item)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()["reference"],1600000)

    def test_benchmark_related_units(self):
        from market import benchmark
        d=benchmark(dict(name="PVC 드레인공사",spec="",unit="식",category="시공"))
        self.assertEqual((d["min"],d["max"],d["basis_unit"],d["same_unit"]),(3000,5000,"m",False))

    def test_real_price_fallback(self):
        from market import benchmark
        d=benchmark(self.item)
        self.assertEqual((d["min"],d["max"],d["basis_unit"]),(1660000,2200000,"대"))
        self.assertFalse(d["close"])
        with patch.dict(os.environ,{"TAVILY_API_KEY":"","SERPAPI_API_KEY":""}):
            r=TestClient(app).post("/api/market/compare",json=self.item)
            self.assertEqual(r.json()["status"],"benchmark")
