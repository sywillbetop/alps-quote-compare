import os
import unittest
from unittest.mock import patch

import main
from model_code import parse, strip_suffix

SET = "AC110CS4DBC1SY"
BASE = SET[:-2]
INDOOR = "AC110CN4DBC1"
OUTDOOR = "AC110CXADBC1"


class ModelCodeTest(unittest.TestCase):
    def test_codes(self):
        for code, kw, kind in [(SET, 11, "set"), (INDOOR, 11, "indoor"),
                               (OUTDOOR, 11, "outdoor"), ("AM080AXVHHH1", 8, "outdoor"),
                               ("AM170BN4DBH1", 17, "indoor")]:
            self.assertEqual(parse(code), dict(series=code[:2], capacity_kw=kw,
                                               kind=kind, base=code.removesuffix("SY")))
        for code in (None, "", "AC110SC4DBC1", "AB110CS4DBC1", "AM80AXVHHH1"):
            self.assertIsNone(parse(code))
        self.assertEqual(strip_suffix(BASE + "ST"), BASE + "ST")
        self.assertEqual(strip_suffix(SET), BASE)

    def compare(self, listings, model=SET, name="에어컨", providers=("serpapi",)):
        def search(query, provider):
            code = listings.get(query, listings.get("*"))
            codes = code if isinstance(code, list) else [code]
            records = [{"title": "삼성 " + name + " 30평 " + value,
                        "snippet": "판매가 800,000원", "url": "https://example.org/" + value} for value in codes if value]
            return {"query": query, "results": records}

        row = main.CompareItem(category="제품", name=name, spec="30평", brand="삼성", unit="대", model=model)
        with patch.dict(os.environ, {"G2B_SERVICE_KEY": ""}), patch.object(main, "benchmark", return_value=None), \
             patch.object(main, "configured", return_value=providers), patch.object(main, "search", side_effect=search) as calls:
            result = main.compare_market(row)
        self.queries = [c.args[0] for c in calls.call_args_list]
        return result

    def test_stop(self):
        self.assertEqual(self.compare({SET: SET})["match_level"], "exact")
        self.assertEqual(self.queries, [SET])
        self.assertEqual(self.compare({BASE: BASE})["match_level"], "suffix")
        self.assertEqual(self.queries, [SET, BASE])
        self.assertEqual(self.compare({BASE: SET}, BASE)["match_level"], "suffix")
        self.assertEqual(self.queries, [BASE])

    def test_components(self):
        result = self.compare({INDOOR: INDOOR, OUTDOOR: OUTDOOR})
        self.assertEqual((result["match_level"], result["reference"]), ("components", 1600000))
        self.assertEqual(len(result["evidence"]), 2)
        self.assertEqual(self.queries, [SET, BASE, INDOOR, OUTDOOR])
        result = self.compare({INDOOR: INDOOR})
        self.assertIsNone(result["reference"])
        self.assertFalse(result["evidence"])
        self.assertFalse(result["candidates"])

    def test_keyword(self):
        for code in ("", "AM080AXVHHH1"):
            result = self.compare({"*": "AM170BN4DBH1"}, code)
            self.assertEqual((result["match_level"], result["reference"]), ("keyword", 800000))
            self.assertEqual(self.queries[-1], "삼성 에어컨 30평")
            if not code:
                self.assertEqual(len(self.queries), 1)

    def test_cap(self):
        result = self.compare({}, providers=("serpapi", "tavily"))
        self.assertEqual(len(self.queries), 6)
        self.assertIsNone(result["reference"])

    def test_mode(self):
        result = self.compare({"*": SET}, name="냉난방 에어컨")
        self.assertIsNone(result["reference"])
        self.assertFalse(result["candidates"])
        self.assertNotIn(INDOOR, self.queries)

    def test_multi(self):
        for code in (SET, INDOOR, OUTDOOR):
            result = self.compare({"*": code}, "", "멀티 시스템 실내기")
            self.assertIsNone(result["reference"])
            self.assertFalse(result["candidates"])
            self.assertEqual(result["diagnostics"][0]["reason"], "멀티 견적과 다른 AC 단품 세트")

    def test_other_series_excluded_in_both_directions(self):
        am = "AM170BN4DBH1"
        for model, other in [(SET, am), (am, SET)]:
            with self.subTest(model=model):
                result = self.compare({model: model + " " + other, "*": other}, model)
                self.assertEqual(result["match_level"], "keyword")
                self.assertIsNone(result["reference"])
                self.assertFalse(result["candidates"])
                self.assertIn("AC/AM", result["diagnostics"][0]["reason"])

    def test_other_series_in_suffix_and_component_listings(self):
        am = " AM170BN4DBH1"
        result = self.compare({BASE: BASE + am, INDOOR: INDOOR + am, OUTDOOR: OUTDOOR})
        self.assertIn(INDOOR, self.queries)
        self.assertIsNone(result["reference"])
        self.assertFalse(result["candidates"])

    def test_mixed_series_without_known_model(self):
        for model in ("", "UNKNOWN"):
            result = self.compare({"*": [SET, "AM170BN4DBH1"]}, model)
            self.assertEqual(result["status"], "inconsistent")
            self.assertIsNone(result["reference"])
            self.assertIn("AC와 AM", result["reason"])
