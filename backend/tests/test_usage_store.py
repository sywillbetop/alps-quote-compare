import unittest
from unittest.mock import patch, MagicMock
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from fastapi.testclient import TestClient
from main import app
import usage_store as u

class UsageStoreTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict("os.environ",{"DATABASE_URL":"","MARKET_DAILY_LIMIT":"3","MARKET_MONTHLY_LIMIT":"10","TAVILY_MONTHLY_LIMIT":"","SERPAPI_MONTHLY_LIMIT":"","G2B_MONTHLY_LIMIT":""})
        self.env.start()
        u._MEMORY.clear()
        u._initialized=False
        self.addCleanup(self.env.stop)

    def test_atomic_memory_quota_and_api(self):
        with ThreadPoolExecutor(max_workers=10) as pool:
            self.assertEqual(sum(pool.map(lambda _:u.reserve("tavily"),range(20))),3)
        self.assertTrue(u.reserve("serpapi"))
        response=TestClient(app).get("/api/market/usage")
        self.assertEqual(response.status_code,200)
        d=response.json()
        self.assertEqual(d["storage"],"memory")
        a=d["providers"][0]
        self.assertEqual((a["daily_used"],a["daily_remaining"],a["monthly_remaining"]),(3,0,7))
        self.assertIsNotNone(a["last_call_at"])

    def test_postgres_atomic_reservation_path(self):
        conn=MagicMock()
        conn.__enter__.return_value=conn
        now=datetime.now(timezone.utc)
        conn.execute.side_effect=[MagicMock(),MagicMock(),MagicMock(),MagicMock(),MagicMock(),
            MagicMock(),MagicMock(),MagicMock(),MagicMock()]
        # Skip schema creation in this unit test; use a mock connection to test the transaction.
        u._initialized=True
        def execute(sql, params=None):
            result=MagicMock()
            if "clock_timestamp()" in sql: result.fetchone.return_value=(now,)
            elif "COUNT(*)" in sql: result.fetchone.return_value=(2,2,now)
            return result
        conn.execute.side_effect=execute
        with patch.dict("os.environ",{"DATABASE_URL":"postgresql://test.invalid/db"}),patch.object(u,"_connect",return_value=conn):
            self.assertTrue(u.reserve("tavily"))
        stmts=[c.args[0] for c in conn.execute.call_args_list]
        self.assertLess(next(i for i,x in enumerate(stmts) if "pg_advisory_xact_lock" in x),next(i for i,x in enumerate(stmts) if "COUNT(*)" in x))
        self.assertTrue(any("INSERT INTO alps_api_usage" in x for x in stmts))
        conn.__exit__.assert_called_once()

    def test_db_failure_fails_closed(self):
        with patch.dict("os.environ",{"DATABASE_URL":"postgresql://test.invalid/db"}),patch.object(u,"_connect",side_effect=OSError("private connection details")):
            with self.assertRaises(u.UsageStorageError): u.reserve("tavily")
            self.assertEqual(u._MEMORY,{})
            response=TestClient(app).get("/api/market/usage")
            self.assertEqual(response.status_code,503)
            self.assertNotIn("private",response.text)

    def test_caps_preserve_existing_behavior(self):
        with patch.dict("os.environ",{"MARKET_MONTHLY_LIMIT":"1000"}):
            self.assertEqual(u.limits("serpapi"),(3,200))
            self.assertEqual(u.limits("g2b"),(3,300))


    def test_configured_provider_cap(self):
        with patch.dict("os.environ",{"TAVILY_MONTHLY_LIMIT":"2"}):
            self.assertEqual(u.limits("tavily"),(3,2))
            self.assertTrue(u.reserve("tavily"))
            self.assertTrue(u.reserve("tavily"))
            self.assertFalse(u.reserve("tavily"))
