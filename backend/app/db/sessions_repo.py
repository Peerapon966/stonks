import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.db.connection import get_db, get_env_var, now_iso


def is_session_chat_ready(session: Optional[Dict[str, Any]]) -> bool:
    """Return True only when a session exists and has real AI advice generated."""
    if not session:
        return False
    advice = (session.get("overall_advice_markdown") or "").strip()
    model_used = (session.get("model_used") or "").strip()
    if not advice or not model_used:
        return False
    low = model_used.lower()
    if "no api key" in low or "quantitative-fallback" in low or low.endswith("(error)"):
        return False
    return True


def deduplicate_daily_sessions() -> int:
    """Guarantee at most one daily_sessions row per trading_date."""
    deleted = 0
    with get_db() as conn:
        dup_dates = conn.execute(
            """
            SELECT trading_date
            FROM daily_sessions
            GROUP BY trading_date
            HAVING COUNT(*) > 1
            """
        ).fetchall()

        for row in dup_dates:
            tdate = row["trading_date"]
            sessions = conn.execute(
                "SELECT * FROM daily_sessions WHERE trading_date = ? ORDER BY id DESC",
                (tdate,),
            ).fetchall()
            valid_sessions = [s for s in sessions if is_session_chat_ready(dict(s))]
            keep_row = valid_sessions[0] if valid_sessions else sessions[0]
            keep_id = keep_row["id"]
            old_ids = [s["id"] for s in sessions if s["id"] != keep_id]

            for old_id in old_ids:
                conn.execute(
                    """
                    UPDATE chat_messages
                    SET session_id = ?
                    WHERE session_id = ? AND role != 'system'
                    """,
                    (keep_id, old_id),
                )
                cur = conn.execute(
                    "DELETE FROM daily_sessions WHERE id = ?",
                    (old_id,),
                )
                deleted += cur.rowcount
    return deleted


def purge_old_sessions(days: int = 7, max_sessions: int = 7) -> int:
    """Enforce a clean rolling history of strictly one session per trading_date and at most max_sessions."""
    deleted = deduplicate_daily_sessions()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with get_db() as conn:
        cur_age = conn.execute(
            "DELETE FROM daily_sessions WHERE created_at < ?",
            (cutoff,),
        )
        deleted += cur_age.rowcount

        if max_sessions > 0:
            keep_rows = conn.execute(
                """
                SELECT id FROM daily_sessions
                ORDER BY trading_date DESC, id DESC
                LIMIT ?
                """,
                (max_sessions,),
            ).fetchall()
            keep_ids = [r["id"] for r in keep_rows]
            if keep_ids:
                placeholders = ",".join("?" for _ in keep_ids)
                cur_cap = conn.execute(
                    f"DELETE FROM daily_sessions WHERE id NOT IN ({placeholders})",
                    keep_ids,
                )
                deleted += cur_cap.rowcount
    return deleted


def create_daily_session(
    trading_date: str,
    usd_thb_rate: float,
    macro_snapshot: Dict[str, Any],
    portfolio_snapshot: List[Dict[str, Any]],
    ticker_summaries: List[Dict[str, Any]],
    overall_advice_markdown: str,
    model_used: str,
    system_context_prompt: str,
    reset_chat: bool = True,
) -> Dict[str, Any]:
    deduplicate_daily_sessions()
    ts = now_iso()
    macro_json = json.dumps(macro_snapshot)
    port_json = json.dumps(portfolio_snapshot)
    summaries_json = json.dumps(ticker_summaries)

    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM daily_sessions WHERE trading_date = ? ORDER BY id DESC LIMIT 1",
            (trading_date,),
        ).fetchone()

        if existing:
            session_id = existing["id"]
            conn.execute(
                """
                UPDATE daily_sessions
                SET created_at = ?,
                    usd_thb_rate_at_gen = ?,
                    macro_snapshot_json = ?,
                    portfolio_snapshot_json = ?,
                    ticker_summaries_json = ?,
                    overall_advice_markdown = ?,
                    model_used = ?
                WHERE id = ?
                """,
                (
                    ts,
                    usd_thb_rate,
                    macro_json,
                    port_json,
                    summaries_json,
                    overall_advice_markdown,
                    model_used,
                    session_id,
                ),
            )
            if reset_chat:
                conn.execute(
                    "DELETE FROM chat_messages WHERE session_id = ? AND role != 'system'",
                    (session_id,),
                )
            cur_sys = conn.execute(
                """
                UPDATE chat_messages
                SET content = ?, created_at = ?
                WHERE session_id = ? AND role = 'system'
                """,
                (system_context_prompt, ts, session_id),
            )
            if cur_sys.rowcount == 0:
                conn.execute(
                    """
                    INSERT INTO chat_messages (session_id, role, channel, content, created_at)
                    VALUES (?, 'system', 'system', ?, ?)
                    """,
                    (session_id, system_context_prompt, ts),
                )
        else:
            cur = conn.execute(
                """
                INSERT INTO daily_sessions (
                    trading_date, created_at, usd_thb_rate_at_gen,
                    macro_snapshot_json, portfolio_snapshot_json,
                    ticker_summaries_json, overall_advice_markdown, model_used
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trading_date,
                    ts,
                    usd_thb_rate,
                    macro_json,
                    port_json,
                    summaries_json,
                    overall_advice_markdown,
                    model_used,
                ),
            )
            session_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO chat_messages (session_id, role, channel, content, created_at)
                VALUES (?, 'system', 'system', ?, ?)
                """,
                (session_id, system_context_prompt, ts),
            )

    purge_old_sessions(days=7, max_sessions=7)
    return get_session_by_id(session_id, channel="web")


def _format_session_row(
    row: sqlite3.Row, include_messages: bool = True, channel: str = "web"
) -> Dict[str, Any]:
    d = dict(row)
    d["macro_snapshot"] = json.loads(d.pop("macro_snapshot_json", "{}") or "{}")
    d["portfolio_snapshot"] = json.loads(d.pop("portfolio_snapshot_json", "[]") or "[]")
    d["ticker_summaries"] = json.loads(d.pop("ticker_summaries_json", "[]") or "[]")
    d["chat_ready"] = is_session_chat_ready(d)
    if include_messages:
        d["messages"] = get_session_messages(
            d["id"], include_system=False, channel=channel
        )
    return d


def purge_stale_no_key_sessions() -> int:
    if not (
        get_env_var("OPENROUTER_API_KEY")
        or get_env_var("OPENCODE_API_KEY")
        or get_env_var("OPENAI_COMPAT_API_KEY")
    ):
        return 0
    with get_db() as conn:
        cur = conn.execute(
            """
            DELETE FROM daily_sessions
            WHERE LOWER(model_used) LIKE '%no api key%'
               OR LOWER(model_used) LIKE '%quantitative-fallback%'
            """
        )
        return cur.rowcount


def get_latest_session(channel: str = "web") -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM daily_sessions ORDER BY trading_date DESC, id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        return _format_session_row(row, include_messages=True, channel=channel)


def get_previous_briefing_session(before_trading_date: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM daily_sessions
            WHERE trading_date < ?
            ORDER BY trading_date DESC, id DESC
            LIMIT 5
            """,
            (before_trading_date,),
        ).fetchall()
    for r in rows:
        d = dict(r)
        if is_session_chat_ready(d):
            return {
                "trading_date": d["trading_date"],
                "overall_advice_markdown": d["overall_advice_markdown"],
                "model_used": d["model_used"],
            }
    return None


def get_session_by_id(
    session_id: int, channel: str = "web"
) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM daily_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not row:
            return None
        return _format_session_row(row, include_messages=True, channel=channel)


def get_session_id_by_trading_date(trading_date: str) -> Optional[int]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM daily_sessions WHERE trading_date = ? ORDER BY id DESC LIMIT 1",
            (trading_date,),
        ).fetchone()
        return int(row["id"]) if row else None


def list_recent_sessions(days: int = 7, max_sessions: int = 7) -> List[Dict[str, Any]]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT s.id,
                   s.trading_date,
                   s.created_at,
                   s.model_used,
                   SUBSTR(s.overall_advice_markdown, 1, 180) AS overall_advice_preview,
                   COUNT(m.id) AS message_count
            FROM daily_sessions s
            LEFT JOIN chat_messages m
              ON m.session_id = s.id AND m.role != 'system' AND m.channel = 'web'
            WHERE s.created_at >= ?
            GROUP BY s.id
            ORDER BY s.trading_date DESC, s.id DESC
            LIMIT ?
            """,
            (cutoff, max_sessions),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "trading_date": r["trading_date"],
                "created_at": r["created_at"],
                "model_used": r["model_used"],
                "overall_advice_preview": r["overall_advice_preview"] or "",
                "message_count": int(r["message_count"] or 0),
            }
            for r in rows
        ]


def _format_chat_row(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    raw_imgs = d.pop("images_json", "[]")
    try:
        imgs = json.loads(raw_imgs or "[]")
        d["images"] = [str(x) for x in imgs if isinstance(x, str)] if isinstance(imgs, list) else []
    except Exception:
        d["images"] = []
    return d


def get_session_messages(
    session_id: int, include_system: bool = False, channel: str = "web"
) -> List[Dict[str, Any]]:
    with get_db() as conn:
        if include_system:
            rows = conn.execute(
                """
                SELECT id, session_id, role, channel, content, images_json, created_at
                FROM chat_messages
                WHERE session_id = ? AND (role = 'system' OR channel = ?)
                ORDER BY id ASC
                """,
                (session_id, channel),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, session_id, role, channel, content, images_json, created_at
                FROM chat_messages
                WHERE session_id = ? AND role != 'system' AND channel = ?
                ORDER BY id ASC
                """,
                (session_id, channel),
            ).fetchall()
        return [_format_chat_row(r) for r in rows]


def add_chat_message(
    session_id: int,
    role: str,
    channel: str,
    content: str,
    images: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ts = now_iso()
    imgs_json = json.dumps(images or [])
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, role, channel, content, images_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (session_id, role, channel, content, imgs_json, ts),
        )
        msg_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, session_id, role, channel, content, images_json, created_at "
            "FROM chat_messages WHERE id = ?",
            (msg_id,),
        ).fetchone()
        return _format_chat_row(row)


def add_chat_turn_atomic(
    session_id: int,
    channel: str,
    user_content: str,
    assistant_content: str,
    expected_session_created_at: str,
    user_images: Optional[List[str]] = None,
) -> Optional[Dict[str, Dict[str, Any]]]:
    ts_user = now_iso()
    ts_assistant = now_iso()
    imgs_json = json.dumps(user_images or [])
    with get_db() as conn:
        row = conn.execute(
            "SELECT created_at FROM daily_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if not row or row["created_at"] != expected_session_created_at:
            return None

        cur_u = conn.execute(
            """
            INSERT INTO chat_messages (session_id, role, channel, content, images_json, created_at)
            VALUES (?, 'user', ?, ?, ?, ?)
            """,
            (session_id, channel, user_content, imgs_json, ts_user),
        )
        u_id = cur_u.lastrowid
        cur_a = conn.execute(
            """
            INSERT INTO chat_messages (session_id, role, channel, content, images_json, created_at)
            VALUES (?, 'assistant', ?, ?, '[]', ?)
            """,
            (session_id, channel, assistant_content, ts_assistant),
        )
        a_id = cur_a.lastrowid
        u_row = conn.execute(
            "SELECT id, session_id, role, channel, content, images_json, created_at "
            "FROM chat_messages WHERE id = ?",
            (u_id,),
        ).fetchone()
        a_row = conn.execute(
            "SELECT id, session_id, role, channel, content, images_json, created_at "
            "FROM chat_messages WHERE id = ?",
            (a_id,),
        ).fetchone()
        return {
            "user_message": _format_chat_row(u_row),
            "assistant_message": _format_chat_row(a_row),
        }


def delete_chat_turn(
    session_id: int, message_id: int, channel: str = "web"
) -> int:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, role FROM chat_messages "
            "WHERE session_id = ? AND role != 'system' AND channel = ? ORDER BY id ASC",
            (session_id, channel),
        ).fetchall()

        ids_to_delete = set()
        for idx, r in enumerate(rows):
            if r["id"] == message_id:
                ids_to_delete.add(r["id"])
                if r["role"] == "user" and idx + 1 < len(rows) and rows[idx + 1]["role"] == "assistant":
                    ids_to_delete.add(rows[idx + 1]["id"])
                elif r["role"] == "assistant" and idx - 1 >= 0 and rows[idx - 1]["role"] == "user":
                    ids_to_delete.add(rows[idx - 1]["id"])
                break

        if not ids_to_delete:
            return 0

        placeholders = ",".join("?" for _ in ids_to_delete)
        cur = conn.execute(
            f"DELETE FROM chat_messages WHERE session_id = ? AND id IN ({placeholders})",
            (session_id, *ids_to_delete),
        )
        return cur.rowcount


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_sessions_and_chats(query: str) -> List[Dict[str, Any]]:
    escaped = _escape_like(query.strip()[:200])
    if not escaped:
        return []
    q = f"%{escaped}%"
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT s.id, s.trading_date, s.created_at,
                            SUBSTR(s.overall_advice_markdown, 1, 220) AS advice_snippet,
                            s.model_used
            FROM daily_sessions s
            LEFT JOIN chat_messages m ON m.session_id = s.id AND m.role != 'system' AND m.channel = 'web'
            WHERE s.overall_advice_markdown LIKE ? ESCAPE '\\'
               OR s.ticker_summaries_json LIKE ? ESCAPE '\\'
               OR m.content LIKE ? ESCAPE '\\'
            ORDER BY s.trading_date DESC, s.id DESC
            LIMIT 25
            """,
            (q, q, q),
        ).fetchall()
        if not rows:
            return []

        sids = [r["id"] for r in rows]
        placeholders = ",".join("?" for _ in sids)
        msg_rows = conn.execute(
            f"""
            SELECT id, session_id, role, channel, content, created_at
            FROM chat_messages
            WHERE session_id IN ({placeholders})
              AND role != 'system'
              AND channel = 'web'
              AND content LIKE ? ESCAPE '\\'
            ORDER BY id ASC
            """,
            (*sids, q),
        ).fetchall()
        msgs_by_sid: Dict[int, List[Dict[str, Any]]] = {}
        for m in msg_rows:
            d = dict(m)
            sid = d.pop("session_id")
            msgs_by_sid.setdefault(sid, []).append(d)

        return [
            {
                "session_id": r["id"],
                "trading_date": r["trading_date"],
                "created_at": r["created_at"],
                "model_used": r["model_used"],
                "advice_snippet": r["advice_snippet"] or "",
                "matching_messages": msgs_by_sid.get(r["id"], []),
            }
            for r in rows
        ]
