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

class ProcurementTest(unittest.TestCase):
    def setUp(self):
        self.item={"name":"멀티형냉난방실내기","model":"AM130BN4DBH1","spec":"36평형(4웨이)","unit":"대","category":"제품","brand":"삼성"}
        self.record={"prdctSpecNm":"삼성전자 AM130BN4DBH1, 13.0kW, 4방향", "prdctMakrNm":"삼성전자", "dtilPrdctClsfcNo":"4010178701","cntrctPrceAmt":"735000","prdctUnit":"대","prdctIdntNo":"12345678","cntrctCorpNm":"테스트 공급사","cntrctEndDate":"2099-12-31","prdctDlvryCndtnNm":"현장설치도","vatAplDivNm":"과세"}
    def test_structured_contract_price_conditions(self):
        from procurement import estimate_procurement
        d=estimate_procurement(self.item,[self.record,dict(self.record,prdctSpecNm="AM130BN4DBH10",prdctIdntNo="12345679"),dict(self.record,cntrctEndDate="2020-01-01",prdctIdntNo="12345680"),dict(self.record,prdctUnit="식",prdctIdntNo="12345681")])
        self.assertEqual(d["reference"],735000)
        self.assertEqual(d["kind"],"procurement")
        self.assertEqual(d["count"],1)
        self.assertIn("현장설치도",d["evidence"][0]["excerpt"])
    def test_no_model_requires_explicit_matching_dimensions(self):
        from procurement import estimate_procurement
        item=dict(self.item,model="")
        self.assertIsNone(estimate_procurement(item,[self.record]))
        d=estimate_procurement(item,[dict(self.record,prdctSpecNm="삼성 36평 4방향")])
        self.assertFalse(d["close"])
    def test_procurement_payload(self):
        from procurement import rows_from_payload
        r,total=rows_from_payload({"response":{"header":{"resultCode":"00"},"body":{"totalCount":1,"items":{"item":self.record}}}})
        self.assertEqual(total,1)
        self.assertEqual(r[0]["cntrctPrceAmt"],"735000")
    def test_procurement_failure_is_logged_without_secrets(self):
        import httpx
        from procurement import rows_from_payload
        url="https://apis.data.go.kr/x?serviceKey=SECRETKEY"
        status_error=httpx.HTTPStatusError("fail "+url,request=httpx.Request("GET",url),response=httpx.Response(403))
        try:
            rows_from_payload({"response":{"header":{"resultCode":"30","resultMsg":"SECRETKEY"}}})
        except RuntimeError as exc:
            result_error=exc
        cases=[(httpx.ReadTimeout("timeout "+url),"type=ReadTimeout status=None result=None"),
               (status_error,"type=HTTPStatusError status=403 result=None"),
               (result_error,"type=RuntimeError status=None result=30")]
        env={"G2B_SERVICE_KEY":"SECRETKEY","SERPAPI_API_KEY":"","TAVILY_API_KEY":""}
        for error,expected in cases:
            with patch.dict(os.environ,env), patch("main.procurement_lookup",side_effect=error), self.assertLogs("uvicorn.error","WARNING") as logs:
                r=TestClient(app).post("/api/market/compare",json=self.item).json()
            output="\n".join(logs.output)
            self.assertIn("market_provider_failure provider=g2b "+expected,output)
            self.assertNotIn("SECRETKEY",output)
            self.assertEqual(r["procurement_state"],"unavailable")
    def test_source_separation_and_priority(self):
        from market import estimate
        from procurement import estimate_procurement
        p=estimate_procurement(self.item,[self.record])
        record={"title":"삼성 AM130BN4DBH1 냉난방 실내기","url":"https://example.com/product","snippet":"판매가 650,000원","merchant":"판매처"}
        with patch.dict(os.environ,{"G2B_SERVICE_KEY":"test","SERPAPI_API_KEY":"test","TAVILY_API_KEY":"test"}), patch("main.procurement_lookup",return_value=p), patch("main.search",return_value={"results":[record]}) as req:
            r=TestClient(app).post("/api/market/compare",json=self.item).json()
            self.assertEqual(req.call_args.args[1],"serpapi")
            self.assertEqual(r["reference"],650000)
            self.assertEqual(r["procurement"]["reference"],735000)
    def test_serpapi_fallback(self):
        record={"title":"삼성 AM130BN4DBH1 냉난방 실내기","url":"https://example.com/product","snippet":"판매가 650,000원"}
        with patch.dict(os.environ,{"G2B_SERVICE_KEY":"","SERPAPI_API_KEY":"test","TAVILY_API_KEY":"test"}), patch("main.search",side_effect=[RuntimeError("limit"),{"results":[record]}]) as req:
            r=TestClient(app).post("/api/market/compare",json=self.item).json()
            self.assertEqual(req.call_count,2)
            self.assertEqual(r["reference"],650000)

    def test_shopping_exact_model_and_accessory_rejection(self):
        from market import estimate
        base={"url":"https://example.com/product","snippet":"판매가 650,000원"}
        exact=estimate(self.item,{"results":[dict(base,title="삼성 AM130BN4DBH1 무풍 4way 시스템 에어컨")]})
        self.assertEqual(exact["reference"],650000)
        accessory=estimate(self.item,{"results":[dict(base,title="AM130BN4DBH1 실내기 호환 리모컨")]})
        self.assertIsNone(accessory["reference"])

class ProviderErrorTests(unittest.TestCase):
    def test_upstream_http_failure_reason_and_no_duplicate(self):
        import httpx
        item={"name":"천정형(4웨이)","spec":"해체및철거","unit":"대","category":"시공"}
        for code, phrase in [(401,"인증 실패"),(403,"접근 권한"),(432,"서비스 이용 한도"),(429,"요청 한도"),(400,"요청 형식"),(503,"서버 장애")]:
            req=httpx.Request("POST","https://example.com/?api_key=secret-test")
            response=httpx.Response(code,request=req)
            exc=httpx.HTTPStatusError("secret-test",request=req,response=response)
            with self.subTest(code=code),patch.dict(os.environ,{"TAVILY_API_KEY":"test","SERPAPI_API_KEY":"","G2B_SERVICE_KEY":""}),patch("main.search",side_effect=exc),patch("main.benchmark",return_value=None):
                r=TestClient(app).post("/api/market/compare",json=item).json()
                self.assertEqual(r["status"],"error")
                self.assertIn(phrase,r["reason"])
                self.assertIn(f"HTTP {code}",r["reason"])
                self.assertEqual(r["provider_notices"],[])
                self.assertNotIn("secret-test",str(r))
