"""Access audit middleware and Resend notifications, isolated from quote APIs."""
import hashlib
import ipaddress
import logging
import os
import secrets
from datetime import datetime, timezone

import httpx
from starlette.concurrency import run_in_threadpool

import access_store

logger = logging.getLogger(__name__)

# Cloudflare's published edge ranges, https://www.cloudflare.com/ips/.
# Only right-hand edge hops may be skipped; never trust an arbitrary leftmost IP.
_CF_NETWORKS = tuple(ipaddress.ip_network(s) for s in (
    "103.21.244.0/22","103.22.200.0/22","103.31.4.0/22","104.16.0.0/13",
    "104.24.0.0/14","108.162.192.0/18","131.0.72.0/22","141.101.64.0/18",
    "162.158.0.0/15","172.64.0.0/13","173.245.48.0/20","188.114.96.0/20",
    "190.93.240.0/20","197.234.240.0/22","198.41.128.0/17",
    "2400:cb00::/32","2606:4700::/32","2803:f800::/32","2405:b500::/32",
    "2405:8100::/32","2a06:98c0::/29","2c0f:f248::/32",
))

def _enabled(key):
    return os.getenv(key, "").strip().lower() in ("1", "true", "yes")

def _ip(value):
    try:
        addr = ipaddress.ip_address(value.strip())
        if "%" in value:
            return None
        return getattr(addr, "ipv4_mapped", None) or addr
    except (ValueError, AttributeError):
        return None

_DIAGNOSTIC_SALT = secrets.token_bytes(32)
_diagnostic_count = 0

def _candidate(headers):
    xff = [v.decode("latin1") for k,v in headers if k.lower()==b"x-forwarded-for"]
    cf = [v.decode("latin1") for k,v in headers if k.lower()==b"cf-connecting-ip"]
    if not xff or sum(map(len,xff)) > 4096:
        return None, None, len(xff), 0, len(cf)
    items = ",".join(xff).split(",")
    edge_ip = _ip(cf[0]) if len(cf)==1 else None
    if len(items)>32:
        return None, edge_ip, len(xff), len(items), len(cf)
    for item in reversed(items):
        candidate = _ip(item)
        if candidate is None:
            break
        if candidate == edge_ip and candidate.is_global:
            return candidate, edge_ip, len(xff), len(items), len(cf)
        if any(candidate in net for net in _CF_NETWORKS):
            continue
        # Render can append internal proxy hops. Skip non-public hops only
        # when a separate, valid public CF client address can corroborate the
        # eventual XFF value. An uncorroborated chain never gets this exception.
        if not candidate.is_global and edge_ip is not None and edge_ip.is_global:
            continue
        return candidate if candidate.is_global else None, edge_ip, len(xff), len(items), len(cf)
    return None, edge_ip, len(xff), len(items), len(cf)

def extract_ip(headers):
    """Use XFF from Render's verified managed edge, never caller prefix.

    Strict default requires independent CF corroboration. The explicit
    render-rightmost mode is only enabled after inspecting the deployed
    ingress with spoofed XFF test headers; malformed/mismatched headers
    fail closed. No IP is an authenticated user identity.
    """
    candidate, edge_ip, _, _, cf_count = _candidate(headers)
    if candidate is None:
        return None
    if cf_count:
        return str(candidate) if cf_count==1 and candidate==edge_ip else None
    if os.getenv("IP_XFF_TRUST_MODE")=="render-rightmost":
        return str(candidate)
    return None

def _diagnose(headers):
    global _diagnostic_count
    if _diagnostic_count >= 12:
        return
    _diagnostic_count += 1
    candidate, edge_ip, fields, hops, cf_count = _candidate(headers)
    # Salted per-process tag permits comparing test requests without storing
    # raw headers, IPs, or stable hashes in the platform logs.
    tag = hashlib.sha256(_DIAGNOSTIC_SALT+str(candidate).encode()).hexdigest()[:12] if candidate else "-"
    logger.warning("IP ingress check fields=%s hops=%s cf=%s cf_public=%s candidate=%s match=%s tag=%s",
                   fields,hops,cf_count,bool(edge_ip and edge_ip.is_global),bool(candidate),candidate==edge_ip and candidate is not None,tag)


def _mail_config():
    if not _enabled("IP_ALERT_ENABLED") or os.getenv("EMAIL_PROVIDER","resend").lower()!="resend":
        return None
    keys = ("RESEND_API_KEY", "EMAIL_FROM", "EMAIL_TO")
    values = tuple(os.getenv(k,"").strip() for k in keys)
    return values if all(values) else None

def _daily_limit():
    try:
        return max(0,min(20,int(os.getenv("IP_ALERT_DAILY_LIMIT","20"))))
    except ValueError:
        return 0

def _send(claim, config):
    key, sender, receiver = config
    ip, path = claim["ip"], claim["path"]
    seen = claim["first_seen_at"].astimezone(access_store.SEOUL).strftime("%Y-%m-%d %H:%M:%S KST")
    body = f"견적 비교 프로그램에 새로운 IP가 접속했습니다.\n\n접속 IP: {ip}\n최초 접속 시각: {seen}\n요청 경로: {path}\n\n동일 IP의 추가 접속에서는 중복 알림을 발송하지 않습니다."
    # Stable idempotency key without exposing the address in API headers.
    identity = hashlib.sha256(ip.encode()).hexdigest()
    response = httpx.post(
        "https://api.resend.com/emails",
        headers={"Authorization":"Bearer "+key,"Idempotency-Key":"alps-first-ip-"+identity},
        json={"from":sender,"to":[receiver],"subject":"[ALPS] 새로운 IP 접속 감지","text":body},
        timeout=8,
    )
    response.raise_for_status()
    message_id = response.json().get("id")
    if not isinstance(message_id,str) or not message_id:
        raise ValueError("Missing message id")
    return message_id

def _audit(ip, accessed_at, method, path, status):
    config = _mail_config()
    try:
        claim = access_store.record(ip, accessed_at, method, path, status, bool(config), _daily_limit())
    except Exception:
        logger.warning("Access audit storage failed")
        return
    if not claim:
        return
    message_id = None
    try:
        message_id = _send(claim, config)
    except Exception:
        # Never print URLs, keys, addresses, or response payloads.
        logger.warning("New IP mail delivery attempt failed")
    try:
        access_store.finish_alert(claim["ip"], message_id)
    except Exception:
        # SENDING is intentionally not automatically retried: acceptance may
        # have succeeded even if the final status write failed.
        logger.warning("New IP mail status update failed")

class AccessAuditMiddleware:
    """ASGI middleware; existing response is sent before audit IO.

    Does not read/alter request bodies, headers, response bodies, or status.
    The audit is awaited after delivery, not an untracked in-memory task.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path","")
        method = scope.get("method","")
        if (scope["type"]!="http" or not _enabled("IP_LOG_ENABLED")
            or not path.startswith("/api/") or method=="OPTIONS"):
            return await self.app(scope, receive, send)
        accessed_at = datetime.now(timezone.utc)
        headers = scope.get("headers", [])
        ip = extract_ip(headers)
        if ip is None:
            _diagnose(headers)
        status = 500
        async def capture(message):
            nonlocal status
            if message["type"]=="http.response.start":
                status = message["status"]
            await send(message)
        try:
            await self.app(scope, receive, capture)
        finally:
            try:
                await run_in_threadpool(_audit, ip, accessed_at, method, path, status)
            except Exception:
                logger.warning("Access audit middleware failed")
