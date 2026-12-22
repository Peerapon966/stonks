import json, sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.db.connection import format_chat_row, get_db, insert_row, now_iso


def is_session_chat_ready(session: Optional[Dict[str, Any]]) -> bool:
    if not session: return False
    advice, model = (session.get("overall_advice_markdown") or "").strip(), (session.get("model_used") or "").strip()
    low = model.lower()
    return bool(advice and model and "no api key" not in low and "quantitative-fallback" not in low and not low.endswith("(error)"))


def deduplicate_daily_sessions() -> int:
    deleted = 0
    with get_db() as conn:
        for row in conn.execute("SELECT trading_date FROM daily_sessions GROUP BY trading_date HAVING COUNT(*) > 1").fetchall():
            sessions = conn.execute("SELECT * FROM daily_sessions WHERE trading_date = ? ORDER BY id DESC", (row["trading_date"],)).fetchall()
            valid = [s for s in sessions if is_session_chat_ready(dict(s))]
            keep_id = (valid[0] if valid else sessions[0])["id"]
            for s in sessions:
                if s["id"] == keep_id: continue
                conn.execute("UPDATE chat_messages SET session_id = ? WHERE session_id = ? AND role != 'system'", (keep_id, s["id"]))
                deleted += conn.execute("DELETE FROM daily_sessions WHERE id = ?", (s["id"],)).rowcount
    return deleted


def purge_old_sessions(days: int = 7, max_sessions: int = 7) -> int:
    deleted = deduplicate_daily_sessions()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with get_db() as conn:
        deleted += conn.execute("DELETE FROM daily_sessions WHERE created_at < ?", (cutoff,)).rowcount
        if max_sessions > 0 and (keep := [r["id"] for r in conn.execute("SELECT id FROM daily_sessions ORDER BY trading_date DESC, id DESC LIMIT ?", (max_sessions,)).fetchall()]):
            deleted += conn.execute(f"DELETE FROM daily_sessions WHERE id NOT IN ({','.join('?' for _ in keep)})", keep).rowcount
    return deleted


def create_daily_session(
    trading_date: str, usd_thb_rate: float, macro_snapshot: Dict[str, Any], portfolio_snapshot: List[Dict[str, Any]],
    ticker_summaries: List[Dict[str, Any]], overall_advice_markdown: str, model_used: str, system_context_prompt: str, reset_chat: bool = True,
) -> Dict[str, Any]:
    deduplicate_daily_sessions()
    ts = now_iso()
    fields = (ts, usd_thb_rate, json.dumps(macro_snapshot), json.dumps(portfolio_snapshot), json.dumps(ticker_summaries), overall_advice_markdown, model_used)
    with get_db() as conn:
        existing = conn.execute("SELECT id FROM daily_sessions WHERE trading_date = ? ORDER BY id DESC LIMIT 1", (trading_date,)).fetchone()
        if existing:
            sid = existing["id"]
            conn.execute(
                "UPDATE daily_sessions SET created_at=?, usd_thb_rate_at_gen=?, macro_snapshot_json=?, portfolio_snapshot_json=?, "
                "ticker_summaries_json=?, overall_advice_markdown=?, model_used=? WHERE id=?", (*fields, sid),
            )
            if reset_chat:
                conn.execute("DELETE FROM chat_messages WHERE session_id = ? AND role != 'system'", (sid,))
            insert_sys = conn.execute("UPDATE chat_messages SET content=?, created_at=? WHERE session_id=? AND role='system'", (system_context_prompt, ts, sid)).rowcount == 0
        else:
            sid = insert_row(conn, "daily_sessions", {
                "trading_date": trading_date, "created_at": ts, "usd_thb_rate_at_gen": usd_thb_rate,
                "macro_snapshot_json": fields[2], "portfolio_snapshot_json": fields[3], "ticker_summaries_json": fields[4],
                "overall_advice_markdown": overall_advice_markdown, "model_used": model_used,
            })
            insert_sys = True
        if insert_sys:
            insert_row(conn, "chat_messages", {"session_id": sid, "role": "system", "channel": "system", "content": system_context_prompt, "created_at": ts})
    purge_old_sessions(days=7, max_sessions=7)
    return get_session_by_id(sid, channel="web")


def _format_session_row(row: sqlite3.Row, include_messages: bool = True, channel: str = "web") -> Dict[str, Any]:
    d = dict(row)
    d["macro_snapshot"] = json.loads(d.pop("macro_snapshot_json", "{}") or "{}")
    d["portfolio_snapshot"] = json.loads(d.pop("portfolio_snapshot_json", "[]") or "[]")
    d["ticker_summaries"] = json.loads(d.pop("ticker_summaries_json", "[]") or "[]")
    d["chat_ready"] = is_session_chat_ready(d)
    if include_messages:
        d["messages"] = get_session_messages(d["id"], include_system=False, channel=channel)
    return d


def get_latest_session(channel: str = "web") -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM daily_sessions ORDER BY trading_date DESC, id DESC LIMIT 1").fetchone()
    return _format_session_row(row, True, channel) if row else None


def get_previous_briefing_session(before_trading_date: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM daily_sessions WHERE trading_date < ? ORDER BY trading_date DESC, id DESC LIMIT 5", (before_trading_date,)).fetchall()
    for r in rows:
        d = dict(r)
        if is_session_chat_ready(d):
            return {"trading_date": d["trading_date"], "overall_advice_markdown": d["overall_advice_markdown"], "model_used": d["model_used"]}
    return None


def get_session_by_id(session_id: int, channel: str = "web") -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM daily_sessions WHERE id = ?", (session_id,)).fetchone()
    return _format_session_row(row, True, channel) if row else None


def get_session_id_by_trading_date(trading_date: str) -> Optional[int]:
    with get_db() as conn:
        row = conn.execute("SELECT id FROM daily_sessions WHERE trading_date = ? ORDER BY id DESC LIMIT 1", (trading_date,)).fetchone()
    return int(row["id"]) if row else None


def list_recent_sessions(days: int = 7, max_sessions: int = 7) -> List[Dict[str, Any]]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT s.id, s.trading_date, s.created_at, s.model_used, SUBSTR(s.overall_advice_markdown, 1, 180) AS overall_advice_preview, "
            "COUNT(m.id) AS message_count FROM daily_sessions s LEFT JOIN chat_messages m ON m.session_id = s.id AND m.role != 'system' AND m.channel = 'web' "
            "WHERE s.created_at >= ? GROUP BY s.id ORDER BY s.trading_date DESC, s.id DESC LIMIT ?", (cutoff, max_sessions),
        ).fetchall()
    return [{**dict(r), "overall_advice_preview": r["overall_advice_preview"] or "", "message_count": int(r["message_count"] or 0)} for r in rows]


def get_session_messages(session_id: int, include_system: bool = False, channel: str = "web") -> List[Dict[str, Any]]:
    cond = "(role = 'system' OR channel = ?)" if include_system else "role != 'system' AND channel = ?"
    with get_db() as conn:
        rows = conn.execute(f"SELECT id, session_id, role, channel, content, images_json, created_at FROM chat_messages WHERE session_id = ? AND {cond} ORDER BY id ASC", (session_id, channel)).fetchall()
    return [format_chat_row(r) for r in rows]


def _insert_chat_msg(conn: sqlite3.Connection, session_id: int, role: str, channel: str, content: str, images: Optional[List[str]] = None) -> Dict[str, Any]:
    ts, clean_imgs = now_iso(), [str(x) for x in (images or []) if isinstance(x, str)]
    mid = insert_row(conn, "chat_messages", {"session_id": session_id, "role": role, "channel": channel, "content": content, "images_json": json.dumps(clean_imgs), "created_at": ts})
    return {"id": mid, "session_id": session_id, "role": role, "channel": channel, "content": content, "images": clean_imgs, "created_at": ts}


def add_chat_message(session_id: int, role: str, channel: str, content: str, images: Optional[List[str]] = None) -> Dict[str, Any]:
    with get_db() as conn: return _insert_chat_msg(conn, session_id, role, channel, content, images)


def add_chat_turn_atomic(session_id: int, channel: str, user_content: str, assistant_content: str, expected_session_created_at: str, user_images: Optional[List[str]] = None) -> Optional[Dict[str, Dict[str, Any]]]:
    with get_db() as conn:
        row = conn.execute("SELECT created_at FROM daily_sessions WHERE id = ?", (session_id,)).fetchone()
        if not row or row["created_at"] != expected_session_created_at: return None
        return {
            "user_message": _insert_chat_msg(conn, session_id, "user", channel, user_content, user_images),
            "assistant_message": _insert_chat_msg(conn, session_id, "assistant", channel, assistant_content),
        }


def delete_chat_turn(session_id: int, message_id: int, channel: str = "web") -> int:
    with get_db() as conn:
        rows = conn.execute("SELECT id, role FROM chat_messages WHERE session_id = ? AND role != 'system' AND channel = ? ORDER BY id ASC", (session_id, channel)).fetchall()
        ids = set()
        for idx, r in enumerate(rows):
            if r["id"] == message_id:
                ids.add(r["id"])
                if r["role"] == "user" and idx + 1 < len(rows) and rows[idx + 1]["role"] == "assistant": ids.add(rows[idx + 1]["id"])
                elif r["role"] == "assistant" and idx > 0 and rows[idx - 1]["role"] == "user": ids.add(rows[idx - 1]["id"])
                break
        if not ids: return 0
        return conn.execute(f"DELETE FROM chat_messages WHERE session_id = ? AND id IN ({','.join('?' for _ in ids)})", (session_id, *ids)).rowcount


def search_sessions_and_chats(query: str) -> List[Dict[str, Any]]:
    escaped = query.strip()[:200].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    if not escaped: return []
    q = f"%{escaped}%"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT DISTINCT s.id, s.trading_date, s.created_at, SUBSTR(s.overall_advice_markdown, 1, 220) AS advice_snippet, s.model_used "
            "FROM daily_sessions s LEFT JOIN chat_messages m ON m.session_id = s.id AND m.role != 'system' AND m.channel = 'web' "
            "WHERE s.overall_advice_markdown LIKE ? ESCAPE '\\' OR s.ticker_summaries_json LIKE ? ESCAPE '\\' OR m.content LIKE ? ESCAPE '\\' "
            "ORDER BY s.trading_date DESC, s.id DESC LIMIT 25", (q, q, q),
        ).fetchall()
        if not rows: return []
        sids = [r["id"] for r in rows]
        msgs_by_sid: Dict[int, List[Dict[str, Any]]] = {}
        for m in conn.execute(
            f"SELECT id, session_id, role, channel, content, created_at FROM chat_messages "
            f"WHERE session_id IN ({','.join('?' for _ in sids)}) AND role != 'system' AND channel = 'web' AND content LIKE ? ESCAPE '\\' ORDER BY id ASC",
            (*sids, q),
        ).fetchall():
            d = dict(m)
            msgs_by_sid.setdefault(d.pop("session_id"), []).append(d)
    return [
        {"session_id": r["id"], "trading_date": r["trading_date"], "created_at": r["created_at"], "model_used": r["model_used"], "advice_snippet": r["advice_snippet"] or "", "matching_messages": msgs_by_sid.get(r["id"], [])}
        for r in rows
    ]
