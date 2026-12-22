import asyncio, logging
from datetime import datetime
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

import httpx

from app.database import (
    add_cfo_chat_turn, get_ledger_performance_stats, get_money_plan_profile,
    get_ytd_tax_deductible_totals, list_cfo_chat_messages, list_holdings,
    list_money_plan_digests, list_net_worth_snapshots, list_transactions,
    list_wealth_accounts, save_money_plan_digest,
)
from app.plugins.line_plugin import line_plugin
from app.services.ai_news import (
    append_untrusted_market_context, build_multimodal_user_content,
    format_chat_history_messages, post_openrouter_chat_with_retry,
    prepare_chat_turn_input, resolve_ai_runtime,
)
from app.services.ai_prompts import build_cfo_system_prompt
from app.services.concurrency import CfoReviewInProgressError, broadcast_event, get_cfo_lock, set_active_cfo_review
from app.services.money_plan_engine import (
    assemble_money_plan_from_db, build_money_plan_dashboard,
    format_trading_profile_block, record_snapshot_from_dashboard,
)
from app.services.pipeline import get_enriched_portfolio
from app.services.thai_tax_engine import simulate_pvd_tax_tradeoff

logger = logging.getLogger(__name__)
BKK_TZ = ZoneInfo("Asia/Bangkok")


def _core_plan_lines(dash: Dict[str, Any]) -> List[str]:
    p, s, cf, tx = dash["profile"], dash["summary"], dash["cashflow"], dash["tax"]
    return [
        f"- Horizon & Goal: Age {p['current_age']} -> Age {p['target_age']} ({s['years_to_target']}y) | North-Star ฿{s['target_net_worth_thb']:,.0f} by Age {p['target_age']}",
        f"- Net Worth: ฿{s['total_net_worth_thb']:,.0f} (${s['total_net_worth_usd']:,.2f}, {s['goal_progress_pct']:.2f}% of goal, Gap ฿{s['gap_to_goal_thb']:,.0f}) | Liquid ฿{s['liquid_net_worth_thb']:,.0f} ({s['liquid_pct']:.1f}%) / Locked ฿{s['retirement_locked_thb']:,.0f}",
        f"- Emergency Runway: {s['runway_months']:.1f} mo vs {s['target_runway_months']:.1f} mo target (Cash ฿{s['emergency_cash_thb']:,.0f}, Gap ฿{s['emergency_gap_thb']:,.0f}, {s['runway_status'].upper()})",
        f"- Monthly Cashflow: Gross ฿{cf['monthly_gross_salary_thb']:,.0f} + Bonus ฿{cf['annual_bonus_gross_thb']:,.0f}/yr | Take-Home ฿{cf['monthly_take_home_ex_bonus_thb']:,.0f} | Burn ฿{cf['monthly_living_burn_thb']:,.0f} | DCA ฿{cf['total_discretionary_dca_thb']:,.0f} + Auto Ret ฿{cf['auto_retirement_monthly_thb']:,.0f} = ฿{cf['total_monthly_wealth_building_thb']:,.0f}/mo | Surplus ฿{cf['monthly_unallocated_cashflow_thb']:+,.0f} | Savings {cf['savings_rate_pct']:.1f}%",
        f"- Thai Tax & PVD: Gross ฿{tx['annual_gross_thb']:,.0f} | Deductions ฿{tx['deductions']['total_deductions_thb']:,.0f} | Taxable ฿{tx['net_taxable_income_thb']:,.0f} | Tax ฿{tx['estimated_annual_tax_thb']:,.0f}/yr (Eff {tx['effective_tax_rate_pct']:.2f}%, Marginal {tx['marginal_tax_bracket_pct']:.0f}%) | Employee PVD {tx['pvd']['employee_pct']:.1f}% + Employer Match {tx['pvd']['employer_pct']:.1f}% | Quotas Left: Ret ฿{tx['quotas']['remaining_retirement_quota_thb']:,.0f}, ESG ฿{tx['quotas']['remaining_thai_esg_quota_thb']:,.0f}",
    ]


def build_cfo_context_packet(dashboard: Dict[str, Any], us_holdings: List[Dict[str, Any]], us_transactions: List[Dict[str, Any]] | None = None) -> str:
    p, s, cf, traj, tax, perf = dashboard["profile"], dashboard["summary"], dashboard["cashflow"], dashboard["trajectory"], dashboard["tax"], dashboard.get("performance") or {}
    fx_rate = float((dashboard.get("fx") or {}).get("rate") or 34.5)
    ytd = tax.get("ytd_ledger") or {}
    alt_pvd = 3.0 if float(p["pvd_employee_pct"]) > 3.0 else 15.0
    pvd_whatif = simulate_pvd_tax_tradeoff({**p, "annual_rmf_thb": float(ytd.get("rmf_bought_thb") or p.get("annual_rmf_thb") or 0.0), "annual_thai_esg_thb": float(ytd.get("thai_esg_bought_thb") or p.get("annual_thai_esg_thb") or 0.0)}, candidate_pvd_employee_pct=alt_pvd, precomputed_baseline=tax)
    comp = pvd_whatif["comparison"]

    lines = [
        "=== PERSONAL CFO & MONEY PLAN DOSSIER (THB BASE) ===",
        f"- Live FX: ฿{fx_rate:.2f}/$ | Stale Non-US Accounts (>30d): {s['stale_accounts_count']}" + (f" (oldest {s['oldest_checkin_days']}d)" if s.get("oldest_checkin_days") is not None else ""),
        *_core_plan_lines(dashboard),
        "", "=== 4 WEALTH BUCKETS & ACTUAL VS. MODEL PACE ===",
    ]
    for r in dashboard["allocation"]["buckets"]:
        lines.append(
            f"- {r['label']}: ฿{r['value_thb']:,.0f} ({r['current_pct']:.1f}% | P&L ฿{float(r.get('total_pnl_thb') or 0):+,.0f} "
            f"[{float(r.get('actual_return_pct') or 0):+.1f}% vs {float(r.get('expected_return_sofar_pct') or 0):+.1f}% @ {r.get('model_annual_return_pct', 6.0)}%/yr, "
            f"alpha {float(r.get('alpha_vs_expected_pct') or 0):+.1f}% -> {str(r.get('status') or 'on_pace').upper()}] | DCA ฿{r['configured_monthly_dca_thb']:,.0f}/mo)"
        )
    if us_holdings:
        top = sorted(us_holdings, key=lambda h: float(h.get("weight_pct") or 0.0), reverse=True)[:8]
        lines.append("- US Holdings: " + ", ".join(f"{h['ticker']} [{(h.get('strategy_tag') or 'untagged').upper()}] {float(h.get('weight_pct') or 0):.1f}% ({float(h.get('unrealized_pnl_pct') or 0):+.1f}%)" for h in top))

    if perf:
        wr = perf.get("closed_win_rate_pct")
        wr_s = f"{int(perf.get('closed_win_count') or 0)}W–{int(perf.get('closed_loss_count') or 0)}L ({wr:.0f}%)" if wr is not None else "No closed exits"
        lines.extend(["", "=== ACTUAL PERFORMANCE AUDIT, WINNERS/LOSERS & RECENT TRANSACTIONS ===", f"- Scorecard: Invested ฿{float(perf.get('total_principal_invested_thb') or 0):,.0f} -> All-Time P&L ฿{float(perf.get('total_investment_pnl_thb') or 0):+,.0f} ({float(perf.get('total_actual_return_pct') or 0):+.2f}%) | Exits: {wr_s}"])
        fmt_pos = lambda items: ", ".join(f"{x['name']} [{x['asset_type']}] ฿{x['pnl_thb']:+,.0f} ({x['return_pct']:+.1f}%)" for x in items)  # noqa: E731
        if w := perf.get("top_winners"): lines.append(f"- Top Winners: {fmt_pos(w)}")
        if l := perf.get("top_laggards"): lines.append(f"- Laggards: {fmt_pos(l)}")
        audits = []
        for tx in (us_transactions if us_transactions is not None else list_transactions(limit=8))[:6]:
            if (ev := tx.get("event_type") or tx.get("side")) == "INIT": continue
            rp = f" [Realized ${float(tx.get('realized_pnl_usd') or 0):+,.2f}]" if ev == "SELL" else ""
            audits.append(f"{str(tx.get('created_at') or '')[:10]} US {ev} {tx.get('ticker', '')} ${float(tx.get('amount_usd') or 0):,.2f}{rp}")
        for wtx in (perf.get("recent_wealth_transactions") or [])[:6]:
            if (ev := wtx.get("event_type")) == "INIT": continue
            sym = "$" if str(wtx.get("currency")).upper() == "USD" else "฿"
            ex = f" [Realized {sym}{float(wtx.get('realized_pnl') or 0):+,.0f}]" if ev == "SELL" else (f" [Mark {sym}{float(wtx.get('valuation_delta') or 0):+,.0f}]" if ev == "VALUATION" else "")
            audits.append(f"{str(wtx.get('tx_date') or '')[:10]} {wtx.get('asset_type', '')} {ev} {wtx.get('account_name', '')} {sym}{float(wtx.get('amount') or 0):,.0f}{ex}")
        if audits: lines.append("- Recent Auditable Transactions: " + " | ".join(audits[:10]))

    if tp := dashboard.get("trading_profile"): lines.extend(["", format_trading_profile_block(tp)])
    next_ms = next((m for m in (dashboard.get("milestones") or []) if m.get("is_next")), None)
    eta, ramp = traj.get("eta_age_at_current_pace"), traj.get("required_annual_dca_ramp_pct")
    ms_txt = f"{next_ms['label']} ({next_ms['progress_pct']:.1f}%, Age {next_ms['projected_age']}/{next_ms['projected_year']})" if next_ms else "Goal reached!"
    cliff_txt = f"฿{tax['headroom_to_next_bracket_thb']:,.0f} below {tax['next_bracket_rate_pct']:.0f}% band (>฿{tax['next_bracket_threshold_thb']:,.0f})" if tax["next_bracket_threshold_thb"] is not None else "Top 35% bracket"
    lines.extend([
        "", "=== TRAJECTORY, MILESTONES & TAX WHAT-IF ===",
        f"- Blended CAGR: {s['blended_cagr_pct']:.2f}%/yr | Step-Up: {traj['annual_income_growth_pct']:.1f}%/yr | Inflation: {traj['inflation_rate_pct']:.1f}%/yr",
        f"- Age {p['target_age']} Projection: Bear ฿{traj['projected_bear_at_target_thb']:,.0f} | Base ฿{traj['projected_base_at_target_thb']:,.0f} | Bull ฿{traj['projected_bull_at_target_thb']:,.0f} | Real Base ฿{traj['projected_real_base_at_target_thb']:,.0f}",
        f"- Status: {'ON TRACK' if s['on_track'] else 'GAP TO CLOSE'} (Base vs Goal ฿{s['projected_gap_at_target_thb']:+,.0f} | Req DCA ฿{cf['required_discretionary_dca_thb']:,.0f}/mo, Gap ฿{cf['monthly_dca_gap_thb']:+,.0f}/mo | ETA: {f'Age {eta}' if eta is not None else 'Beyond Age 80'} | Req Ramp: {f'+{ramp:.1f}%/yr' if ramp is not None else 'Needs phase step-up'})",
        f"- Next Milestone: {ms_txt}",
        f"- Next Tax Cliff: {cliff_txt}",
        f"- This Year's Auditable Tax-Deductible Buys ({ytd.get('tax_year', 'YTD')}): RMF ฿{float(ytd.get('rmf_bought_thb') or 0):,.0f} ({int(ytd.get('rmf_tx_count') or 0)}x) | Thai ESG ฿{float(ytd.get('thai_esg_bought_thb') or 0):,.0f} ({int(ytd.get('thai_esg_tx_count') or 0)}x) | Tax Saved ฿{float(ytd.get('annual_tax_saved_from_pvd_rmf_esg_thb') or 0):,.0f}/yr",
        f"- Pre-Computed What-If ({tax['pvd']['employee_pct']:.1f}% Employee PVD vs {alt_pvd:.1f}% Employee PVD @ {pvd_whatif['redirect_return_pct']}% vs {pvd_whatif['pvd_return_pct']}%): Tax {comp['annual_tax_delta_thb']:+,.0f}/yr ({comp['baseline_marginal_pct']:.0f}%->{comp['candidate_marginal_pct']:.0f}%) | Liquid Cash ฿{comp['monthly_liquid_cash_delta_thb']:+,.0f}/mo | Age-{p['target_age']} Wealth ฿{comp['net_wealth_delta_at_target_thb']:+,.0f}"
        + (f" (BE ~{comp['breakeven_years']}y)" if comp["breakeven_years"] is not None else "")
        + (f" | ESG Cliff Shield ฿{comp['thai_esg_to_stay_below_cliff_thb']:,.0f}/yr" if comp["crossed_higher_bracket"] else ""),
    ])
    if lp := p.get("life_phases"):
        lines.append("- Life Phases: " + " | ".join(f"Age {x['start_age']}–{x['end_age']} '{x['label']}': ฿{x['monthly_dca_thb']:,.0f}/mo" + (f" +฿{x['annual_bonus_thb']:,.0f}/yr" if x.get("annual_bonus_thb") else "") for x in lp))
    return "\n".join(lines)


def build_chat_money_plan_context() -> str:
    try:
        prof, accounts, holdings, perf, snaps = get_money_plan_profile(), list_wealth_accounts(), list_holdings(), get_ledger_performance_stats(), list_net_worth_snapshots(limit=1)
        fx = float(snaps[-1]["usd_thb_rate"]) if snaps else 34.5
        approx_us = max(0.0, sum(float(h.get("shares") or 0) * float(h.get("avg_cost_usd") or 0) for h in holdings) + float(perf.get("available_cash_usd") or 0))
        dash = build_money_plan_dashboard(
            profile=prof, accounts=accounts, us_portfolio_summary={"total_capital_usd": approx_us, "holding_count": len(holdings)},
            fx_info={"rate": fx, "updated_at": None, "source": "cached"}, snapshots=snaps,
            ytd_tax_totals=get_ytd_tax_deductible_totals(tax_year=datetime.now(BKK_TZ).year, fx_rate=fx),
        )
        s, cf = dash["summary"], dash["cashflow"]
        gap_txt = f"Need +฿{max(0.0, cf['monthly_dca_gap_thb']):,.0f}/mo DCA"
        return "\n".join([
            "=== BACKGROUND PERSONAL CFO & MONEY PLAN CONTEXT (USE ONLY WHEN RELEVANT) ===",
            "IMPORTANT: Only cite these figures when asked about total wealth, goal, DCA, emergency fund, PVD, or Thai taxes. Do NOT nag about retirement on pure stock questions.",
            *_core_plan_lines(dash),
            f"- Base Age-{prof['target_age']} Projection: ฿{s['projected_base_at_target_thb']:,.0f} ({'ON TRACK' if s['on_track'] else gap_txt})",
        ])
    except Exception as exc:
        logger.debug("Optional chat Money Plan context skipped: %s", exc)
        return ""


def _build_quantitative_cfo_fallback(dashboard: Dict[str, Any], digest_type: str = "on_demand") -> str:
    p, s, cf, tx = dashboard["profile"], dashboard["summary"], dashboard["cashflow"], dashboard["tax"]
    proj_line = f"Base projection reaches **฿{s['projected_base_at_target_thb']:,.0f}** by Age {p['target_age']} — " + ("**on track**." if s["on_track"] else f"adding **+฿{max(0.0, cf['monthly_dca_gap_thb']):,.0f}/mo** DCA closes the gap.")
    if digest_type == "weekly":
        out = [
            "### 🧭 Weekly Money Plan Pulse",
            f"- **Total Net Worth:** **฿{s['total_net_worth_thb']:,.0f}** (**{s['goal_progress_pct']:.1f}%** of **฿{s['target_net_worth_thb']:,.0f}** Age-{p['target_age']} goal · Liquid **฿{s['liquid_net_worth_thb']:,.0f}** / Locked **฿{s['retirement_locked_thb']:,.0f}**).",
            f"- **Trajectory Check:** {proj_line}",
            f"- **Emergency Runway:** **{s['runway_months']:.1f} mo** vs. **{s['target_runway_months']:.0f}-mo** guardrail.",
            f"- **Allocation & Tax Pulse:** Blended CAGR **{s['blended_cagr_pct']:.1f}%/yr**; Thai marginal band **{tx['marginal_tax_bracket_pct']:.0f}%** (**{tx['pvd']['employee_pct']:.0f}% + {tx['pvd']['employer_pct']:.0f}%** PVD).",
            "- **1 Calm Move This Week:** Stick to your scheduled monthly DCA and let compounding work.",
        ]
        if s["stale_accounts_count"] > 0:
            out.append(f"- **Monthly Check-In Nudge:** **{s['stale_accounts_count']}** non-US account(s) haven't been updated in **{s['oldest_checkin_days']}+ days**.")
        return "\n".join(out)

    headroom = f"**฿{tx['headroom_to_next_bracket_thb']:,.0f}** below **{tx['next_bracket_rate_pct']:.0f}%** cliff" if tx["next_bracket_threshold_thb"] is not None else "top 35% bracket"
    return "\n".join([
        "### 🎯 North-Star Trajectory Verdict",
        f"- **Current Position:** **฿{s['total_net_worth_thb']:,.0f}** (**{s['goal_progress_pct']:.1f}%** toward **฿{s['target_net_worth_thb']:,.0f}** by Age {p['target_age']}, **{s['blended_cagr_pct']:.1f}%** CAGR, **{cf['savings_rate_pct']:.1f}%** savings rate).",
        f"- **Projection:** {proj_line}", "",
        "### 🛡️ Liquidity & Emergency Runway",
        f"- **Emergency Cash:** **฿{s['emergency_cash_thb']:,.0f}** (**{s['runway_months']:.1f} mo** vs **{s['target_runway_months']:.0f} mo** · **{s['runway_status'].upper()}**).",
        f"- **Liquidity Mix:** **{s['liquid_pct']:.1f}%** Liquid (**฿{s['liquid_net_worth_thb']:,.0f}**) vs. Locked (**฿{s['retirement_locked_thb']:,.0f}**).", "",
        "### 🧮 Thai Tax & PVD / RMF / Thai ESG Optimization",
        f"- **Tax Band:** Net taxable **฿{tx['net_taxable_income_thb']:,.0f}** → Tax **฿{tx['estimated_annual_tax_thb']:,.0f}/yr** (**{tx['marginal_tax_bracket_pct']:.0f}%** marginal, {headroom}).",
        f"- **PVD & Quotas:** Employee **{tx['pvd']['employee_pct']:.1f}%** + Match **{tx['pvd']['employer_pct']:.1f}%** (**฿{tx['pvd']['employer_annual_thb']:,.0f}/yr** free); Thai ESG left **฿{tx['quotas']['remaining_thai_esg_quota_thb']:,.0f}**.", "",
        "### 🚀 Next Month's Action Plan",
        f"- **Deploy Monthly DCA:** Invest **฿{cf['total_discretionary_dca_thb']:,.0f}/mo** following your DCA Rebalance Guide.",
        f"- **Emergency Buffer:** {('Direct surplus to close the **฿' + format(s['emergency_gap_thb'], ',.0f') + '** runway gap.') if s['emergency_gap_thb'] > 0 else 'Buffer is full — route new surplus into growth buckets.'}",
    ])


async def _call_cfo_llm(rt: Dict[str, Any], messages: List[Dict[str, Any]], *, has_images: bool = False) -> str:
    payload: Dict[str, Any] = {"model": rt["model_id"], "messages": messages, "temperature": 0.4, "stream": False}
    if rt["enable_reasoning"]: payload["reasoning"] = {"effort": "medium"}
    return await post_openrouter_chat_with_retry(payload=payload, headers=rt["headers"], timeout=httpx.Timeout(90.0, connect=15.0), label=f"{rt['provider_label']} CFO ({rt['model_id']})", base_url=rt["base_url"], has_images=has_images)


async def chat_with_cfo_strategist(user_message: str, channel: str = "web", images: List[str] | None = None) -> Dict[str, Any]:
    clean_msg, valid_imgs, persisted_text = prepare_chat_turn_input(user_message, images)
    port = await get_enriched_portfolio(force_refresh=False)
    dashboard = assemble_money_plan_from_db(port)
    dossier = build_cfo_context_packet(dashboard, port.get("holdings") or [], port.get("recent_transactions"))
    rt = resolve_ai_runtime(app_title="Stonks Personal CFO")
    finnhub_key = (rt["settings"].get("finnhub_api_key") or "").strip()

    low_q = clean_msg.lower()
    wants_ideas = any(kw in low_q for kw in ("stock", "etf", "gold", "gld", "swing", "trade", "trading", "aggressive", "diversif", "buy", "sell", "add", "trim", "rebalance", "run", "visa", "meta", "voo"))
    async def _opt(coro_fn, timeout_s: float) -> str | None:
        try: return await asyncio.wait_for(coro_fn(), timeout=timeout_s)
        except Exception: return None

    from app.services.market_discovery import build_briefing_discovery_context, build_chat_market_enrichment
    avail_cash = float((port.get("summary") or {}).get("available_cash_usd") or 0.0)
    watch_syms = [w["ticker"] for w in (port.get("watchlist") or []) if w.get("ticker")]
    disc_md, live_md = await asyncio.gather(
        _opt(lambda: build_briefing_discovery_context(port.get("holdings") or [], avail_cash, watch_syms), 10.0) if wants_ideas else asyncio.sleep(0, result=None),
        _opt(lambda: build_chat_market_enrichment(clean_msg, dossier, finnhub_key), 8.0) if clean_msg else asyncio.sleep(0, result=None),
    )

    sys_prompt = build_cfo_system_prompt("chat", rt["investor_level"], rt["custom_prompt"])
    user_content = append_untrusted_market_context(
        build_multimodal_user_content(clean_msg, valid_imgs, "Analyze this attached image/chart in the context of my Money Plan, portfolio, and strategy."),
        [b for b in (disc_md, live_md) if b],
    )
    llm_msgs = [{"role": "system", "content": f"{sys_prompt}\n\n{dossier}"}, *format_chat_history_messages(list_cfo_chat_messages(limit=16)), {"role": "user", "content": user_content}]

    if not rt["api_key"] or not rt["base_url"]:
        reply_text = _build_quantitative_cfo_fallback(dashboard, "on_demand")
    else:
        try:
            reply_text = await _call_cfo_llm(rt, llm_msgs, has_images=bool(valid_imgs))
        except Exception as exc:
            if valid_imgs and "does not support image" in str(exc).lower(): raise RuntimeError(str(exc)) from exc
            logger.warning("CFO strategist chat failed, using fallback: %s", exc)
            reply_text = _build_quantitative_cfo_fallback(dashboard, "on_demand")

    turn = add_cfo_chat_turn(persisted_text, reply_text, channel, valid_imgs)
    all_messages = list_cfo_chat_messages(limit=60)
    broadcast_event("cfo_chat_updated", {"reason": "turn_committed", "channel": channel, "messages": all_messages})
    return {"user_message": turn["user_message"], "assistant_message": turn["assistant_message"], "messages": all_messages}


async def run_money_plan_cfo_review(digest_type: str = "on_demand", send_line: bool = False) -> Dict[str, Any]:
    lock = get_cfo_lock()
    if lock.locked(): raise CfoReviewInProgressError("A Personal CFO review is already running. Please wait a moment for it to finish.")
    async with lock:
        set_active_cfo_review(True, source=digest_type)
        try:
            port = await get_enriched_portfolio(force_refresh=False)
            dashboard = assemble_money_plan_from_db(port)
            if digest_type == "weekly":
                record_snapshot_from_dashboard(dashboard, snapshot_date=datetime.now(BKK_TZ).strftime("%Y-%m-%d"), source="weekly_digest")

            rt = resolve_ai_runtime(app_title="Stonks Personal CFO")
            dossier = build_cfo_context_packet(dashboard, port.get("holdings") or [], port.get("recent_transactions"))
            task_prompt = ("Generate this week's calm 5–6 bullet Weekly Money Plan Pulse based strictly on the dossier below.\n\n" if digest_type == "weekly" else "Perform a decisive, baht-for-baht Personal CFO Plan Review based strictly on the dossier below.\n\n") + dossier

            ai_failed = False
            if not rt["api_key"] or not rt["base_url"]:
                markdown_out, model_used = _build_quantitative_cfo_fallback(dashboard, digest_type), "quantitative-cfo-fallback"
            else:
                try:
                    sys_p = build_cfo_system_prompt(digest_type, rt["investor_level"], rt["custom_prompt"])
                    markdown_out = await _call_cfo_llm(rt, [{"role": "system", "content": sys_p}, {"role": "user", "content": task_prompt}])
                    model_used = rt["model_id"]
                except Exception as exc:
                    ai_failed = True
                    logger.warning("CFO call failed after retries (digest_type=%s): %s", digest_type, exc)
                    if digest_type == "weekly":
                        return {"digest": None, "ai_failed": True, "line_notification": {"ok": False, "skipped": True, "reason": "ai_failed"}, "money_plan": dashboard}
                    markdown_out, model_used = _build_quantitative_cfo_fallback(dashboard, digest_type), f"{rt['model_id']} (fallback)"

            s = dashboard["summary"]
            nw, gp, rw = float(s["total_net_worth_thb"]), float(s["goal_progress_pct"]), float(s["runway_months"])
            line_res: Dict[str, Any] = {"ok": False, "skipped": True}
            if send_line and not ai_failed:
                try: line_res = await line_plugin.send_cfo_digest(markdown_out, nw, gp, rw, digest_type)
                except Exception as exc:
                    logger.warning("Failed pushing CFO digest to LINE: %s", exc)
                    line_res = {"ok": False, "error": str(exc)}

            saved = save_money_plan_digest(digest_type, nw, gp, rw, markdown_out, model_used, bool(line_res.get("ok")))
            dashboard["digests"] = list_money_plan_digests(limit=10)
            if digest_type == "weekly" and not ai_failed:
                try:
                    from app.scheduler import cancel_weekly_digest_retry
                    cancel_weekly_digest_retry()
                except Exception: pass
            broadcast_event("money_plan_updated", {"reason": "cfo_digest_created", "digest_id": saved["id"], "digest_type": digest_type})
            return {"digest": saved, "ai_failed": ai_failed, "line_notification": line_res, "money_plan": dashboard}
        finally:
            set_active_cfo_review(False)
