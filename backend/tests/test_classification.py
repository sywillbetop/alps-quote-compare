import json
import unittest
from pathlib import Path
from unittest.mock import patch

from quote_parser import classify, parse_excel


class ClassificationTests(unittest.TestCase):
    def test_shared(self):
        path = Path(__file__).resolve().parents[2] / "tests/fixtures/classify_cases.json"
        for case in json.loads(path.read_text(encoding="utf8")):
            with self.subTest(case=case):
                expected = case.pop("category")
                self.assertEqual(classify(**case), expected)

    def test_sections_and_continuation(self):
        header = ["NO.", "품명", "규격", "수량", "단위", "단가", "금액", "비고"]
        row = [1.0, "실내기", "", 2, "대", 100, 250]
        rows = [header, ["이전", *row[1:]], row, ["", "(ZZ123ABC)"],
                row, ["", "철거"], row, header, row]
        with patch("quote_parser.sheets", return_value=[("표", rows)]):
            data = parse_excel(b"", ".xls")
        items = data["items"]
        self.assertEqual([i["section"] for i in items], ["이전"] * 3 + ["철거", ""])
        self.assertEqual([i["category"] for i in items], ["", "제품", "", "", "제품"])
        self.assertEqual(items[1]["model"], "ZZ123ABC")
        self.assertEqual(items[1]["category_reason"], "rated")
        self.assertEqual(items[0]["amount_state"], "mismatch")
        self.assertEqual(data["summary"]["item_sum"], 1250)

    def test_description_and_section_keep_previous_item_for_later_model(self):
        header = ["NO.", "품명", "규격", "수량", "단위", "단가", "금액"]
        row = ["", "실외기", "", 1, "대", 100, 100]
        rows = [header, ["", "이전"], row, ["", "(추가 설명)"], ["", "(ZZ123ABC)"],
                row, ["", "신설"], ["", "(YY456DEF)"], row]
        with patch("quote_parser.sheets", return_value=[("표", rows)]):
            items = parse_excel(b"", ".xls")["items"]
        self.assertEqual([i["section"] for i in items], ["이전", "이전", "신설"])
        self.assertEqual([i["model"] for i in items], ["ZZ123ABC", "YY456DEF", ""])
        self.assertEqual([i["category"] for i in items], ["제품"] * 3)
