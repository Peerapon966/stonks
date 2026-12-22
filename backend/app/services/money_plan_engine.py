from datetime import datetime, timezone
import math
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from app.db.constants import MODEL_BASELINE_INCOME_GROWTH_PCT, MODEL_BASELINE_INFLATION_PCT, MODEL_BASELINE_RETURN_PCT, VALID_WEALTH_BUCKETS
from app.services.money_plan_performance import compute_money_plan_performance, days_since_iso, us_total_capital_usd
from app.services.thai_tax_engine import annual_compounding_factors, calculate_thai_tax_from_profile

STALE_CHECKIN_DAYS = 30
BUCKET_DISPLAY_META: Dict[str, Dict[str, Any]] = {
    bid: {"id": bid, "label": lbl, "short_label": short, "description": desc, "is_auto": is_auto, "default_liquid": liq}
    for bid, lbl, short, desc, is_auto, liq in (
        ("us_portfolio", "US Portfolio", "US Stocks", "Auto-synced live from Stonks US holdings & brokerage cash", True, True),
        ("cash_emergency", "Cash & Emergency Fund", "Cash", "THB savings, FCD, high-yield & money market accounts", False, True),
        ("thai_retirement", "Thai Tax-Advantaged & Retirement", "PVD / RMF / ESG", "PVD, RMF, SSF & Thai ESG retirement funds", False, False),
        ("gold_crypto", "Gold & Crypto / Alternatives", "Gold & Crypto", "Physical/digital gold, crypto & alternative stores of value", False, True),
    )
}


def _precompute_annual_factors(annual_returns_pct: Dict[str, float], inflation_pct: float = 0.0, rate_shift_pct: float = 0.0) -> Dict[str, Tuple[float, float]]:
    return {b: annual_compounding_factors(max(0.0 if b == "cash_emergency" else -15.0, float(annual_returns_pct.get(b, 6.0)) + float(rate_shift_pct)), inflation_pct) for b in VALID_WEALTH_BUCKETS}


def _simulate_multi_bucket_path(
    start_balances: Dict[str, float], monthly_inflows: Dict[str, float], annual_returns_pct: Dict[str, float],
    annual_bonus_net_thb: float, bonus_weights: Dict[str, float], annual_growth_pct: float, years: int,
    inflation_pct: float = 0.0, rate_shift_pct: float = 0.0, current_age: int = 28,
    life_phases: Optional[List[Dict[str, Any]]] = None, auto_retirement_monthly_thb: float = 0.0,
) -> List[Dict[str, float]]:
    balances = {b: max(0.0, float(start_balances.get(b, 0.0))) for b in VALID_WEALTH_BUCKETS}
    infl, g_y = max(0.0, float(inflation_pct)) / 100.0, float(annual_growth_pct) / 100.0
    factors = _precompute_annual_factors(annual_returns_pct, inflation_pct, rate_shift_pct)
    step_mult, infl_mult = (((1.0 + g_y) / (1.0 + infl)) if infl > 0 else (1.0 + g_y)), ((1.0 + infl) if infl > 0 else 1.0)
    bw = {b: float(bonus_weights.get(b, 0.0)) for b in VALID_WEALTH_BUCKETS}
    base_in = {b: max(0.0, float(monthly_inflows.get(b, 0.0))) for b in VALID_WEALTH_BUCKETS}
    auto_ret = max(0.0, float(auto_retirement_monthly_thb))
    points = [{"year_offset": 0, "total_thb": round(sum(balances.values()), 2), **{b: round(balances[b], 2) for b in VALID_WEALTH_BUCKETS}}]
    step_f = real_def = 1.0

    for yr in range(1, years + 1):
        age = current_age + yr - 1
        phase = next((ph for ph in (life_phases or []) if int(ph.get("start_age", 0)) <= age <= int(ph.get("end_age", 0))), None)
        if phase is not None:
            p_dca, yr_bonus = max(0.0, float(phase.get("monthly_dca_thb", 0.0))) / real_def, max(0.0, float(phase.get("annual_bonus_thb", 0.0))) / real_def
            yr_in = {b: p_dca * bw[b] + (auto_ret * step_f if b == "thai_retirement" else 0.0) for b in VALID_WEALTH_BUCKETS}
        else:
            yr_bonus, yr_in = annual_bonus_net_thb * step_f, {b: base_in[b] * step_f for b in VALID_WEALTH_BUCKETS}
        for b in VALID_WEALTH_BUCKETS:
            a_b, k_b = factors[b]
            balances[b] = balances[b] * a_b + yr_in[b] * k_b + yr_bonus * bw[b]
        points.append({"year_offset": yr, "total_thb": round(sum(balances.values()), 2), **{b: round(balances[b], 2) for b in VALID_WEALTH_BUCKETS}})
        step_f *= step_mult
        real_def *= infl_mult
    return points


def _solve_required_extra_monthly_dca(target: float, start_bal: Dict[str, float], fixed_ret: float, dca_w: Dict[str, float], returns: Dict[str, float], bonus: float, bonus_w: Dict[str, float], growth_pct: float, years: int) -> float:
    if years <= 0 or not math.isfinite(target): return 0.0
    factors, g_m, fv0, slope = _precompute_annual_factors(returns), 1.0 + float(growth_pct) / 100.0, 0.0, 0.0
    for b in VALID_WEALTH_BUCKETS:
        a_b, k_b = factors[b]
        bal, fixed_m, wb, wd, sb, step = max(0.0, float(start_bal.get(b, 0.0))), (max(0.0, fixed_ret) if b == "thai_retirement" else 0.0), float(bonus_w.get(b, 0.0)), max(0.0, float(dca_w.get(b, 0.0))), 0.0, 1.0
        for _ in range(years):
            bal = bal * a_b + (fixed_m * step) * k_b + (bonus * step) * wb
            sb = sb * a_b + (wd * step) * k_b
            step *= g_m
        fv0, slope = fv0 + bal, slope + sb
    return 0.0 if (fv0 >= target or slope <= 1e-12) else round(min((target - fv0) / slope, 10_000_000.0), 2)


def _solve_required_annual_ramp_pct(target: float, start_bal: Dict[str, float], inflows: Dict[str, float], returns: Dict[str, float], bonus: float, bonus_w: Dict[str, float], years: int) -> Optional[float]:
    if years <= 1 or sum(inflows.values()) <= 0 or not math.isfinite(target): return None
    factors = _precompute_annual_factors(returns)
    start_fv = sum(max(0.0, float(start_bal.get(b, 0.0))) * (factors[b][0] ** years) for b in VALID_WEALTH_BUCKETS)
    if start_fv >= target: return 0.0
    terms = [(factors[b][0], cf) for b in VALID_WEALTH_BUCKETS if (cf := max(0.0, float(inflows.get(b, 0.0))) * factors[b][1] + bonus * float(bonus_w.get(b, 0.0))) > 0]
    def _fv(rp: float) -> float:
        gm = 1.0 + rp / 100.0
        return start_fv + sum(cf * (years * (ab ** (years - 1)) if abs(ab - gm) < 1e-12 else (ab ** years - gm ** years) / (ab - gm)) for ab, cf in terms)
    if _fv(0.0) >= target: return 0.0
    if _fv(80.0) < target: return None
    lo, hi = 0.0, 80.0
    for _ in range(24):
        mid = (lo + hi) / 2.0
        if _fv(mid) >= target: hi = mid
        else: lo = mid
    return round(hi, 1)


def _compute_eta_and_milestones(target: float, curr_nw: float, long_path: List[Dict[str, float]], curr_age: int, curr_year: int) -> Tuple[Optional[int], List[Dict[str, Any]]]:
    eta = next((curr_age + int(pt["year_offset"]) for pt in long_path if pt["total_thb"] >= target), None)
    steps = sorted({s for s in (1e6, 3e6, 5e6, 10e6, 20e6, 40e6) if s < target} | {float(target)})
    milestones, next_set = [], False
    for amt in steps:
        ach = curr_nw >= amt
        is_next = (not ach) and (not next_set)
        if is_next: next_set = True
        hit = next((int(pt["year_offset"]) for pt in long_path if pt["total_thb"] >= amt), None)
        milestones.append({"amount_thb": amt, "label": f"฿{amt / 1e6:.0f}M" if amt >= 1e6 else f"฿{amt:,.0f}", "achieved": ach, "is_next": is_next, "progress_pct": round(min(100.0, (curr_nw / amt) * 100.0), 1) if amt > 0 else 0.0, "projected_age": (curr_age + hit) if hit is not None else None, "projected_year": (curr_year + hit) if hit is not None else None})
    return eta, milestones


def _compute_trading_profile_summary(profile: Dict[str, Any], us_sum: Dict[str, Any], us_total_usd: float, fx_rate: float) -> Dict[str, Any]:
    sl_pct, mx_pct, horiz, tdp_pct = float(profile.get("trading_sleeve_pct", 25.0)), float(profile.get("max_single_swing_pct", 10.0)), str(profile.get("swing_horizon") or "1-4w"), float(profile.get("target_dry_powder_pct", 10.0))
    cash = float(us_sum.get("available_cash_usd") or 0.0)
    act_dp_pct = round((cash / us_total_usd) * 100.0, 1) if us_total_usd > 0 else 0.0
    act_tr = float(((us_sum.get("bucket_allocation") or {}).get("trade") or {}).get("market_value_usd") or 0.0)
    t_dp, t_sl, mx_usd = round(us_total_usd * tdp_pct / 100.0, 2), round(us_total_usd * sl_pct / 100.0, 2), round(us_total_usd * mx_pct / 100.0, 2)
    dp_st = "build_cash" if (cash <= 0 or act_dp_pct < max(2.0, tdp_pct * 0.5)) else ("excess" if act_dp_pct > tdp_pct + 8.0 else "ready")
    return {
        "trading_sleeve_pct": sl_pct, "max_single_swing_pct": mx_pct, "swing_horizon": horiz,
        "swing_horizon_label": "1–4 Weeks" if horiz == "1-4w" else "1–3 Months", "target_dry_powder_pct": tdp_pct,
        "actual_trading_sleeve_usd": round(act_tr, 2), "actual_trading_sleeve_pct": round((act_tr / us_total_usd) * 100.0, 1) if us_total_usd > 0 else 0.0,
        "target_trading_sleeve_usd": t_sl, "remaining_trading_sleeve_usd": round(max(0.0, t_sl - act_tr), 2),
        "max_single_swing_usd": mx_usd, "max_single_swing_thb": round(mx_usd * fx_rate, 2),
        "actual_dry_powder_usd": round(cash, 2), "actual_dry_powder_pct": act_dp_pct,
        "target_dry_powder_usd": t_dp, "dry_powder_gap_usd": round(max(0.0, t_dp - cash), 2), "dry_powder_status": dp_st,
    }


def build_money_plan_dashboard(
    profile: Dict[str, Any], accounts: List[Dict[str, Any]], us_portfolio_summary: Dict[str, Any], fx_info: Dict[str, Any],
    snapshots: List[Dict[str, Any]], digests: Optional[List[Dict[str, Any]]] = None, us_holdings: Optional[List[Dict[str, Any]]] = None,
    us_transactions: Optional[List[Dict[str, Any]]] = None, wealth_transactions: Optional[List[Dict[str, Any]]] = None,
    wealth_aggregates: Optional[Dict[int, Dict[str, Any]]] = None, can_undo_wealth_tx: bool = False, ytd_tax_totals: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    now_dt = datetime.now(timezone.utc)
    fx_rate = float(fx_info.get("rate") or 34.5)
    fx_rate = fx_rate if fx_rate > 0 else 34.5
    us_tot_usd = us_total_capital_usd(us_portfolio_summary)
    us_tot_thb = round(us_tot_usd * fx_rate, 2)

    btot = {"us_portfolio": us_tot_thb, "cash_emergency": 0.0, "thai_retirement": 0.0, "gold_crypto": 0.0}
    liq_thb, lock_thb, enriched_accs, stale_cnt, oldest_days = us_tot_thb, 0.0, [], 0, None
    for acc in accounts:
        bal, curr, bid = float(acc.get("balance") or 0.0), (acc.get("currency") or "THB").upper(), acc["bucket"]
        b_thb, b_usd = (round(bal * fx_rate, 2), round(bal, 2)) if curr == "USD" else (round(bal, 2), round(bal / fx_rate, 2))
        if bid in btot: btot[bid] = round(btot[bid] + b_thb, 2)
        if bool(acc.get("is_liquid", bid != "thai_retirement")): liq_thb = round(liq_thb + b_thb, 2)
        else: lock_thb = round(lock_thb + b_thb, 2)
        d_ago = days_since_iso(acc.get("last_checked_at"), now_dt)
        is_stale = d_ago is not None and d_ago >= STALE_CHECKIN_DAYS
        if is_stale: stale_cnt += 1
        if d_ago is not None: oldest_days = d_ago if oldest_days is None else max(oldest_days, d_ago)
        enriched_accs.append({**acc, "balance_thb": b_thb, "balance_usd": b_usd, "days_since_checkin": d_ago, "is_stale": is_stale})

    tot_nw = round(sum(btot.values()), 2)
    perf = compute_money_plan_performance(us_portfolio_summary, us_holdings, us_transactions, enriched_accs, wealth_transactions or [], wealth_aggregates or {}, can_undo_wealth_tx, fx_rate, now_dt)

    ytd = ytd_tax_totals or {}
    eff_rmf = float(ytd.get("rmf_bought_thb") or 0) or float(profile.get("annual_rmf_thb") or 0)
    eff_esg = float(ytd.get("thai_esg_bought_thb") or 0) or float(profile.get("annual_thai_esg_thb") or 0)
    tax = calculate_thai_tax_from_profile(profile, annual_rmf_thb=eff_rmf, annual_thai_esg_thb=eff_esg)
    tax_no_ret = calculate_thai_tax_from_profile(profile, pvd_employee_pct=0.0, annual_rmf_thb=0.0, annual_thai_esg_thb=0.0)
    tax["ytd_ledger"] = {
        "tax_year": int(ytd.get("tax_year") or now_dt.year), "rmf_bought_thb": round(eff_rmf, 2), "thai_esg_bought_thb": round(eff_esg, 2),
        "rmf_tx_count": int(ytd.get("rmf_tx_count") or 0), "thai_esg_tx_count": int(ytd.get("thai_esg_tx_count") or 0),
        "annual_tax_saved_from_pvd_rmf_esg_thb": round(max(0.0, float(tax_no_ret["estimated_annual_tax_thb"]) - float(tax["estimated_annual_tax_thb"])), 2),
    }

    target_nw = max(1.0, float(profile["target_net_worth_thb"]))
    burn, target_rw, emerg_cash = max(0.0, float(profile["monthly_living_burn_thb"])), max(1.0, float(profile["emergency_target_months"])), btot["cash_emergency"]
    rw_mo, emerg_target = (round(emerg_cash / burn, 2) if burn > 0 else 0.0), round(burn * target_rw, 2)
    rw_status = "unset" if burn <= 0 else ("healthy" if rw_mo >= target_rw else ("building" if rw_mo >= target_rw * 0.5 else "low"))

    bcfg = profile["bucket_config"]
    dca_by_b = {b: max(0.0, float((bcfg.get(b) or {}).get("monthly_dca_thb", 0.0))) for b in VALID_WEALTH_BUCKETS}
    tot_dca = round(sum(dca_by_b.values()), 2)
    auto_ret_m = round((tax["pvd"]["combined_annual_thb"] + tax["deductions"]["rmf_thb"] + tax["deductions"]["thai_esg_thb"]) / 12.0, 2)
    m_take_home = tax["monthly_take_home_ex_bonus_thb"]
    m_surplus = round(m_take_home - burn, 2)
    emp_comp = m_take_home + tax["pvd"]["employee_monthly_thb"]
    emp_saved = tot_dca + tax["pvd"]["employee_monthly_thb"] + (tax["deductions"]["rmf_thb"] + tax["deductions"]["thai_esg_thb"]) / 12.0

    c_age, t_age = int(profile["current_age"]), int(profile["target_age"])
    years, returns = max(1, t_age - c_age), dict(MODEL_BASELINE_RETURN_PCT)
    inflows = {b: dca_by_b[b] + (auto_ret_m if b == "thai_retirement" else 0.0) for b in VALID_WEALTH_BUCKETS}
    dca_w = {b: dca_by_b[b] / tot_dca for b in VALID_WEALTH_BUCKETS} if tot_dca > 0 else {"us_portfolio": 1.0, "cash_emergency": 0.0, "thai_retirement": 0.0, "gold_crypto": 0.0}
    bonus_net = max(0.0, float(profile["annual_bonus_thb"]) * (1.0 - float(tax["marginal_tax_bracket_pct"]) / 100.0))
    growth_pct, infl_pct, life_phases = MODEL_BASELINE_INCOME_GROWTH_PCT, MODEL_BASELINE_INFLATION_PCT, profile.get("life_phases") or []

    _sim = lambda infl, shift, yrs=years: _simulate_multi_bucket_path(btot, inflows, returns, bonus_net, dca_w, growth_pct, yrs, inflation_pct=infl, rate_shift_pct=shift, current_age=c_age, life_phases=life_phases, auto_retirement_monthly_thb=auto_ret_m)  # noqa: E731
    nb, nbase, nbull, rb, rbase, rbull = _sim(0.0, -2.0), _sim(0.0, 0.0), _sim(0.0, 2.0), _sim(infl_pct, -2.0), _sim(infl_pct, 0.0), _sim(infl_pct, 2.0)

    eta_age, milestones = _compute_eta_and_milestones(target_nw, tot_nw, _sim(0.0, 0.0, max(1, 80 - c_age)), c_age, now_dt.year)
    req_ramp = _solve_required_annual_ramp_pct(target_nw, btot, inflows, returns, bonus_net, dca_w, years)
    req_dca = _solve_required_extra_monthly_dca(target_nw, btot, auto_ret_m, dca_w, returns, bonus_net, dca_w, growth_pct, years)
    req_in = {b: req_dca * dca_w[b] + (auto_ret_m if b == "thai_retirement" else 0.0) for b in VALID_WEALTH_BUCKETS}
    tpath = _simulate_multi_bucket_path(btot, req_in, returns, bonus_net, dca_w, growth_pct, years)

    proj_base, proj_real = nbase[-1]["total_thb"], rbase[-1]["total_thb"]
    weights = {b: btot[b] / tot_nw for b in VALID_WEALTH_BUCKETS} if tot_nw > 0 else dca_w
    alloc_rows = [
        {
            "bucket": b, "label": BUCKET_DISPLAY_META[b]["label"], "short_label": BUCKET_DISPLAY_META[b]["short_label"],
            "value_thb": round(btot[b], 2), "current_pct": round((btot[b] / tot_nw) * 100.0, 2) if tot_nw > 0 else 0.0,
            "model_annual_return_pct": MODEL_BASELINE_RETURN_PCT[b],
            "principal_invested_thb": float((bp := perf["buckets"].get(b) or {}).get("principal_invested_thb") or 0),
            "total_pnl_thb": float(bp.get("total_pnl_thb") or 0), "actual_return_pct": float(bp.get("actual_return_pct") or 0),
            "expected_return_sofar_pct": float(bp.get("expected_return_sofar_pct") or 0),
            "alpha_vs_expected_pct": float(bp.get("alpha_vs_expected_pct") or 0), "status": str(bp.get("status") or "on_pace"),
            "configured_monthly_dca_thb": round(dca_by_b[b], 2), "suggested_next_dca_thb": round(dca_by_b[b], 2),
        }
        for b in VALID_WEALTH_BUCKETS
    ]
    buckets_detail = [
        {
            **BUCKET_DISPLAY_META[b], "value_thb": btot[b], "value_usd": round(btot[b] / fx_rate, 2),
            "weight_pct": round((btot[b] / tot_nw) * 100.0, 2) if tot_nw > 0 else 0.0,
            "expected_return_pct": MODEL_BASELINE_RETURN_PCT[b], "monthly_dca_thb": dca_by_b[b],
            "performance": perf["buckets"][b], "accounts": (ba := [a for a in enriched_accs if a["bucket"] == b]),
            "account_count": int(us_portfolio_summary.get("holding_count") or 0) if b == "us_portfolio" else len(ba),
        }
        for b in VALID_WEALTH_BUCKETS
    ]
    return {
        "fx": fx_info, "profile": profile,
        "summary": {
            "total_net_worth_thb": tot_nw, "total_net_worth_usd": round(tot_nw / fx_rate, 2),
            "liquid_net_worth_thb": liq_thb, "liquid_net_worth_usd": round(liq_thb / fx_rate, 2),
            "retirement_locked_thb": lock_thb, "retirement_locked_usd": round(lock_thb / fx_rate, 2),
            "liquid_pct": round((liq_thb / tot_nw) * 100.0, 1) if tot_nw > 0 else 0.0,
            "us_portfolio_thb": us_tot_thb, "us_portfolio_usd": round(us_tot_usd, 2),
            "target_net_worth_thb": target_nw, "goal_progress_pct": round((tot_nw / target_nw) * 100.0, 2),
            "gap_to_goal_thb": round(max(0.0, target_nw - tot_nw), 2), "years_to_target": years,
            "on_track": proj_base >= target_nw, "projected_base_at_target_thb": proj_base,
            "projected_real_at_target_thb": proj_real, "projected_gap_at_target_thb": round(proj_base - target_nw, 2),
            "blended_cagr_pct": round(sum(weights[b] * returns[b] for b in VALID_WEALTH_BUCKETS), 2),
            "emergency_cash_thb": emerg_cash, "emergency_target_thb": emerg_target,
            "emergency_gap_thb": round(max(0.0, emerg_target - emerg_cash), 2), "runway_months": rw_mo,
            "target_runway_months": target_rw, "runway_status": rw_status,
            "stale_accounts_count": stale_cnt, "oldest_checkin_days": oldest_days,
        },
        "cashflow": {
            "monthly_gross_salary_thb": float(profile["monthly_gross_salary_thb"]), "monthly_take_home_ex_bonus_thb": m_take_home,
            "monthly_living_burn_thb": burn, "monthly_investable_surplus_thb": m_surplus,
            "total_discretionary_dca_thb": tot_dca, "auto_retirement_monthly_thb": auto_ret_m,
            "total_monthly_wealth_building_thb": round(tot_dca + auto_ret_m, 2),
            "monthly_unallocated_cashflow_thb": round(m_surplus - tot_dca, 2),
            "required_discretionary_dca_thb": req_dca, "monthly_dca_gap_thb": round(req_dca - tot_dca, 2),
            "savings_rate_pct": round((emp_saved / emp_comp) * 100.0, 1) if emp_comp > 0 else 0.0,
            "annual_bonus_gross_thb": float(profile["annual_bonus_thb"]), "annual_bonus_net_est_thb": round(bonus_net, 2),
        },
        "buckets": buckets_detail, "accounts": enriched_accs,
        "allocation": {"total_monthly_dca_thb": tot_dca, "buckets": alloc_rows},
        "trajectory": {
            "current_age": c_age, "target_age": t_age, "years": years, "inflation_rate_pct": infl_pct,
            "annual_income_growth_pct": growth_pct, "uses_life_phases": len(life_phases) > 0,
            "eta_age_at_current_pace": eta_age, "required_annual_dca_ramp_pct": req_ramp,
            "projected_bear_at_target_thb": nb[-1]["total_thb"], "projected_base_at_target_thb": proj_base,
            "projected_bull_at_target_thb": nbull[-1]["total_thb"], "projected_real_base_at_target_thb": proj_real,
            "points": [
                {"year_offset": i, "calendar_year": now_dt.year + i, "age": c_age + i, "nominal_bear_thb": nb[i]["total_thb"], "nominal_base_thb": nbase[i]["total_thb"], "nominal_bull_thb": nbull[i]["total_thb"], "real_bear_thb": rb[i]["total_thb"], "real_base_thb": rbase[i]["total_thb"], "real_bull_thb": rbull[i]["total_thb"], "checkpoint_target_thb": tpath[i]["total_thb"]}
                for i in range(years + 1)
            ],
        },
        "milestones": milestones, "trading_profile": _compute_trading_profile_summary(profile, us_portfolio_summary, us_tot_usd, fx_rate),
        "performance": perf, "tax": tax, "snapshots": snapshots, "digests": digests or [],
    }


def format_trading_profile_block(tp: Dict[str, Any], *, heading: str = "=== ACTIVE TRADING & RUN'N GUN RISK PROFILE ===", include_save_tip: bool = False) -> str:
    tip = f" (Save +${tp['dry_powder_gap_usd']:,.0f} cash or trim a winner before launching a big new swing!)" if include_save_tip and tp.get("dry_powder_status") == "build_cash" else ""
    return "\n".join([
        heading,
        f"- Target Trading Sleeve: {tp['trading_sleeve_pct']:.0f}% (${tp['target_trading_sleeve_usd']:,.0f}) | Currently in TRADE: {tp['actual_trading_sleeve_pct']:.1f}% (${tp['actual_trading_sleeve_usd']:,.0f}, room left: ${tp['remaining_trading_sleeve_usd']:,.0f})",
        f"- Max Single Swing Trade Size: {tp['max_single_swing_pct']:.0f}% (${tp['max_single_swing_usd']:,.0f} / ฿{tp['max_single_swing_thb']:,.0f}) | Preferred Horizon: {tp['swing_horizon_label']}",
        f"- Dry-Powder Cash Reserve: ${tp['actual_dry_powder_usd']:,.2f} ({tp['actual_dry_powder_pct']:.1f}%) vs Target {tp['target_dry_powder_pct']:.0f}% (${tp['target_dry_powder_usd']:,.0f}) — Status: {tp['dry_powder_status'].upper()}{tip}",
    ])


def record_snapshot_from_dashboard(dashboard: Dict[str, Any], snapshot_date: str, source: str = "checkin") -> Dict[str, Any]:
    from app.database import list_net_worth_snapshots, record_net_worth_snapshot
    bm = {b["id"]: float(b["value_thb"]) for b in dashboard["buckets"]}
    snap = record_net_worth_snapshot(snapshot_date, float(dashboard["fx"].get("rate") or 34.5), bm.get("us_portfolio", 0.0), bm.get("cash_emergency", 0.0), bm.get("thai_retirement", 0.0), bm.get("gold_crypto", 0.0), float(dashboard["summary"]["total_net_worth_thb"]), float(dashboard["summary"]["liquid_net_worth_thb"]), float(dashboard["summary"]["retirement_locked_thb"]), source)
    dashboard["snapshots"] = list_net_worth_snapshots(limit=180)
    return snap


def simulate_trajectory_whatif(
    profile: Dict[str, Any], start_balances: Dict[str, float], dca_by_bucket: Dict[str, float],
    auto_retirement_monthly_thb: float, annual_bonus_net_thb: float,
    extra_monthly_dca_thb: float = 0.0, extra_annual_bonus_thb: float = 0.0,
) -> Dict[str, Any]:
    c_age, t_age = int(profile["current_age"]), int(profile["target_age"])
    years, returns = max(1, t_age - c_age), dict(MODEL_BASELINE_RETURN_PCT)
    tot_dca = sum(max(0.0, float(dca_by_bucket.get(b, 0.0))) for b in VALID_WEALTH_BUCKETS)
    w = {b: max(0.0, float(dca_by_bucket.get(b, 0.0))) / tot_dca for b in VALID_WEALTH_BUCKETS} if tot_dca > 0 else {"us_portfolio": 1.0, "cash_emergency": 0.0, "thai_retirement": 0.0, "gold_crypto": 0.0}
    inflows = {b: max(0.0, float(dca_by_bucket.get(b, 0.0)) + extra_monthly_dca_thb * w[b]) + (auto_retirement_monthly_thb if b == "thai_retirement" else 0.0) for b in VALID_WEALTH_BUCKETS}
    bonus = max(0.0, annual_bonus_net_thb + extra_annual_bonus_thb)
    phases = [{**p, "monthly_dca_thb": max(0.0, float(p.get("monthly_dca_thb", 0.0)) + extra_monthly_dca_thb), "annual_bonus_thb": max(0.0, float(p.get("annual_bonus_thb", 0.0)) + extra_annual_bonus_thb)} for p in (profile.get("life_phases") or [])]
    growth, infl = MODEL_BASELINE_INCOME_GROWTH_PCT, MODEL_BASELINE_INFLATION_PCT
    _s = lambda inf, sh: _simulate_multi_bucket_path(start_balances, inflows, returns, bonus, w, growth, years, inflation_pct=inf, rate_shift_pct=sh, current_age=c_age, life_phases=phases, auto_retirement_monthly_thb=auto_retirement_monthly_thb)  # noqa: E731
    nb, nbase, nbull, rb, rbase, rbull = _s(0.0, -2.0), _s(0.0, 0.0), _s(0.0, 2.0), _s(infl, -2.0), _s(infl, 0.0), _s(infl, 2.0)
    now_yr = datetime.now(timezone.utc).year
    return {"points": [{"year_offset": i, "calendar_year": now_yr + i, "age": c_age + i, "nominal_bear_thb": nb[i]["total_thb"], "nominal_base_thb": nbase[i]["total_thb"], "nominal_bull_thb": nbull[i]["total_thb"], "real_bear_thb": rb[i]["total_thb"], "real_base_thb": rbase[i]["total_thb"], "real_bull_thb": rbull[i]["total_thb"]} for i in range(years + 1)]}


def assemble_money_plan_from_db(port: Dict[str, Any]) -> Dict[str, Any]:
    from app.database import (
        can_undo_last_wealth_transaction, get_money_plan_profile, get_wealth_ledger_aggregates,
        get_ytd_tax_deductible_totals, list_money_plan_digests, list_net_worth_snapshots,
        list_transactions, list_wealth_accounts, list_wealth_transactions,
    )
    fx_info = port.get("fx") or {"rate": 34.5, "updated_at": None, "source": "default"}
    fx_rate = float(fx_info.get("rate") or 34.5)
    us_txs = port.get("recent_transactions")
    return build_money_plan_dashboard(
        get_money_plan_profile(), list_wealth_accounts(), port.get("summary") or {}, fx_info,
        list_net_worth_snapshots(180), list_money_plan_digests(10), port.get("holdings") or [],
        us_txs if us_txs is not None else list_transactions(40), list_wealth_transactions(40),
        get_wealth_ledger_aggregates(), can_undo_last_wealth_transaction(),
        get_ytd_tax_deductible_totals(datetime.now(ZoneInfo("Asia/Bangkok")).year, fx_rate),
    )
