import unittest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from main import app
import quote_store as q

class QuoteStoreTests(unittest.TestCase):
    def setup_env(self):
        return patch.dict("os.environ",{"QUOTE_STORAGE_PASSWORD":"1234","QUOTE_SESSION_SECRET":"x"*48,"DATABASE_URL":"postgresql://test.invalid/db"})

    def test_token_expiry_signature_and_rotation(self):
        with self.setup_env():
            _,signing=q._settings()
            token=q._token(signing,now=1000)
            self.assertTrue(q._valid(token,signing,now=1001))
            self.assertFalse(q._valid(token,signing,now=44201))
            self.assertFalse(q._valid(token+"0",signing,now=1001))
            with patch.dict("os.environ",{"QUOTE_STORAGE_PASSWORD":"5678"}):
                self.assertFalse(q._valid(token,q._settings()[1],now=1001))

    def test_all_private_endpoints_require_token(self):
        with self.setup_env():
            c=TestClient(app)
            self.assertEqual(c.get("/api/vault/quotes").status_code,401)
            self.assertEqual(c.get("/api/vault/quotes/invalid").status_code,401)
            self.assertEqual(c.post("/api/vault/quotes",json={}).status_code,401)
            self.assertEqual(c.post("/api/vault/history",json={"name":"실외기","unit":"대"}).status_code,401)
        with patch.dict("os.environ",{"QUOTE_STORAGE_PASSWORD":""}):
            self.assertEqual(TestClient(app).get("/api/vault/quotes").status_code,503)

    def test_pin_configuration_requires_four_ascii_digits(self):
        with self.setup_env():
            for invalid in ("", "123", "12345", "abcd", "１２３４", "1234\n", "test-only-password"):
                with self.subTest(invalid=invalid), patch.dict("os.environ", {"QUOTE_STORAGE_PASSWORD":invalid}):
                    self.assertEqual(TestClient(app).get("/api/vault/quotes").status_code,503)
            with patch.dict("os.environ", {"QUOTE_STORAGE_PASSWORD":"0123"}):
                self.assertEqual(q._settings()[0],"0123")

    def test_scope_and_amount_rules(self):
        a=q.StoredItem(name="냉매배관",spec="동관 15mm",category="시공",unit="m",quantity=20,unit_price=20000)
        self.assertEqual(q.item_amount(a,"estimate"),400000)
        self.assertNotEqual(q.match_key(a),q.match_key(a.model_copy(update={"unit":"식"})))
        self.assertNotEqual(q.match_key(a),q.match_key(a.model_copy(update={"spec":"동관 9mm"})))
        self.assertEqual(q.history_price(a),20000)
        self.assertIsNone(q.history_price(a.model_copy(update={"excluded":True})))
        self.assertIsNone(q.history_price(a.model_copy(update={"review":True})))
        self.assertIsNone(q.match_key(q.PriceIdentity(name="실내기",category="제품",unit="대")))
        self.assertIsNone(q.match_key(q.PriceIdentity(name="실내기",category="제품",unit="대",spec="18평")))
        self.assertEqual(q.match_key(q.PriceIdentity(name="실내기",category="제품",unit="대",model="ABC123",brand="LG")),q.match_key(q.PriceIdentity(name="시스템에어컨",category="제품",unit="대",model="abc123",brand="엘지")))

    def test_preserves_explicit_amount_and_vat(self):
        item=q.StoredItem(name="시설공임",unit="식",category="시공",quantity=2,unit_price=350000,originalAmount=700000,decision="original")
        self.assertEqual(q.item_amount(item,"comparison"),700000)
        data=q.SaveQuote(title="테스트",kind="estimate",items=[item.model_copy(update={"fixed_amount":700000})],vat=True)
        self.assertEqual(q.total_for(data),770000)
        self.assertIsNone(q.total_for(data.model_copy(update={"items":[item.model_copy(update={"review":True})]})))

    def test_save_and_list_authorized(self):
        conn=MagicMock()
        conn.__enter__.return_value=conn
        def execute(sql,params=None):
            result=MagicMock()
            if "SELECT count(*) FROM alps_quote" in sql or "pg_total_relation_size" in sql:result.fetchone.return_value=(0,)
            elif "SELECT id::text" in sql:result.fetchall.return_value=[]
            return result
        conn.execute.side_effect=execute
        with self.setup_env(),patch.object(q,"_schema"),patch.object(q,"_connect",return_value=conn):
            _,signing=q._settings();headers={"Authorization":"Bearer "+q._token(signing)}
            c=TestClient(app)
            res=c.post("/api/vault/quotes",headers=headers,json={"title":"테스트","kind":"estimate","items":[{"name":"실외기","unit":"대","model":"AB123","category":"제품","quantity":1,"unit_price":1000000}]})
            self.assertEqual(res.status_code,200,res.text)
            self.assertEqual(res.headers["cache-control"],"no-store")
            self.assertTrue(any("INSERT INTO alps_quote(" in x.args[0] for x in conn.execute.call_args_list))
            res=c.get("/api/vault/quotes",headers=headers);self.assertEqual(res.status_code,200)
            self.assertEqual(res.json()["quotes"],[])

    def test_login_failure_and_rate_limit(self):
        conn=MagicMock()
        conn.__enter__.return_value=conn
        conn.execute.return_value.fetchone.return_value=(0,)
        with self.setup_env(),patch.object(q,"_schema"),patch.object(q,"_connect",return_value=conn):
            c=TestClient(app)
            self.assertEqual(c.post("/api/vault/login",json={"password":"wrong"}).status_code,401)
            self.assertTrue(any("INSERT INTO alps_quote_login_attempt" in x.args[0] for x in conn.execute.call_args_list))
            self.assertEqual(c.post("/api/vault/login",json={"password":"1234"}).status_code,200)
            conn.execute.return_value.fetchone.return_value=(10,)
            self.assertEqual(c.post("/api/vault/login",json={"password":"1234"}).status_code,429)
