"""Owner decisions on 15평 capacity and maker-specific parts, plus a log line for every request."""
import os
import unittest
from unittest.mock import patch
import main
import market
import procurement
from quote_parser import assign_brands


def item(name, unit="대", category="제품", brand="삼성", spec="", model=""):
    return {"name": name, "unit": unit, "category": category, "brand": brand, "spec": spec, "model": model}


def compare(data):
    return main.compare_market(main.CompareItem(**data))


INDOOR = item("멀티시스템실내기", spec="15평형(4웨이)")


def listing(kw, price, host):
    return {"url": "https://%s/p" % host, "title": "삼성 시스템에어컨 실내기 4way %skW" % kw, "snippet": "판매가 " + price}


def run(records, providers=("serpapi",), per_provider=None):
    def search(query, provider):
        return {"query": query, "results": per_provider[provider] if per_provider else records}
    with patch.object(main, "configured", return_value=list(providers)), patch.object(main, "search", side_effect=search), \
         patch.dict(os.environ, {"G2B_SERVICE_KEY": ""}):
        return compare(INDOOR)


class FifteenPyeongTest(unittest.TestCase):
    def test_six_kw_comes_first(self):
        result = run([listing("7.2", "900,000원", "a.com"), listing("6.0", "700,000원", "b.com")])
        self.assertEqual((result["reference"], result.get("notice")), (700000, None))

    def test_seven_two_is_used_alone_and_announced(self):
        result = run([listing("7.2", "900,000원", "a.com")])
        self.assertEqual(result["reference"], 900000)
        self.assertIn("18평급", result["notice"])
        self.assertIn("18평급", result["reason"])

    def test_a_later_provider_with_six_kw_wins(self):
        result = run([], ("serpapi", "tavily"), {"serpapi": [listing("7.2", "900,000원", "a.com")], "tavily": [listing("6.0", "700,000원", "b.com")]})
        self.assertEqual((result["reference"], result.get("notice")), (700000, None))


class PartMakerTest(unittest.TestCase):
    def test_hose_is_a_shared_material(self):
        rows = [dict(name=n, spec="", model="", note="삼성" if "실내기" in n else "") for n in ("실내기", "시스템분지관", "유선리모컨", "실내기유연호스", "삼성 플렉시블호스")]
        assign_brands(rows, [])
        self.assertEqual([r.get("brand", "") for r in rows], ["삼성", "삼성", "삼성", "", ""])

    def test_server_ignores_a_maker_sent_for_a_hose(self):
        result = compare(item("실내기유연호스", "식", "자재"))
        self.assertEqual(result["status"], "site_check")
        with patch.object(main, "configured", return_value=[]), patch.object(main, "benchmark", return_value=None) as fallback:
            compare(item("실내기유연호스", "개", "자재"))
        self.assertEqual(fallback.call_args.args[0]["brand"], "")


class RequestLogTest(unittest.TestCase):
    def logged(self, data, **search):
        with patch.object(main, "configured", return_value=["tavily"]), patch.object(main, "search", **search), \
             patch.dict(os.environ, {"G2B_SERVICE_KEY": ""}), self.assertLogs("uvicorn.error", "INFO") as logs:
            compare(data)
        return "\n".join(logs.output)

    def test_every_path_leaves_one_line_without_the_item_name(self):
        lump = self.logged(item("냉매충전공사", "식", "시공"))
        self.assertIn("market_compare category=시공 path=lump status=site_check", lump)
        fixed = self.logged(item("냉매배관공사", "m", "시공"))
        self.assertIn("path=fixed status=benchmark", fixed)
        self.assertNotIn("냉매배관", lump + fixed)

    def test_limit_and_failure_are_logged_with_the_reason(self):
        for error, reason in [(main.UsageLimitError("x"), "limit"), (main.UsageStorageError("x"), "storage"), (ValueError("x"), "error")]:
            line = self.logged(item("시스템분지관", "개", "자재"), side_effect=error)
            self.assertIn("market_filter provider=tavily skipped=" + reason, line)
            self.assertIn("path=search", line)

    def test_skipped_procurement_says_why(self):
        for data, reason in [(item("전열교환기"), "분류 대상 아님"), (item("시스템실내기"), "용량 정보 부족")]:
            with self.assertLogs("uvicorn.error", "INFO") as logs, patch.dict(os.environ, {"G2B_SERVICE_KEY": "x"}):
                self.assertIsNone(procurement.lookup(data))
            self.assertIn("market_filter provider=g2b skipped=" + reason, "\n".join(logs.output))
