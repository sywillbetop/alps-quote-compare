"""Persist API access events and atomically claim first-IP notifications."""
import os
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

_SCHEMA_LOCK = threading.Lock()
_CLEANUP_LOCK = threading.Lock()
_initialized = False
_last_cleanup = 0.0
SEOUL = ZoneInfo("Asia/Seoul")

def _connect():
    import psycopg
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5)

SCHEMA_SQL = (
    """CREATE TABLE IF NOT EXISTS alps_access_log (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        ip_address inet,
        accessed_at timestamptz NOT NULL,
        request_method varchar(10) NOT NULL,
        request_path text NOT NULL,
        status_code smallint NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS alps_access_log_time ON alps_access_log(accessed_at)""",
    """CREATE INDEX IF NOT EXISTS alps_access_log_ip_time ON alps_access_log(ip_address, accessed_at)""",
    """CREATE TABLE IF NOT EXISTS alps_access_ip (
        ip_address inet PRIMARY KEY,
        first_seen_at timestamptz NOT NULL,
        last_seen_at timestamptz NOT NULL,
        access_count bigint NOT NULL DEFAULT 1,
        first_request_path text NOT NULL,
        alert_status varchar(20) NOT NULL DEFAULT 'PENDING'
            CHECK (alert_status IN ('PENDING','SENDING','SENT','FAILED')),
        alert_attempted_at timestamptz,
        alert_sent_at timestamptz,
        alert_message_id text
    )""",
    """CREATE INDEX IF NOT EXISTS alps_access_ip_alert_attempt ON alps_access_ip(alert_attempted_at)""",
)

def _schema():
    global _initialized
    with _SCHEMA_LOCK:
        if _initialized:
            return
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '5s'")
            conn.execute("SELECT pg_advisory_xact_lock(294611, 0)")
            for sql in SCHEMA_SQL:
                conn.execute(sql)
        _initialized = True

def _prune():
    """At most daily per running worker, on traffic; never delete known IPs."""
    global _last_cleanup
    with _CLEANUP_LOCK:
        if _last_cleanup and time.monotonic() - _last_cleanup < 86400:
            return
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '5s'")
            conn.execute("DELETE FROM alps_access_log WHERE accessed_at < now() - interval '90 days'")
        _last_cleanup = time.monotonic()

def record(ip, accessed_at, method, path, status, alert_enabled=False, daily_limit=20):
    """One transaction records the request/known IP, and reserves at most one send.

    Unverified IPs have a NULL IP in the detailed log and cannot create alerts.
    The daily cap counts attempts, not successes, with Korean calendar days.
    """
    _schema()
    with _connect() as conn:
        conn.execute("SET LOCAL statement_timeout = '5s'")
        conn.execute(
            """INSERT INTO alps_access_log(ip_address, accessed_at, request_method, request_path, status_code)
               VALUES (%s::inet, %s, %s, %s, %s)""",
            (ip, accessed_at, method[:10], path[:512], status),
        )
        if ip is None:
            claim = None
        else:
            inserted = conn.execute(
                """INSERT INTO alps_access_ip(ip_address, first_seen_at, last_seen_at, first_request_path)
                   VALUES (%s::inet, %s, %s, %s)
                   ON CONFLICT (ip_address) DO NOTHING RETURNING ip_address""",
                (ip, accessed_at, accessed_at, path[:512]),
            ).fetchone()
            if not inserted:
                # Requests can finish out of chronological order.
                conn.execute(
                    """UPDATE alps_access_ip SET access_count=access_count+1,
                       last_seen_at=GREATEST(last_seen_at,%s),
                       first_request_path=CASE WHEN %s < first_seen_at THEN %s ELSE first_request_path END,
                       first_seen_at=LEAST(first_seen_at,%s) WHERE ip_address=%s::inet""",
                    (accessed_at, accessed_at, path[:512], accessed_at, ip),
                )
            claim = None
            if alert_enabled and daily_limit > 0:
                # The prior INSERT/UPDATE holds the IP row lock; serialize only
                # the global email cap across IPs/processes, in this fixed order.
                conn.execute("SELECT pg_advisory_xact_lock(294611, 1)")
                claimed_at = conn.execute("SELECT clock_timestamp()").fetchone()[0]
                day = claimed_at.astimezone(SEOUL).replace(hour=0, minute=0, second=0, microsecond=0)
                used = conn.execute(
                    "SELECT count(*) FROM alps_access_ip WHERE alert_attempted_at >= %s",
                    (day,),
                ).fetchone()[0]
                if used < min(daily_limit,20):
                    row = conn.execute(
                        """UPDATE alps_access_ip SET alert_status='SENDING', alert_attempted_at=%s
                           WHERE ip_address=%s::inet AND alert_status='PENDING'
                           RETURNING first_seen_at, first_request_path""",
                        (claimed_at, ip),
                    ).fetchone()
                    if row:
                        claim = {"ip": ip, "first_seen_at": row[0], "path": row[1]}
    # Cleanup failure cannot roll back the saved request or lose its claim.
    try:
        _prune()
    except Exception:
        import logging
        logging.getLogger(__name__).warning("Access log retention cleanup failed")
    return claim

def finish_alert(ip, message_id=None):
    """A claimed alert is never automatically re-claimed, even after failure."""
    with _connect() as conn:
        conn.execute("SET LOCAL statement_timeout = '5s'")
        conn.execute(
            """UPDATE alps_access_ip SET alert_status=%s,
               alert_sent_at=CASE WHEN %s THEN clock_timestamp() ELSE NULL END,
               alert_message_id=%s
               WHERE ip_address=%s::inet AND alert_status='SENDING'""",
            ("SENT" if message_id else "FAILED", bool(message_id), message_id, ip),
        )
