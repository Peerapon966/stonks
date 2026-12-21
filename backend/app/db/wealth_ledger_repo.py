from datetime import datetime
import math
import re
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.db.connection import get_db, now_iso
from app.db.constants import (
    BUCKET_ALLOWED_ASSET_TYPES,
    DEFAULT_BUCKET_ASSET_TYPE,
    VALID_WEALTH_TX_EVENTS,
)

BKK_TZ = ZoneInfo("Asia/Bangkok")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def infer_or_validate_asset_type(
    bucket: str,
    asset_type: Optional[str] = None,
    name: str = "",
) -> str:
    """Resolve and validate an account's sub-type (CASH, PVD, RMF, THAI_ESG, SSF, GOLD, CRYPTO, OTHER)."""
    allowed = BUCKET_ALLOWED_ASSET_TYPES.get(bucket, ("OTHER",))
    if asset_type is not None and str(asset_type).strip():
        cand = str(asset_type).strip().upper()
        if cand in allowed:
            return cand
        if cand != "OTHER":
            raise ValueError(
                f"Asset type '{cand}' is not valid for bucket '{bucket}'. Allowed: {', '.join(allowed)}."
            )

    low = (name or "").strip().lower()
    if bucket == "cash_emergency":
        return "CASH"
    if bucket == "thai_retirement":
        if "esg" in low:
            return "THAI_ESG"
        if "rmf" in low:
            return "RMF"
        if "ssf" in low:
            return "SSF"
        return "PVD"
    if bucket == "gold_crypto":
        if any(
            kw in low
            for kw in ("btc", "eth", "sol", "crypto", "coin", "usdt", "usdc", "binance", "bitkub")
        ):
            return "CRYPTO"
        return "GOLD"
    return DEFAULT_BUCKET_ASSET_TYPE.get(bucket, "OTHER")


def _resolve_tx_date(raw_date: Optional[str]) -> str:
    if raw_date and str(raw_date).strip():
        clean = str(raw_date).strip()
        if not ISO_DATE_RE.match(clean):
            raise ValueError("Transaction date must be in YYYY-MM-DD format.")
        return clean
    return datetime.now(BKK_TZ).strftime("%Y-%m-%d")


def ensure_wealth_ledger_seeded() -> None:
    """
    Backfill asset_type, cost_basis, and opening INIT transaction rows for any pre-existing
    wealth_accounts so live databases upgrade seamlessly with zero data loss.
    """
    ts = now_iso()
    with get_db() as conn:
        accounts = conn.execute(
            """
            SELECT wa.*, COALESCE(tc.cnt, 0) AS tx_cnt
            FROM wealth_accounts wa
            LEFT JOIN (
                SELECT account_id, COUNT(*) AS cnt FROM wealth_transactions GROUP BY account_id
            ) tc ON tc.account_id = wa.id
            ORDER BY wa.id ASC
            """
        ).fetchall()
        for acc in accounts:
            acc_id = int(acc["id"])
            bucket = acc["bucket"]
            raw_type = acc["asset_type"] if "asset_type" in acc.keys() else "OTHER"
            resolved_type = infer_or_validate_asset_type(bucket, raw_type, acc["name"])

            tx_cnt = int(acc["tx_cnt"] or 0)
            bal = round(float(acc["balance"] or 0.0), 2)
            curr_cost = round(float(acc["cost_basis"] or 0.0), 2)

            if tx_cnt == 0:
                seeded_cost = bal if curr_cost <= 0 and bal > 0 else curr_cost
                conn.execute(
                    "UPDATE wealth_accounts SET asset_type = ?, cost_basis = ? WHERE id = ?",
                    (resolved_type, seeded_cost, acc_id),
                )
                if bal > 0:
                    created_str = str(acc["created_at"] or ts)[:10]
                    tx_date = created_str if ISO_DATE_RE.match(created_str) else ts[:10]
                    conn.execute(
                        """
                        INSERT INTO wealth_transactions (
                            account_id, bucket, asset_type, account_name, currency,
                            event_type, amount, resulting_balance, resulting_cost_basis,
                            realized_pnl, valuation_delta, prev_balance, prev_cost_basis,
                            prev_realized_pnl, prev_yield_earned, tx_date, notes, created_at
                        ) VALUES (?, ?, ?, ?, ?, 'INIT', ?, ?, ?, 0, 0, 0, 0, 0, 0, ?, ?, ?)
                        """,
                        (
                            acc_id,
                            bucket,
                            resolved_type,
                            acc["name"],
                            acc["currency"],
                            bal,
                            bal,
                            seeded_cost,
                            tx_date,
                            "Opening balance",
                            acc["created_at"] or ts,
                        ),
                    )
            elif raw_type != resolved_type:
                conn.execute(
                    "UPDATE wealth_accounts SET asset_type = ? WHERE id = ?",
                    (resolved_type, acc_id),
                )


def seed_opening_account_transaction(
    conn: Any,
    account_row: Any,
    initial_event_type: str = "INIT",
    tx_date: Optional[str] = None,
    notes: str = "",
) -> None:
    """Record an opening INIT or BUY ledger entry when a new account is created with balance > 0."""
    bal = round(float(account_row["balance"] or 0.0), 2)
    if bal <= 0:
        return
    ev = "BUY" if str(initial_event_type or "").strip().upper() == "BUY" else "INIT"
    resolved_date = _resolve_tx_date(tx_date)
    default_note = "Initial purchase" if ev == "BUY" else "Opening balance"
    conn.execute(
        """
        INSERT INTO wealth_transactions (
            account_id, bucket, asset_type, account_name, currency,
            event_type, amount, resulting_balance, resulting_cost_basis,
            realized_pnl, valuation_delta, prev_balance, prev_cost_basis,
            prev_realized_pnl, prev_yield_earned, tx_date, notes, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0, 0, ?, ?, ?)
        """,
        (
            int(account_row["id"]),
            account_row["bucket"],
            account_row["asset_type"],
            account_row["name"],
            account_row["currency"],
            ev,
            bal,
            bal,
            bal,
            resolved_date,
            (notes or default_note).strip()[:240],
            account_row["created_at"],
        ),
    )


def apply_wealth_transaction(
    account_id: int,
    event_type: str,
    amount: float,
    remaining_balance: Optional[float] = None,
    tx_date: Optional[str] = None,
    notes: str = "",
) -> Dict[str, Any]:
    """
    Execute an auditable movement on a non-US wealth account:
    - BUY: Add/invest cash (+balance, +cost_basis; counts toward YTD RMF/THAI_ESG tax if applicable)
    - SELL: Withdraw/sell proceeds (proportional cost_basis reduction + exact realized_pnl)
    - YIELD: Reinvested interest/dividend (+balance, +cost_basis, +yield_earned)
    - VALUATION: Mark-to-market current value update (no cash added/removed; updates unrealized P&L)
    """
    ev = (event_type or "").strip().upper()
    if ev not in VALID_WEALTH_TX_EVENTS or ev == "INIT":
        raise ValueError("Transaction type must be BUY, SELL, YIELD, or VALUATION.")

    amt = round(float(amount), 2)
    if not math.isfinite(amt):
        raise ValueError("Invalid transaction amount.")
    if ev in ("BUY", "SELL", "YIELD") and amt <= 0:
        raise ValueError(f"{ev.title()} amount must be greater than 0.")
    if ev == "VALUATION" and amt < 0:
        raise ValueError("Updated market value cannot be negative.")

    resolved_date = _resolve_tx_date(tx_date)
    clean_notes = (notes or "").strip()[:240]
    ts = now_iso()

    with get_db() as conn:
        acc = conn.execute(
            "SELECT * FROM wealth_accounts WHERE id = ?", (int(account_id),)
        ).fetchone()
        if not acc:
            raise ValueError("Wealth account not found.")

        old_bal = round(float(acc["balance"] or 0.0), 2)
        old_cost = round(float(acc["cost_basis"] or 0.0), 2)
        old_realized = round(float(acc["realized_pnl"] or 0.0), 2)
        old_yield = round(float(acc["yield_earned"] or 0.0), 2)
        asset_type = acc["asset_type"] or infer_or_validate_asset_type(
            acc["bucket"], None, acc["name"]
        )

        tx_realized_pnl = 0.0
        val_delta = 0.0

        if ev == "BUY":
            new_bal = round(old_bal + amt, 2)
            new_cost = round(old_cost + amt, 2)
            new_realized = old_realized
            new_yield = old_yield
        elif ev == "SELL":
            if old_bal <= 0 and old_cost <= 0:
                raise ValueError(f"Cannot sell/withdraw from '{acc['name']}': balance is 0.")
            if asset_type == "CASH" and remaining_balance is None and amt > old_bal + 1e-6:
                raise ValueError(
                    f"Cannot withdraw {amt:,.2f} {acc['currency']} from '{acc['name']}' (balance is {old_bal:,.2f})."
                )
            rem_bal = (
                round(float(remaining_balance), 2)
                if remaining_balance is not None
                else max(0.0, round(old_bal - amt, 2))
            )
            if not math.isfinite(rem_bal) or rem_bal < 0:
                raise ValueError("Remaining account value cannot be negative.")
            implied_total = amt + rem_bal
            frac = (amt / implied_total) if implied_total > 0 else 1.0
            cost_sold = round(old_cost * frac, 4)
            tx_realized_pnl = round(amt - cost_sold, 2)
            new_cost = 0.0 if rem_bal <= 1e-6 else max(0.0, round(old_cost - cost_sold, 2))
            new_bal = rem_bal
            new_realized = round(old_realized + tx_realized_pnl, 2)
            new_yield = old_yield
        elif ev == "YIELD":
            new_bal = round(old_bal + amt, 2)
            new_cost = round(old_cost + amt, 2)
            new_realized = old_realized
            new_yield = round(old_yield + amt, 2)
        else:  # VALUATION
            new_bal = amt
            new_cost = old_cost
            new_realized = old_realized
            new_yield = old_yield
            val_delta = round(new_bal - old_bal, 2)

        conn.execute(
            """
            UPDATE wealth_accounts
            SET balance = ?, cost_basis = ?, realized_pnl = ?, yield_earned = ?,
                asset_type = ?, last_checked_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_bal,
                new_cost,
                new_realized,
                new_yield,
                asset_type,
                ts,
                ts,
                int(account_id),
            ),
        )

        cur = conn.execute(
            """
            INSERT INTO wealth_transactions (
                account_id, bucket, asset_type, account_name, currency,
                event_type, amount, resulting_balance, resulting_cost_basis,
                realized_pnl, valuation_delta, prev_balance, prev_cost_basis,
                prev_realized_pnl, prev_yield_earned, tx_date, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(account_id),
                acc["bucket"],
                asset_type,
                acc["name"],
                acc["currency"],
                ev,
                amt,
                new_bal,
                new_cost,
                tx_realized_pnl,
                val_delta,
                old_bal,
                old_cost,
                old_realized,
                old_yield,
                resolved_date,
                clean_notes,
                ts,
            ),
        )
        tx_row = conn.execute(
            "SELECT * FROM wealth_transactions WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return dict(tx_row)


def undo_last_wealth_transaction() -> Dict[str, Any]:
    """Atomically reverse the most recent user wealth transaction (excluding opening INIT rows)."""
    ts = now_iso()
    with get_db() as conn:
        tx = conn.execute(
            "SELECT * FROM wealth_transactions ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not tx or tx["event_type"] == "INIT":
            raise ValueError("No wealth transaction available to undo.")

        tx_dict = dict(tx)
        acc = conn.execute(
            "SELECT * FROM wealth_accounts WHERE id = ?", (int(tx_dict["account_id"]),)
        ).fetchone()
        if not acc:
            raise ValueError("Target account no longer exists.")

        if abs(float(acc["balance"]) - float(tx_dict["resulting_balance"])) > 0.05:
            raise ValueError(
                f"Cannot undo transaction on '{acc['name']}' because its balance was modified afterward."
            )

        conn.execute(
            """
            UPDATE wealth_accounts
            SET balance = ?, cost_basis = ?, realized_pnl = ?, yield_earned = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                float(tx_dict["prev_balance"]),
                float(tx_dict["prev_cost_basis"]),
                float(tx_dict["prev_realized_pnl"]),
                float(tx_dict["prev_yield_earned"]),
                ts,
                int(tx_dict["account_id"]),
            ),
        )
        conn.execute("DELETE FROM wealth_transactions WHERE id = ?", (int(tx_dict["id"]),))
    return tx_dict


def record_checkin_valuations(
    updates: List[Dict[str, Any]],
    snapshot_date: str,
) -> None:
    """
    During Monthly Check-In, touch last_checked_at on all submitted accounts and record
    auditable VALUATION transactions (preserving cost_basis!) whenever a balance changed.
    """
    ts = now_iso()
    resolved_date = _resolve_tx_date(snapshot_date)
    with get_db() as conn:
        for item in updates:
            acc_id = int(item["account_id"])
            new_bal = round(float(item["balance"]), 2)
            if not math.isfinite(new_bal) or new_bal < 0:
                raise ValueError("Account balance cannot be negative.")
            acc = conn.execute(
                "SELECT * FROM wealth_accounts WHERE id = ?", (acc_id,)
            ).fetchone()
            if not acc:
                continue

            old_bal = round(float(acc["balance"] or 0.0), 2)
            note_in = item.get("notes")
            new_notes = (
                str(note_in).strip()[:300]
                if note_in is not None
                else (acc["notes"] or "")
            )
            conn.execute(
                """
                UPDATE wealth_accounts
                SET balance = ?, notes = ?, last_checked_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_bal, new_notes, ts, ts, acc_id),
            )
            if abs(new_bal - old_bal) >= 0.01:
                conn.execute(
                    """
                    INSERT INTO wealth_transactions (
                        account_id, bucket, asset_type, account_name, currency,
                        event_type, amount, resulting_balance, resulting_cost_basis,
                        realized_pnl, valuation_delta, prev_balance, prev_cost_basis,
                        prev_realized_pnl, prev_yield_earned, tx_date, notes, created_at
                    ) VALUES (?, ?, ?, ?, ?, 'VALUATION', ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        acc_id,
                        acc["bucket"],
                        acc["asset_type"],
                        acc["name"],
                        acc["currency"],
                        new_bal,
                        new_bal,
                        float(acc["cost_basis"] or 0.0),
                        round(new_bal - old_bal, 2),
                        old_bal,
                        float(acc["cost_basis"] or 0.0),
                        float(acc["realized_pnl"] or 0.0),
                        float(acc["yield_earned"] or 0.0),
                        resolved_date,
                        "Monthly check-in market value update",
                        ts,
                    ),
                )


def list_wealth_transactions(limit: int = 40) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM wealth_transactions
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, min(int(limit), 200)),),
        ).fetchall()
    return [dict(r) for r in rows]


def can_undo_last_wealth_transaction() -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT event_type FROM wealth_transactions ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return bool(row and row["event_type"] != "INIT")


def get_ytd_tax_deductible_totals(tax_year: int, fx_rate: float = 34.5) -> Dict[str, Any]:
    """
    Automatically sum calendar-year net BUY contributions into RMF and THAI_ESG accounts.
    Opening INIT balances from prior years are excluded per Thai Revenue Dept rules.
    """
    start_date = f"{int(tax_year):04d}-01-01"
    end_date = f"{int(tax_year) + 1:04d}-01-01"
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT asset_type, currency, event_type, amount, prev_cost_basis, resulting_cost_basis
            FROM wealth_transactions
            WHERE tx_date >= ? AND tx_date < ? AND asset_type IN ('RMF', 'THAI_ESG') AND event_type IN ('BUY', 'SELL')
            """,
            (start_date, end_date),
        ).fetchall()

    rmf_thb = 0.0
    esg_thb = 0.0
    rmf_cnt = 0
    esg_cnt = 0
    safe_fx = fx_rate if fx_rate > 0 else 34.5
    for r in rows:
        mult = safe_fx if str(r["currency"]).upper() == "USD" else 1.0
        if r["event_type"] == "BUY":
            amt_thb = float(r["amount"] or 0.0) * mult
            if r["asset_type"] == "RMF":
                rmf_thb += amt_thb
                rmf_cnt += 1
            elif r["asset_type"] == "THAI_ESG":
                esg_thb += amt_thb
                esg_cnt += 1
        elif r["event_type"] == "SELL":
            sold_cost_thb = max(
                0.0,
                (float(r["prev_cost_basis"] or 0.0) - float(r["resulting_cost_basis"] or 0.0))
                * mult,
            )
            if r["asset_type"] == "RMF":
                rmf_thb = max(0.0, rmf_thb - sold_cost_thb)
            elif r["asset_type"] == "THAI_ESG":
                esg_thb = max(0.0, esg_thb - sold_cost_thb)

    return {
        "tax_year": int(tax_year),
        "rmf_bought_thb": round(max(0.0, rmf_thb), 2),
        "thai_esg_bought_thb": round(max(0.0, esg_thb), 2),
        "rmf_tx_count": rmf_cnt,
        "thai_esg_tx_count": esg_cnt,
    }


def get_wealth_ledger_aggregates() -> Dict[int, Dict[str, Any]]:
    """Return cumulative principal deployed and earliest tx_date per wealth account."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT
                account_id,
                COALESCE(SUM(CASE WHEN event_type IN ('INIT', 'BUY') THEN amount ELSE 0 END), 0.0) AS cumulative_in,
                MIN(tx_date) AS first_tx_date,
                SUM(CASE WHEN event_type = 'SELL' AND realized_pnl > 0 THEN 1 ELSE 0 END) AS win_count,
                SUM(CASE WHEN event_type = 'SELL' AND realized_pnl < 0 THEN 1 ELSE 0 END) AS loss_count
            FROM wealth_transactions
            GROUP BY account_id
            """
        ).fetchall()
    return {
        int(r["account_id"]): {
            "cumulative_in": round(float(r["cumulative_in"] or 0.0), 2),
            "first_tx_date": r["first_tx_date"],
            "win_count": int(r["win_count"] or 0),
            "loss_count": int(r["loss_count"] or 0),
        }
        for r in rows
    }
