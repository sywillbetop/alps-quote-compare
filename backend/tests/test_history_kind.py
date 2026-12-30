"""Past-price ranges come only from estimates the owner wrote. No real database."""
import unittest
from unittest.mock import MagicMock, patch
import quote_store


def call(**kwargs):
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.execute.return_value.fetchall.return_value = []
    identity = quote_store.PriceIdentity(name="냉매배관공사", spec="", category="시공", unit="m")
    with patch.object(quote_store, "_schema"), patch.object(quote_store, "_connect", return_value=conn):
        result = quote_store.history(identity, **kwargs)
    sql, params = conn.execute.call_args_list[-1].args
    return result, sql, params


class HistoryKindTest(unittest.TestCase):
    def test_estimate_filter_leaves_out_received_quotes(self):
        result, sql, params = call(kind="estimate")
        self.assertIn("q.kind=%s", sql)
        self.assertEqual(params[1:], ("estimate",))
        self.assertEqual(result["kind"], "estimate")

    def test_detail_button_still_sees_every_saved_quote(self):
        result, sql, params = call()
        self.assertNotIn("q.kind", sql)
        self.assertEqual(len(params), 1)
        self.assertNotIn("kind", result)
