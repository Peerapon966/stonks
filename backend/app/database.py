import copy
import hashlib
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import dotenv_values

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BASE_DIR.parent
DATA_DIR = Path(os.environ.get("STONKS_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "stonks.db"

VALID_STRATEGY_TAGS = ("core", "satellite", "trade")
STRATEGY_TAG_LABELS: Dict[str, str] = {
    "core": "CORE (Long-Term)",
    "satellite": "SATELLITE (Medium-Term)",
    "trade": "TRADE (Short-Term)",
}


def normalize_strategy_tag(raw: Optional[str], required: bool = False) -> str:
    """Validate and normalize a holding strategy tag ('core' | 'satellite' | 'trade')."""
    val = (raw or "").strip().lower()
    if not val:
        if required:
            raise ValueError(
                "Strategy tag is required before investing (choose 'core', 'satellite', or 'trade')."
            )
        return ""
    if val not in VALID_STRATEGY_TAGS:
        raise ValueError(
            f"Invalid strategy tag '{val}'. Must be one of: core, satellite, trade."
        )
    return val

# Strictly USER CONFIG stored in SQLite (no system API keys or infrastructure secrets)
DEFAULT_SETTINGS: Dict[str, Any] = {
    "ai_flagship_model": "anthropic/claude-opus-4.6",
    "ai_news_model": "",  # Optional separate model for News Summarization; empty = use ai_flagship_model
    "enable_reasoning": True,
    "investor_level": "beginner",  # "beginner" | "intermediate" | "pro"
    "custom_advisor_prompt": "",
    "line_user_id": "",
    "line_enabled": False,
    "available_cash_usd": 0.0,
    "display_currency": "USD",
    "user_timezone": "UTC",
    "market_schedules": {
        "US": {
            "enabled": True,
            "offset_minutes": 30,  # 0 to 1435 in 5-min increments (0h 00m .. 23h 55m before open)
        }
    },
    "event_notifications_enabled": True,
    "event_channels": ["line"],
    "subscribed_events": [
        "login_success",
        "login_failed",
        "session_revoked",
        "portfolio_updated",
        "settings_updated",
    ],
    "line_link_code": "",
    "line_link_code_expires_at": "",
}


def clamp_offset_minutes(raw_minutes: Any, default: int = 30) -> int:
    """Clamp pre-market offset to [0, 1435] (0m to 23h 55m) snapped to 5-minute granularity."""
    try:
        val = int(round(float(raw_minutes)))
    except Exception:
        val = default
    val = max(0, min(1435, val))
    snapped = int(round(val / 5.0)) * 5
    return min(1435, max(0, snapped))


def normalize_market_schedules(raw: Any) -> Dict[str, Dict[str, Any]]:
    """Ensure every supported market has a normalized {enabled, offset_minutes} entry."""
    defaults = copy.deepcopy(DEFAULT_SETTINGS["market_schedules"])
    if not isinstance(raw, dict):
        return defaults
    normalized: Dict[str, Dict[str, Any]] = {}
    for market_id, def_cfg in defaults.items():
        incoming = raw.get(market_id)
        if isinstance(incoming, dict):
            normalized[market_id] = {
                "enabled": bool(incoming.get("enabled", def_cfg["enabled"])),
                "offset_minutes": clamp_offset_minutes(
                    incoming.get("offset_minutes", def_cfg["offset_minutes"]),
                    default=def_cfg["offset_minutes"],
                ),
            }
        else:
            normalized[market_id] = dict(def_cfg)
    # Preserve any future custom markets if present
    for market_id, incoming in raw.items():
        if market_id not in normalized and isinstance(incoming, dict):
            normalized[market_id] = {
                "enabled": bool(incoming.get("enabled", True)),
                "offset_minutes": clamp_offset_minutes(
                    incoming.get("offset_minutes", 30), default=30
                ),
            }
    return normalized


@contextmanager
def get_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def get_env_var(name: str) -> str:
    """
    Read an environment variable dynamically from .env files on disk (for live hot-reload)
    with fallback to os.environ.
    """
    if name in os.environ and os.environ[name] is not None:
        env_val = str(os.environ[name]).strip()
    else:
        env_val = ""
    for env_candidate in [ROOT_DIR / ".env", BASE_DIR / ".env"]:
        if env_candidate.exists():
            try:
                vals = dotenv_values(str(env_candidate))
                if name in vals and vals[name] is not None:
                    disk_val = str(vals[name]).strip()
                    if disk_val:
                        return disk_val
            except Exception:
                pass
    return env_val


def get_current_admin_password() -> str:
    return get_env_var("STONKS_ADMIN_PASSWORD")


def is_auth_enabled() -> bool:
    return bool(get_current_admin_password())


def sync_admin_password_from_env() -> bool:
    """
    Compare current STONKS_ADMIN_PASSWORD hash against stored hash in SQLite.
    If the password changed in .env, automatically revoke all active auth_sessions!
    Returns True if a rotation was detected and sessions were revoked.
    """
    curr_pwd = get_current_admin_password()
    curr_hash = _sha256(curr_pwd) if curr_pwd else ""
    rotated = False

    with get_db() as conn:
        row = conn.execute(
            "SELECT value_json FROM settings WHERE key = '_admin_password_hash'"
        ).fetchone()
        stored_hash = json.loads(row["value_json"]) if row else None

        if stored_hash is None:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('_admin_password_hash', ?)",
                (json.dumps(curr_hash),),
            )
        elif stored_hash != curr_hash:
            # Password was rotated in .env -> revoke all existing sessions immediately
            conn.execute("DELETE FROM auth_sessions")
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('_admin_password_hash', ?)",
                (json.dumps(curr_hash),),
            )
            rotated = True

    return rotated


def init_db() -> None:
    with get_db() as conn:
        # Enable WAL mode so concurrent reads (quotes/UI) never block behind briefing/chat writes
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS portfolio_holdings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL UNIQUE,
                shares REAL NOT NULL,
                avg_cost_usd REAL NOT NULL,
                strategy_tag TEXT NOT NULL DEFAULT '',
                notes TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS portfolio_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
                shares REAL NOT NULL,
                price_usd REAL NOT NULL,
                resulting_shares REAL NOT NULL,
                resulting_avg_cost_usd REAL NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS daily_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trading_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                usd_thb_rate_at_gen REAL NOT NULL,
                macro_snapshot_json TEXT NOT NULL DEFAULT '{}',
                portfolio_snapshot_json TEXT NOT NULL DEFAULT '[]',
                ticker_summaries_json TEXT NOT NULL DEFAULT '[]',
                overall_advice_markdown TEXT NOT NULL DEFAULT '',
                model_used TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('system', 'user', 'assistant')),
                channel TEXT NOT NULL CHECK(channel IN ('web', 'line', 'system')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(session_id) REFERENCES daily_sessions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_hash TEXT NOT NULL UNIQUE,
                device_name TEXT NOT NULL DEFAULT 'Browser',
                ip_address TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS line_magic_tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS ticker_news_snapshots (
                ticker TEXT PRIMARY KEY,
                sentiment TEXT NOT NULL DEFAULT 'NEUTRAL',
                summary_bullets_json TEXT NOT NULL DEFAULT '[]',
                key_takeaway TEXT NOT NULL DEFAULT '',
                references_json TEXT NOT NULL DEFAULT '[]',
                raw_articles_json TEXT NOT NULL DEFAULT '[]',
                model_used TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS watchlist_items (
                ticker TEXT PRIMARY KEY,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_daily_sessions_created_at ON daily_sessions(created_at);
            CREATE INDEX IF NOT EXISTS idx_chat_messages_session_id ON chat_messages(session_id);
            CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires_at ON auth_sessions(expires_at);
            """
        )
        # Safe additive column migration for existing SQLite databases
        holding_cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(portfolio_holdings)").fetchall()
        }
        if "strategy_tag" not in holding_cols:
            conn.execute(
                "ALTER TABLE portfolio_holdings ADD COLUMN strategy_tag TEXT NOT NULL DEFAULT ''"
            )
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)",
                (k, json.dumps(v)),
            )
        # Normalize legacy installs where line_enabled defaulted to True with an empty line_user_id
        le_row = conn.execute(
            "SELECT value_json FROM settings WHERE key = 'line_enabled'"
        ).fetchone()
        lu_row = conn.execute(
            "SELECT value_json FROM settings WHERE key = 'line_user_id'"
        ).fetchone()
        try:
            le_val = json.loads(le_row["value_json"]) if le_row else False
            lu_val = str(json.loads(lu_row["value_json"]) if lu_row else "").strip()
            if le_val is True and not lu_val:
                conn.execute(
                    "UPDATE settings SET value_json = ? WHERE key = 'line_enabled'",
                    (json.dumps(False),),
                )
        except Exception:
            pass
    sync_admin_password_from_env()
    purge_old_sessions(days=7)
    purge_expired_tokens()


def deduplicate_daily_sessions() -> int:
    """
    Guarantee at most one daily_sessions row per trading_date.
    If duplicates exist (e.g. from earlier repeated runs on the same day), keep the newest
    valid session, preserve any non-system chat messages from older duplicates by re-attaching
    them to the surviving row, and remove the redundant duplicate rows.
    """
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
    """
    Enforce a clean rolling history of strictly one session per trading_date and at most
    `max_sessions` sessions total (Latest + up to 6 previous days), while removing sessions
    older than `days` days.
    """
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


def purge_expired_tokens() -> int:
    """Remove expired auth_sessions and expired/used 5-minute LINE magic tickets."""
    now_str = now_iso()
    with get_db() as conn:
        c1 = conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now_str,))
        c2 = conn.execute(
            "DELETE FROM line_magic_tickets WHERE expires_at < ? OR used = 1", (now_str,)
        )
        return c1.rowcount + c2.rowcount


# ---------------------------------------------------------------------------
# Auth Sessions & 5-Min LINE Magic Ticket Operations
# ---------------------------------------------------------------------------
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


def verify_auth_token(raw_token: Optional[str]) -> Optional[Dict[str, Any]]:
    sync_admin_password_from_env()
    if not raw_token:
        return None
    thash = _sha256(raw_token.strip())
    now_str = now_iso()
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
            d["is_current"] = bool(curr_hash and th == curr_hash)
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


# ---------------------------------------------------------------------------
# Settings Operations (Strict separation: USER CONFIG in DB, SYSTEM CONFIG in .env)
# ---------------------------------------------------------------------------
def get_settings(include_raw_secrets: bool = True) -> Dict[str, Any]:
    result = copy.deepcopy(DEFAULT_SETTINGS)
    with get_db() as conn:
        rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
        for row in rows:
            if row["key"].startswith("_") or row["key"] not in DEFAULT_SETTINGS:
                continue
            try:
                result[row["key"]] = json.loads(row["value_json"])
            except Exception:
                result[row["key"]] = row["value_json"]

    result["market_schedules"] = normalize_market_schedules(
        result.get("market_schedules")
    )
    # Convenience mirrors of primary US market schedule
    us_sched = result["market_schedules"]["US"]
    result["schedule_minutes_before_open"] = us_sched["offset_minutes"]
    result["schedule_enabled"] = us_sched["enabled"]

    if include_raw_secrets:
        result["openrouter_api_key"] = get_env_var("OPENROUTER_API_KEY")
        result["finnhub_api_key"] = get_env_var("FINNHUB_API_KEY")
    else:
        result["ai_server_ready"] = bool(get_env_var("OPENROUTER_API_KEY"))

    return result


def get_public_settings() -> Dict[str, Any]:
    """Return strictly USER CONFIG safe for frontend responses (zero API keys or system secrets)."""
    return get_settings(include_raw_secrets=False)


def update_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    with get_db() as conn:
        for k, v in updates.items():
            if k in DEFAULT_SETTINGS:
                if k == "market_schedules":
                    v = normalize_market_schedules(v)
                elif k == "investor_level":
                    v = str(v or "beginner").strip().lower()
                    if v not in ("beginner", "intermediate", "pro"):
                        v = "beginner"
                conn.execute(
                    "INSERT INTO settings (key, value_json) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                    (k, json.dumps(v)),
                )
    return get_settings(include_raw_secrets=True)


# ---------------------------------------------------------------------------
# Portfolio & Transaction Operations
# ---------------------------------------------------------------------------
def list_holdings() -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, ticker, shares, avg_cost_usd, strategy_tag, notes, updated_at "
            "FROM portfolio_holdings ORDER BY ticker ASC"
        ).fetchall()
        holdings = []
        for r in rows:
            d = dict(r)
            d["strategy_tag"] = (d.get("strategy_tag") or "").strip().lower()
            d["net_cost_usd"] = round(d["shares"] * d["avg_cost_usd"], 4)
            holdings.append(d)
        return holdings


def list_transactions(limit: int = 30) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, ticker, side, shares, price_usd, resulting_shares, "
            "resulting_avg_cost_usd, created_at "
            "FROM portfolio_transactions ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def preview_transaction(
    ticker: str,
    side: str,
    shares: float,
    price_usd: float,
    strategy_tag: Optional[str] = None,
) -> Dict[str, Any]:
    """Calculate the resulting shares, avg cost, and net cost without mutating DB."""
    ticker_clean = ticker.strip().upper()
    side_clean = side.strip().upper()
    if shares <= 0:
        raise ValueError("Transaction shares must be greater than 0.")
    if price_usd < 0:
        raise ValueError("Transaction price cannot be negative.")

    if strategy_tag is not None and strategy_tag.strip():
        normalize_strategy_tag(strategy_tag, required=True)

    with get_db() as conn:
        existing = conn.execute(
            "SELECT shares, avg_cost_usd, strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?",
            (ticker_clean,),
        ).fetchone()

    old_shares = float(existing["shares"]) if existing else 0.0
    old_avg = float(existing["avg_cost_usd"]) if existing else 0.0
    existing_tag = (existing["strategy_tag"] or "").strip().lower() if existing else ""

    if side_clean == "BUY":
        new_shares = round(old_shares + shares, 8)
        total_cost = (old_shares * old_avg) + (shares * price_usd)
        new_avg = round(total_cost / new_shares, 6) if new_shares > 0 else 0.0
    elif side_clean == "SELL":
        if not existing or old_shares <= 0:
            raise ValueError(f"Cannot SELL {ticker_clean}: no existing holding found.")
        if shares > old_shares + 1e-8:
            raise ValueError(
                f"Cannot SELL {shares} shares of {ticker_clean}: only holding {old_shares} shares."
            )
        new_shares = max(0.0, round(old_shares - shares, 8))
        new_avg = old_avg if new_shares > 1e-8 else 0.0
    else:
        raise ValueError("Transaction side must be 'BUY' or 'SELL'.")

    resolved_tag = (
        normalize_strategy_tag(strategy_tag, required=False)
        if strategy_tag is not None and strategy_tag.strip()
        else existing_tag
    )

    return {
        "ticker": ticker_clean,
        "side": side_clean,
        "transaction_shares": shares,
        "transaction_price_usd": price_usd,
        "old_shares": old_shares,
        "old_avg_cost_usd": old_avg,
        "old_net_cost_usd": round(old_shares * old_avg, 4),
        "new_shares": new_shares,
        "new_avg_cost_usd": new_avg,
        "new_net_cost_usd": round(new_shares * new_avg, 4),
        "existing_strategy_tag": existing_tag,
        "strategy_tag": resolved_tag,
        "is_new_holding": existing is None,
    }


def apply_transaction(
    ticker: str,
    side: str,
    shares: float,
    price_usd: float,
    strategy_tag: Optional[str] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    calc = preview_transaction(
        ticker, side, shares, price_usd, strategy_tag=strategy_tag
    )
    ticker_clean = calc["ticker"]
    new_shares = calc["new_shares"]
    new_avg = calc["new_avg_cost_usd"]
    ts = now_iso()

    with get_db() as conn:
        existing = conn.execute(
            "SELECT strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?",
            (ticker_clean,),
        ).fetchone()
        existing_tag = (existing["strategy_tag"] or "").strip().lower() if existing else ""
        final_notes = (
            notes
            if notes is not None
            else (existing["notes"] if existing else "")
        )

        if new_shares <= 1e-8:
            final_tag = existing_tag
            conn.execute(
                "DELETE FROM portfolio_holdings WHERE ticker = ?",
                (ticker_clean,),
            )
        else:
            if strategy_tag is not None:
                final_tag = normalize_strategy_tag(strategy_tag, required=True)
            elif existing_tag in VALID_STRATEGY_TAGS:
                final_tag = existing_tag
            else:
                raise ValueError(
                    "Strategy tag is required before investing (choose 'core', 'satellite', or 'trade')."
                )

            conn.execute(
                """
                INSERT INTO portfolio_holdings (ticker, shares, avg_cost_usd, strategy_tag, notes, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    shares = excluded.shares,
                    avg_cost_usd = excluded.avg_cost_usd,
                    strategy_tag = excluded.strategy_tag,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                (ticker_clean, new_shares, new_avg, final_tag, final_notes, ts),
            )

        conn.execute(
            """
            INSERT INTO portfolio_transactions (
                ticker, side, shares, price_usd,
                resulting_shares, resulting_avg_cost_usd, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticker_clean,
                calc["side"],
                shares,
                price_usd,
                new_shares,
                new_avg,
                ts,
            ),
        )

    calc["strategy_tag"] = final_tag
    return calc


def override_holding(
    ticker: str,
    shares: float,
    avg_cost_usd: Optional[float] = None,
    net_cost_usd: Optional[float] = None,
    strategy_tag: Optional[str] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Directly set or override a holding's shares, avg_cost_usd (or net_cost_usd), strategy_tag, and notes."""
    ticker_clean = ticker.strip().upper()
    if not ticker_clean:
        raise ValueError("Ticker is required.")
    if shares < 0:
        raise ValueError("Shares cannot be negative.")

    if shares == 0:
        delete_holding(ticker_clean)
        return {
            "ticker": ticker_clean,
            "shares": 0.0,
            "avg_cost_usd": 0.0,
            "net_cost_usd": 0.0,
            "strategy_tag": "",
            "notes": "",
        }

    if avg_cost_usd is not None:
        final_avg = float(avg_cost_usd)
    elif net_cost_usd is not None:
        final_avg = float(net_cost_usd) / float(shares)
    else:
        raise ValueError("Either avg_cost_usd or net_cost_usd must be provided.")

    ts = now_iso()
    with get_db() as conn:
        existing = conn.execute(
            "SELECT strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?",
            (ticker_clean,),
        ).fetchone()
        existing_tag = (existing["strategy_tag"] or "").strip().lower() if existing else ""
        if strategy_tag is not None:
            final_tag = normalize_strategy_tag(strategy_tag, required=True)
        elif existing_tag in VALID_STRATEGY_TAGS:
            final_tag = existing_tag
        else:
            raise ValueError(
                "Strategy tag is required (choose 'core', 'satellite', or 'trade')."
            )
        final_notes = (
            notes
            if notes is not None
            else (existing["notes"] if existing else "")
        )
        conn.execute(
            """
            INSERT INTO portfolio_holdings (ticker, shares, avg_cost_usd, strategy_tag, notes, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET
                shares = excluded.shares,
                avg_cost_usd = excluded.avg_cost_usd,
                strategy_tag = excluded.strategy_tag,
                notes = excluded.notes,
                updated_at = excluded.updated_at
            """,
            (ticker_clean, round(shares, 8), round(final_avg, 6), final_tag, final_notes, ts),
        )
        row = conn.execute(
            "SELECT id, ticker, shares, avg_cost_usd, strategy_tag, notes, updated_at "
            "FROM portfolio_holdings WHERE ticker = ?",
            (ticker_clean,),
        ).fetchone()
        d = dict(row)
        d["strategy_tag"] = (d.get("strategy_tag") or "").strip().lower()
        d["net_cost_usd"] = round(d["shares"] * d["avg_cost_usd"], 4)
        return d


def delete_holding(ticker: str) -> bool:
    ticker_clean = ticker.strip().upper()
    with get_db() as conn:
        cur = conn.execute(
            "DELETE FROM portfolio_holdings WHERE ticker = ?", (ticker_clean,)
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Watchlist ("Radar") Operations — Lightweight candidate list for Scout Ideas
# ---------------------------------------------------------------------------
WATCHLIST_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
MAX_WATCHLIST_ITEMS = 20


def list_watchlist() -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT ticker, notes, created_at FROM watchlist_items ORDER BY ticker ASC"
        ).fetchall()
        return [dict(r) for r in rows]


def upsert_watchlist_item(ticker: str, notes: str = "") -> Dict[str, Any]:
    sym = (ticker or "").strip().upper()
    if not sym or not WATCHLIST_TICKER_RE.match(sym):
        raise ValueError("Invalid ticker symbol (expected 1–15 letters/digits, e.g. NVDA).")
    clean_notes = (notes or "").strip()
    if len(clean_notes) > 300:
        raise ValueError("Watchlist note cannot exceed 300 characters.")

    ts = now_iso()
    with get_db() as conn:
        existing = conn.execute(
            "SELECT ticker FROM watchlist_items WHERE ticker = ?", (sym,)
        ).fetchone()
        if not existing:
            cnt = conn.execute("SELECT COUNT(*) AS c FROM watchlist_items").fetchone()["c"]
            if cnt >= MAX_WATCHLIST_ITEMS:
                raise ValueError(
                    f"Watchlist is limited to {MAX_WATCHLIST_ITEMS} tickers to keep scouting focused."
                )
        conn.execute(
            """
            INSERT INTO watchlist_items (ticker, notes, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET
                notes = excluded.notes
            """,
            (sym, clean_notes, ts),
        )
        row = conn.execute(
            "SELECT ticker, notes, created_at FROM watchlist_items WHERE ticker = ?",
            (sym,),
        ).fetchone()
        return dict(row)


def delete_watchlist_item(ticker: str) -> bool:
    sym = (ticker or "").strip().upper()
    with get_db() as conn:
        cur = conn.execute("DELETE FROM watchlist_items WHERE ticker = ?", (sym,))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Independent Ticker News Store Operations (Decoupled from Daily Briefings)
# ---------------------------------------------------------------------------
def save_news_snapshots(
    summaries: List[Dict[str, Any]],
    raw_articles_by_ticker: Dict[str, List[Dict[str, Any]]],
    model_used: str = "",
    active_tickers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Persist per-ticker AI news summaries + raw articles independently of daily_sessions."""
    ts = now_iso()
    clean_active = (
        [t.strip().upper() for t in active_tickers if t and t.strip()]
        if active_tickers is not None
        else None
    )

    with get_db() as conn:
        if clean_active is not None:
            if not clean_active:
                conn.execute("DELETE FROM ticker_news_snapshots")
            else:
                placeholders = ",".join("?" for _ in clean_active)
                conn.execute(
                    f"DELETE FROM ticker_news_snapshots WHERE ticker NOT IN ({placeholders})",
                    clean_active,
                )

        summary_by_sym: Dict[str, Dict[str, Any]] = {}
        for item in summaries:
            sym = str(item.get("ticker") or "").strip().upper()
            if sym:
                summary_by_sym[sym] = item

        target_syms = list(
            dict.fromkeys(
                (clean_active or [])
                + list(summary_by_sym.keys())
                + [k.strip().upper() for k in raw_articles_by_ticker.keys() if k.strip()]
            )
        )

        for sym in target_syms:
            item = summary_by_sym.get(sym) or {}
            raw_arts = raw_articles_by_ticker.get(sym, [])
            refs = item.get("references") or [
                {"title": a["title"], "source": a["source"], "url": a["url"]}
                for a in raw_arts[:6]
            ]
            bullets = item.get("summary_bullets") or (
                [a["title"] for a in raw_arts[:4]]
                if raw_arts
                else ["No major headlines found in the past 48 hours."]
            )
            sentiment = str(item.get("sentiment") or "NEUTRAL").strip().upper()
            takeaway = str(item.get("key_takeaway") or "").strip()

            conn.execute(
                """
                INSERT INTO ticker_news_snapshots (
                    ticker, sentiment, summary_bullets_json, key_takeaway,
                    references_json, raw_articles_json, model_used, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    sentiment = excluded.sentiment,
                    summary_bullets_json = excluded.summary_bullets_json,
                    key_takeaway = excluded.key_takeaway,
                    references_json = excluded.references_json,
                    raw_articles_json = excluded.raw_articles_json,
                    model_used = excluded.model_used,
                    updated_at = excluded.updated_at
                """,
                (
                    sym,
                    sentiment,
                    json.dumps(bullets),
                    takeaway,
                    json.dumps(refs),
                    json.dumps(raw_arts),
                    model_used,
                    ts,
                ),
            )

    return get_news_snapshots(tickers=clean_active, include_raw_articles=False)


def get_news_snapshots(
    tickers: Optional[List[str]] = None, include_raw_articles: bool = False
) -> Dict[str, Any]:
    """Read stored per-ticker news summaries (defaulting to current portfolio holdings)."""
    if tickers is None:
        tickers = [h["ticker"] for h in list_holdings()]
    clean_tickers = [t.strip().upper() for t in tickers if t and t.strip()]

    if not clean_tickers:
        return {"updated_at": None, "model_used": "", "items": []}

    placeholders = ",".join("?" for _ in clean_tickers)
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT ticker, sentiment, summary_bullets_json, key_takeaway,
                   references_json, raw_articles_json, model_used, updated_at
            FROM ticker_news_snapshots
            WHERE ticker IN ({placeholders})
            ORDER BY ticker ASC
            """,
            clean_tickers,
        ).fetchall()

    items: List[Dict[str, Any]] = []
    latest_updated: Optional[str] = None
    latest_model: str = ""
    for r in rows:
        updated_at = r["updated_at"]
        if updated_at and (latest_updated is None or updated_at > latest_updated):
            latest_updated = updated_at
            latest_model = r["model_used"] or ""

        entry: Dict[str, Any] = {
            "ticker": r["ticker"],
            "sentiment": r["sentiment"] or "NEUTRAL",
            "summary_bullets": json.loads(r["summary_bullets_json"] or "[]"),
            "key_takeaway": r["key_takeaway"] or "",
            "references": json.loads(r["references_json"] or "[]"),
            "updated_at": updated_at,
        }
        if include_raw_articles:
            entry["raw_articles"] = json.loads(r["raw_articles_json"] or "[]")
        items.append(entry)

    return {
        "updated_at": latest_updated,
        "model_used": latest_model,
        "items": items,
    }


# ---------------------------------------------------------------------------
# Daily Sessions & Platform-Separated 7-Day Chat Operations
# ---------------------------------------------------------------------------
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
    """
    Upsert a daily session for `trading_date`.
    Strictly one session per trading_date (no duplicates). When an existing session for
    that trading_date is overwritten and `reset_chat=True`, clears prior follow-up chat
    messages so the session starts clean and coherent with the newly generated briefing.
    """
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
    """When OPENROUTER_API_KEY is configured, clean up old dummy 'No API key' fallback sessions."""
    if not get_env_var("OPENROUTER_API_KEY"):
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
    purge_stale_no_key_sessions()
    purge_old_sessions(days=7, max_sessions=7)
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM daily_sessions ORDER BY trading_date DESC, id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        return _format_session_row(row, include_messages=True, channel=channel)


def get_previous_briefing_session(before_trading_date: str) -> Optional[Dict[str, Any]]:
    """Return the most recent valid AI briefing prior to `before_trading_date` for stance continuity."""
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
    """Return the existing session ID for `trading_date`, if one exists."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM daily_sessions WHERE trading_date = ? ORDER BY id DESC LIMIT 1",
            (trading_date,),
        ).fetchone()
        return int(row["id"]) if row else None


def list_recent_sessions(days: int = 7, max_sessions: int = 7) -> List[Dict[str, Any]]:
    purge_stale_no_key_sessions()
    purge_old_sessions(days=days, max_sessions=max_sessions)
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM daily_sessions
            ORDER BY trading_date DESC, id DESC
            LIMIT ?
            """,
            (max_sessions,),
        ).fetchall()
        results = []
        for r in rows:
            s = _format_session_row(r, include_messages=True, channel="web")
            results.append(
                {
                    "id": s["id"],
                    "trading_date": s["trading_date"],
                    "created_at": s["created_at"],
                    "model_used": s["model_used"],
                    "overall_advice_preview": (s["overall_advice_markdown"] or "")[:180],
                    "message_count": len(s["messages"]),
                }
            )
        return results


def get_session_messages(
    session_id: int, include_system: bool = False, channel: str = "web"
) -> List[Dict[str, Any]]:
    """
    Return messages for a session filtered by platform channel ('web' vs 'line').
    When include_system=True, includes the shared foundational 'system' context message
    plus messages belonging exclusively to `channel`.
    """
    with get_db() as conn:
        if include_system:
            rows = conn.execute(
                """
                SELECT id, session_id, role, channel, content, created_at
                FROM chat_messages
                WHERE session_id = ? AND (role = 'system' OR channel = ?)
                ORDER BY id ASC
                """,
                (session_id, channel),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, session_id, role, channel, content, created_at
                FROM chat_messages
                WHERE session_id = ? AND role != 'system' AND channel = ?
                ORDER BY id ASC
                """,
                (session_id, channel),
            ).fetchall()
        return [dict(r) for r in rows]


def add_chat_message(
    session_id: int, role: str, channel: str, content: str
) -> Dict[str, Any]:
    ts = now_iso()
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, role, channel, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, role, channel, content, ts),
        )
        msg_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, session_id, role, channel, content, created_at "
            "FROM chat_messages WHERE id = ?",
            (msg_id,),
        ).fetchone()
        return dict(row)


def add_chat_turn_atomic(
    session_id: int,
    channel: str,
    user_content: str,
    assistant_content: str,
    expected_session_created_at: str,
) -> Optional[Dict[str, Dict[str, Any]]]:
    """
    Atomically verify `daily_sessions.created_at == expected_session_created_at`
    and insert both the user and assistant messages in a single SQLite transaction.
    Returns None (writing zero rows) if the session was deleted or overwritten/reset.
    """
    ts_user = now_iso()
    ts_assistant = now_iso()
    with get_db() as conn:
        row = conn.execute(
            "SELECT created_at FROM daily_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if not row or row["created_at"] != expected_session_created_at:
            return None

        cur_u = conn.execute(
            """
            INSERT INTO chat_messages (session_id, role, channel, content, created_at)
            VALUES (?, 'user', ?, ?, ?)
            """,
            (session_id, channel, user_content, ts_user),
        )
        u_id = cur_u.lastrowid
        cur_a = conn.execute(
            """
            INSERT INTO chat_messages (session_id, role, channel, content, created_at)
            VALUES (?, 'assistant', ?, ?, ?)
            """,
            (session_id, channel, assistant_content, ts_assistant),
        )
        a_id = cur_a.lastrowid
        u_row = conn.execute(
            "SELECT id, session_id, role, channel, content, created_at "
            "FROM chat_messages WHERE id = ?",
            (u_id,),
        ).fetchone()
        a_row = conn.execute(
            "SELECT id, session_id, role, channel, content, created_at "
            "FROM chat_messages WHERE id = ?",
            (a_id,),
        ).fetchone()
        return {"user_message": dict(u_row), "assistant_message": dict(a_row)}


def delete_chat_turn(
    session_id: int, message_id: int, channel: str = "web"
) -> int:
    """
    Delete a chat message and its paired user/assistant counterpart in the same turn
    within the specified platform channel.
    """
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


def search_sessions_and_chats(query: str) -> List[Dict[str, Any]]:
    """Search across the last 7 days of AI advice and Web chat messages."""
    purge_old_sessions(days=7, max_sessions=7)
    q = f"%{query.strip()}%"
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT s.id, s.trading_date, s.created_at, s.overall_advice_markdown, s.model_used
            FROM daily_sessions s
            LEFT JOIN chat_messages m ON m.session_id = s.id AND m.role != 'system' AND m.channel = 'web'
            WHERE s.overall_advice_markdown LIKE ?
               OR s.ticker_summaries_json LIKE ?
               OR m.content LIKE ?
            ORDER BY s.trading_date DESC, s.id DESC
            """,
            (q, q, q),
        ).fetchall()

        results = []
        for r in rows:
            sid = r["id"]
            matching_msgs = conn.execute(
                """
                SELECT id, role, channel, content, created_at
                FROM chat_messages
                WHERE session_id = ? AND role != 'system' AND channel = 'web' AND content LIKE ?
                ORDER BY id ASC
                """,
                (sid, q),
            ).fetchall()
            results.append(
                {
                    "session_id": sid,
                    "trading_date": r["trading_date"],
                    "created_at": r["created_at"],
                    "model_used": r["model_used"],
                    "advice_snippet": (r["overall_advice_markdown"] or "")[:220],
                    "matching_messages": [dict(m) for m in matching_msgs],
                }
            )
        return results
