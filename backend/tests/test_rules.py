"""Project rules: labelled fixed prices, lump-sum rows, and a log of what was filtered out."""
import os
import unittest
from unittest.mock import patch, MagicMock
import market
import main
import procurement


def item(name, unit="개", category="자재", brand="", spec="", model=""):
    return {"name": name, "unit": unit, "category": category, "brand": brand, "spec": spec, "model": model}


def compare(data):
    return main.compare_market(main.CompareItem(**data))


class FixedPriceTest(unittest.TestCase):
    def test_built_in_price_is_marked_fixed(self):
        result = market.benchmark(item("냉매배관공사", "m", "시공"))
        self.assertTrue(result["fixed"])
        self.assertIn("고정 참고가", result["reason"])


class LumpSumTest(unittest.TestCase):
    def test_work_priced_as_a_lump_sum_is_not_compared_publicly(self):
        with patch.object(main, "search") as search:
            for unit in ("식", "1식", "일식"):
                result = compare(item("냉매충전공사", unit, "시공"))
                self.assertEqual(result["status"], "site_check", unit)
                self.assertIsNone(result["reference"])
            self.assertEqual(compare(item("배관자재일체", "식"))["status"], "site_check")
            search.assert_not_called()

    def test_equipment_priced_as_a_lump_sum_needs_its_specification(self):
        with patch.object(main, "search") as search:
            for name in ("천정형(1웨이)", "전열교환기"):
                self.assertEqual(compare(item(name, "식", "제품"))["status"], "spec_check", name)
            search.assert_not_called()


class FilterLogTest(unittest.TestCase):
    def test_counts_and_reasons_are_logged_without_query_or_titles(self):
        payload = {"query": "비밀검색어", "raw_count": 5, "results": [
            {"url": "https://example.com/a", "title": "성보식품 단삼", "snippet": "판매가 18,000원"}]}
        with patch.object(main, "configured", return_value=["serpapi"]), \
             patch.object(main, "search", return_value=payload), patch.dict(os.environ, {"G2B_SERVICE_KEY": ""}), \
             self.assertLogs("uvicorn.error", "INFO") as logs:
            compare(item("시스템분지관", brand="삼성"))
        line = "\n".join(logs.output)
        self.assertIn("market_filter provider=serpapi raw=5 usable=1 passed=0 rejected=1", line)
        self.assertIn("제조사 확인 불가:1", line)
        self.assertNotIn("단삼", line)
        self.assertNotIn("비밀검색어", line)

    def test_procurement_rows_are_counted_with_reasons(self):
        target = item("멀티형냉난방실내기", "대", "제품", spec="36평")
        with patch.object(procurement, "catalog", return_value=[{"dtilPrdctClsfcNo": "1"}]), \
             patch.dict(os.environ, {"G2B_SERVICE_KEY": "x"}), self.assertLogs("uvicorn.error", "INFO") as logs:
            self.assertIsNone(procurement.lookup(target))
        self.assertIn("market_filter provider=g2b raw=1 passed=0 rejected=1", "\n".join(logs.output))

    def test_listings_dropped_before_matching_are_logged_too(self):
        response = MagicMock()
        response.json.return_value = {"shopping_results": [
            {"link": "https://example.com/1", "title": "a", "price": "1,000원", "second_hand_condition": "used"},
            {"link": "https://example.com/2", "title": "b", "price": "1,000원", "installment": {}},
            {"link": "https://example.com/3", "title": "c", "price": "1,000원", "installment": {"months": 3}},
            {"link": "https://example.com/4", "title": "d", "price": ""}]}
        with patch.object(market, "allowed", return_value=True), patch.object(market.httpx, "get", return_value=response), \
             patch.dict(os.environ, {"SERPAPI_API_KEY": "x", "G2B_SERVICE_KEY": ""}), \
             patch.object(main, "configured", return_value=["serpapi"]), self.assertLogs("uvicorn.error", "INFO") as logs:
            market._cache.clear()
            compare(item("시스템분지관", brand="삼성"))
        line = "\n".join(logs.output)
        self.assertIn("raw=4 usable=1 passed=0 rejected=4", line)
        for reason in ("중고 상품:1", "할부 상품:1", "가격 표시 없음:1"):
            self.assertIn(reason, line)

    def test_empty_shopping_result_is_not_reported_as_an_outage(self):
        response = MagicMock()
        response.json.return_value = {"error": "Google hasn't returned any results for this query."}
        with patch.object(market, "allowed", return_value=True), patch.object(market.httpx, "get", return_value=response), \
             patch.dict(os.environ, {"SERPAPI_API_KEY": "x"}):
            self.assertEqual(market.search("결과 없는 검색", "serpapi")["results"], [])
