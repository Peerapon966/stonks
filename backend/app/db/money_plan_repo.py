import copy
import json
from typing import Any, Dict, List, Optional

from app.db.connection import get_db, now_iso
from app.db.constants import (
    DEFAULT_MONEY_PLAN_BUCKET_CONFIG,
    DEFAULT_MONEY_PLAN_PROFILE,
    MANUAL_WEALTH_BUCKETS,
    VALID_ACCOUNT_CURRENCIES,
    VALID_SWING_HORIZONS,
    VALID_WEALTH_BUCKETS,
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
    """Normalize per-bucket expected return, monthly DCA, and optional target allocation %."""
    defaults = copy.deepcopy(DEFAULT_MONEY_PLAN_BUCKET_CONFIG)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        return defaults

    normalized: Dict[str, Dict[str, Any]] = {}
    for bucket_id in VALID_WEALTH_BUCKETS:
        base = dict(defaults[bucket_id])
        incoming = raw.get(bucket_id)
        if isinstance(incoming, dict):
            if "expected_return_pct" in incoming and incoming["expected_return_pct"] is not None:
                try:
                    base["expected_return_pct"] = max(
                        -20.0, min(50.0, round(float(incoming["expected_return_pct"]), 2))
                    )
                except (TypeError, ValueError):
                    pass
            if "monthly_dca_thb" in incoming and incoming["monthly_dca_thb"] is not None:
                try:
                    base["monthly_dca_thb"] = max(0.0, round(float(incoming["monthly_dca_thb"]), 2))
                except (TypeError, ValueError):
                    pass
            if "target_allocation_pct" in incoming:
                raw_target = incoming["target_allocation_pct"]
                if raw_target is None or raw_target == "":
                    base["target_allocation_pct"] = None
                else:
                    try:
                        base["target_allocation_pct"] = max(
                            0.0, min(100.0, round(float(raw_target), 2))
                        )
                    except (TypeError, ValueError):
                        base["target_allocation_pct"] = None
        normalized[bucket_id] = base
    return normalized


def _row_to_profile(row: Any) -> Dict[str, Any]:
    if not row:
        prof = copy.deepcopy(DEFAULT_MONEY_PLAN_PROFILE)
        prof["updated_at"] = None
        return prof

    row_keys = set(row.keys())
    raw_horizon = str(row["swing_horizon"]).strip().lower() if "swing_horizon" in row_keys else "1-4w"
    swing_horizon = raw_horizon if raw_horizon in VALID_SWING_HORIZONS else "1-4w"

    return {
        "current_age": int(row["current_age"]),
        "target_age": int(row["target_age"]),
        "target_net_worth_thb": float(row["target_net_worth_thb"]),
        "emergency_target_months": float(row["emergency_target_months"]),
        "monthly_gross_salary_thb": float(row["monthly_gross_salary_thb"]),
        "annual_bonus_thb": float(row["annual_bonus_thb"]),
        "monthly_living_burn_thb": float(row["monthly_living_burn_thb"]),
        "pvd_employee_pct": float(row["pvd_employee_pct"]),
        "pvd_employer_pct": float(row["pvd_employer_pct"]),
        "annual_rmf_thb": float(row["annual_rmf_thb"]),
        "annual_thai_esg_thb": float(row["annual_thai_esg_thb"]),
        "other_tax_deductions_thb": float(row["other_tax_deductions_thb"]),
        "sso_annual_thb": float(row["sso_annual_thb"]),
        "annual_income_growth_pct": float(row["annual_income_growth_pct"]),
        "inflation_rate_pct": float(row["inflation_rate_pct"]),
        "trading_sleeve_pct": float(row["trading_sleeve_pct"]) if "trading_sleeve_pct" in row_keys else 25.0,
        "max_single_swing_pct": float(row["max_single_swing_pct"]) if "max_single_swing_pct" in row_keys else 10.0,
        "swing_horizon": swing_horizon,
        "target_dry_powder_pct": float(row["target_dry_powder_pct"]) if "target_dry_powder_pct" in row_keys else 10.0,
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
    current = get_money_plan_profile()
    merged = copy.deepcopy(current)

    int_fields = ("current_age", "target_age")
    float_fields = (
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
        "annual_income_growth_pct",
        "inflation_rate_pct",
        "trading_sleeve_pct",
        "max_single_swing_pct",
        "target_dry_powder_pct",
    )

    for key in int_fields:
        if key in updates and updates[key] is not None:
            merged[key] = int(updates[key])
    for key in float_fields:
        if key in updates and updates[key] is not None:
            merged[key] = float(updates[key])

    if "swing_horizon" in updates and updates["swing_horizon"] is not None:
        raw_h = str(updates["swing_horizon"]).strip().lower()
        if raw_h not in VALID_SWING_HORIZONS:
            raise ValueError("Swing horizon must be '1-4w' or '1-3m'.")
        merged["swing_horizon"] = raw_h

    if merged["current_age"] < 15 or merged["current_age"] > 95:
        raise ValueError("Current age must be between 15 and 95.")
    if merged["target_age"] <= merged["current_age"] or merged["target_age"] > 100:
        raise ValueError("Target age must be greater than current age (max 100).")
    if merged["target_net_worth_thb"] <= 0:
        raise ValueError("Target net worth must be greater than 0.")
    if merged["pvd_employee_pct"] < 0 or merged["pvd_employee_pct"] > 15:
        raise ValueError("Employee PVD rate must be between 0% and 15%.")
    if merged["pvd_employer_pct"] < 0 or merged["pvd_employer_pct"] > 15:
        raise ValueError("Employer PVD match rate must be between 0% and 15%.")
    merged["trading_sleeve_pct"] = max(0.0, min(100.0, float(merged["trading_sleeve_pct"])))
    merged["max_single_swing_pct"] = max(1.0, min(50.0, float(merged["max_single_swing_pct"])))
    merged["target_dry_powder_pct"] = max(0.0, min(50.0, float(merged["target_dry_powder_pct"])))

    if "life_phases" in updates and updates["life_phases"] is not None:
        merged["life_phases"] = normalize_life_phases(updates["life_phases"])
    else:
        merged["life_phases"] = normalize_life_phases(merged.get("life_phases"))

    if "bucket_config" in updates and updates["bucket_config"] is not None:
        merged["bucket_config"] = normalize_bucket_config(updates["bucket_config"])
    else:
        merged["bucket_config"] = normalize_bucket_config(merged.get("bucket_config"))

    if "setup_completed" in updates and updates["setup_completed"] is not None:
        merged["setup_completed"] = bool(updates["setup_completed"])
    else:
        merged["setup_completed"] = True

    ts = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO money_plan_profile (
                id, current_age, target_age, target_net_worth_thb, emergency_target_months,
                monthly_gross_salary_thb, annual_bonus_thb, monthly_living_burn_thb,
                pvd_employee_pct, pvd_employer_pct, annual_rmf_thb, annual_thai_esg_thb,
                other_tax_deductions_thb, sso_annual_thb, annual_income_growth_pct,
                inflation_rate_pct, trading_sleeve_pct, max_single_swing_pct, swing_horizon,
                target_dry_powder_pct, life_phases_json, bucket_config_json,
                setup_completed, updated_at
            ) VALUES (
                1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(id) DO UPDATE SET
                current_age = excluded.current_age,
                target_age = excluded.target_age,
                target_net_worth_thb = excluded.target_net_worth_thb,
                emergency_target_months = excluded.emergency_target_months,
                monthly_gross_salary_thb = excluded.monthly_gross_salary_thb,
                annual_bonus_thb = excluded.annual_bonus_thb,
                monthly_living_burn_thb = excluded.monthly_living_burn_thb,
                pvd_employee_pct = excluded.pvd_employee_pct,
                pvd_employer_pct = excluded.pvd_employer_pct,
                annual_rmf_thb = excluded.annual_rmf_thb,
                annual_thai_esg_thb = excluded.annual_thai_esg_thb,
                other_tax_deductions_thb = excluded.other_tax_deductions_thb,
                sso_annual_thb = excluded.sso_annual_thb,
                annual_income_growth_pct = excluded.annual_income_growth_pct,
                inflation_rate_pct = excluded.inflation_rate_pct,
                trading_sleeve_pct = excluded.trading_sleeve_pct,
                max_single_swing_pct = excluded.max_single_swing_pct,
                swing_horizon = excluded.swing_horizon,
                target_dry_powder_pct = excluded.target_dry_powder_pct,
                life_phases_json = excluded.life_phases_json,
                bucket_config_json = excluded.bucket_config_json,
                setup_completed = excluded.setup_completed,
                updated_at = excluded.updated_at
            """,
            (
                merged["current_age"],
                merged["target_age"],
                merged["target_net_worth_thb"],
                merged["emergency_target_months"],
                merged["monthly_gross_salary_thb"],
                merged["annual_bonus_thb"],
                merged["monthly_living_burn_thb"],
                merged["pvd_employee_pct"],
                merged["pvd_employer_pct"],
                merged["annual_rmf_thb"],
                merged["annual_thai_esg_thb"],
                merged["other_tax_deductions_thb"],
                merged["sso_annual_thb"],
                merged["annual_income_growth_pct"],
                merged["inflation_rate_pct"],
                merged["trading_sleeve_pct"],
                merged["max_single_swing_pct"],
                merged["swing_horizon"],
                merged["target_dry_powder_pct"],
                json.dumps(merged["life_phases"]),
                json.dumps(merged["bucket_config"]),
                1 if merged["setup_completed"] else 0,
                ts,
            ),
        )
    return get_money_plan_profile()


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
    return {
        "id": int(row["id"]),
        "bucket": row["bucket"],
        "name": row["name"],
        "currency": row["currency"],
        "balance": float(row["balance"]),
        "is_liquid": bool(row["is_liquid"]),
        "notes": row["notes"] or "",
        "last_checked_at": row["last_checked_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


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
    is_liquid: Optional[bool] = None,
    notes: str = "",
) -> Dict[str, Any]:
    norm_bucket = _normalize_manual_bucket(bucket)
    norm_currency = _normalize_currency(currency)
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Account name is required.")
    bal = float(balance)
    if bal < 0:
        raise ValueError("Account balance cannot be negative.")
    liquid_flag = (norm_bucket != "thai_retirement") if is_liquid is None else bool(is_liquid)
    ts = now_iso()

    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO wealth_accounts (
                bucket, name, currency, balance, is_liquid, notes,
                last_checked_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                norm_bucket,
                clean_name[:80],
                norm_currency,
                round(bal, 2),
                1 if liquid_flag else 0,
                (notes or "").strip()[:300],
                ts,
                ts,
                ts,
            ),
        )
        row = conn.execute(
            "SELECT * FROM wealth_accounts WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
    return _row_to_account(row)


def update_wealth_account(
    account_id: int,
    bucket: Optional[str] = None,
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
        new_currency = (
            _normalize_currency(currency) if currency is not None else existing["currency"]
        )
        new_name = (name if name is not None else existing["name"]).strip()
        if not new_name:
            raise ValueError("Account name is required.")
        new_balance = float(balance) if balance is not None else float(existing["balance"])
        if new_balance < 0:
            raise ValueError("Account balance cannot be negative.")
        new_liquid = (
            (1 if bool(is_liquid) else 0)
            if is_liquid is not None
            else (0 if new_bucket == "thai_retirement" else int(existing["is_liquid"]))
        )
        new_notes = (notes if notes is not None else existing["notes"] or "").strip()[:300]
        ts = now_iso()
        new_checked = ts if touch_checked else existing["last_checked_at"]

        conn.execute(
            """
            UPDATE wealth_accounts
            SET bucket = ?, name = ?, currency = ?, balance = ?, is_liquid = ?,
                notes = ?, last_checked_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_bucket,
                new_name[:80],
                new_currency,
                round(new_balance, 2),
                new_liquid,
                new_notes,
                new_checked,
                ts,
                account_id,
            ),
        )
        row = conn.execute(
            "SELECT * FROM wealth_accounts WHERE id = ?", (account_id,)
        ).fetchone()
    return _row_to_account(row)


def delete_wealth_account(account_id: int) -> bool:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM wealth_accounts WHERE id = ?", (account_id,))
    return cur.rowcount > 0


def bulk_update_account_balances(updates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Atomically update multiple manual account balances during Monthly Check-In."""
    ts = now_iso()
    with get_db() as conn:
        for item in updates:
            acc_id = int(item["account_id"])
            bal = float(item["balance"])
            if bal < 0:
                raise ValueError("Account balance cannot be negative.")
            notes = item.get("notes")
            if notes is not None:
                conn.execute(
                    """
                    UPDATE wealth_accounts
                    SET balance = ?, notes = ?, last_checked_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (round(bal, 2), str(notes).strip()[:300], ts, ts, acc_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE wealth_accounts
                    SET balance = ?, last_checked_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (round(bal, 2), ts, ts, acc_id),
                )
        rows = conn.execute(
            "SELECT * FROM wealth_accounts ORDER BY bucket ASC, id ASC"
        ).fetchall()
    return [_row_to_account(r) for r in rows]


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
    ts = now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO net_worth_snapshots (
                snapshot_date, usd_thb_rate, us_portfolio_thb, cash_emergency_thb,
                thai_retirement_thb, gold_crypto_thb, total_net_worth_thb,
                liquid_net_worth_thb, retirement_locked_thb, source, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(snapshot_date) DO UPDATE SET
                usd_thb_rate = excluded.usd_thb_rate,
                us_portfolio_thb = excluded.us_portfolio_thb,
                cash_emergency_thb = excluded.cash_emergency_thb,
                thai_retirement_thb = excluded.thai_retirement_thb,
                gold_crypto_thb = excluded.gold_crypto_thb,
                total_net_worth_thb = excluded.total_net_worth_thb,
                liquid_net_worth_thb = excluded.liquid_net_worth_thb,
                retirement_locked_thb = excluded.retirement_locked_thb,
                source = excluded.source,
                updated_at = excluded.updated_at
            """,
            (
                snapshot_date,
                round(float(usd_thb_rate), 4),
                round(float(us_portfolio_thb), 2),
                round(float(cash_emergency_thb), 2),
                round(float(thai_retirement_thb), 2),
                round(float(gold_crypto_thb), 2),
                round(float(total_net_worth_thb), 2),
                round(float(liquid_net_worth_thb), 2),
                round(float(retirement_locked_thb), 2),
                (source or "checkin")[:32],
                ts,
            ),
        )
        row = conn.execute(
            "SELECT * FROM net_worth_snapshots WHERE snapshot_date = ?",
            (snapshot_date,),
        ).fetchone()
    return dict(row)


def list_net_worth_snapshots(limit: int = 180) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM net_worth_snapshots
            ORDER BY snapshot_date DESC
            LIMIT ?
            """,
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
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO money_plan_digests (
                digest_type, created_at, total_net_worth_thb, goal_progress_pct,
                runway_months, markdown_content, model_used, sent_to_line
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                digest_type,
                ts,
                round(float(total_net_worth_thb), 2),
                round(float(goal_progress_pct), 2),
                round(float(runway_months), 2),
                markdown_content,
                model_used,
                1 if sent_to_line else 0,
            ),
        )
        row = conn.execute(
            "SELECT * FROM money_plan_digests WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
    d = dict(row)
    d["sent_to_line"] = bool(d["sent_to_line"])
    return d


def list_money_plan_digests(limit: int = 15) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM money_plan_digests ORDER BY id DESC LIMIT ?",
            (max(1, min(int(limit), 100)),),
        ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["sent_to_line"] = bool(d["sent_to_line"])
        out.append(d)
    return out


def list_cfo_chat_messages(limit: int = 40) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM cfo_chat_messages ORDER BY id DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_cfo_chat_turn(
    user_content: str,
    assistant_content: str,
    channel: str = "web",
) -> Dict[str, Any]:
    ch = "line" if (channel or "").strip().lower() == "line" else "web"
    ts_u = now_iso()
    ts_a = now_iso()
    with get_db() as conn:
        cur_u = conn.execute(
            "INSERT INTO cfo_chat_messages (role, channel, content, created_at) VALUES ('user', ?, ?, ?)",
            (ch, user_content, ts_u),
        )
        cur_a = conn.execute(
            "INSERT INTO cfo_chat_messages (role, channel, content, created_at) VALUES ('assistant', ?, ?, ?)",
            (ch, assistant_content, ts_a),
        )
        # Keep history bounded to latest 100 messages (~50 turns)
        conn.execute(
            """
            DELETE FROM cfo_chat_messages
            WHERE id NOT IN (SELECT id FROM cfo_chat_messages ORDER BY id DESC LIMIT 100)
            """
        )
        u_row = conn.execute(
            "SELECT * FROM cfo_chat_messages WHERE id = ?", (cur_u.lastrowid,)
        ).fetchone()
        a_row = conn.execute(
            "SELECT * FROM cfo_chat_messages WHERE id = ?", (cur_a.lastrowid,)
        ).fetchone()
    return {
        "user_message": dict(u_row),
        "assistant_message": dict(a_row),
    }


def clear_cfo_chat_messages() -> int:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM cfo_chat_messages")
    return cur.rowcount
