import os
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from main import app
import ip_alert as a

def headers(xff, cf):
    return [(b"x-forwarded-for",xff.encode()),(b"cf-connecting-ip",cf.encode())]

class IpAlertTests(unittest.TestCase):
    def test_headers(self):
        self.assertEqual(a.extract_ip(headers("8.8.8.8","8.8.8.8")), "8.8.8.8")
        self.assertEqual(a.extract_ip(headers("1.1.1.1, 8.8.8.8, 104.16.0.1","8.8.8.8")), "8.8.8.8")
        self.assertIsNone(a.extract_ip(headers("8.8.8.8, 1.1.1.1","8.8.8.8")))
        self.assertEqual(a.extract_ip(headers("1.1.1.1, 8.8.8.8, 104.16.0.1, 10.0.0.1","8.8.8.8")),"8.8.8.8")
        self.assertIsNone(a.extract_ip(headers("8.8.8.8, 1.1.1.1, 10.0.0.1","8.8.8.8")))
        self.assertIsNone(a.extract_ip(headers("8.8.8.8, bad","8.8.8.8")))
        self.assertIsNone(a.extract_ip([(b"x-forwarded-for",b"8.8.8.8")]))
        with patch.dict(os.environ, {"IP_XFF_TRUST_MODE":"render-rightmost"}):
            self.assertEqual(a.extract_ip([(b"x-forwarded-for",b"1.1.1.1,8.8.8.8")]),"8.8.8.8")
            self.assertIsNone(a.extract_ip(headers("1.1.1.1,8.8.8.8","1.1.1.1")))
        self.assertIsNone(a.extract_ip(headers("127.0.0.1","127.0.0.1")))
        self.assertEqual(a.extract_ip(headers("2001:4860:4860::8888","2001:4860:4860::8888")), "2001:4860:4860::8888")
        self.assertIsNone(a.extract_ip(headers("8.8.8.8","8.8.8.8")+[(b"cf-connecting-ip",b"1.1.1.1")]))

    def test_api_only_and_no_query(self):
        with patch.dict(os.environ,{"IP_LOG_ENABLED":"true"}), patch.object(a,"_audit") as audit:
            client=TestClient(app)
            h={"X-Forwarded-For":"8.8.8.8","CF-Connecting-IP":"8.8.8.8"}
            self.assertEqual(client.get("/health",headers=h).status_code,200)
            client.options("/api/market/config",headers=h)
            self.assertEqual(client.get("/api/market/config?secret=not_logged",headers=h).status_code,200)
            self.assertEqual(client.get("/api/does-not-exist",headers=h).status_code,404)
            self.assertEqual(audit.call_count,2)
            self.assertEqual(audit.call_args_list[0].args[0],"8.8.8.8")
            self.assertEqual(audit.call_args_list[0].args[3:],("/api/market/config",200))
            self.assertEqual(audit.call_args_list[1].args[3:],("/api/does-not-exist",404))

    def test_disabled_and_audit_failure_dont_break_api(self):
        with patch.dict(os.environ,{"IP_LOG_ENABLED":"false"}),patch.object(a,"_audit") as audit:
            self.assertEqual(TestClient(app).get("/api/market/config").status_code,200)
            audit.assert_not_called()
        with patch.dict(os.environ,{"IP_LOG_ENABLED":"true"}),patch.object(a,"_audit",side_effect=OSError()):
            self.assertEqual(TestClient(app).get("/api/market/config").status_code,200)

    def test_no_mail_without_key(self):
        with patch.dict(os.environ,{"IP_ALERT_ENABLED":"true","EMAIL_PROVIDER":"resend","RESEND_API_KEY":"","EMAIL_FROM":"x","EMAIL_TO":"y"}):
            self.assertIsNone(a._mail_config())
        self.assertEqual(a._daily_limit(),20)

    def test_only_claim_sends_and_failure_recorded(self):
        claim={"ip":"8.8.8.8","first_seen_at":datetime.now(timezone.utc),"path":"/api/market/config"}
        with patch.object(a,"_mail_config",return_value=("key","sender","receiver")),patch.object(a.access_store,"record",side_effect=[claim,None,claim]),patch.object(a,"_send",side_effect=["message-1",RuntimeError("secret")]) as send,patch.object(a.access_store,"finish_alert") as finish:
            for _ in range(3):
                a._audit("8.8.8.8",datetime.now(timezone.utc),"GET","/api/market/config",200)
            self.assertEqual(send.call_count,2)
            self.assertEqual(finish.call_args_list[0].args,("8.8.8.8","message-1"))
            self.assertEqual(finish.call_args_list[1].args,("8.8.8.8",None))

    def test_resend_idempotency_and_recipient(self):
        claim={"ip":"8.8.8.8","first_seen_at":datetime.now(timezone.utc),"path":"/api/market/config"}
        result=MagicMock()
        result.json.return_value={"id":"mail1"}
        with patch.object(a.httpx,"post",return_value=result) as post:
            self.assertEqual(a._send(claim,("test-key","sender@example.test","to@example.test")),"mail1")
            a._send(claim,("test-key","sender@example.test","to@example.test"))
            args=post.call_args.kwargs
            self.assertEqual(args["json"]["to"],["to@example.test"])
            self.assertEqual(post.call_args_list[0].kwargs["headers"]["Idempotency-Key"],args["headers"]["Idempotency-Key"])
            self.assertNotIn("8.8.8.8",args["headers"]["Idempotency-Key"])
