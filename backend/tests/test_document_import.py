import unittest
from io import BytesIO
from zipfile import ZipFile
from fastapi.testclient import TestClient
from main import app
from document_import import read_other
class ImportTests(unittest.TestCase):
    def test_csv(self):
        resp=TestClient(app).post('/api/quotes/analyze',files={'file':('quote.csv','품목,수량,단가\n실내기,2,300000'.encode('utf-8'),'text/csv')})
        self.assertEqual(resp.status_code,200)
        self.assertIn('실내기 | 2 | 300000',resp.json()['text'])
    def test_hwpx(self):
        b=BytesIO()
        with ZipFile(b,'w') as z:z.writestr('Contents/section0.xml','<section><p><t>테스트 문서</t></p></section>')
        self.assertEqual(read_other(b.getvalue(),'.hwpx'),'테스트 문서')
    def test_txt(self):
        self.assertEqual(read_other('한글 문서'.encode('cp949'),'.txt'),'한글 문서')
