import unittest

from market import extract_krw


class PriceCommaTests(unittest.TestCase):
    def test_bare_commas_are_ignored(self):
        for text in ("설치비, 원산지", "가격 ₩, 문의"):
            with self.subTest(text=text):
                self.assertEqual(extract_krw(text), [])

    def test_stray_comma_preserves_real_price(self):
        self.assertEqual(extract_krw("설치비, 원산지 국내, 가격 12,000원"), [12_000])

    def test_normal_prices(self):
        for text, amount in (("1,000원", 1000), ("₩1,000", 1000), ("50만원", 500_000)):
            with self.subTest(text=text):
                self.assertEqual(extract_krw(text), [amount])
