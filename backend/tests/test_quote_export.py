import unittest
from io import BytesIO
from openpyxl import load_workbook
from fastapi.testclient import TestClient
from main import app

class QuoteExportTest(unittest.TestCase):
    def test_export(self):
        r = TestClient(app).post('/api/quotes/export', json={
            'meta': {'site':'=1+1','unknown':['양중']},
            'items':[{'name':'실내기','quantity':3,'unit':'대','unit_price':123456},
                     {'name':'배선','quantity':None,'unit':'m','unit_price':None}],
            'vat':True})
        self.assertEqual(r.status_code, 200)
        w=load_workbook(BytesIO(r.content)).active
        self.assertEqual(w['B2'].data_type,'s')
        self.assertEqual(w['C6'].value,3)
        self.assertIsNone(w['E7'].value)
        self.assertIn('COUNT', w['F10'].value)
        self.assertEqual(w['A10'].value,'포함 항목 견적 합계')
