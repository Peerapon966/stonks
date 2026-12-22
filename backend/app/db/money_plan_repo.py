import copy
import json
from typing import Any, Dict, List, Optional

from app.db.connection import format_chat_row, get_db, now_iso, upsert_row
from app.db.constants import (
    DEFAULT_MONEY_PLAN_BUCKET_CONFIG,
    DEFAULT_MONEY_PLAN_PROFILE,
    MANUAL_WEALTH_BUCKETS,
    MODEL_BASELINE_INCOME_GROWTH_PCT,
    MODEL_BASELINE_INFLATION_PCT,
    MODEL_BASELINE_RETURN_PCT,
    VALID_ACCOUNT_CURRENCIES,
    VALID_SWING_HORIZONS,
    VALID_WEALTH_BUCKETS,
)
from app.db.wealth_ledger_repo import (
    infer_or_validate_asset_type,
    insert_valuation_tx,
    seed_opening_account_transaction,
)


def normalize_life_phases(raw: Any) -> List[Dict[str, Any]]:
    """Normalize multi-stage income/DCA life phases used by the trajectory planner."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = []
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw[:12]):
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or f"Phase {idx + 1}").strip()[:60]
        try:
            start_age = max(15, min(99, int(item.get("start_age", 28))))
            end_age = max(start_age, min(100, int(item.get("end_age", start_age + 2))))
            monthly_dca = max(0.0, round(float(item.get("monthly_dca_thb", 0.0)), 2))
            annual_bonus = max(0.0, round(float(item.get("annual_bonus_thb", 0.0)), 2))
        except (TypeError, ValueError):
            continue
        out.append(
            {
                "id": str(item.get("id") or f"phase_{idx + 1}")[:32],
                "label": label,
                "start_age": start_age,
                "end_age": end_age,
                "monthly_dca_thb": monthly_dca,
                "annual_bonus_thb": annual_bonus,
                "notes": str(item.get("notes") or "").strip()[:160],
            }
        )
    out.sort(key=lambda p: (p["start_age"], p["end_age"]))
    return out


def normalize_bucket_config(raw: Any) -> Dict[str, Dict[str, Any]]:
    """Normalize per-bucket monthly DCA while locking internal model baseline returns."""
    defaults = copy.deepcopy(DEFAULT_MONEY_PLAN_BUCKET_CONFIG)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}

    normalized: Dict[str, Dict[str, Any]] = {}
    for bucket_id in VALID_WEALTH_BUCKETS:
        base = dict(defaults[bucket_id])
        base["expected_return_pct"] = MODEL_BASELINE_RETURN_PCT[bucket_id]
        base["target_allocation_pct"] = None
        incoming = raw.get(bucket_id)
        if isinstance(incoming, dict):
            if "monthly_dca_thb" in incoming and incoming["monthly_dca_thb"] is not None:
                try:
                    base["monthly_dca_thb"] = max(0.0, round(float(incoming["monthly_dca_thb"]), 2))
                except (TypeError, ValueError):
                    pass
        normalized[bucket_id] = base
    return normalized


_PROFILE_INT_FIELDS = ("current_age", "target_age")
_PROFILE_FLOAT_FIELDS = (
    "target_net_worth_thb",
    "emergency_target_months",
    "monthly_gross_salary_thb",
    "annual_bonus_thb",
    "monthly_living_burn_thb",
    "pvd_employee_pct",
    "pvd_employer_pct",
    "annual_rmf_thb",
    "annual_thai_esg_thb",
    "other_tax_deductions_thb",
    "sso_annual_thb",
)
_PROFILE_OPT_FLOAT_DEFAULTS = (
    ("trading_sleeve_pct", 25.0),
    ("max_single_swing_pct", 10.0),
    ("target_dry_powder_pct", 10.0),
)


def _row_to_profile(row: Any) -> Dict[str, Any]:
    if not row:
        prof = copy.deepcopy(DEFAULT_MONEY_PLAN_PROFILE)
        prof["updated_at"] = None
        return prof

    row_keys = set(row.keys())
    raw_horizon = str(row["swing_horizon"]).strip().lower() if "swing_horizon" in row_keys else "1-4w"
    return {
        **{k: int(row[k]) for k in _PROFILE_INT_FIELDS},
        **{k: float(row[k]) for k in _PROFILE_FLOAT_FIELDS},
        **{k: float(row[k]) if k in row_keys else d for k, d in _PROFILE_OPT_FLOAT_DEFAULTS},
        "annual_income_growth_pct": MODEL_BASELINE_INCOME_GROWTH_PCT,
        "inflation_rate_pct": MODEL_BASELINE_INFLATION_PCT,
        "swing_horizon": raw_horizon if raw_horizon in VALID_SWING_HORIZONS else "1-4w",
        "life_phases": normalize_life_phases(row["life_phases_json"]) if "life_phases_json" in row_keys else [],
        "bucket_config": normalize_bucket_config(row["bucket_config_json"]),
        "setup_completed": bool(row["setup_completed"]),
        "updated_at": row["updated_at"],
    }


def get_money_plan_profile() -> Dict[str, Any]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM money_plan_profile WHERE id = 1").fetchone()
    return _row_to_profile(row)


def upsert_money_plan_profile(updates: Dict[str, Any]) -> Dict[str, Any]:
    merged = copy.deepcopy(get_money_plan_profile())
    all_float_fields = _PROFILE_FLOAT_FIELDS + tuple(k for k, _ in _PROFILE_OPT_FLOAT_DEFAULTS)

    for key in _PROFILE_INT_FIELDS:
        if updates.get(key) is not None:
            merged[key] = int(updates[key])
    for key in all_float_fields:
        if updates.get(key) is not None:
            merged[key] = float(updates[key])
    merged["annual_income_growth_pct"] = MODEL_BASELINE_INCOME_GROWTH_PCT
    merged["inflation_rate_pct"] = MODEL_BASELINE_INFLATION_PCT

    if updates.get("swing_horizon") is not None:
        raw_h = str(updates["swing_horizon"]).strip().lower()
        if raw_h not in VALID_SWING_HORIZONS:
            raise ValueError("Swing horizon must be '1-4w' or '1-3m'.")
        merged["swing_horizon"] = raw_h

    for bad, msg in (
        (not (15 <= merged["current_age"] <= 95), "Current age must be between 15 and 95."),
        (merged["target_age"] <= merged["current_age"] or merged["target_age"] > 100, "Target age must be greater than current age (max 100)."),
        (merged["target_net_worth_thb"] <= 0, "Target net worth must be greater than 0."),
        (not (0 <= merged["pvd_employee_pct"] <= 15), "Employee PVD rate must be between 0% and 15%."),
        (not (0 <= merged["pvd_employer_pct"] <= 15), "Employer PVD match rate must be between 0% and 15%."),
    ):
        if bad:
            raise ValueError(msg)

    merged["trading_sleeve_pct"] = max(0.0, min(100.0, float(merged["trading_sleeve_pct"])))
    merged["max_single_swing_pct"] = max(1.0, min(50.0, float(merged["max_single_swing_pct"])))
    merged["target_dry_powder_pct"] = max(0.0, min(50.0, float(merged["target_dry_powder_pct"])))
    merged["life_phases"] = normalize_life_phases(
        updates["life_phases"] if updates.get("life_phases") is not None else merged.get("life_phases")
    )
    merged["bucket_config"] = normalize_bucket_config(
        updates["bucket_config"] if updates.get("bucket_config") is not None else merged.get("bucket_config")
    )
    merged["setup_completed"] = bool(updates["setup_completed"]) if updates.get("setup_completed") is not None else True

    ts = now_iso()
    db_data = {
        "id": 1,
        **{k: merged[k] for k in _PROFILE_INT_FIELDS + all_float_fields},
        "annual_income_growth_pct": merged["annual_income_growth_pct"],
        "inflation_rate_pct": merged["inflation_rate_pct"],
        "swing_horizon": merged["swing_horizon"],
        "life_phases_json": json.dumps(merged["life_phases"]),
        "bucket_config_json": json.dumps(merged["bucket_config"]),
        "setup_completed": 1 if merged["setup_completed"] else 0,
        "updated_at": ts,
    }
    with get_db() as conn:
        upsert_row(conn, "money_plan_profile", "id", db_data)
    merged["updated_at"] = ts
    return merged


def _normalize_manual_bucket(raw: str) -> str:
    val = (raw or "").strip().lower()
    if val not in MANUAL_WEALTH_BUCKETS:
        raise ValueError(
            f"Invalid wealth bucket '{raw}'. Must be one of: {', '.join(MANUAL_WEALTH_BUCKETS)}."
        )
    return val


def _normalize_currency(raw: str) -> str:
    val = (raw or "THB").strip().upper()
    if val not in VALID_ACCOUNT_CURRENCIES:
        raise ValueError(f"Invalid currency '{raw}'. Must be THB or USD.")
    return val


def _row_to_account(row: Any) -> Dict[str, Any]:
    keys = set(row.keys())
    bucket = row["bucket"]
    bal = float(row["balance"])
    return {
        "id": int(row["id"]),
        "bucket": bucket,
        "asset_type": infer_or_validate_asset_type(bucket, row["asset_type"] if "asset_type" in keys else None, row["name"]),
        "name": row["name"],
        "currency": row["currency"],
        "balance": bal,
        "cost_basis": float(row["cost_basis"]) if "cost_basis" in keys else bal,
        "realized_pnl": float(row["realized_pnl"]) if "realized_pnl" in keys else 0.0,
        "yield_earned": float(row["yield_earned"]) if "yield_earned" in keys else 0.0,
        "is_liquid": bool(row["is_liquid"]),
        "notes": row["notes"] or "",
        "last_checked_at": row["last_checked_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _validate_name_and_balance(name: str, balance: float) -> tuple[str, float]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Account name is required.")
    bal = round(float(balance), 2)
    if bal < 0:
        raise ValueError("Account balance cannot be negative.")
    return clean_name[:80], bal


def list_wealth_accounts() -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM wealth_accounts ORDER BY bucket ASC, id ASC"
        ).fetchall()
    return [_row_to_account(r) for r in rows]


def create_wealth_account(
    bucket: str,
    name: str,
    currency: str = "THB",
    balance: float = 0.0,
    asset_type: Optional[str] = None,
    is_liquid: Optional[bool] = None,
    notes: str = "",
    initial_event_type: str = "INIT",
    tx_date: Optional[str] = None,
) -> Dict[str, Any]:
    norm_bucket = _normalize_manual_bucket(bucket)
    norm_currency = _normalize_currency(currency)
    clean_name, bal = _validate_name_and_balance(name, balance)
    resolved_type = infer_or_validate_asset_type(norm_bucket, asset_type, clean_name)
    liquid_flag = (norm_bucket != "thai_retirement") if is_liquid is None else bool(is_liquid)
    ts = now_iso()
    clean_notes = (notes or "").strip()[:300]
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO wealth_accounts (bucket, asset_type, name, currency, balance, cost_basis, "
            "realized_pnl, yield_earned, is_liquid, notes, last_checked_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 0.0, 0.0, ?, ?, ?, ?, ?)",
            (norm_bucket, resolved_type, clean_name, norm_currency, bal, bal, 1 if liquid_flag else 0, clean_notes, ts, ts, ts),
        )
        acc_dict = {
            "id": int(cur.lastrowid), "bucket": norm_bucket, "asset_type": resolved_type,
            "name": clean_name, "currency": norm_currency, "balance": bal, "cost_basis": bal,
            "realized_pnl": 0.0, "yield_earned": 0.0, "is_liquid": liquid_flag,
            "notes": clean_notes, "last_checked_at": ts, "created_at": ts, "updated_at": ts,
        }
        seed_opening_account_transaction(conn=conn, account_row=acc_dict, initial_event_type=initial_event_type, tx_date=tx_date, notes=notes)
    return acc_dict


def update_wealth_account(
    account_id: int,
    bucket: Optional[str] = None,
    asset_type: Optional[str] = None,
    name: Optional[str] = None,
    currency: Optional[str] = None,
    balance: Optional[float] = None,
    is_liquid: Optional[bool] = None,
    notes: Optional[str] = None,
    touch_checked: bool = True,
) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        existing = conn.execute(
            "SELECT * FROM wealth_accounts WHERE id = ?", (account_id,)
        ).fetchone()
        if not existing:
            return None

        new_bucket = _normalize_manual_bucket(bucket) if bucket is not None else existing["bucket"]
        new_currency = _normalize_currency(currency) if currency is not None else existing["currency"]
        old_balance = round(float(existing["balance"]), 2)
        new_name, new_balance = _validate_name_and_balance(
            name if name is not None else existing["name"],
            balance if balance is not None else old_balance,
        )
        raw_type = asset_type if asset_type is not None else (existing["asset_type"] if new_bucket == existing["bucket"] else None)
        new_type = infer_or_validate_asset_type(new_bucket, raw_type, new_name)
        new_liquid = (
            (1 if bool(is_liquid) else 0)
            if is_liquid is not None
            else (0 if new_bucket == "thai_retirement" else int(existing["is_liquid"]))
        )
        new_notes = (notes if notes is not None else existing["notes"] or "").strip()[:300]
        ts = now_iso()
        new_checked = ts if touch_checked else existing["last_checked_at"]

        conn.execute(
            "UPDATE wealth_accounts SET bucket = ?, asset_type = ?, name = ?, currency = ?, balance = ?, "
            "is_liquid = ?, notes = ?, last_checked_at = ?, updated_at = ? WHERE id = ?",
            (new_bucket, new_type, new_name, new_currency, new_balance, new_liquid, new_notes, new_checked, ts, account_id),
        )
        conn.execute(
            "UPDATE wealth_transactions SET bucket = ?, asset_type = ?, account_name = ?, currency = ? WHERE account_id = ?",
            (new_bucket, new_type, new_name, new_currency, account_id),
        )
        if balance is not None and abs(new_balance - old_balance) >= 0.01:
            insert_valuation_tx(
                conn,
                {"id": account_id, "bucket": new_bucket, "asset_type": new_type, "name": new_name, "currency": new_currency},
                new_balance=new_balance, old_balance=old_balance,
                cost_basis=float(existing["cost_basis"] or 0.0),
                realized_pnl=float(existing["realized_pnl"] or 0.0),
                yield_earned=float(existing["yield_earned"] or 0.0),
                tx_date=ts[:10], notes="Market value updated", created_at=ts,
            )
        row = conn.execute("SELECT * FROM wealth_accounts WHERE id = ?", (account_id,)).fetchone()
    return _row_to_account(row)


def delete_wealth_account(account_id: int) -> bool:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM wealth_accounts WHERE id = ?", (account_id,))
    return cur.rowcount > 0


def record_net_worth_snapshot(
    snapshot_date: str,
    usd_thb_rate: float,
    us_portfolio_thb: float,
    cash_emergency_thb: float,
    thai_retirement_thb: float,
    gold_crypto_thb: float,
    total_net_worth_thb: float,
    liquid_net_worth_thb: float,
    retirement_locked_thb: float,
    source: str = "checkin",
) -> Dict[str, Any]:
    data = {
        "snapshot_date": snapshot_date,
        "usd_thb_rate": round(float(usd_thb_rate), 4),
        "us_portfolio_thb": round(float(us_portfolio_thb), 2),
        "cash_emergency_thb": round(float(cash_emergency_thb), 2),
        "thai_retirement_thb": round(float(thai_retirement_thb), 2),
        "gold_crypto_thb": round(float(gold_crypto_thb), 2),
        "total_net_worth_thb": round(float(total_net_worth_thb), 2),
        "liquid_net_worth_thb": round(float(liquid_net_worth_thb), 2),
        "retirement_locked_thb": round(float(retirement_locked_thb), 2),
        "source": (source or "checkin")[:32],
        "updated_at": now_iso(),
    }
    with get_db() as conn:
        upsert_row(conn, "net_worth_snapshots", "snapshot_date", data)
    return data


def list_net_worth_snapshots(limit: int = 180) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM net_worth_snapshots ORDER BY snapshot_date DESC LIMIT ?",
            (max(1, min(int(limit), 1000)),),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def save_money_plan_digest(
    digest_type: str,
    total_net_worth_thb: float,
    goal_progress_pct: float,
    runway_months: float,
    markdown_content: str,
    model_used: str,
    sent_to_line: bool = False,
) -> Dict[str, Any]:
    ts = now_iso()
    nw = round(float(total_net_worth_thb), 2)
    gp = round(float(goal_progress_pct), 2)
    rw = round(float(runway_months), 2)
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO money_plan_digests (
                digest_type, created_at, total_net_worth_thb, goal_progress_pct,
                runway_months, markdown_content, model_used, sent_to_line
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (digest_type, ts, nw, gp, rw, markdown_content, model_used, 1 if sent_to_line else 0),
        )
    return {
        "id": cur.lastrowid,
        "digest_type": digest_type,
        "created_at": ts,
        "total_net_worth_thb": nw,
        "goal_progress_pct": gp,
        "runway_months": rw,
        "markdown_content": markdown_content,
        "model_used": model_used,
        "sent_to_line": bool(sent_to_line),
    }


def list_money_plan_digests(limit: int = 15) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM money_plan_digests ORDER BY id DESC LIMIT ?",
            (max(1, min(int(limit), 100)),),
        ).fetchall()
    return [{**dict(r), "sent_to_line": bool(r["sent_to_line"])} for r in rows]


def list_cfo_chat_messages(limit: int = 40) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM cfo_chat_messages ORDER BY id DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        ).fetchall()
    return [format_chat_row(r) for r in reversed(rows)]


def add_cfo_chat_turn(
    user_content: str,
    assistant_content: str,
    channel: str = "web",
    user_images: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ch = "line" if (channel or "").strip().lower() == "line" else "web"
    ts_u = now_iso()
    ts_a = now_iso()
    clean_imgs = [str(x) for x in (user_images or []) if isinstance(x, str)]
    with get_db() as conn:
        cur_u = conn.execute(
            "INSERT INTO cfo_chat_messages (role, channel, content, images_json, created_at) VALUES ('user', ?, ?, ?, ?)",
            (ch, user_content, json.dumps(clean_imgs), ts_u),
        )
        cur_a = conn.execute(
            "INSERT INTO cfo_chat_messages (role, channel, content, images_json, created_at) VALUES ('assistant', ?, ?, '[]', ?)",
            (ch, assistant_content, ts_a),
        )
        # Keep history bounded to latest 100 messages (~50 turns)
        conn.execute(
            "DELETE FROM cfo_chat_messages "
            "WHERE id NOT IN (SELECT id FROM cfo_chat_messages ORDER BY id DESC LIMIT 100)"
        )
    return {
        "user_message": {
            "id": cur_u.lastrowid, "role": "user", "channel": ch,
            "content": user_content, "images": clean_imgs, "created_at": ts_u,
        },
        "assistant_message": {
            "id": cur_a.lastrowid, "role": "assistant", "channel": ch,
            "content": assistant_content, "images": [], "created_at": ts_a,
        },
    }


def clear_cfo_chat_messages() -> int:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM cfo_chat_messages")
    return cur.rowcount
