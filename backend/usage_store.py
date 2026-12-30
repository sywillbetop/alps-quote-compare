"""Persist outgoing API reservations without retaining quote or customer data.

DATABASE_URL enables PostgreSQL. Without it, quotas retain the original
process-local behavior. When configured, a storage failure blocks outbound
requests rather than silently bypassing the quota.
"""
import os
import threading
from datetime import datetime, timezone

PROVIDERS = ("tavily", "serpapi", "g2b")
_MEMORY = {}
_LOCK = threading.Lock()
_SCHEMA_LOCK = threading.Lock()
_initialized = False

class UsageStorageError(RuntimeError):
    pass

class UsageLimitError(RuntimeError):
    pass

def storage_mode():
    return "postgresql" if os.getenv("DATABASE_URL", "").strip() else "memory"

def limits(provider):
    if provider not in PROVIDERS:
        raise ValueError("지원하지 않는 검색 제공자")
    daily = max(0, int(os.getenv("MARKET_DAILY_LIMIT", "60")))
    monthly = max(0, int(os.getenv("MARKET_MONTHLY_LIMIT", "500")))
    if provider == "serpapi":
        monthly = min(monthly, 200)
    elif provider == "g2b":
        monthly = min(monthly, 300)
    provider_cap = os.getenv(f"{provider.upper()}_MONTHLY_LIMIT")
    if provider_cap is not None and provider_cap.strip():
        monthly = min(monthly, max(0, int(provider_cap)))
    return daily, monthly

def period(now):
    return now.replace(hour=0, minute=0, second=0, microsecond=0), now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

def _memory_counts(provider, day, month):
    # Call times are retained only for the current UTC month in fallback mode.
    timestamps = [t for t in _MEMORY.get(provider, []) if t >= month]
    _MEMORY[provider] = timestamps
    return sum(t >= day for t in timestamps), len(timestamps), max(timestamps, default=None)

def _connect():
    import psycopg
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5)

def _schema():
    global _initialized
    with _SCHEMA_LOCK:
        if _initialized:
            return
        # Transaction-level lock makes schema creation safe across workers.
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '10s'")
            conn.execute("SELECT pg_advisory_xact_lock(294610, 0)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS alps_api_usage (
                    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    provider text NOT NULL CHECK (provider IN ('tavily','serpapi','g2b')),
                    called_at timestamptz NOT NULL DEFAULT clock_timestamp()
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS alps_api_usage_provider_time ON alps_api_usage(provider, called_at)")
        _initialized = True

_COUNTS = """
    SELECT COUNT(*) FILTER (WHERE called_at >= %s),
           COUNT(*), MAX(called_at)
    FROM alps_api_usage
    WHERE provider = %s AND called_at >= %s
"""

def reserve(provider):
    daily, monthly = limits(provider)
    if storage_mode() == "memory":
        with _LOCK:
            now = datetime.now(timezone.utc)
            day, month = period(now)
            used_day, used_month, _ = _memory_counts(provider, day, month)
            if used_day >= daily or used_month >= monthly:
                return False
            _MEMORY[provider].append(now)
            return True
    try:
        _schema()
        with _connect() as conn:
            conn.execute("SET LOCAL statement_timeout = '10s'")
            # Serialize check + reservation for each provider. Different providers
            # can run concurrently. Locks are released even on rollback.
            conn.execute("SELECT pg_advisory_xact_lock(294610, %s)", (PROVIDERS.index(provider) + 1,))
            now = conn.execute("SELECT clock_timestamp()").fetchone()[0].astimezone(timezone.utc)
            day, month = period(now)
            used_day, used_month, _ = conn.execute(_COUNTS, (day, provider, month)).fetchone()
            if used_day >= daily or used_month >= monthly:
                return False
            conn.execute("INSERT INTO alps_api_usage(provider, called_at) VALUES (%s, %s)", (provider, now))
            return True
    except Exception:
        # Do not expose secrets or DB connection errors to public clients.
        raise UsageStorageError("API 사용량 DB에 연결할 수 없어 외부 조회를 중단했습니다.") from None

def _summary(provider, counts):
    used_day, used_month, last = counts
    daily, monthly = limits(provider)
    return {
        "provider": provider,
        "daily_used": used_day, "daily_limit": daily, "daily_remaining": max(0, daily-used_day),
        "monthly_used": used_month, "monthly_limit": monthly, "monthly_remaining": max(0, monthly-used_month),
        "last_call_at": last.isoformat() if last else None,
    }

def snapshot():
    mode = storage_mode()
    if mode == "memory":
        with _LOCK:
            day, month = period(datetime.now(timezone.utc))
            entries = [_summary(p, _memory_counts(p, day, month)) for p in PROVIDERS]
    else:
        try:
            _schema()
            with _connect() as conn:
                conn.execute("SET LOCAL statement_timeout = '10s'")
                now = conn.execute("SELECT clock_timestamp()").fetchone()[0].astimezone(timezone.utc)
                day, month = period(now)
                entries = [_summary(p, conn.execute(_COUNTS, (day, p, month)).fetchone()) for p in PROVIDERS]
        except Exception:
            raise UsageStorageError("API 사용량 DB에 연결할 수 없습니다.") from None
    return {"storage": mode, "period_timezone": "UTC", "providers": entries}

