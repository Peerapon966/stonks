import hashlib, hmac, json, os, secrets, sqlite3, threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from app.db.constants import DEFAULT_SETTINGS

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ROOT_DIR = BASE_DIR.parent
DATA_DIR = Path(os.environ.get("STONKS_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "stonks.db"

_ENV_FILE_CACHE: Dict[str, Tuple[int, int, Dict[str, Optional[str]]]] = {}
_ADMIN_SYNC_CACHE: Dict[str, str] = {}
_TLS = threading.local()


def _env_paths() -> list[Path]:
    return [ROOT_DIR / ".env"] if ROOT_DIR == BASE_DIR else [ROOT_DIR / ".env", BASE_DIR / ".env"]


def _safe_close(conn: sqlite3.Connection) -> None:
    try: conn.close()
    except Exception: pass


def _get_thread_conn(db_path: Path) -> sqlite3.Connection:
    conns: Dict[str, sqlite3.Connection] = getattr(_TLS, "conns", None) or {}
    _TLS.conns = conns
    key = str(db_path)
    if (conn := conns.get(key)) is not None:
        if db_path.exists():
            return conn
        _safe_close(conn)
        conns.pop(key, None)
    if len(conns) >= 4:
        old_k, old_c = next(iter(conns.items()))
        conns.pop(old_k, None)
        _safe_close(old_c)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(key, check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    for pragma in ("foreign_keys = ON", "busy_timeout = 30000", "synchronous = NORMAL", "cache_size = -16000", "temp_store = MEMORY"):
        conn.execute(f"PRAGMA {pragma};")
    conns[key] = conn
    return conn


@contextmanager
def get_db():
    db_path = Path(DB_PATH)
    conn, key = _get_thread_conn(db_path), str(db_path)
    depths: Dict[str, int] = getattr(_TLS, "depths", None) or {}
    _TLS.depths = depths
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
        if depth <= 0: depths.pop(key, None)
        else: depths[key] = depth


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def insert_row(conn: sqlite3.Connection, table: str, data: Dict[str, Any]) -> int:
    cols = list(data.keys())
    cur = conn.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", tuple(data.values()))
    return int(cur.lastrowid or 0)


def upsert_row(conn: sqlite3.Connection, table: str, pk: str, data: Dict[str, Any], coalesce_cols: Sequence[str] = ()) -> None:
    cols, cset = list(data.keys()), set(coalesce_cols)
    updates = ", ".join(f"{c} = COALESCE(excluded.{c}, {table}.{c})" if c in cset else f"{c} = excluded.{c}" for c in cols if c != pk)
    conn.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) ON CONFLICT({pk}) DO UPDATE SET {updates}", tuple(data.values()))


def upsert_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    upsert_row(conn, "settings", "key", {"key": key, "value_json": json.dumps(value)})


def format_chat_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    try:
        imgs = json.loads(d.pop("images_json", "[]") or "[]")
        d["images"] = [str(x) for x in imgs if isinstance(x, str)] if isinstance(imgs, list) else []
    except Exception:
        d["images"] = []
    return d


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _scrypt_hex(pwd: str, salt_hex: str) -> str:
    return hashlib.scrypt(pwd.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=16384, r=8, p=1, dklen=32).hex()


def _hash_admin_password(pwd: str) -> str:
    if not pwd: return ""
    salt = secrets.token_hex(16)
    return f"scrypt${salt}${_scrypt_hex(pwd, salt)}"


def _verify_stored_admin_hash(pwd: str, stored: str) -> bool:
    if not pwd and not stored: return True
    if not pwd or not stored or not stored.startswith("scrypt$"): return False
    parts = stored.split("$")
    if len(parts) != 3: return False
    try: return hmac.compare_digest(_scrypt_hex(pwd, parts[1]), parts[2])
    except Exception: return False


def _parse_dotenv(env_path: Path) -> Dict[str, Optional[str]]:
    out: Dict[str, Optional[str]] = {}
    for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"): continue
        if line.startswith("export ") and "=" in line: line = line[7:].lstrip()
        if "=" not in line: continue
        k, v = line.split("=", 1)
        if not (key := k.strip()): continue
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            q, val = val[0], val[1:-1]
            if q == '"':
                val = val.replace("\\n", "\n").replace("\\r", "\r").replace("\\t", "\t").replace('\\"', '"').replace("\\\\", "\\")
        elif (hi := val.find(" #")) != -1:
            val = val[:hi].rstrip()
        out[key] = val
    return out


def _read_dotenv_cached(env_path: Path) -> Dict[str, Optional[str]]:
    key = str(env_path)
    try: st = env_path.stat()
    except OSError:
        _ENV_FILE_CACHE.pop(key, None)
        return {}
    cached = _ENV_FILE_CACHE.get(key)
    if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    try: vals = _parse_dotenv(env_path)
    except Exception: vals = {}
    _ENV_FILE_CACHE[key] = (st.st_mtime_ns, st.st_size, vals)
    return vals


def load_env_file() -> None:
    for cand in _env_paths():
        if cand.is_file():
            for k, v in _read_dotenv_cached(cand).items():
                if v is not None and k not in os.environ:
                    os.environ[k] = v


def get_env_var(name: str) -> str:
    env_val = str(os.environ.get(name) or "").strip()
    for cand in _env_paths():
        vals = _read_dotenv_cached(cand)
        if name in vals and vals[name] is not None and (dv := str(vals[name]).strip()):
            return dv
    return env_val


def get_current_admin_password() -> str: return get_env_var("STONKS_ADMIN_PASSWORD")
def is_auth_enabled() -> bool: return bool(get_current_admin_password())


def sync_admin_password_from_env() -> bool:
    db_key, curr_pwd = str(DB_PATH), get_current_admin_password()
    if _ADMIN_SYNC_CACHE.get(db_key) == curr_pwd:
        return False
    rotated = False
    with get_db() as conn:
        row = conn.execute("SELECT value_json FROM settings WHERE key = '_admin_password_hash'").fetchone()
        stored = json.loads(row["value_json"]) if row else None
        if stored is None:
            upsert_setting(conn, "_admin_password_hash", _hash_admin_password(curr_pwd))
        elif not _verify_stored_admin_hash(curr_pwd, str(stored)):
            conn.execute("DELETE FROM auth_sessions")
            upsert_setting(conn, "_admin_password_hash", _hash_admin_password(curr_pwd))
            rotated = True
    _ADMIN_SYNC_CACHE[db_key] = curr_pwd
    return rotated


_COLUMN_MIGRATIONS: Dict[str, Sequence[Tuple[str, str]]] = {
    "portfolio_holdings": (("strategy_tag", "TEXT NOT NULL DEFAULT ''"),),
    "money_plan_profile": (
        ("trading_sleeve_pct", "REAL NOT NULL DEFAULT 25.0"), ("max_single_swing_pct", "REAL NOT NULL DEFAULT 10.0"),
        ("swing_horizon", "TEXT NOT NULL DEFAULT '1-4w'"), ("target_dry_powder_pct", "REAL NOT NULL DEFAULT 10.0"),
        ("life_phases_json", "TEXT NOT NULL DEFAULT '[]'"),
    ),
    "wealth_accounts": (
        ("asset_type", "TEXT NOT NULL DEFAULT 'OTHER'"), ("cost_basis", "REAL NOT NULL DEFAULT 0.0"),
        ("realized_pnl", "REAL NOT NULL DEFAULT 0.0"), ("yield_earned", "REAL NOT NULL DEFAULT 0.0"),
    ),
    "chat_messages": (("images_json", "TEXT NOT NULL DEFAULT '[]'"),),
    "cfo_chat_messages": (("images_json", "TEXT NOT NULL DEFAULT '[]'"),),
}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS portfolio_holdings (id INTEGER PRIMARY KEY AUTOINCREMENT, ticker TEXT NOT NULL UNIQUE, shares REAL NOT NULL, avg_cost_usd REAL NOT NULL, strategy_tag TEXT NOT NULL DEFAULT '', notes TEXT DEFAULT '', updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS portfolio_transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL DEFAULT 'BUY', ticker TEXT NOT NULL DEFAULT '', side TEXT NOT NULL DEFAULT 'BUY', shares REAL NOT NULL DEFAULT 0.0, price_usd REAL NOT NULL DEFAULT 0.0, amount_usd REAL NOT NULL DEFAULT 0.0, fee_usd REAL NOT NULL DEFAULT 0.0, cash_delta_usd REAL NOT NULL DEFAULT 0.0, resulting_cash_usd REAL NOT NULL DEFAULT 0.0, resulting_shares REAL NOT NULL DEFAULT 0.0, resulting_avg_cost_usd REAL NOT NULL DEFAULT 0.0, avg_cost_at_sale_usd REAL NOT NULL DEFAULT 0.0, realized_pnl_usd REAL NOT NULL DEFAULT 0.0, strategy_tag TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', had_holding_before INTEGER NOT NULL DEFAULT 0, prev_shares REAL NOT NULL DEFAULT 0.0, prev_avg_cost_usd REAL NOT NULL DEFAULT 0.0, prev_strategy_tag TEXT NOT NULL DEFAULT '', prev_notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS portfolio_equity_snapshots (trading_date TEXT PRIMARY KEY, total_capital_usd REAL NOT NULL, market_value_usd REAL NOT NULL, cash_usd REAL NOT NULL, net_contributed_usd REAL NOT NULL, unrealized_pnl_usd REAL NOT NULL, realized_pnl_usd REAL NOT NULL, dividends_usd REAL NOT NULL, all_time_pnl_usd REAL NOT NULL, all_time_return_pct REAL NOT NULL, voo_price_usd REAL DEFAULT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS daily_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, trading_date TEXT NOT NULL, created_at TEXT NOT NULL, usd_thb_rate_at_gen REAL NOT NULL, macro_snapshot_json TEXT NOT NULL DEFAULT '{}', portfolio_snapshot_json TEXT NOT NULL DEFAULT '[]', ticker_summaries_json TEXT NOT NULL DEFAULT '[]', overall_advice_markdown TEXT NOT NULL DEFAULT '', model_used TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS chat_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER NOT NULL, role TEXT NOT NULL CHECK(role IN ('system', 'user', 'assistant')), channel TEXT NOT NULL CHECK(channel IN ('web', 'line', 'system')), content TEXT NOT NULL, images_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, FOREIGN KEY(session_id) REFERENCES daily_sessions(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS auth_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT NOT NULL UNIQUE, device_name TEXT NOT NULL DEFAULT 'Browser', ip_address TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS line_magic_tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS ticker_news_snapshots (ticker TEXT PRIMARY KEY, sentiment TEXT NOT NULL DEFAULT 'NEUTRAL', summary_bullets_json TEXT NOT NULL DEFAULT '[]', key_takeaway TEXT NOT NULL DEFAULT '', references_json TEXT NOT NULL DEFAULT '[]', raw_articles_json TEXT NOT NULL DEFAULT '[]', model_used TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS watchlist_items (ticker TEXT PRIMARY KEY, notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS money_plan_profile (id INTEGER PRIMARY KEY CHECK(id = 1), current_age INTEGER NOT NULL DEFAULT 28, target_age INTEGER NOT NULL DEFAULT 40, target_net_worth_thb REAL NOT NULL DEFAULT 40000000.0, emergency_target_months REAL NOT NULL DEFAULT 6.0, monthly_gross_salary_thb REAL NOT NULL DEFAULT 57000.0, annual_bonus_thb REAL NOT NULL DEFAULT 0.0, monthly_living_burn_thb REAL NOT NULL DEFAULT 25000.0, pvd_employee_pct REAL NOT NULL DEFAULT 15.0, pvd_employer_pct REAL NOT NULL DEFAULT 7.0, annual_rmf_thb REAL NOT NULL DEFAULT 0.0, annual_thai_esg_thb REAL NOT NULL DEFAULT 0.0, other_tax_deductions_thb REAL NOT NULL DEFAULT 0.0, sso_annual_thb REAL NOT NULL DEFAULT 9000.0, annual_income_growth_pct REAL NOT NULL DEFAULT 5.0, inflation_rate_pct REAL NOT NULL DEFAULT 2.5, trading_sleeve_pct REAL NOT NULL DEFAULT 25.0, max_single_swing_pct REAL NOT NULL DEFAULT 10.0, swing_horizon TEXT NOT NULL DEFAULT '1-4w', target_dry_powder_pct REAL NOT NULL DEFAULT 10.0, life_phases_json TEXT NOT NULL DEFAULT '[]', bucket_config_json TEXT NOT NULL DEFAULT '{}', setup_completed INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wealth_accounts (id INTEGER PRIMARY KEY AUTOINCREMENT, bucket TEXT NOT NULL CHECK(bucket IN ('cash_emergency', 'thai_retirement', 'gold_crypto')), asset_type TEXT NOT NULL DEFAULT 'OTHER', name TEXT NOT NULL, currency TEXT NOT NULL DEFAULT 'THB' CHECK(currency IN ('THB', 'USD')), balance REAL NOT NULL DEFAULT 0.0, cost_basis REAL NOT NULL DEFAULT 0.0, realized_pnl REAL NOT NULL DEFAULT 0.0, yield_earned REAL NOT NULL DEFAULT 0.0, is_liquid INTEGER NOT NULL DEFAULT 1, notes TEXT NOT NULL DEFAULT '', last_checked_at TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wealth_transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, bucket TEXT NOT NULL, asset_type TEXT NOT NULL DEFAULT 'OTHER', account_name TEXT NOT NULL DEFAULT '', currency TEXT NOT NULL DEFAULT 'THB', event_type TEXT NOT NULL, amount REAL NOT NULL DEFAULT 0.0, resulting_balance REAL NOT NULL DEFAULT 0.0, resulting_cost_basis REAL NOT NULL DEFAULT 0.0, realized_pnl REAL NOT NULL DEFAULT 0.0, valuation_delta REAL NOT NULL DEFAULT 0.0, prev_balance REAL NOT NULL DEFAULT 0.0, prev_cost_basis REAL NOT NULL DEFAULT 0.0, prev_realized_pnl REAL NOT NULL DEFAULT 0.0, prev_yield_earned REAL NOT NULL DEFAULT 0.0, tx_date TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, FOREIGN KEY(account_id) REFERENCES wealth_accounts(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS net_worth_snapshots (snapshot_date TEXT PRIMARY KEY, usd_thb_rate REAL NOT NULL, us_portfolio_thb REAL NOT NULL DEFAULT 0.0, cash_emergency_thb REAL NOT NULL DEFAULT 0.0, thai_retirement_thb REAL NOT NULL DEFAULT 0.0, gold_crypto_thb REAL NOT NULL DEFAULT 0.0, total_net_worth_thb REAL NOT NULL DEFAULT 0.0, liquid_net_worth_thb REAL NOT NULL DEFAULT 0.0, retirement_locked_thb REAL NOT NULL DEFAULT 0.0, source TEXT NOT NULL DEFAULT 'checkin', updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS money_plan_digests (id INTEGER PRIMARY KEY AUTOINCREMENT, digest_type TEXT NOT NULL DEFAULT 'on_demand', created_at TEXT NOT NULL, total_net_worth_thb REAL NOT NULL DEFAULT 0.0, goal_progress_pct REAL NOT NULL DEFAULT 0.0, runway_months REAL NOT NULL DEFAULT 0.0, markdown_content TEXT NOT NULL DEFAULT '', model_used TEXT NOT NULL DEFAULT '', sent_to_line INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS cfo_chat_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL CHECK(role IN ('user', 'assistant')), channel TEXT NOT NULL DEFAULT 'web' CHECK(channel IN ('web', 'line')), content TEXT NOT NULL, images_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_portfolio_tx_event_type ON portfolio_transactions(event_type);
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
"""


def init_db() -> None:
    from app.db.auth_repo import purge_expired_tokens
    from app.db.ledger_repo import ensure_ledger_baseline_seeded
    from app.db.sessions_repo import purge_old_sessions
    from app.db.wealth_ledger_repo import ensure_wealth_ledger_seeded

    with get_db() as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.executescript(_SCHEMA_SQL)
        for table, migrations in _COLUMN_MIGRATIONS.items():
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for col_name, col_ddl in migrations:
                if col_name not in cols:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_ddl}")
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute("INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)", (k, json.dumps(v)))
        rows = dict(conn.execute("SELECT key, value_json FROM settings WHERE key IN ('line_enabled', 'line_user_id')").fetchall())
        try:
            if json.loads(rows.get("line_enabled", "false")) is True and not str(json.loads(rows.get("line_user_id", '""')) or "").strip():
                upsert_setting(conn, "line_enabled", False)
        except Exception:
            pass

    _ADMIN_SYNC_CACHE.pop(str(DB_PATH), None)
    ensure_ledger_baseline_seeded()
    ensure_wealth_ledger_seeded()
    sync_admin_password_from_env()
    purge_old_sessions(days=7)
    purge_expired_tokens()
