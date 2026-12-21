import json
import math
import re
import sqlite3
from typing import Any, Dict, List, Optional

from app.db.connection import get_db, now_iso
from app.db.constants import (
    VALID_STRATEGY_TAGS,
    normalize_strategy_tag,
)

WATCHLIST_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
MAX_WATCHLIST_ITEMS = 20


def _read_setting_float(conn: sqlite3.Connection, key: str, default: float = 0.0) -> float:
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if not row:
        return default
    try:
        val = float(json.loads(row["value_json"]))
        return val if math.isfinite(val) else default
    except Exception:
        return default


def _write_setting_json(conn: sqlite3.Connection, key: str, val: Any) -> None:
    conn.execute(
        "INSERT INTO settings (key, value_json) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
        (key, json.dumps(val)),
    )


def ensure_ledger_baseline_seeded() -> None:
    """
    Seed baseline cash & open holdings cost basis once so existing portfolios upgrade
    seamlessly without losing current cash or breaking All-Time Return math.
    """
    with get_db() as conn:
        seeded_row = conn.execute(
            "SELECT value_json FROM settings WHERE key = '_ledger_baseline_seeded'"
        ).fetchone()
        if seeded_row and json.loads(seeded_row["value_json"]) is True:
            return

        curr_cash = round(_read_setting_float(conn, "available_cash_usd", 0.0), 4)
        h_row = conn.execute(
            "SELECT COALESCE(SUM(shares * avg_cost_usd), 0.0) AS total_cost FROM portfolio_holdings"
        ).fetchone()
        holdings_cost = round(float(h_row["total_cost"] or 0.0), 4)

        _write_setting_json(conn, "_baseline_cash_usd", curr_cash)
        _write_setting_json(conn, "_baseline_holdings_cost_usd", holdings_cost)
        _write_setting_json(conn, "_ledger_baseline_seeded", True)

        tx_cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM portfolio_transactions"
        ).fetchone()["c"]
        if tx_cnt == 0 and abs(curr_cash) > 1e-6:
            conn.execute(
                """
                INSERT INTO portfolio_transactions (
                    event_type, ticker, side, shares, price_usd, amount_usd, fee_usd,
                    cash_delta_usd, resulting_cash_usd, notes, created_at
                ) VALUES ('INIT', 'CASH', 'INIT', 0, 0, ?, 0, 0, ?, 'Opening cash balance', ?)
                """,
                (curr_cash, curr_cash, now_iso()),
            )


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


def list_transactions(limit: int = 40) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, event_type, ticker, side, shares, price_usd, amount_usd,
                   fee_usd, cash_delta_usd, resulting_cash_usd, resulting_shares,
                   resulting_avg_cost_usd, avg_cost_at_sale_usd, realized_pnl_usd,
                   strategy_tag, notes, created_at
            FROM portfolio_transactions
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def preview_transaction(
    ticker: str = "",
    side: str = "BUY",
    shares: float = 0.0,
    price_usd: float = 0.0,
    strategy_tag: Optional[str] = None,
    fee_usd: float = 0.0,
    amount_usd: Optional[float] = None,
) -> Dict[str, Any]:
    """Calculate resulting holding, cash balance, and realized P&L without mutating DB."""
    event_clean = (side or "").strip().upper()
    if event_clean not in ("BUY", "SELL", "DEPOSIT", "WITHDRAW", "DIVIDEND"):
        raise ValueError(
            "Transaction type must be BUY, SELL, DEPOSIT, WITHDRAW, or DIVIDEND."
        )

    fee = round(float(fee_usd or 0.0), 4)
    if not math.isfinite(fee) or fee < 0:
        raise ValueError("Transaction fee cannot be negative.")

    with get_db() as conn:
        old_cash = round(_read_setting_float(conn, "available_cash_usd", 0.0), 4)

        if event_clean in ("DEPOSIT", "WITHDRAW", "DIVIDEND"):
            raw_amt = amount_usd if amount_usd is not None else price_usd
            amt = round(float(raw_amt or 0.0), 4)
            if not math.isfinite(amt) or amt <= 0:
                raise ValueError(f"{event_clean.title()} amount must be greater than $0.")
            ticker_clean = (ticker or "").strip().upper()
            if event_clean == "DIVIDEND":
                if ticker_clean and ticker_clean != "CASH" and not WATCHLIST_TICKER_RE.match(ticker_clean):
                    raise ValueError("Invalid dividend ticker symbol.")
                ticker_clean = ticker_clean or "CASH"
            else:
                ticker_clean = "CASH"

            cash_delta = -amt if event_clean == "WITHDRAW" else amt
            new_cash = round(old_cash + cash_delta, 4)
            return {
                "event_type": event_clean,
                "side": event_clean,
                "ticker": ticker_clean,
                "transaction_shares": 0.0,
                "transaction_price_usd": 0.0,
                "amount_usd": amt,
                "fee_usd": 0.0,
                "cash_delta_usd": cash_delta,
                "old_cash_usd": old_cash,
                "new_cash_usd": new_cash,
                "is_cash_negative": new_cash < -0.005,
                "old_shares": 0.0,
                "old_avg_cost_usd": 0.0,
                "old_net_cost_usd": 0.0,
                "new_shares": 0.0,
                "new_avg_cost_usd": 0.0,
                "new_net_cost_usd": 0.0,
                "avg_cost_at_sale_usd": 0.0,
                "realized_pnl_usd": 0.0,
                "existing_strategy_tag": "",
                "strategy_tag": "",
                "is_new_holding": False,
            }

        # Stock BUY or SELL
        ticker_clean = (ticker or "").strip().upper()
        if not ticker_clean or not WATCHLIST_TICKER_RE.match(ticker_clean):
            raise ValueError("Valid stock ticker is required.")
        if not math.isfinite(shares) or shares <= 0:
            raise ValueError("Transaction shares must be greater than 0.")
        if not math.isfinite(price_usd) or price_usd < 0:
            raise ValueError("Transaction price cannot be negative.")

        if strategy_tag is not None and strategy_tag.strip():
            normalize_strategy_tag(strategy_tag, required=True)

        existing = conn.execute(
            "SELECT shares, avg_cost_usd, strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?",
            (ticker_clean,),
        ).fetchone()

    old_shares = float(existing["shares"]) if existing else 0.0
    old_avg = float(existing["avg_cost_usd"]) if existing else 0.0
    existing_tag = (existing["strategy_tag"] or "").strip().lower() if existing else ""
    gross_usd = round(shares * price_usd, 4)
    realized_pnl = 0.0
    avg_cost_at_sale = 0.0

    if event_clean == "BUY":
        new_shares = round(old_shares + shares, 8)
        total_cost = (old_shares * old_avg) + (shares * price_usd) + fee
        new_avg = round(total_cost / new_shares, 6) if new_shares > 0 else 0.0
        cash_delta = -round(gross_usd + fee, 4)
    else:  # SELL
        if not existing or old_shares <= 0:
            raise ValueError(f"Cannot SELL {ticker_clean}: no existing holding found.")
        if shares > old_shares + 1e-8:
            raise ValueError(
                f"Cannot SELL {shares} shares of {ticker_clean}: only holding {old_shares} shares."
            )
        new_shares = max(0.0, round(old_shares - shares, 8))
        new_avg = old_avg if new_shares > 1e-8 else 0.0
        avg_cost_at_sale = old_avg
        realized_pnl = round(((price_usd - old_avg) * shares) - fee, 4)
        cash_delta = round(gross_usd - fee, 4)

    resolved_tag = (
        normalize_strategy_tag(strategy_tag, required=False)
        if strategy_tag is not None and strategy_tag.strip()
        else existing_tag
    )
    new_cash = round(old_cash + cash_delta, 4)

    return {
        "event_type": event_clean,
        "side": event_clean,
        "ticker": ticker_clean,
        "transaction_shares": shares,
        "transaction_price_usd": price_usd,
        "amount_usd": gross_usd,
        "fee_usd": fee,
        "cash_delta_usd": cash_delta,
        "old_cash_usd": old_cash,
        "new_cash_usd": new_cash,
        "is_cash_negative": new_cash < -0.005,
        "old_shares": old_shares,
        "old_avg_cost_usd": old_avg,
        "old_net_cost_usd": round(old_shares * old_avg, 4),
        "new_shares": new_shares,
        "new_avg_cost_usd": new_avg,
        "new_net_cost_usd": round(new_shares * new_avg, 4),
        "avg_cost_at_sale_usd": round(avg_cost_at_sale, 6),
        "realized_pnl_usd": realized_pnl,
        "existing_strategy_tag": existing_tag,
        "strategy_tag": resolved_tag,
        "is_new_holding": existing is None,
    }


def apply_transaction(
    ticker: str = "",
    side: str = "BUY",
    shares: float = 0.0,
    price_usd: float = 0.0,
    strategy_tag: Optional[str] = None,
    notes: Optional[str] = None,
    fee_usd: float = 0.0,
    amount_usd: Optional[float] = None,
) -> Dict[str, Any]:
    ensure_ledger_baseline_seeded()
    calc = preview_transaction(
        ticker=ticker,
        side=side,
        shares=shares,
        price_usd=price_usd,
        strategy_tag=strategy_tag,
        fee_usd=fee_usd,
        amount_usd=amount_usd,
    )
    event_clean = calc["event_type"]
    ticker_clean = calc["ticker"]
    new_shares = calc["new_shares"]
    new_avg = calc["new_avg_cost_usd"]
    ts = now_iso()

    with get_db() as conn:
        old_cash = round(_read_setting_float(conn, "available_cash_usd", 0.0), 4)
        new_cash = round(old_cash + calc["cash_delta_usd"], 4)

        had_before = 0
        prev_shares = 0.0
        prev_avg = 0.0
        prev_tag = ""
        prev_notes = ""
        final_tag = ""
        tx_note = (notes or "").strip()

        if event_clean in ("BUY", "SELL"):
            existing = conn.execute(
                "SELECT shares, avg_cost_usd, strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?",
                (ticker_clean,),
            ).fetchone()
            if existing:
                had_before = 1
                prev_shares = float(existing["shares"])
                prev_avg = float(existing["avg_cost_usd"])
                prev_tag = (existing["strategy_tag"] or "").strip().lower()
                prev_notes = existing["notes"] or ""

            holding_notes = (
                tx_note
                if notes is not None and event_clean == "BUY" and tx_note
                else (prev_notes if notes is None or event_clean == "SELL" else tx_note)
            )

            if new_shares <= 1e-8:
                final_tag = prev_tag
                conn.execute(
                    "DELETE FROM portfolio_holdings WHERE ticker = ?",
                    (ticker_clean,),
                )
            else:
                if strategy_tag is not None and strategy_tag.strip():
                    final_tag = normalize_strategy_tag(strategy_tag, required=True)
                elif prev_tag in VALID_STRATEGY_TAGS:
                    final_tag = prev_tag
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
                    (ticker_clean, new_shares, new_avg, final_tag, holding_notes, ts),
                )

        _write_setting_json(conn, "available_cash_usd", new_cash)

        cur = conn.execute(
            """
            INSERT INTO portfolio_transactions (
                event_type, ticker, side, shares, price_usd, amount_usd, fee_usd,
                cash_delta_usd, resulting_cash_usd, resulting_shares, resulting_avg_cost_usd,
                avg_cost_at_sale_usd, realized_pnl_usd, strategy_tag, notes,
                had_holding_before, prev_shares, prev_avg_cost_usd, prev_strategy_tag, prev_notes,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_clean,
                ticker_clean,
                event_clean,
                shares if event_clean in ("BUY", "SELL") else 0.0,
                price_usd if event_clean in ("BUY", "SELL") else 0.0,
                calc["amount_usd"],
                calc["fee_usd"],
                calc["cash_delta_usd"],
                new_cash,
                new_shares,
                new_avg,
                calc["avg_cost_at_sale_usd"],
                calc["realized_pnl_usd"],
                final_tag,
                tx_note,
                had_before,
                prev_shares,
                prev_avg,
                prev_tag,
                prev_notes,
                ts,
            ),
        )
        tx_id = cur.lastrowid

    calc["transaction_id"] = tx_id
    calc["strategy_tag"] = final_tag
    calc["new_cash_usd"] = new_cash
    calc["is_cash_negative"] = new_cash < -0.005
    return calc


def undo_last_transaction() -> Dict[str, Any]:
    """Atomically reverse the most recent user ledger entry (BUY, SELL, DEPOSIT, WITHDRAW, DIVIDEND)."""
    ensure_ledger_baseline_seeded()
    ts = now_iso()
    with get_db() as conn:
        tx = conn.execute(
            "SELECT * FROM portfolio_transactions ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not tx or tx["event_type"] == "INIT":
            raise ValueError("No transaction available to undo.")

        tx_dict = dict(tx)
        ev = tx_dict["event_type"]
        sym = tx_dict["ticker"]

        if ev in ("BUY", "SELL"):
            curr_h = conn.execute(
                "SELECT shares FROM portfolio_holdings WHERE ticker = ?", (sym,)
            ).fetchone()
            curr_shares = float(curr_h["shares"]) if curr_h else 0.0
            if abs(curr_shares - float(tx_dict["resulting_shares"])) > 1e-5:
                raise ValueError(
                    f"Cannot undo {ev} {sym} because {sym} was manually edited afterward in Settings."
                )

            if tx_dict["had_holding_before"]:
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
                    (
                        sym,
                        tx_dict["prev_shares"],
                        tx_dict["prev_avg_cost_usd"],
                        tx_dict["prev_strategy_tag"],
                        tx_dict["prev_notes"],
                        ts,
                    ),
                )
            else:
                conn.execute(
                    "DELETE FROM portfolio_holdings WHERE ticker = ?", (sym,)
                )

        curr_cash = round(_read_setting_float(conn, "available_cash_usd", 0.0), 4)
        restored_cash = round(curr_cash - float(tx_dict["cash_delta_usd"]), 4)
        _write_setting_json(conn, "available_cash_usd", restored_cash)

        conn.execute("DELETE FROM portfolio_transactions WHERE id = ?", (tx_dict["id"],))

    return {
        "undone_transaction": tx_dict,
        "restored_cash_usd": restored_cash,
        "is_cash_negative": restored_cash < -0.005,
    }


def override_holding(
    ticker: str,
    shares: float,
    avg_cost_usd: Optional[float] = None,
    net_cost_usd: Optional[float] = None,
    strategy_tag: Optional[str] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Emergency manual override of a holding's shares, avg_cost_usd, strategy_tag, or notes.
    Does NOT move Cash; adjusts baseline holdings cost so Net Contributed Capital stays balanced.
    """
    ensure_ledger_baseline_seeded()
    ticker_clean = ticker.strip().upper()
    if not ticker_clean or not WATCHLIST_TICKER_RE.match(ticker_clean):
        raise ValueError("Invalid ticker format.")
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
            "SELECT shares, avg_cost_usd, strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?",
            (ticker_clean,),
        ).fetchone()
        old_cost = (
            float(existing["shares"]) * float(existing["avg_cost_usd"])
            if existing
            else 0.0
        )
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
            notes if notes is not None else (existing["notes"] if existing else "")
        )

        clean_shares = round(shares, 8)
        clean_avg = round(final_avg, 6)
        new_cost = clean_shares * clean_avg
        base_cost = _read_setting_float(conn, "_baseline_holdings_cost_usd", 0.0)
        _write_setting_json(
            conn,
            "_baseline_holdings_cost_usd",
            round(base_cost + (new_cost - old_cost), 4),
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
            (ticker_clean, clean_shares, clean_avg, final_tag, final_notes, ts),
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
    ensure_ledger_baseline_seeded()
    ticker_clean = ticker.strip().upper()
    with get_db() as conn:
        existing = conn.execute(
            "SELECT shares, avg_cost_usd FROM portfolio_holdings WHERE ticker = ?",
            (ticker_clean,),
        ).fetchone()
        if not existing:
            return False
        old_cost = float(existing["shares"]) * float(existing["avg_cost_usd"])
        base_cost = _read_setting_float(conn, "_baseline_holdings_cost_usd", 0.0)
        _write_setting_json(
            conn, "_baseline_holdings_cost_usd", round(base_cost - old_cost, 4)
        )
        cur = conn.execute(
            "DELETE FROM portfolio_holdings WHERE ticker = ?", (ticker_clean,)
        )
        return cur.rowcount > 0


def get_ledger_performance_stats() -> Dict[str, Any]:
    """Compute cumulative realized P&L, dividends, net contributed capital, and win-rate scorecard."""
    ensure_ledger_baseline_seeded()
    with get_db() as conn:
        cash_usd = round(_read_setting_float(conn, "available_cash_usd", 0.0), 4)
        base_cash = _read_setting_float(conn, "_baseline_cash_usd", 0.0)
        base_h_cost = _read_setting_float(conn, "_baseline_holdings_cost_usd", 0.0)

        agg = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN event_type = 'DEPOSIT' THEN amount_usd ELSE 0 END), 0.0) AS deposits,
                COALESCE(SUM(CASE WHEN event_type = 'WITHDRAW' THEN amount_usd ELSE 0 END), 0.0) AS withdrawals,
                COALESCE(SUM(CASE WHEN event_type = 'DIVIDEND' THEN amount_usd ELSE 0 END), 0.0) AS dividends,
                COALESCE(SUM(CASE WHEN event_type = 'SELL' THEN realized_pnl_usd ELSE 0 END), 0.0) AS realized_pnl,
                COALESCE(SUM(CASE WHEN event_type = 'SELL' AND LOWER(TRIM(strategy_tag)) = 'core' THEN realized_pnl_usd ELSE 0 END), 0.0) AS pnl_core,
                COALESCE(SUM(CASE WHEN event_type = 'SELL' AND LOWER(TRIM(strategy_tag)) = 'satellite' THEN realized_pnl_usd ELSE 0 END), 0.0) AS pnl_satellite,
                COALESCE(SUM(CASE WHEN event_type = 'SELL' AND LOWER(TRIM(strategy_tag)) = 'trade' THEN realized_pnl_usd ELSE 0 END), 0.0) AS pnl_trade,
                SUM(CASE WHEN event_type = 'SELL' THEN 1 ELSE 0 END) AS closed_cnt,
                SUM(CASE WHEN event_type = 'SELL' AND realized_pnl_usd > 0 THEN 1 ELSE 0 END) AS win_cnt,
                SUM(CASE WHEN event_type = 'SELL' AND realized_pnl_usd < 0 THEN 1 ELSE 0 END) AS loss_cnt,
                COALESCE(SUM(CASE WHEN event_type = 'SELL' AND realized_pnl_usd > 0 THEN realized_pnl_usd ELSE 0 END), 0.0) AS win_sum,
                COALESCE(SUM(CASE WHEN event_type = 'SELL' AND realized_pnl_usd < 0 THEN realized_pnl_usd ELSE 0 END), 0.0) AS loss_sum
            FROM portfolio_transactions
            """
        ).fetchone()

        last_tx = conn.execute(
            "SELECT event_type FROM portfolio_transactions ORDER BY id DESC LIMIT 1"
        ).fetchone()

    deposits = float(agg["deposits"] or 0.0)
    withdrawals = float(agg["withdrawals"] or 0.0)
    dividends = round(float(agg["dividends"] or 0.0), 4)
    realized_pnl = round(float(agg["realized_pnl"] or 0.0), 4)
    net_contributed = round(base_h_cost + base_cash + deposits - withdrawals, 4)

    closed_cnt = int(agg["closed_cnt"] or 0)
    win_cnt = int(agg["win_cnt"] or 0)
    loss_cnt = int(agg["loss_cnt"] or 0)
    win_rate = round((win_cnt / closed_cnt) * 100.0, 1) if closed_cnt > 0 else None

    is_neg = cash_usd < -0.005
    return {
        "available_cash_usd": round(cash_usd, 2),
        "is_cash_negative": is_neg,
        "cash_deficit_usd": round(abs(cash_usd), 2) if is_neg else 0.0,
        "net_contributed_capital_usd": round(net_contributed, 2),
        "realized_pnl_usd": round(realized_pnl, 2),
        "dividends_usd": round(dividends, 2),
        "realized_by_bucket": {
            "core": round(float(agg["pnl_core"] or 0.0), 2),
            "satellite": round(float(agg["pnl_satellite"] or 0.0), 2),
            "trade": round(float(agg["pnl_trade"] or 0.0), 2),
        },
        "closed_trade_stats": {
            "closed_count": closed_cnt,
            "win_count": win_cnt,
            "loss_count": loss_cnt,
            "win_rate_pct": win_rate,
            "avg_win_usd": round(float(agg["win_sum"] or 0.0) / win_cnt, 2) if win_cnt else 0.0,
            "avg_loss_usd": round(float(agg["loss_sum"] or 0.0) / loss_cnt, 2) if loss_cnt else 0.0,
        },
        "can_undo_last": bool(last_tx and last_tx["event_type"] != "INIT"),
    }


def record_equity_snapshot(
    trading_date: str,
    total_capital_usd: float,
    market_value_usd: float,
    cash_usd: float,
    net_contributed_usd: float,
    unrealized_pnl_usd: float,
    realized_pnl_usd: float,
    dividends_usd: float,
    all_time_pnl_usd: float,
    all_time_return_pct: float,
    voo_price_usd: Optional[float] = None,
) -> None:
    if not trading_date:
        return
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO portfolio_equity_snapshots (
                trading_date, total_capital_usd, market_value_usd, cash_usd,
                net_contributed_usd, unrealized_pnl_usd, realized_pnl_usd,
                dividends_usd, all_time_pnl_usd, all_time_return_pct,
                voo_price_usd, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(trading_date) DO UPDATE SET
                total_capital_usd = excluded.total_capital_usd,
                market_value_usd = excluded.market_value_usd,
                cash_usd = excluded.cash_usd,
                net_contributed_usd = excluded.net_contributed_usd,
                unrealized_pnl_usd = excluded.unrealized_pnl_usd,
                realized_pnl_usd = excluded.realized_pnl_usd,
                dividends_usd = excluded.dividends_usd,
                all_time_pnl_usd = excluded.all_time_pnl_usd,
                all_time_return_pct = excluded.all_time_return_pct,
                voo_price_usd = COALESCE(excluded.voo_price_usd, portfolio_equity_snapshots.voo_price_usd),
                updated_at = excluded.updated_at
            """,
            (
                trading_date,
                round(total_capital_usd, 2),
                round(market_value_usd, 2),
                round(cash_usd, 2),
                round(net_contributed_usd, 2),
                round(unrealized_pnl_usd, 2),
                round(realized_pnl_usd, 2),
                round(dividends_usd, 2),
                round(all_time_pnl_usd, 2),
                round(all_time_return_pct, 2),
                round(voo_price_usd, 4) if voo_price_usd and voo_price_usd > 0 else None,
                now_iso(),
            ),
        )


def backfill_equity_snapshots_from_sessions() -> int:
    """Backfill historical equity & P&L snapshots from past daily_sessions rows."""
    inserted = 0
    with get_db() as conn:
        existing_dates = {
            r["trading_date"]
            for r in conn.execute("SELECT trading_date FROM portfolio_equity_snapshots").fetchall()
        }
        sessions = conn.execute(
            "SELECT trading_date, macro_snapshot_json, portfolio_snapshot_json "
            "FROM daily_sessions ORDER BY trading_date ASC, id DESC"
        ).fetchall()
        base_cash = _read_setting_float(conn, "_baseline_cash_usd", 0.0)

        for s in sessions:
            tdate = s["trading_date"]
            if not tdate or tdate in existing_dates:
                continue
            try:
                items = json.loads(s["portfolio_snapshot_json"] or "[]")
                macro = json.loads(s["macro_snapshot_json"] or "{}")
            except Exception:
                continue
            if not isinstance(items, list) or not items:
                continue

            mkt_val = 0.0
            cost_val = 0.0
            voo_price: Optional[float] = None
            for it in items:
                sh = float(it.get("shares") or 0.0)
                avg = float(it.get("avg_cost_usd") or 0.0)
                px = float(it.get("current_price_usd") or avg)
                mkt_val += sh * px
                cost_val += sh * avg
                if str(it.get("ticker") or "").upper() == "VOO" and px > 0:
                    voo_price = px
            if voo_price is None and isinstance(macro.get("SPY"), dict):
                spy_px = float(macro["SPY"].get("price") or 0.0)
                if spy_px > 0:
                    voo_price = spy_px

            unreal = mkt_val - cost_val
            net_contrib = cost_val + base_cash
            tot_cap = mkt_val + base_cash
            ret_pct = ((unreal / net_contrib) * 100.0) if net_contrib > 0 else 0.0
            conn.execute(
                """
                INSERT OR IGNORE INTO portfolio_equity_snapshots (
                    trading_date, total_capital_usd, market_value_usd, cash_usd,
                    net_contributed_usd, unrealized_pnl_usd, realized_pnl_usd,
                    dividends_usd, all_time_pnl_usd, all_time_return_pct,
                    voo_price_usd, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?)
                """,
                (
                    tdate,
                    round(tot_cap, 2),
                    round(mkt_val, 2),
                    round(base_cash, 2),
                    round(net_contrib, 2),
                    round(unreal, 2),
                    round(unreal, 2),
                    round(ret_pct, 2),
                    round(voo_price, 4) if voo_price else None,
                    now_iso(),
                ),
            )
            existing_dates.add(tdate)
            inserted += 1
    return inserted


def list_equity_snapshots(limit: int = 365) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT trading_date, total_capital_usd, market_value_usd, cash_usd,
                   net_contributed_usd, unrealized_pnl_usd, realized_pnl_usd,
                   dividends_usd, all_time_pnl_usd, all_time_return_pct, voo_price_usd
            FROM (
                SELECT * FROM portfolio_equity_snapshots
                ORDER BY trading_date DESC
                LIMIT ?
            )
            ORDER BY trading_date ASC
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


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
            ON CONFLICT(ticker) DO UPDATE SET notes = excluded.notes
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
