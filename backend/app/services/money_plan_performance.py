from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.db.constants import MODEL_BASELINE_INCOME_GROWTH_PCT, MODEL_BASELINE_INFLATION_PCT, MODEL_BASELINE_RETURN_PCT, VALID_WEALTH_BUCKETS


def days_since_iso(raw: Optional[str], now_dt: datetime) -> Optional[int]:
    if not raw: return None
    s = str(raw).strip()
    try:
        dt = datetime.fromisoformat(f"{s}T00:00:00+00:00") if len(s) == 10 and s[4] == "-" and s[7] == "-" else datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
        return max(0, int((now_dt - dt).total_seconds() // 86400))
    except Exception:
        return None


def us_total_capital_usd(s: Dict[str, Any]) -> float:
    return float(s["total_capital_usd"]) if s.get("total_capital_usd") is not None else float(s.get("total_market_value_usd") or 0) + float(s.get("available_cash_usd") or 0)


def compute_money_plan_performance(
    us_portfolio_summary: Dict[str, Any], us_holdings: Optional[List[Dict[str, Any]]],
    us_transactions: Optional[List[Dict[str, Any]]], enriched_accounts: List[Dict[str, Any]],
    wealth_transactions: List[Dict[str, Any]], wealth_aggregates: Dict[int, Dict[str, Any]],
    can_undo_wealth_tx: bool, fx_rate: float, now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    now_utc, safe_fx = now_dt or datetime.now(timezone.utc), (fx_rate if fx_rate > 0 else 34.5)
    for acc in enriched_accounts:
        mult = safe_fx if str(acc.get("currency") or "THB").upper() == "USD" else 1.0
        bal = float(acc.get("balance") or 0)
        cost = float(acc["cost_basis"] if acc.get("cost_basis") is not None else bal)
        real, yld = float(acc.get("realized_pnl") or 0), float(acc.get("yield_earned") or 0)
        unr, tot = round(bal - cost, 2), round(bal - cost + real + yld, 2)
        agg = wealth_aggregates.get(int(acc["id"])) or {}
        prin = max(float(agg.get("cumulative_in") or 0), max(0.0, cost - yld))
        acc.update(
            cost_basis=round(cost, 2), cost_basis_thb=round(cost * mult, 2), unrealized_pnl=unr, unrealized_pnl_thb=round(unr * mult, 2),
            realized_pnl=round(real, 2), realized_pnl_thb=round(real * mult, 2), yield_earned=round(yld, 2), yield_earned_thb=round(yld * mult, 2),
            total_pnl=tot, total_pnl_thb=round(tot * mult, 2), principal_invested_thb=round(prin * mult, 2),
            return_pct=round((tot / prin) * 100.0, 2) if prin > 0 else 0.0, first_tx_date=agg.get("first_tx_date"),
        )

    us_tot = us_total_capital_usd(us_portfolio_summary)
    us_unr, us_real, us_div = float(us_portfolio_summary.get("total_unrealized_pnl_usd") or 0), float(us_portfolio_summary.get("realized_pnl_usd") or 0), float(us_portfolio_summary.get("dividends_usd") or 0)
    us_all = float(us_portfolio_summary["all_time_pnl_usd"]) if us_portfolio_summary.get("all_time_pnl_usd") is not None else (us_unr + us_real + us_div)
    us_contrib = float(us_portfolio_summary["net_contributed_capital_usd"]) if us_portfolio_summary.get("net_contributed_capital_usd") is not None else max(0.0, us_tot - us_all)
    us_ret = float(us_portfolio_summary["all_time_return_pct"]) if us_portfolio_summary.get("all_time_return_pct") is not None else ((us_all / us_contrib * 100.0) if us_contrib > 0 else 0.0)
    us_days = max((days_since_iso(t.get("created_at"), now_utc) or 0 for t in (us_transactions or [])), default=(90 if abs(us_all) > 0.01 else 0))

    buckets_perf: Dict[str, Dict[str, Any]] = {}
    for b in VALID_WEALTH_BUCKETS:
        mr = MODEL_BASELINE_RETURN_PCT[b]
        if b == "us_portfolio":
            val_thb, prin_thb, unr_thb, real_thb, yld_thb, tot_thb, act_pct, days_tr = round(us_tot * safe_fx, 2), round(us_contrib * safe_fx, 2), round(us_unr * safe_fx, 2), round(us_real * safe_fx, 2), round(us_div * safe_fx, 2), round(us_all * safe_fx, 2), round(us_ret, 2), us_days
        else:
            ba = [a for a in enriched_accounts if a["bucket"] == b]
            val_thb, prin_thb = round(sum(float(a["balance_thb"]) for a in ba), 2), round(sum(float(a["principal_invested_thb"]) for a in ba), 2)
            unr_thb, real_thb, yld_thb = round(sum(float(a["unrealized_pnl_thb"]) for a in ba), 2), round(sum(float(a["realized_pnl_thb"]) for a in ba), 2), round(sum(float(a["yield_earned_thb"]) for a in ba), 2)
            tot_thb = round(unr_thb + real_thb + yld_thb, 2)
            act_pct = round((tot_thb / prin_thb) * 100.0, 2) if prin_thb > 0 else 0.0
            days_tr = max((days_since_iso(a.get("first_tx_date") or a.get("created_at"), now_utc) or 0 for a in ba), default=0)

        if prin_thb <= 0 and val_thb <= 0 and b != "cash_emergency":
            exp_sf, alpha, status = 0.0, 0.0, "empty"
        else:
            exp_sf = round(((1.0 + mr / 100.0) ** (max(days_tr, 30) / 365.0) - 1.0) * 100.0, 2) if (prin_thb > 0 or b != "cash_emergency") else 0.0
            alpha = round(act_pct - exp_sf, 2)
            status = "safety_net" if b == "cash_emergency" else ("on_pace" if (days_tr < 7 and abs(act_pct) < 1.0) else ("outperforming" if alpha >= 1.5 else ("underperforming" if alpha <= -1.5 else "on_pace")))
        buckets_perf[b] = {"bucket": b, "value_thb": val_thb, "principal_invested_thb": prin_thb, "unrealized_pnl_thb": unr_thb, "realized_pnl_thb": real_thb, "yield_thb": yld_thb, "total_pnl_thb": tot_thb, "actual_return_pct": act_pct, "model_annual_return_pct": mr, "expected_return_sofar_pct": exp_sf, "alpha_vs_expected_pct": alpha, "days_tracked": days_tr, "status": status}

    positions = [
        {"bucket": "us_portfolio", "name": str(h.get("ticker") or ""), "asset_type": str(h.get("strategy_tag") or "stock").upper(), "pnl_thb": round(float(h.get("unrealized_pnl_usd") or 0) * safe_fx, 2), "return_pct": round(float(h.get("unrealized_pnl_pct") or 0), 2)}
        for h in (us_holdings or [])
    ] + [
        {"bucket": a["bucket"], "name": a["name"], "asset_type": a["asset_type"], "pnl_thb": float(a["total_pnl_thb"]), "return_pct": float(a["return_pct"])}
        for a in enriched_accounts if a["bucket"] != "cash_emergency" and (abs(float(a["total_pnl_thb"])) >= 1.0 or float(a["balance_thb"]) > 0)
    ]
    us_cl = us_portfolio_summary.get("closed_trade_stats") or {}
    tot_w = int(us_cl.get("win_count") or 0) + sum(int(v.get("win_count") or 0) for v in wealth_aggregates.values())
    tot_l = int(us_cl.get("loss_count") or 0) + sum(int(v.get("loss_count") or 0) for v in wealth_aggregates.values())
    tot_prin = round(sum(bp["principal_invested_thb"] for bp in buckets_perf.values()), 2)
    tot_pnl = round(sum(bp["total_pnl_thb"] for bp in buckets_perf.values()), 2)

    return {
        "model_baselines": {"bucket_returns_pct": dict(MODEL_BASELINE_RETURN_PCT), "annual_income_growth_pct": MODEL_BASELINE_INCOME_GROWTH_PCT, "inflation_rate_pct": MODEL_BASELINE_INFLATION_PCT},
        "total_principal_invested_thb": tot_prin, "total_investment_pnl_thb": tot_pnl,
        "total_actual_return_pct": round((tot_pnl / tot_prin) * 100.0, 2) if tot_prin > 0 else 0.0,
        "closed_win_count": tot_w, "closed_loss_count": tot_l,
        "closed_win_rate_pct": round((tot_w / (tot_w + tot_l)) * 100.0, 1) if (tot_w + tot_l) > 0 else None,
        "buckets": buckets_perf,
        "top_winners": sorted([p for p in positions if p["pnl_thb"] > 0], key=lambda x: x["pnl_thb"], reverse=True)[:5],
        "top_laggards": sorted([p for p in positions if p["pnl_thb"] < 0], key=lambda x: x["pnl_thb"])[:5],
        "recent_wealth_transactions": [{**tx, "amount_thb": round(float(tx.get("amount") or 0) * m, 2), "realized_pnl_thb": round(float(tx.get("realized_pnl") or 0) * m, 2), "valuation_delta_thb": round(float(tx.get("valuation_delta") or 0) * m, 2)} for tx in wealth_transactions for m in (safe_fx if str(tx.get("currency") or "THB").upper() == "USD" else 1.0,)],
        "can_undo_wealth_transaction": bool(can_undo_wealth_tx),
    }
