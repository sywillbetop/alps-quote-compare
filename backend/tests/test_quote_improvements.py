import unittest
from io import BytesIO
from openpyxl import Workbook
from quote_parser import parse_excel
from market import estimate,make_query

class QuoteImprovementsTests(unittest.TestCase):
    def test_single_header_and_exception_states(self):
        wb=Workbook();ws=wb.active
        ws.append(["품명","규격","수량","단위","단가","금액","비고"])
        ws.append(["배관자재일체","",None,None,None,400000,""])
        ws.append(["시설공임","",2,"식",300000,700000,""])
        ws.append(["냉매배관공사","",20,"M",None,"재사용",""])
        f=BytesIO();wb.save(f)
        rows=parse_excel(f.getvalue(),".xlsx")["items"]
        self.assertEqual([r["amount_state"] for r in rows],["amount_only","mismatch","reuse"])
        self.assertEqual(rows[0]["amount"],400000)
        self.assertEqual(rows[1]["amount"],700000)
        self.assertIsNone(rows[2]["amount"])
    def test_diagnostic_and_unmatched_listing_not_a_reference(self):
        item={"name":"멀티시스템냉방실외기","spec":"6마력","unit":"대","brand":"삼성","category":"제품","model":""}
        record={"title":"삼성 시스템 실외기 8마력","snippet":"판매가 1,500,000원","url":"https://example.com/a"}
        result=estimate(item,{"results":[record]})
        self.assertEqual(result["status"],"insufficient")
        self.assertIsNone(result["reference"])
        self.assertEqual(result["leads"][0]["listing_price"],1500000)
        self.assertTrue(result["diagnostics"])
        self.assertIn("시스템 에어컨",make_query(item))
