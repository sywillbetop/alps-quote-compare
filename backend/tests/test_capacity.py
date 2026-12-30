import unittest

from market import compare_record, matches_by_kilowatt, sizes_in


def match(spec, listing, name="멀티냉난방실외기"):
    item = {"name": name, "spec": spec, "category": "제품", "unit": "대"}
    record = {"title": f"{name} {listing}", "snippet": "판매가 900,000원",
              "url": "https://example.com/product"}
    return compare_record(item, record)


class CapacityTest(unittest.TestCase):
    def test_dual_capacity(self):
        for listing in ("8마력", "8HP", "8마력 60평"):
            with self.subTest(listing=listing):
                self.assertIsNotNone(match("8마력(60평)", listing))
        for listing in ("10마력", "10마력 60평", "8마력 58평", "60평"):
            self.assertIsNone(match("8마력(60평)", listing))
        self.assertIsNone(match("8마력(60평) 4way", "8마력 1way"))

    def test_confirmed_defaults(self):
        for size, kw in [(6, 2.3), (8, 3.2), (10, 4.0), (12, 4.7), (13, 5.2),
                         (15, 6.0), (17, 7.0), (18, 7.2), (20, 8.1), (23, 8.3),
                         (28, 10), (30, 11), (36, 13), (40, 14.5), (58, 21), (63, 23)]:
            with self.subTest(size=size):
                self.assertIsNotNone(match(f"{size}평 4way", f"4way {kw}kW", "멀티시스템실내기"))

    def test_nearest_and_ties(self):
        for size, kw in [(17, 7.2), (18, 7), (20, 8.3), (23, 8.1),
                         (17, 7.1), (18, 7.1), (15, 7.1), (20, 8.2), (23, 8.2), (6, 2.4)]:
            with self.subTest(size=size, kw=kw):
                self.assertIsNone(matches_by_kilowatt(sizes_in(f"{size}평"), sizes_in(f"{kw}kW")))
        self.assertEqual(matches_by_kilowatt(sizes_in("15평"), sizes_in("7.2kW")), "alternate")
        self.assertEqual(matches_by_kilowatt(sizes_in("17평"), sizes_in("7.09kW")), "default")
