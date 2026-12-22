import hmac, secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.db.connection import _sha256, get_db, insert_row, now_iso, sync_admin_password_from_env
from app.db.settings_repo import update_settings

_LAST_SEEN_THROTTLE_SECONDS = 300


def purge_expired_tokens() -> int:
    now_str = now_iso()
    with get_db() as conn:
        c1 = conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now_str,))
        c2 = conn.execute("DELETE FROM line_magic_tickets WHERE expires_at < ? OR used = 1", (now_str,))
        return c1.rowcount + c2.rowcount


def create_auth_session(device_name: str, ip_address: str, ttl_days: int = 30) -> Dict[str, Any]:
    purge_expired_tokens()
    raw_token = secrets.token_urlsafe(40)
    now_dt = datetime.now(timezone.utc)
    ts, exp, dev, ip = now_dt.isoformat(), (now_dt + timedelta(days=ttl_days)).isoformat(), device_name[:120], ip_address[:64]
    with get_db() as conn:
        sid = insert_row(conn, "auth_sessions", {"token_hash": _sha256(raw_token), "device_name": dev, "ip_address": ip, "created_at": ts, "last_seen_at": ts, "expires_at": exp})
    return {"id": sid, "device_name": dev, "ip_address": ip, "created_at": ts, "last_seen_at": ts, "expires_at": exp, "raw_token": raw_token}


def verify_auth_token(raw_token: Optional[str], *, touch_last_seen: bool = True) -> Optional[Dict[str, Any]]:
    sync_admin_password_from_env()
    if not raw_token: return None
    now_dt = datetime.now(timezone.utc)
    now_str = now_dt.isoformat()
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, token_hash, device_name, ip_address, created_at, last_seen_at, expires_at "
            "FROM auth_sessions WHERE token_hash = ? AND expires_at >= ?",
            (_sha256(raw_token.strip()), now_str),
        ).fetchone()
        if not row: return None
        if touch_last_seen:
            should_touch = True
            if row["last_seen_at"]:
                try:
                    prev_dt = datetime.fromisoformat(str(row["last_seen_at"]))
                    if prev_dt.tzinfo is None: prev_dt = prev_dt.replace(tzinfo=timezone.utc)
                    should_touch = (now_dt - prev_dt).total_seconds() >= _LAST_SEEN_THROTTLE_SECONDS
                except Exception:
                    pass
            if should_touch:
                conn.execute("UPDATE auth_sessions SET last_seen_at = ? WHERE id = ?", (now_str, row["id"]))
        d = dict(row)
        d.pop("token_hash", None)
        return d


def list_auth_sessions(current_raw_token: Optional[str] = None) -> List[Dict[str, Any]]:
    purge_expired_tokens()
    curr_hash = _sha256(current_raw_token.strip()) if current_raw_token else ""
    with get_db() as conn:
        rows = conn.execute("SELECT id, token_hash, device_name, ip_address, created_at, last_seen_at, expires_at FROM auth_sessions ORDER BY last_seen_at DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        th = d.pop("token_hash", "")
        d["is_current"] = bool(curr_hash and th and hmac.compare_digest(th, curr_hash))
        out.append(d)
    return out


def revoke_auth_session_by_id(session_id: int) -> bool:
    with get_db() as conn: return conn.execute("DELETE FROM auth_sessions WHERE id = ?", (session_id,)).rowcount > 0


def revoke_auth_token(raw_token: Optional[str]) -> bool:
    if not raw_token: return False
    with get_db() as conn: return conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_sha256(raw_token.strip()),)).rowcount > 0


def revoke_all_auth_sessions() -> int:
    with get_db() as conn: return conn.execute("DELETE FROM auth_sessions").rowcount


def create_line_magic_ticket(ttl_minutes: int = 5) -> str:
    purge_expired_tokens()
    raw_ticket = secrets.token_urlsafe(32)
    now_dt = datetime.now(timezone.utc)
    with get_db() as conn:
        insert_row(conn, "line_magic_tickets", {"ticket_hash": _sha256(raw_ticket), "created_at": now_dt.isoformat(), "expires_at": (now_dt + timedelta(minutes=ttl_minutes)).isoformat(), "used": 0})
    return raw_ticket


def consume_line_magic_ticket(raw_ticket: str) -> bool:
    if not raw_ticket: return False
    with get_db() as conn:
        return conn.execute(
            "UPDATE line_magic_tickets SET used = 1 WHERE ticket_hash = ? AND used = 0 AND expires_at >= ?",
            (_sha256(raw_ticket.strip()), now_iso()),
        ).rowcount > 0


def generate_line_link_code(ttl_minutes: int = 10) -> Dict[str, str]:
    code = f"{secrets.randbelow(900000) + 100000}"
    exp = (datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)).isoformat()
    update_settings({"line_link_code": code, "line_link_code_expires_at": exp})
    return {"code": code, "expires_at": exp}
