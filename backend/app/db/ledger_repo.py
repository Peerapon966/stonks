import json, math, re, sqlite3
from typing import Any, Dict, List, Optional

from app.db.connection import get_db, insert_row, now_iso, upsert_row, upsert_setting
from app.db.constants import VALID_STRATEGY_TAGS, normalize_strategy_tag

WATCHLIST_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
MAX_WATCHLIST_ITEMS = 20


def _read_setting_float(conn: sqlite3.Connection, key: str, default: float = 0.0) -> float:
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if not row: return default
    try:
        val = float(json.loads(row["value_json"]))
        return val if math.isfinite(val) else default
    except Exception:
        return default


def _upsert_holding(conn: sqlite3.Connection, ticker: str, shares: float, avg_cost_usd: float, strategy_tag: str, notes: str, updated_at: str) -> None:
    upsert_row(conn, "portfolio_holdings", "ticker", {"ticker": ticker, "shares": shares, "avg_cost_usd": avg_cost_usd, "strategy_tag": strategy_tag, "notes": notes, "updated_at": updated_at})


def _resolve_required_tag(incoming: Optional[str], existing: str, err_msg: str) -> str:
    if incoming is not None and incoming.strip(): return normalize_strategy_tag(incoming, required=True)
    if existing in VALID_STRATEGY_TAGS: return existing
    raise ValueError(err_msg)


def _format_holding(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["strategy_tag"] = (d.get("strategy_tag") or "").strip().lower()
    d["net_cost_usd"] = round(d["shares"] * d["avg_cost_usd"], 4)
    return d


def ensure_ledger_baseline_seeded() -> None:
    with get_db() as conn:
        seeded = conn.execute("SELECT value_json FROM settings WHERE key = '_ledger_baseline_seeded'").fetchone()
        if seeded and json.loads(seeded["value_json"]) is True:
            return
        curr_cash = round(_read_setting_float(conn, "available_cash_usd", 0.0), 4)
        holdings_cost = round(float(conn.execute("SELECT COALESCE(SUM(shares * avg_cost_usd), 0.0) FROM portfolio_holdings").fetchone()[0] or 0.0), 4)
        upsert_setting(conn, "_baseline_cash_usd", curr_cash)
        upsert_setting(conn, "_baseline_holdings_cost_usd", holdings_cost)
        upsert_setting(conn, "_ledger_baseline_seeded", True)
        if conn.execute("SELECT COUNT(*) FROM portfolio_transactions").fetchone()[0] == 0 and abs(curr_cash) > 1e-6:
            insert_row(conn, "portfolio_transactions", {
                "event_type": "INIT", "ticker": "CASH", "side": "INIT", "shares": 0, "price_usd": 0,
                "amount_usd": curr_cash, "fee_usd": 0, "cash_delta_usd": 0, "resulting_cash_usd": curr_cash,
                "notes": "Opening cash balance", "created_at": now_iso(),
            })


def list_holdings() -> List[Dict[str, Any]]:
    with get_db() as conn:
        return [_format_holding(r) for r in conn.execute("SELECT id, ticker, shares, avg_cost_usd, strategy_tag, notes, updated_at FROM portfolio_holdings ORDER BY ticker ASC").fetchall()]


def list_transactions(limit: int = 40) -> List[Dict[str, Any]]:
    with get_db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, event_type, ticker, side, shares, price_usd, amount_usd, fee_usd, cash_delta_usd, resulting_cash_usd, "
            "resulting_shares, resulting_avg_cost_usd, avg_cost_at_sale_usd, realized_pnl_usd, strategy_tag, notes, created_at "
            "FROM portfolio_transactions ORDER BY id DESC LIMIT ?", (limit,),
        ).fetchall()]


def _preview_result(event_clean: str, ticker_clean: str, old_cash: float, cash_delta: float, **overrides: Any) -> Dict[str, Any]:
    new_cash = round(old_cash + cash_delta, 4)
    return {
        "event_type": event_clean, "side": event_clean, "ticker": ticker_clean,
        "transaction_shares": 0.0, "transaction_price_usd": 0.0, "amount_usd": 0.0, "fee_usd": 0.0,
        "cash_delta_usd": cash_delta, "old_cash_usd": old_cash, "new_cash_usd": new_cash, "is_cash_negative": new_cash < -0.005,
        "old_shares": 0.0, "old_avg_cost_usd": 0.0, "old_net_cost_usd": 0.0,
        "new_shares": 0.0, "new_avg_cost_usd": 0.0, "new_net_cost_usd": 0.0,
        "avg_cost_at_sale_usd": 0.0, "realized_pnl_usd": 0.0,
        "existing_strategy_tag": "", "strategy_tag": "", "is_new_holding": False, **overrides,
    }


def preview_transaction(
    ticker: str = "", side: str = "BUY", shares: float = 0.0, price_usd: float = 0.0,
    strategy_tag: Optional[str] = None, fee_usd: float = 0.0, amount_usd: Optional[float] = None,
) -> Dict[str, Any]:
    ev = (side or "").strip().upper()
    if ev not in ("BUY", "SELL", "DEPOSIT", "WITHDRAW", "DIVIDEND"):
        raise ValueError("Transaction type must be BUY, SELL, DEPOSIT, WITHDRAW, or DIVIDEND.")
    fee = round(float(fee_usd or 0.0), 4)
    if not math.isfinite(fee) or fee < 0:
        raise ValueError("Transaction fee cannot be negative.")

    with get_db() as conn:
        old_cash = round(_read_setting_float(conn, "available_cash_usd", 0.0), 4)
        if ev in ("DEPOSIT", "WITHDRAW", "DIVIDEND"):
            amt = round(float((amount_usd if amount_usd is not None else price_usd) or 0.0), 4)
            if not math.isfinite(amt) or amt <= 0:
                raise ValueError(f"{ev.title()} amount must be greater than $0.")
            sym = (ticker or "").strip().upper()
            if ev == "DIVIDEND":
                if sym and sym != "CASH" and not WATCHLIST_TICKER_RE.match(sym):
                    raise ValueError("Invalid dividend ticker symbol.")
                sym = sym or "CASH"
            else:
                sym = "CASH"
            return _preview_result(ev, sym, old_cash, -amt if ev == "WITHDRAW" else amt, amount_usd=amt)

        sym = (ticker or "").strip().upper()
        if not sym or not WATCHLIST_TICKER_RE.match(sym): raise ValueError("Valid stock ticker is required.")
        if not math.isfinite(shares) or shares <= 0: raise ValueError("Transaction shares must be greater than 0.")
        if not math.isfinite(price_usd) or price_usd < 0: raise ValueError("Transaction price cannot be negative.")
        if strategy_tag is not None and strategy_tag.strip(): normalize_strategy_tag(strategy_tag, required=True)
        existing = conn.execute("SELECT shares, avg_cost_usd, strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?", (sym,)).fetchone()

    old_sh = float(existing["shares"]) if existing else 0.0
    old_avg = float(existing["avg_cost_usd"]) if existing else 0.0
    existing_tag = (existing["strategy_tag"] or "").strip().lower() if existing else ""
    gross = round(shares * price_usd, 4)
    realized_pnl = avg_at_sale = 0.0

    if ev == "BUY":
        new_sh = round(old_sh + shares, 8)
        new_avg = round(((old_sh * old_avg) + (shares * price_usd) + fee) / new_sh, 6) if new_sh > 0 else 0.0
        cash_delta = -round(gross + fee, 4)
    else:
        if not existing or old_sh <= 0: raise ValueError(f"Cannot SELL {sym}: no existing holding found.")
        if shares > old_sh + 1e-8: raise ValueError(f"Cannot SELL {shares} shares of {sym}: only holding {old_sh} shares.")
        new_sh = max(0.0, round(old_sh - shares, 8))
        new_avg = old_avg if new_sh > 1e-8 else 0.0
        avg_at_sale = old_avg
        realized_pnl = round(((price_usd - old_avg) * shares) - fee, 4)
        cash_delta = round(gross - fee, 4)

    resolved_tag = normalize_strategy_tag(strategy_tag, required=False) if (strategy_tag is not None and strategy_tag.strip()) else existing_tag
    return _preview_result(
        ev, sym, old_cash, cash_delta,
        transaction_shares=shares, transaction_price_usd=price_usd, amount_usd=gross, fee_usd=fee,
        old_shares=old_sh, old_avg_cost_usd=old_avg, old_net_cost_usd=round(old_sh * old_avg, 4),
        new_shares=new_sh, new_avg_cost_usd=new_avg, new_net_cost_usd=round(new_sh * new_avg, 4),
        avg_cost_at_sale_usd=round(avg_at_sale, 6), realized_pnl_usd=realized_pnl,
        existing_strategy_tag=existing_tag, strategy_tag=resolved_tag, is_new_holding=existing is None,
    )


def apply_transaction(
    ticker: str = "", side: str = "BUY", shares: float = 0.0, price_usd: float = 0.0,
    strategy_tag: Optional[str] = None, notes: Optional[str] = None, fee_usd: float = 0.0, amount_usd: Optional[float] = None,
) -> Dict[str, Any]:
    ensure_ledger_baseline_seeded()
    calc = preview_transaction(ticker=ticker, side=side, shares=shares, price_usd=price_usd, strategy_tag=strategy_tag, fee_usd=fee_usd, amount_usd=amount_usd)
    ev, sym, new_sh, new_avg, ts = calc["event_type"], calc["ticker"], calc["new_shares"], calc["new_avg_cost_usd"], now_iso()

    with get_db() as conn:
        new_cash = round(round(_read_setting_float(conn, "available_cash_usd", 0.0), 4) + calc["cash_delta_usd"], 4)
        had_before, prev_sh, prev_avg, prev_tag, prev_notes, final_tag, tx_note = 0, 0.0, 0.0, "", "", "", (notes or "").strip()

        if ev in ("BUY", "SELL"):
            if (existing := conn.execute("SELECT shares, avg_cost_usd, strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?", (sym,)).fetchone()):
                had_before, prev_sh, prev_avg = 1, float(existing["shares"]), float(existing["avg_cost_usd"])
                prev_tag, prev_notes = (existing["strategy_tag"] or "").strip().lower(), existing["notes"] or ""
            holding_notes = tx_note if (notes is not None and ev == "BUY" and tx_note) else (prev_notes if notes is None or ev == "SELL" else tx_note)
            if new_sh <= 1e-8:
                final_tag = prev_tag
                conn.execute("DELETE FROM portfolio_holdings WHERE ticker = ?", (sym,))
            else:
                final_tag = _resolve_required_tag(strategy_tag, prev_tag, "Strategy tag is required before investing (choose 'core', 'satellite', or 'trade').")
                _upsert_holding(conn, sym, new_sh, new_avg, final_tag, holding_notes, ts)

        upsert_setting(conn, "available_cash_usd", new_cash)
        tx_id = insert_row(conn, "portfolio_transactions", {
            "event_type": ev, "ticker": sym, "side": ev,
            "shares": shares if ev in ("BUY", "SELL") else 0.0, "price_usd": price_usd if ev in ("BUY", "SELL") else 0.0,
            "amount_usd": calc["amount_usd"], "fee_usd": calc["fee_usd"], "cash_delta_usd": calc["cash_delta_usd"],
            "resulting_cash_usd": new_cash, "resulting_shares": new_sh, "resulting_avg_cost_usd": new_avg,
            "avg_cost_at_sale_usd": calc["avg_cost_at_sale_usd"], "realized_pnl_usd": calc["realized_pnl_usd"],
            "strategy_tag": final_tag, "notes": tx_note, "had_holding_before": had_before,
            "prev_shares": prev_sh, "prev_avg_cost_usd": prev_avg, "prev_strategy_tag": prev_tag, "prev_notes": prev_notes, "created_at": ts,
        })

    calc.update(transaction_id=tx_id, strategy_tag=final_tag, new_cash_usd=new_cash, is_cash_negative=new_cash < -0.005)
    return calc


def undo_last_transaction() -> Dict[str, Any]:
    ensure_ledger_baseline_seeded()
    ts = now_iso()
    with get_db() as conn:
        tx = conn.execute("SELECT * FROM portfolio_transactions ORDER BY id DESC LIMIT 1").fetchone()
        if not tx or tx["event_type"] == "INIT": raise ValueError("No transaction available to undo.")
        d = dict(tx)
        ev, sym = d["event_type"], d["ticker"]
        if ev in ("BUY", "SELL"):
            curr_h = conn.execute("SELECT shares FROM portfolio_holdings WHERE ticker = ?", (sym,)).fetchone()
            if abs((float(curr_h["shares"]) if curr_h else 0.0) - float(d["resulting_shares"])) > 1e-5:
                raise ValueError(f"Cannot undo {ev} {sym} because {sym} was manually edited afterward in Settings.")
            if d["had_holding_before"]:
                _upsert_holding(conn, sym, d["prev_shares"], d["prev_avg_cost_usd"], d["prev_strategy_tag"], d["prev_notes"], ts)
            else:
                conn.execute("DELETE FROM portfolio_holdings WHERE ticker = ?", (sym,))
        restored_cash = round(round(_read_setting_float(conn, "available_cash_usd", 0.0), 4) - float(d["cash_delta_usd"]), 4)
        upsert_setting(conn, "available_cash_usd", restored_cash)
        conn.execute("DELETE FROM portfolio_transactions WHERE id = ?", (d["id"],))
    return {"undone_transaction": d, "restored_cash_usd": restored_cash, "is_cash_negative": restored_cash < -0.005}


def override_holding(
    ticker: str, shares: float, avg_cost_usd: Optional[float] = None,
    net_cost_usd: Optional[float] = None, strategy_tag: Optional[str] = None, notes: Optional[str] = None,
) -> Dict[str, Any]:
    ensure_ledger_baseline_seeded()
    sym = ticker.strip().upper()
    if not sym or not WATCHLIST_TICKER_RE.match(sym): raise ValueError("Invalid ticker format.")
    if shares < 0: raise ValueError("Shares cannot be negative.")
    if shares == 0:
        delete_holding(sym)
        return {"ticker": sym, "shares": 0.0, "avg_cost_usd": 0.0, "net_cost_usd": 0.0, "strategy_tag": "", "notes": ""}
    if avg_cost_usd is not None: final_avg = float(avg_cost_usd)
    elif net_cost_usd is not None: final_avg = float(net_cost_usd) / float(shares)
    else: raise ValueError("Either avg_cost_usd or net_cost_usd must be provided.")

    ts = now_iso()
    with get_db() as conn:
        existing = conn.execute("SELECT shares, avg_cost_usd, strategy_tag, notes FROM portfolio_holdings WHERE ticker = ?", (sym,)).fetchone()
        old_cost = float(existing["shares"]) * float(existing["avg_cost_usd"]) if existing else 0.0
        existing_tag = (existing["strategy_tag"] or "").strip().lower() if existing else ""
        final_tag = normalize_strategy_tag(strategy_tag, required=True) if strategy_tag is not None else _resolve_required_tag(None, existing_tag, "Strategy tag is required (choose 'core', 'satellite', or 'trade').")
        final_notes = notes if notes is not None else (existing["notes"] if existing else "")
        clean_sh, clean_avg = round(shares, 8), round(final_avg, 6)
        upsert_setting(conn, "_baseline_holdings_cost_usd", round(_read_setting_float(conn, "_baseline_holdings_cost_usd", 0.0) + (clean_sh * clean_avg - old_cost), 4))
        _upsert_holding(conn, sym, clean_sh, clean_avg, final_tag, final_notes, ts)
        return _format_holding(conn.execute("SELECT id, ticker, shares, avg_cost_usd, strategy_tag, notes, updated_at FROM portfolio_holdings WHERE ticker = ?", (sym,)).fetchone())


def delete_holding(ticker: str) -> bool:
    ensure_ledger_baseline_seeded()
    sym = ticker.strip().upper()
    with get_db() as conn:
        existing = conn.execute("SELECT shares, avg_cost_usd FROM portfolio_holdings WHERE ticker = ?", (sym,)).fetchone()
        if not existing: return False
        upsert_setting(conn, "_baseline_holdings_cost_usd", round(_read_setting_float(conn, "_baseline_holdings_cost_usd", 0.0) - float(existing["shares"]) * float(existing["avg_cost_usd"]), 4))
        return conn.execute("DELETE FROM portfolio_holdings WHERE ticker = ?", (sym,)).rowcount > 0


def get_ledger_performance_stats() -> Dict[str, Any]:
    ensure_ledger_baseline_seeded()
    with get_db() as conn:
        cash_usd = round(_read_setting_float(conn, "available_cash_usd", 0.0), 4)
        base_cash = _read_setting_float(conn, "_baseline_cash_usd", 0.0)
        base_h_cost = _read_setting_float(conn, "_baseline_holdings_cost_usd", 0.0)
        agg = conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN event_type='DEPOSIT' THEN amount_usd ELSE 0 END),0.0) AS deposits,"
            " COALESCE(SUM(CASE WHEN event_type='WITHDRAW' THEN amount_usd ELSE 0 END),0.0) AS withdrawals,"
            " COALESCE(SUM(CASE WHEN event_type='DIVIDEND' THEN amount_usd ELSE 0 END),0.0) AS dividends,"
            " COALESCE(SUM(CASE WHEN event_type='SELL' THEN realized_pnl_usd ELSE 0 END),0.0) AS realized_pnl,"
            " COALESCE(SUM(CASE WHEN event_type='SELL' AND LOWER(TRIM(strategy_tag))='core' THEN realized_pnl_usd ELSE 0 END),0.0) AS pnl_core,"
            " COALESCE(SUM(CASE WHEN event_type='SELL' AND LOWER(TRIM(strategy_tag))='satellite' THEN realized_pnl_usd ELSE 0 END),0.0) AS pnl_satellite,"
            " COALESCE(SUM(CASE WHEN event_type='SELL' AND LOWER(TRIM(strategy_tag))='trade' THEN realized_pnl_usd ELSE 0 END),0.0) AS pnl_trade,"
            " SUM(CASE WHEN event_type='SELL' THEN 1 ELSE 0 END) AS closed_cnt,"
            " SUM(CASE WHEN event_type='SELL' AND realized_pnl_usd>0 THEN 1 ELSE 0 END) AS win_cnt,"
            " SUM(CASE WHEN event_type='SELL' AND realized_pnl_usd<0 THEN 1 ELSE 0 END) AS loss_cnt,"
            " COALESCE(SUM(CASE WHEN event_type='SELL' AND realized_pnl_usd>0 THEN realized_pnl_usd ELSE 0 END),0.0) AS win_sum,"
            " COALESCE(SUM(CASE WHEN event_type='SELL' AND realized_pnl_usd<0 THEN realized_pnl_usd ELSE 0 END),0.0) AS loss_sum"
            " FROM portfolio_transactions"
        ).fetchone()
        last_tx = conn.execute("SELECT event_type FROM portfolio_transactions ORDER BY id DESC LIMIT 1").fetchone()

    closed_cnt, win_cnt, loss_cnt = int(agg["closed_cnt"] or 0), int(agg["win_cnt"] or 0), int(agg["loss_cnt"] or 0)
    net_contrib = round(base_h_cost + base_cash + float(agg["deposits"] or 0.0) - float(agg["withdrawals"] or 0.0), 4)
    is_neg = cash_usd < -0.005
    return {
        "available_cash_usd": round(cash_usd, 2), "is_cash_negative": is_neg,
        "cash_deficit_usd": round(abs(cash_usd), 2) if is_neg else 0.0,
        "net_contributed_capital_usd": round(net_contrib, 2),
        "realized_pnl_usd": round(float(agg["realized_pnl"] or 0.0), 2),
        "dividends_usd": round(float(agg["dividends"] or 0.0), 2),
        "realized_by_bucket": {k: round(float(agg[f"pnl_{k}"] or 0.0), 2) for k in ("core", "satellite", "trade")},
        "closed_trade_stats": {
            "closed_count": closed_cnt, "win_count": win_cnt, "loss_count": loss_cnt,
            "win_rate_pct": round((win_cnt / closed_cnt) * 100.0, 1) if closed_cnt else None,
            "avg_win_usd": round(float(agg["win_sum"] or 0.0) / win_cnt, 2) if win_cnt else 0.0,
            "avg_loss_usd": round(float(agg["loss_sum"] or 0.0) / loss_cnt, 2) if loss_cnt else 0.0,
        },
        "can_undo_last": bool(last_tx and last_tx["event_type"] != "INIT"),
    }


def record_equity_snapshot(
    trading_date: str, total_capital_usd: float, market_value_usd: float, cash_usd: float,
    net_contributed_usd: float, unrealized_pnl_usd: float, realized_pnl_usd: float,
    dividends_usd: float, all_time_pnl_usd: float, all_time_return_pct: float, voo_price_usd: Optional[float] = None,
) -> None:
    if not trading_date: return
    row = {
        "trading_date": trading_date, "total_capital_usd": round(total_capital_usd, 2), "market_value_usd": round(market_value_usd, 2),
        "cash_usd": round(cash_usd, 2), "net_contributed_usd": round(net_contributed_usd, 2), "unrealized_pnl_usd": round(unrealized_pnl_usd, 2),
        "realized_pnl_usd": round(realized_pnl_usd, 2), "dividends_usd": round(dividends_usd, 2), "all_time_pnl_usd": round(all_time_pnl_usd, 2),
        "all_time_return_pct": round(all_time_return_pct, 2), "voo_price_usd": round(voo_price_usd, 4) if voo_price_usd and voo_price_usd > 0 else None,
        "updated_at": now_iso(),
    }
    with get_db() as conn:
        upsert_row(conn, "portfolio_equity_snapshots", "trading_date", row, coalesce_cols=("voo_price_usd",))


def list_equity_snapshots(limit: int = 365) -> List[Dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT trading_date, total_capital_usd, market_value_usd, cash_usd, net_contributed_usd, unrealized_pnl_usd, "
            "realized_pnl_usd, dividends_usd, all_time_pnl_usd, all_time_return_pct, voo_price_usd "
            "FROM portfolio_equity_snapshots ORDER BY trading_date DESC LIMIT ?", (limit,),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def list_watchlist() -> List[Dict[str, Any]]:
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT ticker, notes, created_at FROM watchlist_items ORDER BY ticker ASC").fetchall()]


def upsert_watchlist_item(ticker: str, notes: str = "") -> Dict[str, Any]:
    sym = (ticker or "").strip().upper()
    if not sym or not WATCHLIST_TICKER_RE.match(sym): raise ValueError("Invalid ticker symbol (expected 1–15 letters/digits, e.g. NVDA).")
    clean_notes = (notes or "").strip()
    if len(clean_notes) > 300: raise ValueError("Watchlist note cannot exceed 300 characters.")
    ts = now_iso()
    with get_db() as conn:
        existing = conn.execute("SELECT created_at FROM watchlist_items WHERE ticker = ?", (sym,)).fetchone()
        if not existing and conn.execute("SELECT COUNT(*) FROM watchlist_items").fetchone()[0] >= MAX_WATCHLIST_ITEMS:
            raise ValueError(f"Watchlist is limited to {MAX_WATCHLIST_ITEMS} tickers to keep scouting focused.")
        conn.execute("INSERT INTO watchlist_items (ticker, notes, created_at) VALUES (?, ?, ?) ON CONFLICT(ticker) DO UPDATE SET notes = excluded.notes", (sym, clean_notes, ts))
        return {"ticker": sym, "notes": clean_notes, "created_at": existing["created_at"] if existing else ts}


def delete_watchlist_item(ticker: str) -> bool:
    with get_db() as conn:
        return conn.execute("DELETE FROM watchlist_items WHERE ticker = ?", ((ticker or "").strip().upper(),)).rowcount > 0
