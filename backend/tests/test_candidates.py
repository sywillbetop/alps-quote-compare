"""Listings the user may choose from when nothing matches automatically."""
import unittest
from market import candidates, compare_record


def item(name, spec="", category="제품", unit="대", brand="삼성"):
    return {"name": name, "spec": spec, "model": "", "brand": brand, "category": category, "unit": unit}


def record(title, price="1,000,000원", url=None):
    return {"url": url or "https://example.com/" + str(abs(hash(title))), "title": title, "snippet": "판매가 " + price}


class CandidateTest(unittest.TestCase):
    unit = item("멀티실내기(4웨이)", "30평형")

    def titles(self, target, *titles):
        return [c["title"] for c in candidates(target, [record(t) for t in titles])]

    def test_card_has_brand_model_price_and_link(self):
        card = candidates(self.unit, [record("삼성 천장형 에어컨 4way 30평 AM170BN4DBH1", "900,000원")])[0]
        self.assertEqual((card["brand"], card["model"], card["price"]), ("삼성", "AM170BN4DBH1", 900000))
        self.assertTrue(card["url"].startswith("https://"))
        self.assertEqual(self.titles(self.unit, "삼성 천장형 에어컨 4way 30평 AC110CS4DBC1SY"), [])

    def test_rental_used_and_other_goods_are_left_out(self):
        self.assertEqual(self.titles(self.unit,
            "삼성 에어컨 30평 렌탈", "삼성 에어컨 30평 중고", "삼성 에어컨 30평 3년약정",
            "삼성 에어컨 30평 60개월", "삼성 냉장고 300L", "LG 에어컨 30평", "삼성 에어컨 리모컨"), [])

    def test_unmarked_monthly_fees_are_left_out(self):
        # Seen live: rental shops list the monthly fee with no rental wording.
        for title, price in [("삼성 에어컨 천장형 4WAY 30평", "97,900원"), ("삼성 에어컨 4way 30평 3년/4년/5년", "970,000원")]:
            self.assertEqual(candidates(self.unit, [record(title, price)]), [], title)

    def test_other_unit_shapes_are_left_out(self):
        self.assertEqual(self.titles(self.unit,
            "삼성 벽걸이 에어컨", "삼성 스탠드 에어컨 17평", "삼성 투인원 에어컨", "삼성 에어컨 1way 30평"), [])

    def test_outdoor_unit_means_the_outdoor_unit_itself(self):
        target = item("멀티냉난방실외기", "8마력")
        self.assertEqual(self.titles(target,
            "삼성 에어컨 실외기포함 세트", "삼성 시스템에어컨 5실", "삼성 시스템에어컨 실외기 8마력"),
            ["삼성 시스템에어컨 실외기 8마력"])

    def test_tv_remote_is_not_an_aircon_remote(self):
        target = item("유선리모컨", category="자재", unit="개")
        self.assertEqual(self.titles(target,
            "삼성 TV 전용 리모컨", "삼성 벽걸이 에어컨 리모컨", "삼성 시스템에어컨 유선리모컨 MWR-WE13N"),
            ["삼성 시스템에어컨 유선리모컨 MWR-WE13N"])

    def test_parts_need_the_part_name(self):
        target = item("시스템분지관", category="자재", unit="개")
        self.assertEqual(self.titles(target, "삼성 분지관 MXJ-YA1509M", "삼성 삼치 순살 800g"), ["삼성 분지관 MXJ-YA1509M"])

    def test_at_most_five_with_matching_size_first(self):
        records = [record("삼성 에어컨 18평 모델%d" % n) for n in range(6)] + [record("삼성 에어컨 30평")]
        cards = candidates(self.unit, records)
        self.assertEqual(len(cards), 5)
        self.assertEqual(cards[0]["title"], "삼성 에어컨 30평")

    def test_labor_has_no_candidates(self):
        self.assertEqual(candidates(item("설치공임", category="시공"), [record("삼성 에어컨 설치 공임")]), [])


class MonthlyFeeTest(unittest.TestCase):
    """A typed model number must not turn a rental shop's monthly fee into a price."""
    def test_monthly_fee_with_the_exact_model_is_rejected(self):
        target = dict(item("멀티실내기(4웨이)", "30평형"), model="AC110CS4DBC1SY")
        title = "[삼성] 에어컨 천장형 4WAY 30평 AC110CS4DBC1SY"
        self.assertIsNone(compare_record(target, record(title, "97,900원")))
        self.assertIsNone(compare_record(target, record(title + " 3년/4년/5년", "900,000원")))
        self.assertIsNotNone(compare_record(target, record(title, "900,000원")))

    def test_card_of_another_size_is_marked(self):
        cards = candidates(item("멀티실내기(4웨이)", "30평형"), [record("삼성 에어컨 4way 48평")])
        self.assertFalse(cards[0]["size_match"])
