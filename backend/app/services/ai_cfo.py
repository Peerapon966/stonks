from datetime import datetime
import logging
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

import httpx

from app.database import (
    get_ledger_performance_stats,
    get_money_plan_profile,
    get_settings,
    list_holdings,
    list_money_plan_digests,
    list_net_worth_snapshots,
    list_wealth_accounts,
    record_net_worth_snapshot,
    save_money_plan_digest,
)
from app.plugins.line_plugin import line_plugin
from app.services.ai_prompts import build_cfo_system_prompt
from app.services.concurrency import (
    CfoReviewInProgressError,
    broadcast_event,
    get_cfo_lock,
    set_active_cfo_review,
)
from app.services.money_plan_engine import build_money_plan_dashboard
from app.services.pipeline import get_enriched_portfolio
from app.services.thai_tax_engine import simulate_pvd_tax_tradeoff

logger = logging.getLogger(__name__)
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
BKK_TZ = ZoneInfo("Asia/Bangkok")


def build_cfo_context_packet(
    dashboard: Dict[str, Any],
    us_holdings: List[Dict[str, Any]],
) -> str:
    """Serialize live Money Plan, Trajectory, Allocation, and Thai Tax/PVD math for the LLM."""
    prof = dashboard["profile"]
    summ = dashboard["summary"]
    cf = dashboard["cashflow"]
    traj = dashboard["trajectory"]
    tax = dashboard["tax"]
    alloc = dashboard["allocation"]
    fx_rate = float((dashboard.get("fx") or {}).get("rate") or 34.5)

    alt_pvd_pct = 3.0 if float(prof["pvd_employee_pct"]) > 3.0 else 15.0
    pvd_tradeoff = simulate_pvd_tax_tradeoff(prof, candidate_pvd_employee_pct=alt_pvd_pct)
    comp = pvd_tradeoff["comparison"]

    lines: List[str] = [
        "=== PERSONAL CFO & MONEY PLAN DOSSIER (ALL BASE FIGURES IN THB) ===",
        f"- Live FX Rate: ฿{fx_rate:.2f} per $1 USD",
        f"- Investor Age Horizon: Age {prof['current_age']} -> Target Age {prof['target_age']} ({summ['years_to_target']} years)",
        f"- North-Star Goal: ฿{summ['target_net_worth_thb']:,.0f} by Age {prof['target_age']}",
        f"- Current Total Net Worth: ฿{summ['total_net_worth_thb']:,.0f} (${summ['total_net_worth_usd']:,.2f}) — {summ['goal_progress_pct']:.2f}% of goal (Remaining gap: ฿{summ['gap_to_goal_thb']:,.0f})",
        f"- Liquidity Split: Liquid ฿{summ['liquid_net_worth_thb']:,.0f} ({summ['liquid_pct']:.1f}%) | Retirement-Locked ฿{summ['retirement_locked_thb']:,.0f}",
        f"- Emergency Fund Runway (Cash Bucket Only): {summ['runway_months']:.1f} months vs {summ['target_runway_months']:.1f} months target (Cash: ฿{summ['emergency_cash_thb']:,.0f}, Gap: ฿{summ['emergency_gap_thb']:,.0f}, Status: {summ['runway_status'].upper()})",
        f"- Stale Non-US Accounts (>30 days since check-in): {summ['stale_accounts_count']}"
        + (
            f" (oldest check-in: {summ['oldest_checkin_days']} days ago)"
            if summ.get("oldest_checkin_days") is not None
            else ""
        ),
        "",
        "=== 4 WEALTH BUCKETS & ALLOCATION DRIFT ===",
    ]

    for row in alloc["buckets"]:
        b_detail = next((b for b in dashboard["buckets"] if b["id"] == row["bucket"]), {})
        exp_r = b_detail.get("expected_return_pct", 6.0)
        t_str = (
            f"Target {row['target_pct']:.1f}% (Drift {row['drift_pct']:+.1f}%)"
            if row["target_pct"] is not None
            else "No target % set"
        )
        lines.append(
            f"- {row['label']}: ฿{row['value_thb']:,.0f} ({row['current_pct']:.1f}% | {t_str} | Exp CAGR {exp_r}% | Planned DCA ฿{row['configured_monthly_dca_thb']:,.0f}/mo | Suggested Next DCA ฿{row['suggested_next_dca_thb']:,.0f}/mo)"
        )

    if us_holdings:
        top_us = sorted(
            us_holdings, key=lambda h: float(h.get("weight_pct") or 0.0), reverse=True
        )[:6]
        us_str = ", ".join(
            f"{h['ticker']} ({float(h.get('weight_pct') or 0.0):.1f}%)" for h in top_us
        )
        lines.append(f"- Top US Portfolio Holdings: {us_str}")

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
    so follow-up questions about 40M goal, DCA, PVD, or Thai taxes have exact figures,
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
        dash = build_money_plan_dashboard(
            profile=prof,
            accounts=accounts,
            us_portfolio_summary={
                "total_capital_usd": approx_us_usd,
                "holding_count": len(holdings),
            },
            fx_info={"rate": fx_rate, "updated_at": None, "source": "cached"},
            snapshots=snaps,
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
            "IMPORTANT: Only reference these Money Plan / Thai Tax / PVD figures when the user asks about their total wealth, 40M goal, savings/DCA budget, emergency fund, PVD, or Thai taxes. Do NOT nag about retirement on pure stock questions.\n"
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


async def _call_openrouter_cfo(
    system_prompt: str,
    user_dossier: str,
    api_key: str,
    model_id: str,
    enable_reasoning: bool,
) -> str:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://stonks.local",
        "X-Title": "Stonks Personal CFO",
    }
    base_payload: Dict[str, Any] = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_dossier},
        ],
        "temperature": 0.35,
        "stream": False,
    }
    if enable_reasoning:
        base_payload["reasoning"] = {"effort": "medium"}

    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
        for attempt in range(2):
            resp = await client.post(
                f"{OPENROUTER_BASE_URL}/chat/completions",
                headers=headers,
                json=base_payload,
            )
            if resp.status_code >= 400 and "reasoning" in base_payload and attempt == 0:
                base_payload.pop("reasoning", None)
                continue
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            content = (
                (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            ).strip()
            if not content:
                raise RuntimeError("Empty CFO response from OpenRouter.")
            return content
    raise RuntimeError("OpenRouter CFO request failed.")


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
            profile = get_money_plan_profile()
            accounts = list_wealth_accounts()
            snapshots = list_net_worth_snapshots(limit=180)
            dashboard = build_money_plan_dashboard(
                profile=profile,
                accounts=accounts,
                us_portfolio_summary=port.get("summary") or {},
                fx_info=port.get("fx") or {"rate": 34.5, "updated_at": None, "source": "default"},
                snapshots=snapshots,
                digests=list_money_plan_digests(limit=10),
            )

            # On scheduled weekly pulse, auto-record a weekly Net Worth snapshot
            if digest_type == "weekly":
                snap_date = datetime.now(BKK_TZ).strftime("%Y-%m-%d")
                buckets_map = {b["id"]: float(b["value_thb"]) for b in dashboard["buckets"]}
                record_net_worth_snapshot(
                    snapshot_date=snap_date,
                    usd_thb_rate=float(dashboard["fx"].get("rate") or 34.5),
                    us_portfolio_thb=buckets_map.get("us_portfolio", 0.0),
                    cash_emergency_thb=buckets_map.get("cash_emergency", 0.0),
                    thai_retirement_thb=buckets_map.get("thai_retirement", 0.0),
                    gold_crypto_thb=buckets_map.get("gold_crypto", 0.0),
                    total_net_worth_thb=float(dashboard["summary"]["total_net_worth_thb"]),
                    liquid_net_worth_thb=float(dashboard["summary"]["liquid_net_worth_thb"]),
                    retirement_locked_thb=float(dashboard["summary"]["retirement_locked_thb"]),
                    source="weekly_digest",
                )
                dashboard["snapshots"] = list_net_worth_snapshots(limit=180)

            settings = get_settings()
            api_key = (settings.get("openrouter_api_key") or "").strip()
            configured_model = (
                settings.get("ai_flagship_model") or "anthropic/claude-opus-4.6"
            ).strip()
            investor_level = (settings.get("investor_level") or "beginner").strip().lower()
            custom_prompt = (settings.get("custom_advisor_prompt") or "").strip()
            enable_reasoning = bool(settings.get("enable_reasoning", True))

            dossier = build_cfo_context_packet(
                dashboard=dashboard,
                us_holdings=port.get("holdings") or [],
            )
            task_prompt = (
                "Generate this week's calm 5–6 bullet Weekly Money Plan Pulse based strictly on the dossier below.\n\n"
                if digest_type == "weekly"
                else "Perform a decisive, baht-for-baht Personal CFO Plan Review based strictly on the dossier below.\n\n"
            ) + dossier

            if not api_key:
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
                    )
                    model_used = configured_model
                except Exception as exc:
                    logger.warning("OpenRouter CFO call failed, using quantitative fallback: %s", exc)
                    markdown_out = _build_quantitative_cfo_fallback(
                        dashboard, digest_type=digest_type
                    )
                    model_used = f"{configured_model} (fallback)"

            line_res: Dict[str, Any] = {"ok": False, "skipped": True}
            if send_line:
                try:
                    line_res = await line_plugin.send_cfo_digest(
                        markdown_content=markdown_out,
                        total_net_worth_thb=float(dashboard["summary"]["total_net_worth_thb"]),
                        goal_progress_pct=float(dashboard["summary"]["goal_progress_pct"]),
                        runway_months=float(dashboard["summary"]["runway_months"]),
                        digest_type=digest_type,
                    )
                except Exception as line_exc:
                    logger.warning("Failed pushing CFO digest to LINE: %s", line_exc)
                    line_res = {"ok": False, "error": str(line_exc)}

            saved = save_money_plan_digest(
                digest_type=digest_type,
                total_net_worth_thb=float(dashboard["summary"]["total_net_worth_thb"]),
                goal_progress_pct=float(dashboard["summary"]["goal_progress_pct"]),
                runway_months=float(dashboard["summary"]["runway_months"]),
                markdown_content=markdown_out,
                model_used=model_used,
                sent_to_line=bool(line_res.get("ok")),
            )
            dashboard["digests"] = list_money_plan_digests(limit=10)

            broadcast_event(
                "money_plan_updated",
                {"reason": "cfo_digest_created", "digest_id": saved["id"], "digest_type": digest_type},
            )
            return {
                "digest": saved,
                "line_notification": line_res,
                "money_plan": dashboard,
            }
        finally:
            set_active_cfo_review(False)
