import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from dotenv import dotenv_values

from app.db.constants import DEFAULT_SETTINGS

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ROOT_DIR = BASE_DIR.parent
DATA_DIR = Path(os.environ.get("STONKS_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "stonks.db"

# Per-path mtime cache for .env files (eliminates repeated disk I/O per request)
_ENV_FILE_CACHE: Dict[str, Tuple[int, int, Dict[str, Optional[str]]]] = {}
# Cache of last verified (db_path -> admin_password) so sync_admin_password_from_env() is O(1)
_ADMIN_SYNC_CACHE: Dict[str, str] = {}
# Thread-local SQLite connection pool keyed by resolved DB path
_TLS = threading.local()


def _resolve_db_path() -> Path:
    db_mod = sys.modules.get("app.database")
    if db_mod is not None and getattr(db_mod, "DB_PATH", None) is not None:
        return Path(db_mod.DB_PATH)
    return DB_PATH


def _resolve_env_dirs() -> list[Path]:
    db_mod = sys.modules.get("app.database")
    r_dir = Path(getattr(db_mod, "ROOT_DIR", ROOT_DIR)) if db_mod else ROOT_DIR
    b_dir = Path(getattr(db_mod, "BASE_DIR", BASE_DIR)) if db_mod else BASE_DIR
    if r_dir == b_dir:
        return [r_dir / ".env"]
    return [r_dir / ".env", b_dir / ".env"]


def _get_thread_conn(db_path: Path) -> sqlite3.Connection:
    conns: Dict[str, sqlite3.Connection] = getattr(_TLS, "conns", None)
    if conns is None:
        conns = {}
        _TLS.conns = conns

    key = str(db_path)
    conn = conns.get(key)
    if conn is not None:
        try:
            # Verify connection is still open & pointing to an existing file (pytest may recreate tmp DBs)
            if db_path.exists():
                return conn
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass
        conns.pop(key, None)

    # Cap thread-local cache (e.g., many temp DBs across pytest runs)
    if len(conns) >= 4:
        old_key, old_conn = next(iter(conns.items()))
        conns.pop(old_key, None)
        try:
            old_conn.close()
        except Exception:
            pass

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(key, check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA cache_size = -16000;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conns[key] = conn
    return conn


def reset_db_caches() -> None:
    """Clear in-memory DB/env caches (useful when tests recreate DB files)."""
    _ADMIN_SYNC_CACHE.clear()
    conns: Optional[Dict[str, sqlite3.Connection]] = getattr(_TLS, "conns", None)
    if conns:
        for c in list(conns.values()):
            try:
                c.close()
            except Exception:
                pass
        conns.clear()


@contextmanager
def get_db():
    db_path = _resolve_db_path()
    conn = _get_thread_conn(db_path)
    depths: Dict[str, int] = getattr(_TLS, "depths", None)
    if depths is None:
        depths = {}
        _TLS.depths = depths

    key = str(db_path)
    depth = depths.get(key, 0)
    depths[key] = depth + 1
    try:
        yield conn
        if depth == 0 and conn.in_transaction:
            conn.commit()
    except Exception:
        if depth == 0 and conn.in_transaction:
            conn.rollback()
        raise
    finally:
        new_depth = depths.get(key, 1) - 1
        if new_depth <= 0:
            depths.pop(key, None)
        else:
            depths[key] = new_depth


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _hash_admin_password(pwd: str) -> str:
    """Derive a salted scrypt digest for storing the admin-password rotation marker in SQLite."""
    if not pwd:
        return ""
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(pwd.encode("utf-8"), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt}${dk.hex()}"


def _verify_stored_admin_hash(pwd: str, stored: str) -> bool:
    if not pwd and not stored:
        return True
    if not pwd or not stored:
        return False
    if stored.startswith("scrypt$"):
        parts = stored.split("$")
        if len(parts) != 3:
            return False
        _, salt_hex, expected_hex = parts
        try:
            dk = hashlib.scrypt(
                pwd.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=16384, r=8, p=1, dklen=32
            )
            return hmac.compare_digest(dk.hex(), expected_hex)
        except Exception:
            return False
    # Backward-compatible check for legacy unsalted sha256 marker
    return hmac.compare_digest(_sha256(pwd), stored)


def _read_dotenv_cached(env_path: Path) -> Dict[str, Optional[str]]:
    key = str(env_path)
    try:
        st = env_path.stat()
    except OSError:
        _ENV_FILE_CACHE.pop(key, None)
        return {}
    cached = _ENV_FILE_CACHE.get(key)
    if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    try:
        vals = dict(dotenv_values(key))
    except Exception:
        vals = {}
    _ENV_FILE_CACHE[key] = (st.st_mtime_ns, st.st_size, vals)
    return vals


def get_env_var(name: str) -> str:
    """
    Read an environment variable dynamically from .env files on disk (mtime-cached for live hot-reload)
    with fallback to os.environ.
    """
    env_val = str(os.environ.get(name) or "").strip()
    for env_candidate in _resolve_env_dirs():
        vals = _read_dotenv_cached(env_candidate)
        if name in vals and vals[name] is not None:
            disk_val = str(vals[name]).strip()
            if disk_val:
                return disk_val
    return env_val


def get_current_admin_password() -> str:
    return get_env_var("STONKS_ADMIN_PASSWORD")


def is_auth_enabled() -> bool:
    return bool(get_current_admin_password())


def sync_admin_password_from_env() -> bool:
    """
    Compare current STONKS_ADMIN_PASSWORD against stored salted hash in SQLite.
    Fast-paths in O(1) memory when password has not changed since the last check;
    if rotated, automatically revokes all active auth_sessions.
    """
    db_key = str(_resolve_db_path())
    curr_pwd = get_current_admin_password()
    if _ADMIN_SYNC_CACHE.get(db_key) == curr_pwd:
        return False

    rotated = False
    with get_db() as conn:
        row = conn.execute(
            "SELECT value_json FROM settings WHERE key = '_admin_password_hash'"
        ).fetchone()
        stored_hash = json.loads(row["value_json"]) if row else None

        if stored_hash is None:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('_admin_password_hash', ?)",
                (json.dumps(_hash_admin_password(curr_pwd)),),
            )
        elif not _verify_stored_admin_hash(curr_pwd, str(stored_hash)):
            conn.execute("DELETE FROM auth_sessions")
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('_admin_password_hash', ?)",
                (json.dumps(_hash_admin_password(curr_pwd)),),
            )
            rotated = True
        elif curr_pwd and not str(stored_hash).startswith("scrypt$"):
            # Transparently upgrade legacy unsalted sha256 marker to salted scrypt
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('_admin_password_hash', ?)",
                (json.dumps(_hash_admin_password(curr_pwd)),),
            )

    _ADMIN_SYNC_CACHE[db_key] = curr_pwd
    return rotated


def _migrate_transactions_table(conn: sqlite3.Connection) -> None:
    """Upgrade legacy portfolio_transactions (which had CHECK(side IN ('BUY','SELL'))) to v2 ledger schema."""
    tbl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='portfolio_transactions'"
    ).fetchone()
    if not tbl:
        return
    ddl = tbl["sql"] or ""
    cols = {
        r["name"]
        for r in conn.execute("PRAGMA table_info(portfolio_transactions)").fetchall()
    }
    needs_rebuild = "CHECK(side IN ('BUY', 'SELL'))" in ddl or "event_type" not in cols
    if not needs_rebuild:
        return

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS portfolio_transactions_v2 (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL DEFAULT 'BUY',
            ticker TEXT NOT NULL DEFAULT '',
            side TEXT NOT NULL DEFAULT 'BUY',
            shares REAL NOT NULL DEFAULT 0.0,
            price_usd REAL NOT NULL DEFAULT 0.0,
            amount_usd REAL NOT NULL DEFAULT 0.0,
            fee_usd REAL NOT NULL DEFAULT 0.0,
            cash_delta_usd REAL NOT NULL DEFAULT 0.0,
            resulting_cash_usd REAL NOT NULL DEFAULT 0.0,
            resulting_shares REAL NOT NULL DEFAULT 0.0,
            resulting_avg_cost_usd REAL NOT NULL DEFAULT 0.0,
            avg_cost_at_sale_usd REAL NOT NULL DEFAULT 0.0,
            realized_pnl_usd REAL NOT NULL DEFAULT 0.0,
            strategy_tag TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            had_holding_before INTEGER NOT NULL DEFAULT 0,
            prev_shares REAL NOT NULL DEFAULT 0.0,
            prev_avg_cost_usd REAL NOT NULL DEFAULT 0.0,
            prev_strategy_tag TEXT NOT NULL DEFAULT '',
            prev_notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        INSERT INTO portfolio_transactions_v2 (
            id, event_type, ticker, side, shares, price_usd, amount_usd,
            resulting_shares, resulting_avg_cost_usd, created_at
        )
        SELECT
            id, side, ticker, side, shares, price_usd, ROUND(shares * price_usd, 4),
            resulting_shares, resulting_avg_cost_usd, created_at
        FROM portfolio_transactions;

        DROP TABLE portfolio_transactions;
        ALTER TABLE portfolio_transactions_v2 RENAME TO portfolio_transactions;
        """
    )


def init_db() -> None:
    from app.db.auth_repo import purge_expired_tokens
    from app.db.ledger_repo import (
        backfill_equity_snapshots_from_sessions,
        ensure_ledger_baseline_seeded,
    )
    from app.db.sessions_repo import purge_old_sessions
    from app.db.wealth_ledger_repo import ensure_wealth_ledger_seeded

    with get_db() as conn:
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
                event_type TEXT NOT NULL DEFAULT 'BUY',
                ticker TEXT NOT NULL DEFAULT '',
                side TEXT NOT NULL DEFAULT 'BUY',
                shares REAL NOT NULL DEFAULT 0.0,
                price_usd REAL NOT NULL DEFAULT 0.0,
                amount_usd REAL NOT NULL DEFAULT 0.0,
                fee_usd REAL NOT NULL DEFAULT 0.0,
                cash_delta_usd REAL NOT NULL DEFAULT 0.0,
                resulting_cash_usd REAL NOT NULL DEFAULT 0.0,
                resulting_shares REAL NOT NULL DEFAULT 0.0,
                resulting_avg_cost_usd REAL NOT NULL DEFAULT 0.0,
                avg_cost_at_sale_usd REAL NOT NULL DEFAULT 0.0,
                realized_pnl_usd REAL NOT NULL DEFAULT 0.0,
                strategy_tag TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                had_holding_before INTEGER NOT NULL DEFAULT 0,
                prev_shares REAL NOT NULL DEFAULT 0.0,
                prev_avg_cost_usd REAL NOT NULL DEFAULT 0.0,
                prev_strategy_tag TEXT NOT NULL DEFAULT '',
                prev_notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS portfolio_equity_snapshots (
                trading_date TEXT PRIMARY KEY,
                total_capital_usd REAL NOT NULL,
                market_value_usd REAL NOT NULL,
                cash_usd REAL NOT NULL,
                net_contributed_usd REAL NOT NULL,
                unrealized_pnl_usd REAL NOT NULL,
                realized_pnl_usd REAL NOT NULL,
                dividends_usd REAL NOT NULL,
                all_time_pnl_usd REAL NOT NULL,
                all_time_return_pct REAL NOT NULL,
                voo_price_usd REAL DEFAULT NULL,
                updated_at TEXT NOT NULL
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
                images_json TEXT NOT NULL DEFAULT '[]',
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

            CREATE TABLE IF NOT EXISTS money_plan_profile (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                current_age INTEGER NOT NULL DEFAULT 28,
                target_age INTEGER NOT NULL DEFAULT 40,
                target_net_worth_thb REAL NOT NULL DEFAULT 40000000.0,
                emergency_target_months REAL NOT NULL DEFAULT 6.0,
                monthly_gross_salary_thb REAL NOT NULL DEFAULT 57000.0,
                annual_bonus_thb REAL NOT NULL DEFAULT 0.0,
                monthly_living_burn_thb REAL NOT NULL DEFAULT 25000.0,
                pvd_employee_pct REAL NOT NULL DEFAULT 15.0,
                pvd_employer_pct REAL NOT NULL DEFAULT 7.0,
                annual_rmf_thb REAL NOT NULL DEFAULT 0.0,
                annual_thai_esg_thb REAL NOT NULL DEFAULT 0.0,
                other_tax_deductions_thb REAL NOT NULL DEFAULT 0.0,
                sso_annual_thb REAL NOT NULL DEFAULT 9000.0,
                annual_income_growth_pct REAL NOT NULL DEFAULT 5.0,
                inflation_rate_pct REAL NOT NULL DEFAULT 2.5,
                trading_sleeve_pct REAL NOT NULL DEFAULT 25.0,
                max_single_swing_pct REAL NOT NULL DEFAULT 10.0,
                swing_horizon TEXT NOT NULL DEFAULT '1-4w',
                target_dry_powder_pct REAL NOT NULL DEFAULT 10.0,
                life_phases_json TEXT NOT NULL DEFAULT '[]',
                bucket_config_json TEXT NOT NULL DEFAULT '{}',
                setup_completed INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS wealth_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bucket TEXT NOT NULL CHECK(bucket IN ('cash_emergency', 'thai_retirement', 'gold_crypto')),
                asset_type TEXT NOT NULL DEFAULT 'OTHER',
                name TEXT NOT NULL,
                currency TEXT NOT NULL DEFAULT 'THB' CHECK(currency IN ('THB', 'USD')),
                balance REAL NOT NULL DEFAULT 0.0,
                cost_basis REAL NOT NULL DEFAULT 0.0,
                realized_pnl REAL NOT NULL DEFAULT 0.0,
                yield_earned REAL NOT NULL DEFAULT 0.0,
                is_liquid INTEGER NOT NULL DEFAULT 1,
                notes TEXT NOT NULL DEFAULT '',
                last_checked_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS wealth_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                bucket TEXT NOT NULL,
                asset_type TEXT NOT NULL DEFAULT 'OTHER',
                account_name TEXT NOT NULL DEFAULT '',
                currency TEXT NOT NULL DEFAULT 'THB',
                event_type TEXT NOT NULL,
                amount REAL NOT NULL DEFAULT 0.0,
                resulting_balance REAL NOT NULL DEFAULT 0.0,
                resulting_cost_basis REAL NOT NULL DEFAULT 0.0,
                realized_pnl REAL NOT NULL DEFAULT 0.0,
                valuation_delta REAL NOT NULL DEFAULT 0.0,
                prev_balance REAL NOT NULL DEFAULT 0.0,
                prev_cost_basis REAL NOT NULL DEFAULT 0.0,
                prev_realized_pnl REAL NOT NULL DEFAULT 0.0,
                prev_yield_earned REAL NOT NULL DEFAULT 0.0,
                tx_date TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(account_id) REFERENCES wealth_accounts(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS net_worth_snapshots (
                snapshot_date TEXT PRIMARY KEY,
                usd_thb_rate REAL NOT NULL,
                us_portfolio_thb REAL NOT NULL DEFAULT 0.0,
                cash_emergency_thb REAL NOT NULL DEFAULT 0.0,
                thai_retirement_thb REAL NOT NULL DEFAULT 0.0,
                gold_crypto_thb REAL NOT NULL DEFAULT 0.0,
                total_net_worth_thb REAL NOT NULL DEFAULT 0.0,
                liquid_net_worth_thb REAL NOT NULL DEFAULT 0.0,
                retirement_locked_thb REAL NOT NULL DEFAULT 0.0,
                source TEXT NOT NULL DEFAULT 'checkin',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS money_plan_digests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                digest_type TEXT NOT NULL DEFAULT 'on_demand',
                created_at TEXT NOT NULL,
                total_net_worth_thb REAL NOT NULL DEFAULT 0.0,
                goal_progress_pct REAL NOT NULL DEFAULT 0.0,
                runway_months REAL NOT NULL DEFAULT 0.0,
                markdown_content TEXT NOT NULL DEFAULT '',
                model_used TEXT NOT NULL DEFAULT '',
                sent_to_line INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS cfo_chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                channel TEXT NOT NULL DEFAULT 'web' CHECK(channel IN ('web', 'line')),
                content TEXT NOT NULL,
                images_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_daily_sessions_created_at ON daily_sessions(created_at);
            CREATE INDEX IF NOT EXISTS idx_daily_sessions_trading_date ON daily_sessions(trading_date);
            CREATE INDEX IF NOT EXISTS idx_chat_messages_session_id ON chat_messages(session_id);
            CREATE INDEX IF NOT EXISTS idx_chat_messages_sess_chan_role ON chat_messages(session_id, channel, role, id);
            CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires_at ON auth_sessions(expires_at);
            CREATE INDEX IF NOT EXISTS idx_line_magic_tickets_expires ON line_magic_tickets(expires_at);
            CREATE INDEX IF NOT EXISTS idx_wealth_accounts_bucket ON wealth_accounts(bucket);
            CREATE INDEX IF NOT EXISTS idx_wealth_tx_account_id ON wealth_transactions(account_id);
            CREATE INDEX IF NOT EXISTS idx_wealth_tx_date ON wealth_transactions(tx_date);
            CREATE INDEX IF NOT EXISTS idx_money_plan_digests_created_at ON money_plan_digests(created_at);
            DROP INDEX IF EXISTS idx_cfo_chat_messages_id;
            """
        )
        _migrate_transactions_table(conn)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_portfolio_tx_event_type ON portfolio_transactions(event_type);"
        )

        holding_cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(portfolio_holdings)").fetchall()
        }
        if "strategy_tag" not in holding_cols:
            conn.execute(
                "ALTER TABLE portfolio_holdings ADD COLUMN strategy_tag TEXT NOT NULL DEFAULT ''"
            )

        mp_cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(money_plan_profile)").fetchall()
        }
        mp_migrations = [
            ("trading_sleeve_pct", "REAL NOT NULL DEFAULT 25.0"),
            ("max_single_swing_pct", "REAL NOT NULL DEFAULT 10.0"),
            ("swing_horizon", "TEXT NOT NULL DEFAULT '1-4w'"),
            ("target_dry_powder_pct", "REAL NOT NULL DEFAULT 10.0"),
            ("life_phases_json", "TEXT NOT NULL DEFAULT '[]'"),
        ]
        for col_name, col_ddl in mp_migrations:
            if col_name not in mp_cols:
                conn.execute(
                    f"ALTER TABLE money_plan_profile ADD COLUMN {col_name} {col_ddl}"
                )

        wa_cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(wealth_accounts)").fetchall()
        }
        wa_migrations = [
            ("asset_type", "TEXT NOT NULL DEFAULT 'OTHER'"),
            ("cost_basis", "REAL NOT NULL DEFAULT 0.0"),
            ("realized_pnl", "REAL NOT NULL DEFAULT 0.0"),
            ("yield_earned", "REAL NOT NULL DEFAULT 0.0"),
        ]
        for col_name, col_ddl in wa_migrations:
            if col_name not in wa_cols:
                conn.execute(
                    f"ALTER TABLE wealth_accounts ADD COLUMN {col_name} {col_ddl}"
                )

        cm_cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(chat_messages)").fetchall()
        }
        if "images_json" not in cm_cols:
            conn.execute(
                "ALTER TABLE chat_messages ADD COLUMN images_json TEXT NOT NULL DEFAULT '[]'"
            )

        cfo_cm_cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(cfo_chat_messages)").fetchall()
        }
        if "images_json" not in cfo_cm_cols:
            conn.execute(
                "ALTER TABLE cfo_chat_messages ADD COLUMN images_json TEXT NOT NULL DEFAULT '[]'"
            )

        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)",
                (k, json.dumps(v)),
            )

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

    _ADMIN_SYNC_CACHE.pop(str(_resolve_db_path()), None)
    ensure_ledger_baseline_seeded()
    ensure_wealth_ledger_seeded()
    backfill_equity_snapshots_from_sessions()
    sync_admin_password_from_env()
    purge_old_sessions(days=7)
    purge_expired_tokens()
