import unittest
from market import compare_record, benchmark, make_query
from quote_parser import classify
from synonyms import canonical

SAME = [
    ("시스템분지관", "시스템분기관"), ("시스템분지관", "y분지관"), ("유선리모컨", "유선리모콘"),
    ("유연호스", "실내기유연호스"), ("유연호스", "플렉시블호스"), ("후렉시블배관공사", "플렉시블배관공사"),
    ("후렉시블공사", "호렉시블공사"), ("실외기받침대", "실외기받침다이"), ("실외기받침대", "실외기거치대"),
    ("중장비대여", "중장비임대"), ("배수펌프", "드레인펌프"), ("실외기풍향가이드", "실외기바람막이"),
    ("진공및냉매충전", "냉매가스충전"), ("pvc드레인공사", "pvc드레인배관공사"), ("시설공임", "설치공임"),
    ("실내전원및통신공사", "실내외통신및전원공사"), ("실내전원및통신공사", "실내외통신및실내전원"),
    ("메인전원공사", "메인전원배선공사"), ("라인디퓨저", "라인디퓨져"), ("천장형1웨이", "천정형1way"),
    ("시스템분지관", "y조인트"), ("시스템분지관", "리프넷"), ("냉매배관공사", "동배관공사"),
    ("코아타공", "코어타공"), ("드레인호스", "배수호스"), ("후렉시블", "자바라덕트"),
]
DIFFERENT = [("덕트분기관", "시스템분지관"), ("후렉시블배관공사", "냉매배관공사"), ("유선리모컨", "무선리모컨")]


def item(name, spec="", category="자재", unit="개", brand=""):
    return {"name": name, "spec": spec, "model": "", "brand": brand, "category": category, "unit": unit}


def accepted(target, title):
    return compare_record(target, {"url": "https://example.com/p", "title": title, "snippet": "판매가 600,000원"}) is not None


class SynonymTest(unittest.TestCase):
    def test_same_part_written_differently(self):
        for a, b in SAME:
            self.assertEqual(canonical(a), canonical(b), (a, b))

    def test_different_parts_stay_different(self):
        for a, b in DIFFERENT:
            self.assertNotEqual(canonical(a), canonical(b), (a, b))

    def test_listing_with_another_word_is_accepted(self):
        self.assertTrue(accepted(item("유선리모컨"), "유선 리모콘"))
        self.assertTrue(accepted(item("시스템분기관"), "Y분지관"))
        self.assertTrue(accepted(item("실내기유연호스"), "에어컨 플렉시블호스"))

    def test_unit_written_without_the_word_indoor(self):
        target = item("천정형냉난방(1웨이)", "8평형", "제품", "대", "삼성")
        self.assertTrue(accepted(target, "삼성 천장형 냉난방 시스템에어컨 1way 8평"))
        self.assertFalse(accepted(target, "삼성 천장형 냉난방 시스템에어컨 4way 8평"))
        self.assertIn("실내기", make_query(target))
        self.assertEqual(classify("천정형(1웨이)", "", ""), "제품")
        self.assertEqual(classify("천정형(4웨이)", "해체및철거", ""), "시공")

    def test_reference_price_is_not_borrowed_from_another_job(self):
        self.assertIsNone(benchmark(item("철거및시설공임", category="시공", unit="식")))
        self.assertIsNone(benchmark(item("덕트분기관")))
        self.assertIsNotNone(benchmark(item("드레인펌프")))


class SearchQueryTest(unittest.TestCase):
    def test_query_keeps_the_wording_of_the_estimate(self):
        for name, word in [("시스템분지관", "시스템분지관"), ("진공및냉매충전", "진공및냉매충전"), ("실내전원및통신공사", "실내전원및통신공사")]:
            self.assertIn(word, make_query(item(name)), name)

    def test_convertible_is_searched_as_a_ceiling_unit(self):
        # Live search: "컨버터블" returned kimchi refrigerators.
        query = make_query(item("천정형냉난방(컨버터블)", "23평", "제품", "대", "LG"))
        self.assertEqual(query, "LG 천장형 냉난방기 23평")

    def test_model_number_alone_is_the_query(self):
        target = item("멀티형냉난방실내기", "36평형(4웨이)", "제품", "대", "삼성")
        target["model"] = "AM130BN4DBH1"
        self.assertEqual(make_query(target), "AM130BN4DBH1")

    def test_queries_carry_no_long_tail(self):
        for target in [item("멀티실내기(4웨이)", "30평형", "제품", "대"), item("유선리모컨"), item("시스템분지관")]:
            query = make_query(target)
            for word in ("업소용", "판매 가격", "-중고", "-냉장고", "자재 단가"):
                self.assertNotIn(word, query)

    def test_samsung_multi_indoor_unit_uses_the_series_name(self):
        self.assertEqual(make_query(item("멀티실내기(4웨이)", "30평형", "제품", "대", "삼성")), "삼성 DVM 실내기 4way 30평")

    def test_lg_parts_are_searched_by_product_code(self):
        self.assertIn("PREMTB001", make_query(item("유선리모컨", brand="LG")))
        self.assertNotIn("PREMTB001", make_query(item("유선리모컨", brand="삼성")))

    def test_indoor_listing_that_excludes_the_outdoor_unit(self):
        target = item("멀티형냉난방실내기", "36평형(4웨이)", "제품", "대", "삼성")
        target["model"] = "AM130BN4DBH1"
        self.assertTrue(accepted(target, "삼성 멀티 4Way 시스템 에어컨 AM130BN4DBH1 36평형 실외기별도"))
        self.assertFalse(accepted(target, "삼성 AM130BN4DBH1 실외기 36평형"))

    def test_dvm_counts_as_a_samsung_multi_system(self):
        target = item("멀티실내기(4웨이)", "30평형", "제품", "대", "삼성")
        self.assertTrue(accepted(target, "삼성 DVM 실내기 4way 30평"))

    def test_other_product_code_is_not_evidence(self):
        target = item("유선리모컨", brand="LG")
        self.assertTrue(accepted(target, "LG 유선리모컨 PREMTB001"))
        self.assertFalse(accepted(target, "LG PREMTA211 유선리모컨"))

    def test_duct_unit_keeps_its_shape_in_the_query(self):
        self.assertIn("덕트", make_query(item("멀티형냉난방실내기", "고정압매립덕트(40평)", "제품", "대", "삼성")))

    def test_monthly_contract_is_not_a_sale_price(self):
        target = item("멀티실내기(4웨이)", "30평형", "제품", "대")
        for tail in ("3년약정", "60개월"):
            self.assertFalse(accepted(target, "삼성 시스템에어컨 멀티 실내기 4way 30평 " + tail), tail)

    def test_direction_count_is_kept_in_the_query(self):
        for name, spec in [("천정형(1웨이)", ""), ("천정형냉난방(4웨이)", "8평형"), ("멀티형냉난방실내기", "15평형(4웨이)")]:
            query = make_query(item(name, spec, "제품", "대"))
            self.assertIn("way", query, name)

    def test_duct_or_drain_branch_is_not_a_refrigerant_branch(self):
        self.assertFalse(accepted(item("시스템분지관"), "덕트 분지관"))
        self.assertFalse(accepted(item("시스템분지관"), "PVC 배수 분기관"))
