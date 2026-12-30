"""Regression tests for original cells in quote exception review."""
import unittest
from io import BytesIO
from openpyxl import Workbook
from quote_parser import parse_excel

class QuoteSourceTest(unittest.TestCase):
    def test_original_unpriced_and_bundle_values(self):
        wb=Workbook()
        ws=wb.active
        ws.append(["품명","규격","수량","단위","단가","금액","비고"])
        ws.append(["DESCRIPTION","MODEL","QUANTITY","UNIT","UNIT PRICE","TOTAL","NOTE"])
        ws.append(["냉매배관공사",None,20,"M",None,"재사용",None])
        ws.append(["기존시설철거공사",None,None,None,None,1200000,None])
        ws.append(["메인전원공사",None,None,None,None,"재사용",None])
        ws.append(["시설공임",None,2,"식",300000,700000,None])
        ws.append([None,None,None,None,"합계",1900000,"단위절삭"])
        f=BytesIO();wb.save(f)
        d=parse_excel(f.getvalue(),".xlsx")
        a,b,c,m=d["items"]
        self.assertEqual(a["source"]["amount"],"재사용")
        self.assertIsNone(a["amount"])
        self.assertEqual(b["source"]["quantity"],"")
        self.assertEqual(b["amount"],1200000)
        self.assertEqual(c["source"]["amount"],"재사용")
        self.assertEqual(m["source"]["unit_price"],"300000")
        self.assertEqual(m["amount"],700000)
        self.assertEqual(d["summary"]["item_sum"],1900000)
