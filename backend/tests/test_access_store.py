import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import access_store as s

class AccessStoreTests(unittest.TestCase):
    def fake_conn(self, insert=True, used=0, claim=True):
        conn=MagicMock()
        conn.__enter__.return_value=conn
        def execute(sql, params=None):
            result=MagicMock()
            if "ON CONFLICT" in sql:
                result.fetchone.return_value=("8.8.8.8",) if insert else None
            elif "SELECT clock_timestamp()" in sql:
                result.fetchone.return_value=(datetime.now(timezone.utc),)
            elif "SELECT count(*)" in sql:
                result.fetchone.return_value=(used,)
            elif "RETURNING first_seen_at" in sql:
                result.fetchone.return_value=(datetime.now(timezone.utc),"/api/market/config") if claim else None
            return result
        conn.execute.side_effect=execute
        return conn

    def run_record(self, conn, ip="8.8.8.8", enabled=True):
        with patch.object(s,"_schema"),patch.object(s,"_prune"),patch.object(s,"_connect",return_value=conn):
            return s.record(ip,datetime.now(timezone.utc),"GET","/api/market/config",200,enabled,20)

    def test_new_ip_claim_and_global_cap_lock(self):
        c=self.fake_conn()
        self.assertEqual(self.run_record(c)["ip"],"8.8.8.8")
        sql=[i.args[0] for i in c.execute.call_args_list]
        self.assertTrue(any("INSERT INTO alps_access_log" in x for x in sql))
        self.assertTrue(any("ON CONFLICT (ip_address) DO NOTHING" in x for x in sql))
        self.assertLess(next(i for i,x in enumerate(sql) if "pg_advisory_xact_lock" in x),next(i for i,x in enumerate(sql) if "SELECT count(*)" in x))
        self.assertTrue(any("alert_status='PENDING'" in x for x in sql))

    def test_repeat_only_updates_count(self):
        c=self.fake_conn(insert=False,claim=False)
        self.assertIsNone(self.run_record(c))
        self.assertTrue(any("access_count=access_count+1" in x.args[0] for x in c.execute.call_args_list))

    def test_cap_and_unknown_ip(self):
        c=self.fake_conn(used=20)
        self.assertIsNone(self.run_record(c))
        self.assertFalse(any("RETURNING first_seen_at" in x.args[0] for x in c.execute.call_args_list))
        c=self.fake_conn()
        self.assertIsNone(self.run_record(c,ip=None))
        self.assertFalse(any("INSERT INTO alps_access_ip" in x.args[0] for x in c.execute.call_args_list))

    def test_no_alert_config_and_cleanup(self):
        c=self.fake_conn()
        self.assertIsNone(self.run_record(c,enabled=False))
        self.assertFalse(any("SELECT count(*)" in x.args[0] for x in c.execute.call_args_list))
        with patch.object(s,"_last_cleanup",0),patch.object(s,"_connect",return_value=c):
            s._prune()
            s._prune()
        deletes=[x.args[0] for x in c.execute.call_args_list if "DELETE FROM" in x.args[0]]
        self.assertEqual(len(deletes),1)
        self.assertIn("90 days",deletes[0])
        self.assertIn("alps_access_log",deletes[0])
