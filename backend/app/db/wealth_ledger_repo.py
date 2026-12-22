from datetime import datetime
import math, re
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.db.connection import get_db, insert_row, now_iso
from app.db.constants import BUCKET_ALLOWED_ASSET_TYPES, DEFAULT_BUCKET_ASSET_TYPE, VALID_WEALTH_TX_EVENTS

BKK_TZ = ZoneInfo("Asia/Bangkok")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def infer_or_validate_asset_type(bucket: str, asset_type: Optional[str] = None, name: str = "") -> str:
    allowed = BUCKET_ALLOWED_ASSET_TYPES.get(bucket, ("OTHER",))
    if asset_type is not None and str(asset_type).strip():
        cand = str(asset_type).strip().upper()
        if cand in allowed: return cand
        if cand != "OTHER": raise ValueError(f"Asset type '{cand}' is not valid for bucket '{bucket}'. Allowed: {', '.join(allowed)}.")
    low = (name or "").strip().lower()
    if bucket == "cash_emergency": return "CASH"
    if bucket == "thai_retirement":
        for kw, code in (("esg", "THAI_ESG"), ("rmf", "RMF"), ("ssf", "SSF")):
            if kw in low: return code
        return "PVD"
    if bucket == "gold_crypto":
        return "CRYPTO" if any(kw in low for kw in ("btc", "eth", "sol", "crypto", "coin", "usdt", "usdc", "binance", "bitkub")) else "GOLD"
    return DEFAULT_BUCKET_ASSET_TYPE.get(bucket, "OTHER")


def _resolve_tx_date(raw_date: Optional[str]) -> str:
    if raw_date and (clean := str(raw_date).strip()):
        if not ISO_DATE_RE.match(clean): raise ValueError("Transaction date must be in YYYY-MM-DD format.")
        return clean
    return datetime.now(BKK_TZ).strftime("%Y-%m-%d")


def insert_wealth_tx(
    conn: Any, acc: Any, *, event_type: str, amount: float, resulting_balance: float, resulting_cost_basis: float,
    tx_date: str, created_at: str, notes: str = "", realized_pnl: float = 0.0, valuation_delta: float = 0.0,
    prev_balance: float = 0.0, prev_cost_basis: float = 0.0, prev_realized_pnl: float = 0.0,
    prev_yield_earned: float = 0.0, asset_type: Optional[str] = None,
) -> Dict[str, Any]:
    row = {
        "account_id": int(acc["id"]), "bucket": acc["bucket"], "asset_type": asset_type or acc["asset_type"],
        "account_name": acc["name"], "currency": acc["currency"], "event_type": event_type, "amount": amount,
        "resulting_balance": resulting_balance, "resulting_cost_basis": resulting_cost_basis,
        "realized_pnl": realized_pnl, "valuation_delta": valuation_delta, "prev_balance": prev_balance,
        "prev_cost_basis": prev_cost_basis, "prev_realized_pnl": prev_realized_pnl,
        "prev_yield_earned": prev_yield_earned, "tx_date": tx_date, "notes": notes, "created_at": created_at,
    }
    return {"id": insert_row(conn, "wealth_transactions", row), **row}


def insert_valuation_tx(conn: Any, acc: Any, *, new_balance: float, old_balance: float, cost_basis: float, realized_pnl: float, yield_earned: float, tx_date: str, notes: str, created_at: str) -> Dict[str, Any]:
    return insert_wealth_tx(
        conn, acc, event_type="VALUATION", amount=new_balance, resulting_balance=new_balance, resulting_cost_basis=cost_basis,
        valuation_delta=round(new_balance - old_balance, 2), prev_balance=old_balance, prev_cost_basis=cost_basis,
        prev_realized_pnl=realized_pnl, prev_yield_earned=yield_earned, tx_date=tx_date, notes=notes, created_at=created_at,
    )


def ensure_wealth_ledger_seeded() -> None:
    ts = now_iso()
    with get_db() as conn:
        accounts = conn.execute(
            "SELECT wa.*, COALESCE(tc.cnt, 0) AS tx_cnt FROM wealth_accounts wa "
            "LEFT JOIN (SELECT account_id, COUNT(*) AS cnt FROM wealth_transactions GROUP BY account_id) tc "
            "ON tc.account_id = wa.id ORDER BY wa.id ASC"
        ).fetchall()
        for acc in accounts:
            acc_id = int(acc["id"])
            raw_type = acc["asset_type"] if "asset_type" in acc.keys() else "OTHER"
            resolved = infer_or_validate_asset_type(acc["bucket"], raw_type, acc["name"])
            bal, curr_cost = round(float(acc["balance"] or 0.0), 2), round(float(acc["cost_basis"] or 0.0), 2)
            if int(acc["tx_cnt"] or 0) == 0:
                seeded_cost = bal if curr_cost <= 0 and bal > 0 else curr_cost
                conn.execute("UPDATE wealth_accounts SET asset_type = ?, cost_basis = ? WHERE id = ?", (resolved, seeded_cost, acc_id))
                if bal > 0:
                    cstr = str(acc["created_at"] or ts)[:10]
                    insert_wealth_tx(conn, acc, event_type="INIT", amount=bal, resulting_balance=bal, resulting_cost_basis=seeded_cost,
                                     tx_date=cstr if ISO_DATE_RE.match(cstr) else ts[:10], notes="Opening balance", created_at=acc["created_at"] or ts, asset_type=resolved)
            elif raw_type != resolved:
                conn.execute("UPDATE wealth_accounts SET asset_type = ? WHERE id = ?", (resolved, acc_id))


def seed_opening_account_transaction(conn: Any, account_row: Any, initial_event_type: str = "INIT", tx_date: Optional[str] = None, notes: str = "") -> None:
    bal = round(float(account_row["balance"] or 0.0), 2)
    if bal <= 0: return
    ev = "BUY" if str(initial_event_type or "").strip().upper() == "BUY" else "INIT"
    insert_wealth_tx(conn, account_row, event_type=ev, amount=bal, resulting_balance=bal, resulting_cost_basis=bal,
                     tx_date=_resolve_tx_date(tx_date), notes=(notes or ("Initial purchase" if ev == "BUY" else "Opening balance")).strip()[:240], created_at=account_row["created_at"])


def apply_wealth_transaction(account_id: int, event_type: str, amount: float, remaining_balance: Optional[float] = None, tx_date: Optional[str] = None, notes: str = "") -> Dict[str, Any]:
    ev = (event_type or "").strip().upper()
    if ev not in VALID_WEALTH_TX_EVENTS or ev == "INIT": raise ValueError("Transaction type must be BUY, SELL, YIELD, or VALUATION.")
    amt = round(float(amount), 2)
    if not math.isfinite(amt): raise ValueError("Invalid transaction amount.")
    if ev in ("BUY", "SELL", "YIELD") and amt <= 0: raise ValueError(f"{ev.title()} amount must be greater than 0.")
    if ev == "VALUATION" and amt < 0: raise ValueError("Updated market value cannot be negative.")
    resolved_date, clean_notes, ts = _resolve_tx_date(tx_date), (notes or "").strip()[:240], now_iso()

    with get_db() as conn:
        acc = conn.execute("SELECT * FROM wealth_accounts WHERE id = ?", (int(account_id),)).fetchone()
        if not acc: raise ValueError("Wealth account not found.")
        old_bal, old_cost = round(float(acc["balance"] or 0.0), 2), round(float(acc["cost_basis"] or 0.0), 2)
        old_real, old_yld = round(float(acc["realized_pnl"] or 0.0), 2), round(float(acc["yield_earned"] or 0.0), 2)
        atype = acc["asset_type"] or infer_or_validate_asset_type(acc["bucket"], None, acc["name"])
        tx_real = val_delta = 0.0
        new_real, new_yld = old_real, old_yld

        if ev in ("BUY", "YIELD"):
            new_bal, new_cost = round(old_bal + amt, 2), round(old_cost + amt, 2)
            if ev == "YIELD": new_yld = round(old_yld + amt, 2)
        elif ev == "SELL":
            if old_bal <= 0 and old_cost <= 0: raise ValueError(f"Cannot sell/withdraw from '{acc['name']}': balance is 0.")
            if atype == "CASH" and remaining_balance is None and amt > old_bal + 1e-6:
                raise ValueError(f"Cannot withdraw {amt:,.2f} {acc['currency']} from '{acc['name']}' (balance is {old_bal:,.2f}).")
            rem = round(float(remaining_balance), 2) if remaining_balance is not None else max(0.0, round(old_bal - amt, 2))
            if not math.isfinite(rem) or rem < 0: raise ValueError("Remaining account value cannot be negative.")
            implied = amt + rem
            cost_sold = round(old_cost * ((amt / implied) if implied > 0 else 1.0), 4)
            tx_real = round(amt - cost_sold, 2)
            new_bal, new_cost, new_real = rem, (0.0 if rem <= 1e-6 else max(0.0, round(old_cost - cost_sold, 2))), round(old_real + tx_real, 2)
        else:
            new_bal, new_cost, val_delta = amt, old_cost, round(amt - old_bal, 2)

        conn.execute(
            "UPDATE wealth_accounts SET balance=?, cost_basis=?, realized_pnl=?, yield_earned=?, asset_type=?, last_checked_at=?, updated_at=? WHERE id=?",
            (new_bal, new_cost, new_real, new_yld, atype, ts, ts, int(account_id)),
        )
        return insert_wealth_tx(
            conn, acc, event_type=ev, amount=amt, resulting_balance=new_bal, resulting_cost_basis=new_cost,
            realized_pnl=tx_real, valuation_delta=val_delta, prev_balance=old_bal, prev_cost_basis=old_cost,
            prev_realized_pnl=old_real, prev_yield_earned=old_yld, tx_date=resolved_date, notes=clean_notes, created_at=ts, asset_type=atype,
        )


def undo_last_wealth_transaction() -> Dict[str, Any]:
    ts = now_iso()
    with get_db() as conn:
        tx = conn.execute("SELECT * FROM wealth_transactions ORDER BY id DESC LIMIT 1").fetchone()
        if not tx or tx["event_type"] == "INIT": raise ValueError("No wealth transaction available to undo.")
        d = dict(tx)
        acc = conn.execute("SELECT * FROM wealth_accounts WHERE id = ?", (int(d["account_id"]),)).fetchone()
        if not acc: raise ValueError("Target account no longer exists.")
        if abs(float(acc["balance"]) - float(d["resulting_balance"])) > 0.05:
            raise ValueError(f"Cannot undo transaction on '{acc['name']}' because its balance was modified afterward.")
        conn.execute(
            "UPDATE wealth_accounts SET balance=?, cost_basis=?, realized_pnl=?, yield_earned=?, updated_at=? WHERE id=?",
            (float(d["prev_balance"]), float(d["prev_cost_basis"]), float(d["prev_realized_pnl"]), float(d["prev_yield_earned"]), ts, int(d["account_id"])),
        )
        conn.execute("DELETE FROM wealth_transactions WHERE id = ?", (int(d["id"]),))
    return d


def record_checkin_valuations(updates: List[Dict[str, Any]], snapshot_date: str) -> None:
    ts, resolved_date = now_iso(), _resolve_tx_date(snapshot_date)
    with get_db() as conn:
        for item in updates:
            acc_id, new_bal = int(item["account_id"]), round(float(item["balance"]), 2)
            if not math.isfinite(new_bal) or new_bal < 0: raise ValueError("Account balance cannot be negative.")
            acc = conn.execute("SELECT * FROM wealth_accounts WHERE id = ?", (acc_id,)).fetchone()
            if not acc: continue
            old_bal = round(float(acc["balance"] or 0.0), 2)
            new_notes = str(item["notes"]).strip()[:300] if item.get("notes") is not None else (acc["notes"] or "")
            conn.execute("UPDATE wealth_accounts SET balance=?, notes=?, last_checked_at=?, updated_at=? WHERE id=?", (new_bal, new_notes, ts, ts, acc_id))
            if abs(new_bal - old_bal) >= 0.01:
                insert_valuation_tx(conn, acc, new_balance=new_bal, old_balance=old_bal, cost_basis=float(acc["cost_basis"] or 0.0),
                                    realized_pnl=float(acc["realized_pnl"] or 0.0), yield_earned=float(acc["yield_earned"] or 0.0),
                                    tx_date=resolved_date, notes="Monthly check-in market value update", created_at=ts)


def list_wealth_transactions(limit: int = 40) -> List[Dict[str, Any]]:
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM wealth_transactions ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 200)),)).fetchall()]


def can_undo_last_wealth_transaction() -> bool:
    with get_db() as conn:
        row = conn.execute("SELECT event_type FROM wealth_transactions ORDER BY id DESC LIMIT 1").fetchone()
    return bool(row and row["event_type"] != "INIT")


def get_ytd_tax_deductible_totals(tax_year: int, fx_rate: float = 34.5) -> Dict[str, Any]:
    yr = int(tax_year)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT asset_type, currency, event_type, amount, prev_cost_basis, resulting_cost_basis FROM wealth_transactions "
            "WHERE tx_date >= ? AND tx_date < ? AND asset_type IN ('RMF', 'THAI_ESG') AND event_type IN ('BUY', 'SELL')",
            (f"{yr:04d}-01-01", f"{yr + 1:04d}-01-01"),
        ).fetchall()
    totals, counts, safe_fx = {"RMF": 0.0, "THAI_ESG": 0.0}, {"RMF": 0, "THAI_ESG": 0}, (fx_rate if fx_rate > 0 else 34.5)
    for r in rows:
        if (at := r["asset_type"]) not in totals: continue
        mult = safe_fx if str(r["currency"]).upper() == "USD" else 1.0
        if r["event_type"] == "BUY":
            totals[at] += float(r["amount"] or 0.0) * mult
            counts[at] += 1
        elif r["event_type"] == "SELL":
            totals[at] = max(0.0, totals[at] - max(0.0, (float(r["prev_cost_basis"] or 0.0) - float(r["resulting_cost_basis"] or 0.0)) * mult))
    return {"tax_year": yr, "rmf_bought_thb": round(max(0.0, totals["RMF"]), 2), "thai_esg_bought_thb": round(max(0.0, totals["THAI_ESG"]), 2), "rmf_tx_count": counts["RMF"], "thai_esg_tx_count": counts["THAI_ESG"]}


def get_wealth_ledger_aggregates() -> Dict[int, Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT account_id, COALESCE(SUM(CASE WHEN event_type IN ('INIT','BUY') THEN amount ELSE 0 END),0.0) AS cumulative_in,"
            " MIN(tx_date) AS first_tx_date, SUM(CASE WHEN event_type='SELL' AND realized_pnl>0 THEN 1 ELSE 0 END) AS win_count,"
            " SUM(CASE WHEN event_type='SELL' AND realized_pnl<0 THEN 1 ELSE 0 END) AS loss_count"
            " FROM wealth_transactions GROUP BY account_id"
        ).fetchall()
    return {int(r["account_id"]): {"cumulative_in": round(float(r["cumulative_in"] or 0.0), 2), "first_tx_date": r["first_tx_date"], "win_count": int(r["win_count"] or 0), "loss_count": int(r["loss_count"] or 0)} for r in rows}
