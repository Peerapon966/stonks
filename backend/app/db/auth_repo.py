import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.db.connection import (
    _sha256,
    get_db,
    now_iso,
    sync_admin_password_from_env,
)
from app.db.settings_repo import update_settings

_LAST_SEEN_THROTTLE_SECONDS = 300  # 5 minutes (avoid SQLite write lock on every GET/WS ping)


def purge_expired_tokens() -> int:
    """Remove expired auth_sessions and expired/used 5-minute LINE magic tickets."""
    now_str = now_iso()
    with get_db() as conn:
        c1 = conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now_str,))
        c2 = conn.execute(
            "DELETE FROM line_magic_tickets WHERE expires_at < ? OR used = 1", (now_str,)
        )
        return c1.rowcount + c2.rowcount


def create_auth_session(
    device_name: str, ip_address: str, ttl_days: int = 30
) -> Dict[str, Any]:
    purge_expired_tokens()
    raw_token = secrets.token_urlsafe(40)
    thash = _sha256(raw_token)
    now_dt = datetime.now(timezone.utc)
    ts = now_dt.isoformat()
    exp = (now_dt + timedelta(days=ttl_days)).isoformat()

    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO auth_sessions (
                token_hash, device_name, ip_address, created_at, last_seen_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (thash, device_name[:120], ip_address[:64], ts, ts, exp),
        )
        sid = cur.lastrowid
        row = conn.execute(
            "SELECT id, device_name, ip_address, created_at, last_seen_at, expires_at "
            "FROM auth_sessions WHERE id = ?",
            (sid,),
        ).fetchone()
        res = dict(row)
        res["raw_token"] = raw_token
        return res


def verify_auth_token(
    raw_token: Optional[str], *, touch_last_seen: bool = True
) -> Optional[Dict[str, Any]]:
    sync_admin_password_from_env()
    if not raw_token:
        return None
    thash = _sha256(raw_token.strip())
    now_dt = datetime.now(timezone.utc)
    now_str = now_dt.isoformat()
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT id, token_hash, device_name, ip_address, created_at, last_seen_at, expires_at
            FROM auth_sessions
            WHERE token_hash = ? AND expires_at >= ?
            """,
            (thash, now_str),
        ).fetchone()
        if not row:
            return None
        if touch_last_seen:
            should_touch = True
            prev_seen = row["last_seen_at"]
            if prev_seen:
                try:
                    prev_dt = datetime.fromisoformat(str(prev_seen))
                    if prev_dt.tzinfo is None:
                        prev_dt = prev_dt.replace(tzinfo=timezone.utc)
                    should_touch = (now_dt - prev_dt).total_seconds() >= _LAST_SEEN_THROTTLE_SECONDS
                except Exception:
                    should_touch = True
            if should_touch:
                conn.execute(
                    "UPDATE auth_sessions SET last_seen_at = ? WHERE id = ?",
                    (now_str, row["id"]),
                )
        d = dict(row)
        d.pop("token_hash", None)
        return d


def list_auth_sessions(current_raw_token: Optional[str] = None) -> List[Dict[str, Any]]:
    purge_expired_tokens()
    curr_hash = _sha256(current_raw_token.strip()) if current_raw_token else ""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, token_hash, device_name, ip_address, created_at, last_seen_at, expires_at "
            "FROM auth_sessions ORDER BY last_seen_at DESC"
        ).fetchall()
        results = []
        for r in rows:
            d = dict(r)
            th = d.pop("token_hash", "")
            d["is_current"] = bool(curr_hash and th and hmac.compare_digest(th, curr_hash))
            results.append(d)
        return results


def revoke_auth_session_by_id(session_id: int) -> bool:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM auth_sessions WHERE id = ?", (session_id,))
        return cur.rowcount > 0


def revoke_auth_token(raw_token: Optional[str]) -> bool:
    if not raw_token:
        return False
    thash = _sha256(raw_token.strip())
    with get_db() as conn:
        cur = conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (thash,))
        return cur.rowcount > 0


def revoke_all_auth_sessions() -> int:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM auth_sessions")
        return cur.rowcount


def create_line_magic_ticket(ttl_minutes: int = 5) -> str:
    purge_expired_tokens()
    raw_ticket = secrets.token_urlsafe(32)
    thash = _sha256(raw_ticket)
    now_dt = datetime.now(timezone.utc)
    ts = now_dt.isoformat()
    exp = (now_dt + timedelta(minutes=ttl_minutes)).isoformat()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO line_magic_tickets (ticket_hash, created_at, expires_at, used) "
            "VALUES (?, ?, ?, 0)",
            (thash, ts, exp),
        )
    return raw_ticket


def consume_line_magic_ticket(raw_ticket: str) -> bool:
    if not raw_ticket:
        return False
    thash = _sha256(raw_ticket.strip())
    now_str = now_iso()
    with get_db() as conn:
        cur = conn.execute(
            """
            UPDATE line_magic_tickets
            SET used = 1
            WHERE ticket_hash = ? AND used = 0 AND expires_at >= ?
            """,
            (thash, now_str),
        )
        return cur.rowcount > 0


def generate_line_link_code(ttl_minutes: int = 10) -> Dict[str, str]:
    """Generate a 6-digit one-time code for linking a personal LINE account via webhook."""
    code = f"{secrets.randbelow(900000) + 100000}"
    exp = (datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)).isoformat()
    update_settings({"line_link_code": code, "line_link_code_expires_at": exp})
    return {"code": code, "expires_at": exp}
