from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.db.constants import (
    MODEL_BASELINE_INCOME_GROWTH_PCT,
    MODEL_BASELINE_INFLATION_PCT,
    MODEL_BASELINE_RETURN_PCT,
    VALID_WEALTH_BUCKETS,
)


def _days_since_iso_or_date(raw: Optional[str], now_dt: datetime) -> int:
    if not raw:
        return 0
    s = str(raw).strip()
    try:
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            dt = datetime.fromisoformat(f"{s}T00:00:00+00:00")
        else:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        return max(0, int((now_dt - dt).total_seconds() // 86400))
    except Exception:
        return 0


def compute_money_plan_performance(
    us_portfolio_summary: Dict[str, Any],
    us_holdings: Optional[List[Dict[str, Any]]],
    us_transactions: Optional[List[Dict[str, Any]]],
    enriched_accounts: List[Dict[str, Any]],
    wealth_transactions: List[Dict[str, Any]],
    wealth_aggregates: Dict[int, Dict[str, Any]],
    can_undo_wealth_tx: bool,
    fx_rate: float,
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Compute auditable cost basis, realized/unrealized P&L, winners vs. losers, and
    actual-vs-model-baseline performance across all 4 wealth buckets.
    """
    now_utc = now_dt or datetime.now(timezone.utc)
    safe_fx = fx_rate if fx_rate > 0 else 34.5

    # 1. Enrich non-US accounts with THB/native P&L metrics
    for acc in enriched_accounts:
        curr = str(acc.get("currency") or "THB").upper()
        mult = safe_fx if curr == "USD" else 1.0
        bal = float(acc.get("balance") or 0.0)
        cost = float(acc.get("cost_basis") if acc.get("cost_basis") is not None else bal)
        realized = float(acc.get("realized_pnl") or 0.0)
        yld = float(acc.get("yield_earned") or 0.0)
        unrealized = round(bal - cost, 2)
        tot_pnl = round(unrealized + realized + yld, 2)

        agg = wealth_aggregates.get(int(acc["id"])) or {}
        cum_in = float(agg.get("cumulative_in") or 0.0)
        principal_native = max(cum_in, max(0.0, cost - yld))
        ret_pct = round((tot_pnl / principal_native) * 100.0, 2) if principal_native > 0 else 0.0

        acc["cost_basis"] = round(cost, 2)
        acc["cost_basis_thb"] = round(cost * mult, 2)
        acc["unrealized_pnl"] = unrealized
        acc["unrealized_pnl_thb"] = round(unrealized * mult, 2)
        acc["realized_pnl"] = round(realized, 2)
        acc["realized_pnl_thb"] = round(realized * mult, 2)
        acc["yield_earned"] = round(yld, 2)
        acc["yield_earned_thb"] = round(yld * mult, 2)
        acc["total_pnl"] = tot_pnl
        acc["total_pnl_thb"] = round(tot_pnl * mult, 2)
        acc["principal_invested_thb"] = round(principal_native * mult, 2)
        acc["return_pct"] = ret_pct
        acc["first_tx_date"] = agg.get("first_tx_date")

    # 2. US Portfolio performance metrics in THB
    us_total_usd = float(
        us_portfolio_summary.get("total_capital_usd")
        if us_portfolio_summary.get("total_capital_usd") is not None
        else (
            float(us_portfolio_summary.get("total_market_value_usd") or 0.0)
            + float(us_portfolio_summary.get("available_cash_usd") or 0.0)
        )
    )
    us_val_thb = round(us_total_usd * safe_fx, 2)
    us_unreal_usd = float(us_portfolio_summary.get("total_unrealized_pnl_usd") or 0.0)
    us_real_usd = float(us_portfolio_summary.get("realized_pnl_usd") or 0.0)
    us_div_usd = float(us_portfolio_summary.get("dividends_usd") or 0.0)
    us_all_pnl_usd = float(
        us_portfolio_summary.get("all_time_pnl_usd")
        if us_portfolio_summary.get("all_time_pnl_usd") is not None
        else (us_unreal_usd + us_real_usd + us_div_usd)
    )
    us_net_contrib_usd = float(
        us_portfolio_summary.get("net_contributed_capital_usd")
        if us_portfolio_summary.get("net_contributed_capital_usd") is not None
        else max(0.0, us_total_usd - us_all_pnl_usd)
    )
    us_ret_pct = float(
        us_portfolio_summary.get("all_time_return_pct")
        if us_portfolio_summary.get("all_time_return_pct") is not None
        else ((us_all_pnl_usd / us_net_contrib_usd * 100.0) if us_net_contrib_usd > 0 else 0.0)
    )

    us_txs = us_transactions or []
    us_days = max(
        (_days_since_iso_or_date(t.get("created_at"), now_utc) for t in us_txs),
        default=(90 if abs(us_all_pnl_usd) > 0.01 else 0),
    )

    buckets_perf: Dict[str, Dict[str, Any]] = {}
    for b in VALID_WEALTH_BUCKETS:
        model_r = MODEL_BASELINE_RETURN_PCT[b]
        if b == "us_portfolio":
            val_thb = us_val_thb
            principal_thb = round(us_net_contrib_usd * safe_fx, 2)
            unreal_thb = round(us_unreal_usd * safe_fx, 2)
            real_thb = round(us_real_usd * safe_fx, 2)
            yield_thb = round(us_div_usd * safe_fx, 2)
            tot_pnl_thb = round(us_all_pnl_usd * safe_fx, 2)
            act_pct = round(us_ret_pct, 2)
            days_tracked = us_days
        else:
            b_accs = [a for a in enriched_accounts if a["bucket"] == b]
            val_thb = round(sum(float(a["balance_thb"]) for a in b_accs), 2)
            principal_thb = round(sum(float(a["principal_invested_thb"]) for a in b_accs), 2)
            unreal_thb = round(sum(float(a["unrealized_pnl_thb"]) for a in b_accs), 2)
            real_thb = round(sum(float(a["realized_pnl_thb"]) for a in b_accs), 2)
            yield_thb = round(sum(float(a["yield_earned_thb"]) for a in b_accs), 2)
            tot_pnl_thb = round(unreal_thb + real_thb + yield_thb, 2)
            act_pct = round((tot_pnl_thb / principal_thb) * 100.0, 2) if principal_thb > 0 else 0.0
            days_tracked = max(
                (
                    _days_since_iso_or_date(a.get("first_tx_date") or a.get("created_at"), now_utc)
                    for a in b_accs
                ),
                default=0,
            )

        if b == "cash_emergency":
            exp_sofar = round(
                ((1.0 + model_r / 100.0) ** (max(days_tracked, 30) / 365.0) - 1.0) * 100.0, 2
            ) if principal_thb > 0 else 0.0
            alpha_pct = round(act_pct - exp_sofar, 2)
            status = "safety_net"
        elif principal_thb <= 0 and val_thb <= 0:
            exp_sofar = 0.0
            alpha_pct = 0.0
            status = "empty"
        else:
            eff_days = max(days_tracked, 30)
            exp_sofar = round(((1.0 + model_r / 100.0) ** (eff_days / 365.0) - 1.0) * 100.0, 2)
            alpha_pct = round(act_pct - exp_sofar, 2)
            if days_tracked < 7 and abs(act_pct) < 1.0:
                status = "on_pace"
            elif alpha_pct >= 1.5:
                status = "outperforming"
            elif alpha_pct <= -1.5:
                status = "underperforming"
            else:
                status = "on_pace"

        buckets_perf[b] = {
            "bucket": b,
            "value_thb": val_thb,
            "principal_invested_thb": principal_thb,
            "unrealized_pnl_thb": unreal_thb,
            "realized_pnl_thb": real_thb,
            "yield_thb": yield_thb,
            "total_pnl_thb": tot_pnl_thb,
            "actual_return_pct": act_pct,
            "model_annual_return_pct": model_r,
            "expected_return_sofar_pct": exp_sofar,
            "alpha_vs_expected_pct": alpha_pct,
            "days_tracked": days_tracked,
            "status": status,
        }

    # 3. Position-level Winners & Laggards across US Stocks + Non-Cash Wealth Accounts
    positions: List[Dict[str, Any]] = []
    for h in us_holdings or []:
        pnl_usd = float(h.get("unrealized_pnl_usd") or 0.0)
        pnl_pct = float(h.get("unrealized_pnl_pct") or 0.0)
        positions.append(
            {
                "bucket": "us_portfolio",
                "name": str(h.get("ticker") or ""),
                "asset_type": str(h.get("strategy_tag") or "stock").upper(),
                "pnl_thb": round(pnl_usd * safe_fx, 2),
                "return_pct": round(pnl_pct, 2),
            }
        )
    for acc in enriched_accounts:
        if acc["bucket"] == "cash_emergency":
            continue
        if abs(float(acc["total_pnl_thb"])) >= 1.0 or float(acc["balance_thb"]) > 0:
            positions.append(
                {
                    "bucket": acc["bucket"],
                    "name": acc["name"],
                    "asset_type": acc["asset_type"],
                    "pnl_thb": float(acc["total_pnl_thb"]),
                    "return_pct": float(acc["return_pct"]),
                }
            )

    top_winners = sorted(
        [p for p in positions if p["pnl_thb"] > 0],
        key=lambda x: x["pnl_thb"],
        reverse=True,
    )[:5]
    top_laggards = sorted(
        [p for p in positions if p["pnl_thb"] < 0],
        key=lambda x: x["pnl_thb"],
    )[:5]

    # 4. Combined Closed-Trade Win/Loss Tally
    us_closed = us_portfolio_summary.get("closed_trade_stats") or {}
    w_wins = sum(int(v.get("win_count") or 0) for v in wealth_aggregates.values())
    w_losses = sum(int(v.get("loss_count") or 0) for v in wealth_aggregates.values())
    total_wins = int(us_closed.get("win_count") or 0) + w_wins
    total_losses = int(us_closed.get("loss_count") or 0) + w_losses
    total_closed = total_wins + total_losses

    total_principal_thb = round(
        sum(bp["principal_invested_thb"] for bp in buckets_perf.values()), 2
    )
    total_pnl_thb = round(sum(bp["total_pnl_thb"] for bp in buckets_perf.values()), 2)
    total_return_pct = (
        round((total_pnl_thb / total_principal_thb) * 100.0, 2)
        if total_principal_thb > 0
        else 0.0
    )

    # Enrich wealth transactions with THB equivalents for UI & AI audit trail
    enriched_w_txs: List[Dict[str, Any]] = []
    for tx in wealth_transactions:
        mult = safe_fx if str(tx.get("currency") or "THB").upper() == "USD" else 1.0
        enriched_w_txs.append(
            {
                **tx,
                "amount_thb": round(float(tx.get("amount") or 0.0) * mult, 2),
                "realized_pnl_thb": round(float(tx.get("realized_pnl") or 0.0) * mult, 2),
                "valuation_delta_thb": round(float(tx.get("valuation_delta") or 0.0) * mult, 2),
            }
        )

    return {
        "model_baselines": {
            "bucket_returns_pct": dict(MODEL_BASELINE_RETURN_PCT),
            "annual_income_growth_pct": MODEL_BASELINE_INCOME_GROWTH_PCT,
            "inflation_rate_pct": MODEL_BASELINE_INFLATION_PCT,
        },
        "total_principal_invested_thb": total_principal_thb,
        "total_investment_pnl_thb": total_pnl_thb,
        "total_actual_return_pct": total_return_pct,
        "closed_win_count": total_wins,
        "closed_loss_count": total_losses,
        "closed_win_rate_pct": round((total_wins / total_closed) * 100.0, 1)
        if total_closed > 0
        else None,
        "buckets": buckets_perf,
        "top_winners": top_winners,
        "top_laggards": top_laggards,
        "recent_wealth_transactions": enriched_w_txs,
        "can_undo_wealth_transaction": bool(can_undo_wealth_tx),
    }
