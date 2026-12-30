"""Rules the owner decided: other-maker parts are labelled, kW-only listings are converted."""
import unittest
from market import compare_record, benchmark


def item(name, spec="", category="자재", unit="개", brand="삼성", model=""):
    return {"name": name, "spec": spec, "model": model, "brand": brand, "category": category, "unit": unit}


def match(target, title):
    return compare_record(target, {"url": "https://example.com/p", "title": title, "snippet": "판매가 600,000원"})


class OtherMakerPartTest(unittest.TestCase):
    def test_other_maker_price_is_labelled(self):
        for name in ("시스템분지관", "유선리모컨", "무선리모컨"):
            result = benchmark(item(name))
            self.assertEqual(result["other_brand"], "LG", name)
            self.assertFalse(result["close"])
            self.assertIn("타사(LG) 참고", result["reason"])

    def test_same_or_unknown_maker_is_not_labelled(self):
        self.assertIsNone(benchmark(item("시스템분지관", brand="LG")).get("other_brand"))
        self.assertIsNone(benchmark(item("시스템분지관", brand="")).get("other_brand"))


class KilowattTest(unittest.TestCase):
    """평 and kW pairs taken from model numbers written in the owner's quotes."""

    def indoor(self, pyeong, model=""):
        return item("멀티시스템실내기", pyeong+"평형(4웨이)", "제품", "대", model=model)

    def listing(self, kw):
        return "삼성 시스템에어컨 실내기 4way 냉방 "+kw+"kW 난방 16.0kW"

    def test_confirmed_pairs_are_converted(self):
        for pyeong, kw in [("15", "7.2"), ("36", "13.0"), ("40", "14.5")]:
            found = match(self.indoor(pyeong), self.listing(kw))
            self.assertIsNotNone(found, pyeong)
            self.assertIn("kW 환산", found["excerpt"])

    def test_neighbouring_size_is_not_accepted(self):
        for pyeong, kw in [("17", "7.2"), ("36", "14.5"), ("40", "13.0")]:
            self.assertIsNone(match(self.indoor(pyeong), self.listing(kw)), pyeong)

    def test_unconfirmed_size_is_not_converted(self):
        self.assertIsNone(match(self.indoor("16"), self.listing("5.2")))

    def test_stated_pyeong_and_model_number_come_first(self):
        self.assertIsNone(match(self.indoor("15"), "삼성 시스템에어컨 실내기 4way 18평 7.2kW"))
        self.assertIsNone(match(self.indoor("15", "AM072BN4DBH1"), self.listing("7.2")))
