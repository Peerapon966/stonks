import asyncio
from datetime import datetime
import logging
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

import httpx

from app.database import (
    add_cfo_chat_turn,
    get_ledger_performance_stats,
    get_money_plan_profile,
    get_ytd_tax_deductible_totals,
    list_cfo_chat_messages,
    list_holdings,
    list_money_plan_digests,
    list_net_worth_snapshots,
    list_transactions,
    list_wealth_accounts,
    save_money_plan_digest,
)
from app.plugins.line_plugin import line_plugin
from app.services.ai_news import (
    OPENROUTER_BASE_URL,
    append_untrusted_market_context,
    build_multimodal_user_content,
    format_chat_history_messages,
    post_openrouter_chat_with_retry,
    prepare_chat_turn_input,
    resolve_ai_runtime,
    sanitize_chat_images,
)
from app.services.ai_prompts import build_cfo_system_prompt
from app.services.concurrency import (
    CfoReviewInProgressError,
    broadcast_event,
    get_cfo_lock,
    set_active_cfo_review,
)
from app.services.money_plan_engine import (
    assemble_money_plan_from_db,
    build_money_plan_dashboard,
    format_trading_profile_block,
    record_snapshot_from_dashboard,
)
from app.services.pipeline import get_enriched_portfolio
from app.services.thai_tax_engine import simulate_pvd_tax_tradeoff

logger = logging.getLogger(__name__)
BKK_TZ = ZoneInfo("Asia/Bangkok")


def build_cfo_context_packet(
    dashboard: Dict[str, Any],
    us_holdings: List[Dict[str, Any]],
    us_transactions: List[Dict[str, Any]] | None = None,
) -> str:
    """Serialize live Money Plan, Auditable Performance vs. Baselines, and Thai Tax/PVD math for the LLM."""
    prof = dashboard["profile"]
    summ = dashboard["summary"]
    cf = dashboard["cashflow"]
    traj = dashboard["trajectory"]
    tax = dashboard["tax"]
    alloc = dashboard["allocation"]
    perf = dashboard.get("performance") or {}
    fx_rate = float((dashboard.get("fx") or {}).get("rate") or 34.5)

    ytd_ledger = tax.get("ytd_ledger") or {}
    prof_for_tax = {
        **prof,
        "annual_rmf_thb": float(ytd_ledger.get("rmf_bought_thb") or prof.get("annual_rmf_thb") or 0.0),
        "annual_thai_esg_thb": float(
            ytd_ledger.get("thai_esg_bought_thb") or prof.get("annual_thai_esg_thb") or 0.0
        ),
    }
    alt_pvd_pct = 3.0 if float(prof["pvd_employee_pct"]) > 3.0 else 15.0
    pvd_tradeoff = simulate_pvd_tax_tradeoff(
        prof_for_tax, candidate_pvd_employee_pct=alt_pvd_pct, precomputed_baseline=tax
    )
    comp = pvd_tradeoff["comparison"]

    lines: List[str] = [
        "=== PERSONAL CFO & MONEY PLAN DOSSIER (ALL BASE FIGURES IN THB) ===",
        f"- Live FX Rate: ฿{fx_rate:.2f} per $1 USD",
        f"- Investor Age Horizon: Age {prof['current_age']} -> Target Age {prof['target_age']} ({summ['years_to_target']} years)",
        f"- North-Star Goal: ฿{summ['target_net_worth_thb']:,.0f} by Age {prof['target_age']}",
        f"- Current Total Net Worth: ฿{summ['total_net_worth_thb']:,.0f} (${summ['total_net_worth_usd']:,.2f}) — {summ['goal_progress_pct']:.2f}% of goal (Remaining gap: ฿{summ['gap_to_goal_thb']:,.0f})",
        f"- Liquidity Split: Liquid ฿{summ['liquid_net_worth_thb']:,.0f} ({summ['liquid_pct']:.1f}%) | Retirement-Locked ฿{summ['retirement_locked_thb']:,.0f}",
        f"- Emergency Fund Runway (Protected Cash Shield): {summ['runway_months']:.1f} months vs {summ['target_runway_months']:.1f} months target (Cash: ฿{summ['emergency_cash_thb']:,.0f}, Gap: ฿{summ['emergency_gap_thb']:,.0f}, Status: {summ['runway_status'].upper()})",
        f"- Stale Non-US Accounts (>30 days since check-in): {summ['stale_accounts_count']}"
        + (
            f" (oldest check-in: {summ['oldest_checkin_days']} days ago)"
            if summ.get("oldest_checkin_days") is not None
            else ""
        ),
        "",
        "=== 4 WEALTH BUCKETS & ACTUAL VS. MODEL BASELINE PACE ===",
    ]

    for row in alloc["buckets"]:
        lines.append(
            f"- {row['label']}: ฿{row['value_thb']:,.0f} ({row['current_pct']:.1f}% weight | "
            f"All-Time P&L ฿{float(row.get('total_pnl_thb') or 0.0):+,.0f} "
            f"[{float(row.get('actual_return_pct') or 0.0):+.1f}% actual vs {float(row.get('expected_return_sofar_pct') or 0.0):+.1f}% "
            f"model pace @ {row.get('model_annual_return_pct', 6.0)}%/yr, alpha {float(row.get('alpha_vs_expected_pct') or 0.0):+.1f}% -> "
            f"{str(row.get('status') or 'on_pace').upper()}] | Planned DCA ฿{row['configured_monthly_dca_thb']:,.0f}/mo)"
        )

    if us_holdings:
        top_us = sorted(us_holdings, key=lambda h: float(h.get("weight_pct") or 0.0), reverse=True)[:8]
        lines.append(
            "- US Portfolio Holdings: "
            + ", ".join(
                f"{h['ticker']} [{(h.get('strategy_tag') or 'untagged').upper()}] "
                f"{float(h.get('weight_pct') or 0.0):.1f}% (P&L {float(h.get('unrealized_pnl_pct') or 0.0):+.1f}%)"
                for h in top_us
            )
        )

    if perf:
        wr = perf.get("closed_win_rate_pct")
        wr_str = (
            f"{int(perf.get('closed_win_count') or 0)}W–{int(perf.get('closed_loss_count') or 0)}L ({wr:.0f}% win rate)"
            if wr is not None
            else "No closed exits yet"
        )
        lines.extend([
            "",
            "=== ACTUAL PERFORMANCE AUDIT, WINNERS/LOSERS & RECENT TRANSACTIONS ===",
            f"- Overall Investment Scorecard: Principal Invested ฿{float(perf.get('total_principal_invested_thb') or 0.0):,.0f} "
            f"-> Total All-Time P&L ฿{float(perf.get('total_investment_pnl_thb') or 0.0):+,.0f} "
            f"({float(perf.get('total_actual_return_pct') or 0.0):+.2f}%) | Closed Exits: {wr_str}",
        ])
        def _fmt_positions(items: List[Dict[str, Any]]) -> str:
            return ", ".join(f"{p['name']} [{p['asset_type']}] ฿{p['pnl_thb']:+,.0f} ({p['return_pct']:+.1f}%)" for p in items)

        if winners := perf.get("top_winners"):
            lines.append(f"- Top Winning Positions: {_fmt_positions(winners)}")
        if laggards := perf.get("top_laggards"):
            lines.append(f"- Lagging / Drawdown Positions: {_fmt_positions(laggards)}")

        audit_entries: List[str] = []
        for tx in (us_transactions if us_transactions is not None else list_transactions(limit=8))[:6]:
            ev = tx.get("event_type") or tx.get("side")
            if ev == "INIT":
                continue
            dt = str(tx.get("created_at") or "")[:10]
            rpnl = float(tx.get("realized_pnl_usd") or 0.0)
            rpnl_tag = f" [Realized ${rpnl:+,.2f}]" if ev == "SELL" else ""
            audit_entries.append(
                f"{dt} US {ev} {tx.get('ticker', '')} ${float(tx.get('amount_usd') or 0.0):,.2f}{rpnl_tag}"
            )
        for wtx in (perf.get("recent_wealth_transactions") or [])[:6]:
            ev = wtx.get("event_type")
            if ev == "INIT":
                continue
            dt = str(wtx.get("tx_date") or "")[:10]
            sym = "$" if str(wtx.get("currency")).upper() == "USD" else "฿"
            extra = ""
            if ev == "SELL":
                extra = f" [Realized {sym}{float(wtx.get('realized_pnl') or 0.0):+,.0f}]"
            elif ev == "VALUATION":
                extra = f" [Mark Delta {sym}{float(wtx.get('valuation_delta') or 0.0):+,.0f}]"
            audit_entries.append(
                f"{dt} {wtx.get('asset_type', '')} {ev} {wtx.get('account_name', '')} {sym}{float(wtx.get('amount') or 0.0):,.0f}{extra}"
            )
        if audit_entries:
            lines.append("- Recent Auditable Transactions: " + " | ".join(audit_entries[:10]))

    tp = dashboard.get("trading_profile") or {}
    if tp:
        lines.extend(["", format_trading_profile_block(tp)])

    milestones = dashboard.get("milestones") or []
    next_ms = next((m for m in milestones if m.get("is_next")), None)
    eta_age = traj.get("eta_age_at_current_pace")
    req_ramp = traj.get("required_annual_dca_ramp_pct")
    life_phases = prof.get("life_phases") or []
    lines.extend(
        [
            "",
            "=== REVERSE-SOLVED PATHS TO GOAL & MILESTONES ===",
            f"- Current Pace ETA for ฿{summ['target_net_worth_thb']:,.0f}: "
            + (f"Age {eta_age}" if eta_age is not None else "Beyond Age 80 at current flat pace"),
            f"- Required Annual DCA Growth Ramp (from current DCA): "
            + (f"+{req_ramp:.1f}%/yr" if req_ramp is not None else "Needs income/career phase step-ups or higher return"),
            f"- Next Reachable Milestone: "
            + (
                f"{next_ms['label']} ({next_ms['progress_pct']:.1f}% there, projected Age {next_ms['projected_age']} / {next_ms['projected_year']})"
                if next_ms
                else "Goal reached!"
            ),
        ]
    )
    if life_phases:
        ph_summary = " | ".join(
            f"Age {p['start_age']}–{p['end_age']} '{p['label']}': ฿{p['monthly_dca_thb']:,.0f}/mo DCA"
            + (f" + ฿{p['annual_bonus_thb']:,.0f}/yr bonus" if p.get("annual_bonus_thb") else "")
            for p in life_phases
        )
        lines.append(f"- Configured Life Phases: {ph_summary}")

    lines.extend(
        [
            "",
            "=== MONTHLY CASHFLOW & TRAJECTORY PROJECTION ===",
            f"- Gross Monthly Salary: ฿{cf['monthly_gross_salary_thb']:,.0f} | Annual Bonus: ฿{cf['annual_bonus_gross_thb']:,.0f} (Est. after-tax bonus: ฿{cf['annual_bonus_net_est_thb']:,.0f})",
            f"- Estimated Monthly Take-Home (after Employee PVD, SSO & prorated Tax): ฿{cf['monthly_take_home_ex_bonus_thb']:,.0f}",
            f"- Monthly Fixed Living Burn: ฿{cf['monthly_living_burn_thb']:,.0f}",
            f"- Planned Discretionary Monthly DCA: ฿{cf['total_discretionary_dca_thb']:,.0f}/mo + Auto Retirement (PVD+Employer+RMF/ESG): ฿{cf['auto_retirement_monthly_thb']:,.0f}/mo = Total Wealth Build ฿{cf['total_monthly_wealth_building_thb']:,.0f}/mo",
            f"- Unallocated Monthly Surplus/Deficit: ฿{cf['monthly_unallocated_cashflow_thb']:+,.0f}/mo | Personal Savings Rate: {cf['savings_rate_pct']:.1f}%",
            f"- Weighted Expected CAGR: {summ['blended_cagr_pct']:.2f}%/yr | Annual Income/DCA Step-Up: {traj['annual_income_growth_pct']:.1f}%/yr | Inflation Assumption: {traj['inflation_rate_pct']:.1f}%/yr",
            f"- Age {prof['target_age']} Projected Net Worth: Bear ฿{traj['projected_bear_at_target_thb']:,.0f} | Base ฿{traj['projected_base_at_target_thb']:,.0f} | Bull ฿{traj['projected_bull_at_target_thb']:,.0f} | Today's Baht (Real Base): ฿{traj['projected_real_base_at_target_thb']:,.0f}",
            f"- Trajectory Status: {'ON TRACK' if summ['on_track'] else 'GAP TO CLOSE'} (Base vs Goal: ฿{summ['projected_gap_at_target_thb']:+,.0f} | Required Discretionary DCA: ฿{cf['required_discretionary_dca_thb']:,.0f}/mo, DCA Gap: ฿{cf['monthly_dca_gap_thb']:+,.0f}/mo)",
            "",
            "=== THAI PERSONAL INCOME TAX & PVD / RMF / THAI ESG OPTIMIZER ===",
            f"- Annual Gross Income: ฿{tax['annual_gross_thb']:,.0f} | Total Deductions: ฿{tax['deductions']['total_deductions_thb']:,.0f} | Net Taxable Income: ฿{tax['net_taxable_income_thb']:,.0f}",
            f"- Estimated Annual Tax: ฿{tax['estimated_annual_tax_thb']:,.0f} (Effective Rate: {tax['effective_tax_rate_pct']:.2f}% | Current Marginal Tax Band: {tax['marginal_tax_bracket_pct']:.0f}%)",
            f"- Next Tax Cliff Headroom: "
            + (
                f"฿{tax['headroom_to_next_bracket_thb']:,.0f} before jumping to {tax['next_bracket_rate_pct']:.0f}% band (above ฿{tax['next_bracket_threshold_thb']:,.0f})"
                if tax["next_bracket_threshold_thb"] is not None
                else "Already in top 35% bracket"
            ),
            f"- Current PVD Structure: Employee {tax['pvd']['employee_pct']:.1f}% (฿{tax['pvd']['employee_annual_thb']:,.0f}/yr) + Employer Free Match {tax['pvd']['employer_pct']:.1f}% (฿{tax['pvd']['employer_annual_thb']:,.0f}/yr)",
            f"- This Year's Auditable Tax-Deductible Buys ({ytd_ledger.get('tax_year', 'YTD')}): RMF ฿{float(ytd_ledger.get('rmf_bought_thb') or 0.0):,.0f} ({int(ytd_ledger.get('rmf_tx_count') or 0)} buys) | Thai ESG ฿{float(ytd_ledger.get('thai_esg_bought_thb') or 0.0):,.0f} ({int(ytd_ledger.get('thai_esg_tx_count') or 0)} buys) | Annual Tax Saved from PVD+RMF+ESG: ฿{float(ytd_ledger.get('annual_tax_saved_from_pvd_rmf_esg_thb') or 0.0):,.0f}/yr",
            f"- Statutory Quotas Remaining: PVD+RMF Retirement Remaining ฿{tax['quotas']['remaining_retirement_quota_thb']:,.0f} (of ฿{tax['quotas']['retirement_cap_thb']:,.0f}) | Thai ESG Remaining ฿{tax['quotas']['remaining_thai_esg_quota_thb']:,.0f} (of ฿{tax['quotas']['thai_esg_cap_thb']:,.0f})",
            f"- Pre-Computed What-If ({tax['pvd']['employee_pct']:.1f}% Employee PVD vs {alt_pvd_pct:.1f}% Employee PVD, keeping {tax['pvd']['employer_pct']:.1f}% Employer Match, redirecting freed after-tax cash at {pvd_tradeoff['redirect_return_pct']}% vs PVD {pvd_tradeoff['pvd_return_pct']}%):",
            f"  • Annual Tax Delta: ฿{comp['annual_tax_delta_thb']:+,.0f}/yr (Marginal Band {comp['baseline_marginal_pct']:.0f}% -> {comp['candidate_marginal_pct']:.0f}%)",
            f"  • Freed/Absorbed Liquid Monthly Cash: ฿{comp['monthly_liquid_cash_delta_thb']:+,.0f}/mo",
            f"  • Age-{prof['target_age']} Net Wealth Delta: ฿{comp['net_wealth_delta_at_target_thb']:+,.0f}"
            + (
                f" (Higher return overtakes upfront tax in ~{comp['breakeven_years']} years)"
                if comp["breakeven_years"] is not None
                else ""
            )
            + (
                f" | Thai ESG needed to shield bracket jump: ฿{comp['thai_esg_to_stay_below_cliff_thb']:,.0f}/yr"
                if comp["crossed_higher_bracket"]
                else ""
            ),
        ]
    )
    return "\n".join(lines)


def build_chat_money_plan_context() -> str:
    """
    Fast, zero-network Money Plan summary injected into interactive Web/LINE chat
    so follow-up questions about the user's wealth goal, DCA, PVD, or Thai taxes have exact figures,
    without pestering the user about retirement during pure stock discussions.
    """
    try:
        prof = get_money_plan_profile()
        accounts = list_wealth_accounts()
        holdings = list_holdings()
        perf = get_ledger_performance_stats()
        cash_usd = float(perf.get("available_cash_usd") or 0.0)
        cost_basis_usd = sum(
            float(h.get("shares") or 0.0) * float(h.get("avg_cost_usd") or 0.0)
            for h in holdings
        )
        snaps = list_net_worth_snapshots(limit=1)
        fx_rate = float(snaps[-1]["usd_thb_rate"]) if snaps else 34.5
        approx_us_usd = max(0.0, cost_basis_usd + cash_usd)
        ytd_tax = get_ytd_tax_deductible_totals(
            tax_year=datetime.now(BKK_TZ).year, fx_rate=fx_rate
        )
        dash = build_money_plan_dashboard(
            profile=prof,
            accounts=accounts,
            us_portfolio_summary={
                "total_capital_usd": approx_us_usd,
                "holding_count": len(holdings),
            },
            fx_info={"rate": fx_rate, "updated_at": None, "source": "cached"},
            snapshots=snaps,
            ytd_tax_totals=ytd_tax,
        )
        s = dash["summary"]
        cf = dash["cashflow"]
        tx = dash["tax"]
        track_note = (
            "ON TRACK"
            if s["on_track"]
            else f"Need +฿{max(0.0, cf['monthly_dca_gap_thb']):,.0f}/mo DCA"
        )
        return (
            "=== BACKGROUND PERSONAL CFO & MONEY PLAN CONTEXT (USE ONLY WHEN RELEVANT) ===\n"
            "IMPORTANT: Only reference these Money Plan / Thai Tax / PVD figures when the user asks about their total wealth, wealth goal, savings/DCA budget, emergency fund, PVD, or Thai taxes. Do NOT nag about retirement on pure stock questions.\n"
            f"- North-Star Goal: ฿{s['target_net_worth_thb']:,.0f} by Age {prof['target_age']} (Currently Age {prof['current_age']}, {s['years_to_target']} yrs left)\n"
            f"- Approx Total Net Worth: ฿{s['total_net_worth_thb']:,.0f} ({s['goal_progress_pct']:.1f}% of goal | Liquid ฿{s['liquid_net_worth_thb']:,.0f} / Retirement-Locked ฿{s['retirement_locked_thb']:,.0f})\n"
            f"- Emergency Runway: {s['runway_months']:.1f} mo vs {s['target_runway_months']:.1f} mo target | Planned Monthly DCA: ฿{cf['total_discretionary_dca_thb']:,.0f}/mo (+ ฿{cf['auto_retirement_monthly_thb']:,.0f}/mo auto PVD/Tax)\n"
            f"- Base Age-{prof['target_age']} Projection: ฿{s['projected_base_at_target_thb']:,.0f} ({track_note})\n"
            f"- Thai Tax & PVD: Gross ฿{cf['monthly_gross_salary_thb']:,.0f}/mo + Bonus ฿{cf['annual_bonus_gross_thb']:,.0f}/yr | Employee PVD {tx['pvd']['employee_pct']}% + Employer Match {tx['pvd']['employer_pct']}% | Net Taxable ฿{tx['net_taxable_income_thb']:,.0f} ({tx['marginal_tax_bracket_pct']:.0f}% marginal band, Est. Tax ฿{tx['estimated_annual_tax_thb']:,.0f}/yr, Thai ESG quota left ฿{tx['quotas']['remaining_thai_esg_quota_thb']:,.0f})"
        )
    except Exception as exc:
        logger.debug("Optional chat Money Plan context skipped: %s", exc)
        return ""


def _build_quantitative_cfo_fallback(
    dashboard: Dict[str, Any], digest_type: str = "on_demand"
) -> str:
    prof = dashboard["profile"]
    s = dashboard["summary"]
    cf = dashboard["cashflow"]
    tx = dashboard["tax"]

    if digest_type == "weekly":
        bullets = [
            "### 🧭 Weekly Money Plan Pulse",
            f"- **Total Net Worth:** **฿{s['total_net_worth_thb']:,.0f}** (**{s['goal_progress_pct']:.1f}%** of your **฿{s['target_net_worth_thb']:,.0f}** Age-{prof['target_age']} goal · Liquid **฿{s['liquid_net_worth_thb']:,.0f}** / Locked **฿{s['retirement_locked_thb']:,.0f}**).",
            (
                f"- **Trajectory Check:** Base projection reaches **฿{s['projected_base_at_target_thb']:,.0f}** by Age {prof['target_age']} — you are **on track** at your current **฿{cf['total_monthly_wealth_building_thb']:,.0f}/mo** wealth-building pace."
                if s["on_track"]
                else f"- **Trajectory Check:** Base projection reaches **฿{s['projected_base_at_target_thb']:,.0f}** by Age {prof['target_age']} — adding **+฿{max(0.0, cf['monthly_dca_gap_thb']):,.0f}/mo** in DCA closes the gap cleanly."
            ),
            f"- **Emergency Runway:** **{s['runway_months']:.1f} months** of living burn funded vs. your **{s['target_runway_months']:.0f}-month** guardrail.",
            f"- **Allocation & Tax Pulse:** Weighted expected CAGR is **{s['blended_cagr_pct']:.1f}%/yr**; current Thai marginal tax band is **{tx['marginal_tax_bracket_pct']:.0f}%** (**{tx['pvd']['employee_pct']:.0f}% + {tx['pvd']['employer_pct']:.0f}%** PVD).",
            "- **1 Calm Move This Week:** Stick to your scheduled monthly DCA allocation and let compounding do the heavy lifting.",
        ]
        if s["stale_accounts_count"] > 0:
            bullets.append(
                f"- **Monthly Check-In Nudge:** **{s['stale_accounts_count']}** non-US account(s) haven't been updated in **{s['oldest_checkin_days']}+ days** — take 2 minutes for a quick Monthly Check-In when convenient."
            )
        return "\n".join(bullets)

    headroom_txt = (
        f"**฿{tx['headroom_to_next_bracket_thb']:,.0f}** headroom below the **{tx['next_bracket_rate_pct']:.0f}%** cliff"
        if tx["next_bracket_threshold_thb"] is not None
        else "top 35% bracket"
    )
    return "\n".join(
        [
            "### 🎯 North-Star Trajectory Verdict",
            f"- **Current Position:** **฿{s['total_net_worth_thb']:,.0f}** (**{s['goal_progress_pct']:.1f}%** toward **฿{s['target_net_worth_thb']:,.0f}** by Age {prof['target_age']}, **{s['blended_cagr_pct']:.1f}%** blended CAGR, **{cf['savings_rate_pct']:.1f}%** savings rate).",
            (
                f"- **Projection:** On track — Base curve reaches **฿{s['projected_base_at_target_thb']:,.0f}** (**+฿{s['projected_gap_at_target_thb']:,.0f}** buffer)."
                if s["on_track"]
                else f"- **Projection:** Base curve reaches **฿{s['projected_base_at_target_thb']:,.0f}** — raise discretionary DCA from **฿{cf['total_discretionary_dca_thb']:,.0f}/mo** toward **฿{cf['required_discretionary_dca_thb']:,.0f}/mo** as income grows."
            ),
            "",
            "### 🛡️ Liquidity & Emergency Runway",
            f"- **Emergency Cash:** **฿{s['emergency_cash_thb']:,.0f}** (**{s['runway_months']:.1f} mo** vs **{s['target_runway_months']:.0f} mo** target · Status: **{s['runway_status'].upper()}**).",
            f"- **Liquidity Mix:** **{s['liquid_pct']:.1f}%** Liquid (**฿{s['liquid_net_worth_thb']:,.0f}**) vs. Retirement-Locked (**฿{s['retirement_locked_thb']:,.0f}**).",
            "",
            "### 🧮 Thai Tax & PVD / RMF / Thai ESG Optimization",
            f"- **Tax Band:** Net taxable **฿{tx['net_taxable_income_thb']:,.0f}** → Est. tax **฿{tx['estimated_annual_tax_thb']:,.0f}/yr** (**{tx['marginal_tax_bracket_pct']:.0f}%** marginal band, {headroom_txt}).",
            f"- **PVD & Quotas:** Employee **{tx['pvd']['employee_pct']:.1f}%** + Employer Free Match **{tx['pvd']['employer_pct']:.1f}%** (**฿{tx['pvd']['employer_annual_thb']:,.0f}/yr** free match); remaining Thai ESG quota **฿{tx['quotas']['remaining_thai_esg_quota_thb']:,.0f}**.",
            "",
            "### 🚀 Next Month's Action Plan",
            f"- **Deploy Monthly DCA:** Invest **฿{cf['total_discretionary_dca_thb']:,.0f}/mo** following your Next Month's DCA Rebalance Guide.",
            (
                f"- **Top Up Emergency Buffer:** Direct surplus toward closing the **฿{s['emergency_gap_thb']:,.0f}** cash runway gap."
                if s["emergency_gap_thb"] > 0
                else "- **Avoid Cash Drag:** Emergency buffer is full — keep routing new surplus into higher-CAGR growth buckets."
            ),
        ]
    )


async def _call_openrouter_cfo_messages(
    messages: List[Dict[str, Any]],
    api_key: str,
    model_id: str,
    enable_reasoning: bool,
    provider_cfg: Dict[str, Any] | None = None,
    has_images: bool = False,
) -> str:
    headers = (
        provider_cfg["headers"]
        if provider_cfg is not None
        else {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://stonks.local",
            "X-Title": "Stonks Personal CFO",
        }
    )
    base_url = provider_cfg["base_url"] if provider_cfg is not None else OPENROUTER_BASE_URL
    label = f"{provider_cfg['provider_label'] if provider_cfg is not None else 'Personal'} CFO ({model_id})"
    payload: Dict[str, Any] = {"model": model_id, "messages": messages, "temperature": 0.4, "stream": False}
    if enable_reasoning:
        payload["reasoning"] = {"effort": "medium"}
    return await post_openrouter_chat_with_retry(
        payload=payload, headers=headers, timeout=httpx.Timeout(90.0, connect=15.0),
        label=label, base_url=base_url, has_images=has_images,
    )


async def _call_openrouter_cfo(
    system_prompt: str,
    user_dossier: str,
    api_key: str,
    model_id: str,
    enable_reasoning: bool,
    provider_cfg: Dict[str, Any] | None = None,
) -> str:
    return await _call_openrouter_cfo_messages(
        messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_dossier}],
        api_key=api_key, model_id=model_id, enable_reasoning=enable_reasoning, provider_cfg=provider_cfg,
    )


async def chat_with_cfo_strategist(
    user_message: str,
    channel: str = "web",
    images: List[str] | None = None,
) -> Dict[str, Any]:
    """
    Always-unlocked interactive Personal CFO & Strategy Co-Pilot chat.
    Combines live Money Plan, Thai Tax/PVD, Trading & Risk Profile, US Holdings,
    and live US/Gold/ETF market discovery into a persistent conversation.
    """
    clean_msg, valid_images, persisted_user_text = prepare_chat_turn_input(user_message, images)

    port = await get_enriched_portfolio(force_refresh=False)
    dashboard = assemble_money_plan_from_db(port)

    dossier = build_cfo_context_packet(
        dashboard=dashboard,
        us_holdings=port.get("holdings") or [],
        us_transactions=port.get("recent_transactions"),
    )

    rt = resolve_ai_runtime(app_title="Stonks Personal CFO")
    finnhub_key = (rt["settings"].get("finnhub_api_key") or "").strip()
    provider_cfg = rt["provider_cfg"]
    api_key, base_url, model_id = rt["api_key"], rt["base_url"], rt["model_id"]
    enable_reasoning = rt["enable_reasoning"]

    # Optional live market discovery + ticker lookup in parallel (saves up to 8-10s pre-LLM latency)
    low_q = clean_msg.lower()
    wants_market_ideas = any(
        kw in low_q
        for kw in (
            "stock", "etf", "gold", "gld", "swing", "trade", "trading", "aggressive",
            "diversif", "buy", "sell", "add", "trim", "rebalance", "run", "visa", "meta", "voo",
        )
    )

    async def _optional(coro_fn, timeout_s: float, label: str) -> str | None:
        try:
            return await asyncio.wait_for(coro_fn(), timeout=timeout_s)
        except Exception as exc:
            logger.debug("Optional CFO %s skipped: %s", label, exc)
            return None

    from app.services.market_discovery import build_briefing_discovery_context, build_chat_market_enrichment

    avail_cash = float((port.get("summary") or {}).get("available_cash_usd") or 0.0)
    watch_syms = [w["ticker"] for w in (port.get("watchlist") or []) if w.get("ticker")]

    disc_md, live_ticker_md = await asyncio.gather(
        _optional(
            lambda: build_briefing_discovery_context(
                enriched_holdings=port.get("holdings") or [],
                available_cash_usd=avail_cash,
                watchlist_tickers=watch_syms,
            ),
            10.0,
            "market discovery",
        )
        if wants_market_ideas
        else asyncio.sleep(0, result=None),
        _optional(
            lambda: build_chat_market_enrichment(
                user_message=clean_msg, session_system_prompt=dossier, finnhub_api_key=finnhub_key
            ),
            8.0,
            "ticker enrichment",
        )
        if clean_msg
        else asyncio.sleep(0, result=None),
    )
    market_extra_blocks = [b for b in (disc_md, live_ticker_md) if b]

    sys_prompt = build_cfo_system_prompt(
        digest_type="chat",
        investor_level=rt["investor_level"],
        user_custom_prompt=rt["custom_prompt"],
    )
    # Keep messages[0] static across turns (preserves prompt caching & prevents system-role injection)
    llm_messages: List[Dict[str, Any]] = [
        {"role": "system", "content": f"{sys_prompt}\n\n{dossier}"},
        *format_chat_history_messages(list_cfo_chat_messages(limit=16)),
    ]

    user_content = build_multimodal_user_content(
        text=clean_msg,
        images=valid_images,
        default_image_prompt="Analyze this attached image/chart in the context of my Money Plan, portfolio, and strategy.",
    )
    user_content = append_untrusted_market_context(user_content, market_extra_blocks)
    llm_messages.append({"role": "user", "content": user_content})

    if not api_key or not base_url:
        reply_text = _build_quantitative_cfo_fallback(dashboard, digest_type="on_demand")
    else:
        try:
            reply_text = await _call_openrouter_cfo_messages(
                messages=llm_messages,
                api_key=api_key,
                model_id=model_id,
                enable_reasoning=enable_reasoning,
                provider_cfg=provider_cfg,
                has_images=bool(valid_images),
            )
        except Exception as exc:
            err_msg = str(exc)
            if valid_images and "does not support image" in err_msg.lower():
                raise RuntimeError(err_msg) from exc
            logger.warning("CFO strategist chat failed, using fallback: %s", exc)
            reply_text = _build_quantitative_cfo_fallback(dashboard, digest_type="on_demand")

    turn = add_cfo_chat_turn(
        user_content=persisted_user_text,
        assistant_content=reply_text,
        channel=channel,
        user_images=valid_images,
    )
    all_messages = list_cfo_chat_messages(limit=60)
    broadcast_event(
        "cfo_chat_updated",
        {"reason": "turn_committed", "channel": channel, "messages": all_messages},
    )
    return {
        "user_message": turn["user_message"],
        "assistant_message": turn["assistant_message"],
        "messages": all_messages,
    }


async def run_money_plan_cfo_review(
    digest_type: str = "on_demand",
    send_line: bool = False,
) -> Dict[str, Any]:
    """
    Execute an AI Personal CFO Review ('on_demand' | 'line_plan' | 'weekly'),
    persist it to money_plan_digests, optionally push to LINE, and broadcast live updates.
    """
    lock = get_cfo_lock()
    if lock.locked():
        raise CfoReviewInProgressError(
            "A Personal CFO review is already running. Please wait a moment for it to finish."
        )

    async with lock:
        set_active_cfo_review(True, source=digest_type)
        try:
            port = await get_enriched_portfolio(force_refresh=False)
            dashboard = assemble_money_plan_from_db(port)

            # On scheduled weekly pulse, auto-record a weekly Net Worth snapshot
            if digest_type == "weekly":
                record_snapshot_from_dashboard(
                    dashboard,
                    snapshot_date=datetime.now(BKK_TZ).strftime("%Y-%m-%d"),
                    source="weekly_digest",
                )

            rt = resolve_ai_runtime(app_title="Stonks Personal CFO")
            provider_cfg = rt["provider_cfg"]
            api_key, base_url, configured_model = rt["api_key"], rt["base_url"], rt["model_id"]
            investor_level, custom_prompt = rt["investor_level"], rt["custom_prompt"]
            enable_reasoning = rt["enable_reasoning"]

            dossier = build_cfo_context_packet(
                dashboard=dashboard,
                us_holdings=port.get("holdings") or [],
                us_transactions=port.get("recent_transactions"),
            )
            task_prompt = (
                "Generate this week's calm 5–6 bullet Weekly Money Plan Pulse based strictly on the dossier below.\n\n"
                if digest_type == "weekly"
                else "Perform a decisive, baht-for-baht Personal CFO Plan Review based strictly on the dossier below.\n\n"
            ) + dossier

            ai_failed = False
            if not api_key or not base_url:
                markdown_out = _build_quantitative_cfo_fallback(dashboard, digest_type=digest_type)
                model_used = "quantitative-cfo-fallback"
            else:
                sys_prompt = build_cfo_system_prompt(
                    digest_type=digest_type,
                    investor_level=investor_level,
                    user_custom_prompt=custom_prompt,
                )
                try:
                    markdown_out = await _call_openrouter_cfo(
                        system_prompt=sys_prompt,
                        user_dossier=task_prompt,
                        api_key=api_key,
                        model_id=configured_model,
                        enable_reasoning=enable_reasoning,
                        provider_cfg=provider_cfg,
                    )
                    model_used = configured_model
                except Exception as exc:
                    ai_failed = True
                    logger.warning(
                        "OpenRouter CFO call failed after retries (digest_type=%s): %s",
                        digest_type,
                        exc,
                    )
                    if digest_type == "weekly":
                        return {
                            "digest": None,
                            "ai_failed": True,
                            "line_notification": {
                                "ok": False,
                                "skipped": True,
                                "reason": "ai_failed",
                            },
                            "money_plan": dashboard,
                        }
                    markdown_out = _build_quantitative_cfo_fallback(
                        dashboard, digest_type=digest_type
                    )
                    model_used = f"{configured_model} (fallback)"

            summ = dashboard["summary"]
            nw_thb = float(summ["total_net_worth_thb"])
            gp_pct = float(summ["goal_progress_pct"])
            rw_mo = float(summ["runway_months"])

            line_res: Dict[str, Any] = {"ok": False, "skipped": True}
            if send_line and not ai_failed:
                try:
                    line_res = await line_plugin.send_cfo_digest(
                        markdown_content=markdown_out,
                        total_net_worth_thb=nw_thb,
                        goal_progress_pct=gp_pct,
                        runway_months=rw_mo,
                        digest_type=digest_type,
                    )
                except Exception as line_exc:
                    logger.warning("Failed pushing CFO digest to LINE: %s", line_exc)
                    line_res = {"ok": False, "error": str(line_exc)}

            saved = save_money_plan_digest(
                digest_type=digest_type,
                total_net_worth_thb=nw_thb,
                goal_progress_pct=gp_pct,
                runway_months=rw_mo,
                markdown_content=markdown_out,
                model_used=model_used,
                sent_to_line=bool(line_res.get("ok")),
            )
            dashboard["digests"] = list_money_plan_digests(limit=10)

            if digest_type == "weekly" and not ai_failed:
                try:
                    from app.scheduler import cancel_weekly_digest_retry

                    cancel_weekly_digest_retry()
                except Exception:
                    pass

            broadcast_event(
                "money_plan_updated",
                {"reason": "cfo_digest_created", "digest_id": saved["id"], "digest_type": digest_type},
            )
            return {
                "digest": saved,
                "ai_failed": ai_failed,
                "line_notification": line_res,
                "money_plan": dashboard,
            }
        finally:
            set_active_cfo_review(False)
