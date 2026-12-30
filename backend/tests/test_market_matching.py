import unittest
from io import BytesIO
from openpyxl import Workbook
from market import compare_record, benchmark
from quote_parser import parse_excel


def item(name, spec, brand="삼성", category="제품", unit="대"):
    return {"name": name, "spec": spec, "model": "", "brand": brand, "category": category, "unit": unit}


def accepted(target, title):
    record = {"url": "https://example.com/p", "title": title, "snippet": "판매가 600,000원"}
    return compare_record(target, record) is not None


class UnitMatchingTest(unittest.TestCase):
    indoor = item("멀티시스템실내기", "8평형(1웨이)")
    outdoor = item("멀티시스템냉방실외기", "6마력")

    def test_natural_product_titles_match(self):
        self.assertTrue(accepted(self.indoor, "삼성 시스템에어컨 실내기 1웨이 8평"))
        self.assertTrue(accepted(self.indoor, "삼성 시스템에어컨 실내기 1WAY 8평형"))
        self.assertTrue(accepted(self.outdoor, "삼성 시스템에어컨 냉방 실외기 6마력"))
        self.assertTrue(accepted(self.outdoor, "삼성 멀티 냉방 실외기 6HP"))

    def test_number_is_not_matched_inside_a_bigger_number(self):
        self.assertFalse(accepted(self.indoor, "삼성 시스템에어컨 실내기 1웨이 18평"))
        self.assertFalse(accepted(self.outdoor, "삼성 시스템에어컨 냉방 실외기 16마력"))

    def test_different_product_is_rejected(self):
        self.assertFalse(accepted(self.outdoor, "삼성 시스템에어컨 냉난방 실외기 6마력"))
        self.assertFalse(accepted(self.indoor, "삼성 벽걸이 에어컨 실내기 1웨이 8평"))
        self.assertFalse(accepted(self.indoor, "LG 시스템에어컨 실내기 1웨이 8평"))
        self.assertFalse(accepted(self.indoor, "삼성 시스템에어컨 실내기 4웨이 8평"))


class BenchmarkTest(unittest.TestCase):
    def test_flexible_duct_is_not_priced_as_refrigerant_pipe(self):
        self.assertIsNone(benchmark(item("후렉시블배관공사", "125*100", "", "시공", "식")))


class SummarySheetBrandTest(unittest.TestCase):
    def parse(self, *summary_lines):
        wb = Workbook()
        summary = wb.active
        summary.title = "견적서"
        for line in summary_lines:
            summary.append(["A", line, 1000])
        detail = wb.create_sheet("세부사항")
        detail.append(["품명", "규격", "수량", "", "단가", "금액", "비고"])
        detail.append(["멀티시스템실내기", "8평형(1웨이)", 1, "대", 1000, 1000, "와이파이"])
        detail.append(["전열교환기", "100CMH", 1, "대", 1000, 1000, "힘펠"])
        buf = BytesIO()
        wb.save(buf)
        return {i["name"]: i for i in parse_excel(buf.getvalue(), ".xlsx")["items"]}

    def test_brand_on_summary_sheet_applies_to_units_only(self):
        items = self.parse("삼성 주거용냉방 제품대")
        self.assertEqual(items["멀티시스템실내기"].get("brand"), "삼성")
        self.assertEqual(items["전열교환기"].get("brand"), "힘펠")  # its own note, not the summary

    def test_two_brands_on_summary_sheet_are_not_guessed(self):
        items = self.parse("삼성 냉방 제품대", "LG 냉난방 제품대")
        self.assertIsNone(items["멀티시스템실내기"].get("brand"))


class BrandEvidenceTest(unittest.TestCase):
    def parse(self, *rows):
        wb = Workbook()
        ws = wb.active
        ws.append(["품명", "규격", "수량", "", "단가", "금액", "비고"])
        for name, spec, note in rows:
            ws.append([name, spec, 1, "대", 1000, 1000, note])
        buf = BytesIO()
        wb.save(buf)
        return [i.get("brand") for i in parse_excel(buf.getvalue(), ".xlsx")["items"]]

    def test_indoor_units_and_parts_follow_the_outdoor_unit(self):
        self.assertEqual(self.parse(("냉방실외기", "12마력", "삼성신형"), ("냉방실내기", "8평", "주방"),
                                    ("시스템분지관", "", ""), ("유선리모컨", "", ""), ("시설공임", "", "")),
                         ["삼성", "삼성", "삼성", "삼성", None])

    def test_product_line_and_model_number_identify_the_maker(self):
        self.assertEqual(self.parse(("실내기", "30평", "무풍")), ["삼성"])
        self.assertEqual(self.parse(("실외기 AM300AXVGHH1", "30마력", "")), ["삼성"])
        self.assertEqual(self.parse(("실내기", "30평", "휘센")), ["LG"])

    def test_mixed_makers_are_not_guessed(self):
        self.assertEqual(self.parse(("실외기", "8마력", "삼성"), ("실외기", "5마력", "LG"), ("실내기", "8평", "")),
                         ["삼성", "LG", None])

    def test_relocated_unit_of_another_maker_does_not_change_the_project_maker(self):
        self.assertEqual(self.parse(("실외기", "8마력", "삼성"), ("이전시설", "18평스탠드(엘지)", ""), ("실내기", "8평", ""))[2],
                         "삼성")

    def test_units_named_without_indoor_or_outdoor_are_equipment(self):
        self.assertEqual(self.parse(("천정형냉난방(컨버터블)", "23평", "LG"), ("유선리모컨", "", "")), ["LG", "LG"])
        self.assertEqual(self.parse(("실외기", "8마력", "삼성"), ("멀티형냉난방(4웨이)", "30평", ""),
                                    ("실외기받침대", "", ""), ("실외기시설공임", "", "")), ["삼성", "삼성", None, None])


class BrandDictionaryTest(unittest.TestCase):
    def test_common_hvac_brands_and_their_aliases_are_found(self):
        from brands import makers_in
        for text, brand in [("Samsung 시스템", "삼성"), ("휘센", "LG"), ("오텍 캐리어", "캐리어"), ("DAIKIN", "다이킨"),
                            ("센추리", "센추리"), ("귀뚜라미", "귀뚜라미"), ("경동나비엔", "경동")]:
            self.assertEqual(makers_in(text), {brand}, text)
        self.assertEqual(makers_in("ALGORITHM"), set())

    def test_listing_may_use_another_spelling_of_the_brand(self):
        target = item("멀티시스템실내기", "8평형(1웨이)")
        self.assertTrue(accepted(target, "Samsung 시스템에어컨 실내기 1way 8평"))
