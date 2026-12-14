from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.db.constants import VALID_WEALTH_BUCKETS
from app.services.thai_tax_engine import calculate_thai_tax_summary

STALE_CHECKIN_DAYS = 30

BUCKET_DISPLAY_META: Dict[str, Dict[str, Any]] = {
    "us_portfolio": {
        "id": "us_portfolio",
        "label": "US Portfolio",
        "short_label": "US Stocks",
        "description": "Auto-synced live from Stonks US holdings & brokerage cash",
        "is_auto": True,
        "default_liquid": True,
    },
    "cash_emergency": {
        "id": "cash_emergency",
        "label": "Cash & Emergency Fund",
        "short_label": "Cash",
        "description": "THB savings, FCD, high-yield & money market accounts",
        "is_auto": False,
        "default_liquid": True,
    },
    "thai_retirement": {
        "id": "thai_retirement",
        "label": "Thai Tax-Advantaged & Retirement",
        "short_label": "PVD / RMF / ESG",
        "description": "PVD, RMF, SSF & Thai ESG retirement funds",
        "is_auto": False,
        "default_liquid": False,
    },
    "gold_crypto": {
        "id": "gold_crypto",
        "label": "Gold & Crypto / Alternatives",
        "short_label": "Gold & Crypto",
        "description": "Physical/digital gold, crypto & alternative stores of value",
        "is_auto": False,
        "default_liquid": True,
    },
}


def _parse_iso_days_ago(iso_str: Optional[str], now_dt: datetime) -> Optional[int]:
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = now_dt - dt
        return max(0, int(delta.total_seconds() // 86400))
    except Exception:
        return None


def _find_active_phase(
    age: int, life_phases: Optional[List[Dict[str, Any]]]
) -> Optional[Dict[str, Any]]:
    if not life_phases:
        return None
    for ph in life_phases:
        if int(ph.get("start_age", 0)) <= age <= int(ph.get("end_age", 0)):
            return ph
    return None


def _simulate_multi_bucket_path(
    start_balances: Dict[str, float],
    monthly_inflows: Dict[str, float],
    annual_returns_pct: Dict[str, float],
    annual_bonus_net_thb: float,
    bonus_weights: Dict[str, float],
    annual_growth_pct: float,
    years: int,
    inflation_pct: float = 0.0,
    rate_shift_pct: float = 0.0,
    current_age: int = 28,
    life_phases: Optional[List[Dict[str, Any]]] = None,
    auto_retirement_monthly_thb: float = 0.0,
) -> List[Dict[str, float]]:
    """
    Simulate month-by-month compounding across the 4 wealth buckets.
    When `life_phases` covers a given age, uses that phase's monthly_dca_thb & annual_bonus_thb
    (distributed across buckets via bonus_weights + automatic PVD/tax inflows).
    """
    balances = {b: max(0.0, float(start_balances.get(b, 0.0))) for b in VALID_WEALTH_BUCKETS}
    monthly_rates: Dict[str, float] = {}
    infl = max(0.0, float(inflation_pct)) / 100.0

    for b in VALID_WEALTH_BUCKETS:
        raw_r = float(annual_returns_pct.get(b, 6.0)) + float(rate_shift_pct)
        if b == "cash_emergency":
            raw_r = max(0.0, raw_r)
        else:
            raw_r = max(-15.0, raw_r)
        nom_r = raw_r / 100.0
        eff_r = ((1.0 + nom_r) / (1.0 + infl) - 1.0) if infl > 0 else nom_r
        monthly_rates[b] = (1.0 + eff_r) ** (1.0 / 12.0) - 1.0

    g_y = float(annual_growth_pct) / 100.0
    points: List[Dict[str, float]] = [
        {
            "year_offset": 0,
            "total_thb": round(sum(balances.values()), 2),
            **{b: round(balances[b], 2) for b in VALID_WEALTH_BUCKETS},
        }
    ]

    for yr in range(1, years + 1):
        age_for_yr = current_age + yr - 1
        phase = _find_active_phase(age_for_yr, life_phases)

        if infl > 0:
            step_factor = ((1.0 + g_y) / (1.0 + infl)) ** (yr - 1)
            real_deflator = (1.0 + infl) ** (yr - 1)
        else:
            step_factor = (1.0 + g_y) ** (yr - 1)
            real_deflator = 1.0

        if phase is not None:
            phase_dca = max(0.0, float(phase.get("monthly_dca_thb", 0.0))) / real_deflator
            phase_bonus = max(0.0, float(phase.get("annual_bonus_thb", 0.0))) / real_deflator
            auto_ret_adj = max(0.0, float(auto_retirement_monthly_thb)) * step_factor
            yr_monthly_by_bucket = {
                b: phase_dca * float(bonus_weights.get(b, 0.0))
                + (auto_ret_adj if b == "thai_retirement" else 0.0)
                for b in VALID_WEALTH_BUCKETS
            }
            yr_bonus = phase_bonus
        else:
            yr_monthly_by_bucket = {
                b: max(0.0, float(monthly_inflows.get(b, 0.0))) * step_factor
                for b in VALID_WEALTH_BUCKETS
            }
            yr_bonus = annual_bonus_net_thb * step_factor

        for _m in range(12):
            for b in VALID_WEALTH_BUCKETS:
                balances[b] = balances[b] * (1.0 + monthly_rates[b]) + yr_monthly_by_bucket[b]

        if yr_bonus > 0:
            for b in VALID_WEALTH_BUCKETS:
                w = float(bonus_weights.get(b, 0.0))
                if w > 0:
                    balances[b] += yr_bonus * w

        points.append(
            {
                "year_offset": yr,
                "total_thb": round(sum(balances.values()), 2),
                **{b: round(balances[b], 2) for b in VALID_WEALTH_BUCKETS},
            }
        )

    return points


def _solve_required_extra_monthly_dca(
    target_net_worth_thb: float,
    start_balances: Dict[str, float],
    fixed_retirement_monthly_thb: float,
    dca_weights: Dict[str, float],
    annual_returns_pct: Dict[str, float],
    annual_bonus_net_thb: float,
    bonus_weights: Dict[str, float],
    annual_growth_pct: float,
    years: int,
) -> float:
    """
    Binary search for the total discretionary monthly DCA (THB/mo, on top of automatic
    PVD/RMF/Thai ESG payroll/tax flows) needed to hit target_net_worth_thb at Base CAGR.
    """
    if years <= 0:
        return 0.0

    def final_value_for_dca(total_dca_m: float) -> float:
        inflows = {
            b: total_dca_m * float(dca_weights.get(b, 0.0))
            + (fixed_retirement_monthly_thb if b == "thai_retirement" else 0.0)
            for b in VALID_WEALTH_BUCKETS
        }
        pts = _simulate_multi_bucket_path(
            start_balances=start_balances,
            monthly_inflows=inflows,
            annual_returns_pct=annual_returns_pct,
            annual_bonus_net_thb=annual_bonus_net_thb,
            bonus_weights=bonus_weights,
            annual_growth_pct=annual_growth_pct,
            years=years,
            inflation_pct=0.0,
            rate_shift_pct=0.0,
        )
        return pts[-1]["total_thb"]

    if final_value_for_dca(0.0) >= target_net_worth_thb:
        return 0.0

    lo = 0.0
    hi = max(50_000.0, target_net_worth_thb / max(1, years * 12))
    while final_value_for_dca(hi) < target_net_worth_thb and hi < 10_000_000.0:
        hi *= 2.0

    for _ in range(45):
        mid = (lo + hi) / 2.0
        if final_value_for_dca(mid) >= target_net_worth_thb:
            hi = mid
        else:
            lo = mid

    return round(hi, 2)


def _solve_required_annual_ramp_pct(
    target_net_worth_thb: float,
    start_balances: Dict[str, float],
    monthly_inflows: Dict[str, float],
    annual_returns_pct: Dict[str, float],
    annual_bonus_net_thb: float,
    bonus_weights: Dict[str, float],
    years: int,
) -> Optional[float]:
    """Solve for the annual DCA growth % needed (from current DCA) to hit target_net_worth_thb."""
    if years <= 1 or sum(monthly_inflows.values()) <= 0:
        return None

    def final_for_ramp(ramp_pct: float) -> float:
        pts = _simulate_multi_bucket_path(
            start_balances=start_balances,
            monthly_inflows=monthly_inflows,
            annual_returns_pct=annual_returns_pct,
            annual_bonus_net_thb=annual_bonus_net_thb,
            bonus_weights=bonus_weights,
            annual_growth_pct=ramp_pct,
            years=years,
        )
        return pts[-1]["total_thb"]

    if final_for_ramp(0.0) >= target_net_worth_thb:
        return 0.0
    if final_for_ramp(80.0) < target_net_worth_thb:
        return None

    lo, hi = 0.0, 80.0
    for _ in range(35):
        mid = (lo + hi) / 2.0
        if final_for_ramp(mid) >= target_net_worth_thb:
            hi = mid
        else:
            lo = mid
    return round(hi, 1)


def _compute_eta_and_milestones(
    target_net_worth_thb: float,
    current_net_worth_thb: float,
    start_balances: Dict[str, float],
    monthly_inflows: Dict[str, float],
    annual_returns_pct: Dict[str, float],
    annual_bonus_net_thb: float,
    bonus_weights: Dict[str, float],
    annual_growth_pct: float,
    current_age: int,
    current_year: int,
    life_phases: Optional[List[Dict[str, Any]]],
    auto_retirement_monthly_thb: float,
) -> Tuple[Optional[int], List[Dict[str, Any]]]:
    """Simulate up to age 80 to compute exact Goal ETA Age and Milestone Staircase."""
    horizon = max(1, 80 - current_age)
    long_path = _simulate_multi_bucket_path(
        start_balances=start_balances,
        monthly_inflows=monthly_inflows,
        annual_returns_pct=annual_returns_pct,
        annual_bonus_net_thb=annual_bonus_net_thb,
        bonus_weights=bonus_weights,
        annual_growth_pct=annual_growth_pct,
        years=horizon,
        current_age=current_age,
        life_phases=life_phases,
        auto_retirement_monthly_thb=auto_retirement_monthly_thb,
    )

    eta_age: Optional[int] = None
    for pt in long_path:
        if pt["total_thb"] >= target_net_worth_thb:
            eta_age = current_age + int(pt["year_offset"])
            break

    base_steps = [1_000_000.0, 3_000_000.0, 5_000_000.0, 10_000_000.0, 20_000_000.0, 40_000_000.0]
    steps = sorted({s for s in base_steps if s < target_net_worth_thb} | {float(target_net_worth_thb)})

    milestones: List[Dict[str, Any]] = []
    next_assigned = False
    for amt in steps:
        achieved = current_net_worth_thb >= amt
        is_next = (not achieved) and (not next_assigned)
        if is_next:
            next_assigned = True
        proj_age: Optional[int] = None
        proj_year: Optional[int] = None
        for pt in long_path:
            if pt["total_thb"] >= amt:
                offset = int(pt["year_offset"])
                proj_age = current_age + offset
                proj_year = current_year + offset
                break
        milestones.append(
            {
                "amount_thb": amt,
                "label": f"฿{amt / 1_000_000:.0f}M" if amt >= 1_000_000 else f"฿{amt:,.0f}",
                "achieved": achieved,
                "is_next": is_next,
                "progress_pct": round(min(100.0, (current_net_worth_thb / amt) * 100.0), 1)
                if amt > 0
                else 0.0,
                "projected_age": proj_age,
                "projected_year": proj_year,
            }
        )
    return eta_age, milestones


def _compute_trading_profile_summary(
    profile: Dict[str, Any],
    us_portfolio_summary: Dict[str, Any],
    us_total_usd: float,
    fx_rate: float,
) -> Dict[str, Any]:
    """Compute actionable Run'n Gun swing sizing & dry-powder reserve status."""
    sleeve_pct = float(profile.get("trading_sleeve_pct", 25.0))
    max_swing_pct = float(profile.get("max_single_swing_pct", 10.0))
    swing_horizon = str(profile.get("swing_horizon") or "1-4w")
    target_dp_pct = float(profile.get("target_dry_powder_pct", 10.0))

    actual_cash_usd = float(us_portfolio_summary.get("available_cash_usd") or 0.0)
    actual_dp_pct = round((actual_cash_usd / us_total_usd) * 100.0, 1) if us_total_usd > 0 else 0.0

    bucket_alloc = us_portfolio_summary.get("bucket_allocation") or {}
    trade_entry = bucket_alloc.get("trade") or {}
    actual_trade_usd = float(trade_entry.get("market_value_usd") or 0.0)
    actual_trade_pct = round((actual_trade_usd / us_total_usd) * 100.0, 1) if us_total_usd > 0 else 0.0

    target_dp_usd = round(us_total_usd * (target_dp_pct / 100.0), 2)
    target_sleeve_usd = round(us_total_usd * (sleeve_pct / 100.0), 2)
    max_single_swing_usd = round(us_total_usd * (max_swing_pct / 100.0), 2)
    remaining_sleeve_usd = round(max(0.0, target_sleeve_usd - actual_trade_usd), 2)

    if actual_cash_usd <= 0 or actual_dp_pct < max(2.0, target_dp_pct * 0.5):
        dp_status = "build_cash"
    elif actual_dp_pct > target_dp_pct + 8.0:
        dp_status = "excess"
    else:
        dp_status = "ready"

    return {
        "trading_sleeve_pct": sleeve_pct,
        "max_single_swing_pct": max_swing_pct,
        "swing_horizon": swing_horizon,
        "swing_horizon_label": "1–4 Weeks" if swing_horizon == "1-4w" else "1–3 Months",
        "target_dry_powder_pct": target_dp_pct,
        "actual_trading_sleeve_usd": round(actual_trade_usd, 2),
        "actual_trading_sleeve_pct": actual_trade_pct,
        "target_trading_sleeve_usd": target_sleeve_usd,
        "remaining_trading_sleeve_usd": remaining_sleeve_usd,
        "max_single_swing_usd": max_single_swing_usd,
        "max_single_swing_thb": round(max_single_swing_usd * fx_rate, 2),
        "actual_dry_powder_usd": round(actual_cash_usd, 2),
        "actual_dry_powder_pct": actual_dp_pct,
        "target_dry_powder_usd": target_dp_usd,
        "dry_powder_gap_usd": round(max(0.0, target_dp_usd - actual_cash_usd), 2),
        "dry_powder_status": dp_status,
    }


def _compute_allocation_and_next_dca(
    bucket_totals_thb: Dict[str, float],
    total_net_worth_thb: float,
    bucket_config: Dict[str, Dict[str, Any]],
    total_discretionary_dca_thb: float,
) -> Dict[str, Any]:
    """
    Compute current allocation %, optional target allocation %, drift, and an optimal
    'Next Month DCA' rebalance-by-contribution plan (without selling anything).
    """
    targets: Dict[str, Optional[float]] = {
        b: (bucket_config.get(b) or {}).get("target_allocation_pct")
        for b in VALID_WEALTH_BUCKETS
    }
    configured_targets = [v for v in targets.values() if v is not None]
    target_sum = round(sum(configured_targets), 2)
    has_valid_targets = len(configured_targets) > 0 and 99.0 <= target_sum <= 101.0

    current_pcts: Dict[str, float] = {}
    for b in VALID_WEALTH_BUCKETS:
        current_pcts[b] = (
            round((bucket_totals_thb[b] / total_net_worth_thb) * 100.0, 2)
            if total_net_worth_thb > 0
            else 0.0
        )

    # Rebalance-by-contribution math:
    # Target balance after adding D = (Total + D) * target_weight
    # Deficit_b = max(0, TargetBalance_b - CurrentBalance_b)
    # Allocate D proportionally to Deficit_b!
    next_dca_by_bucket: Dict[str, float] = {}
    if has_valid_targets and total_discretionary_dca_thb > 0:
        post_total = total_net_worth_thb + total_discretionary_dca_thb
        deficits: Dict[str, float] = {}
        for b in VALID_WEALTH_BUCKETS:
            t_pct = float(targets[b] or 0.0)
            target_val = post_total * (t_pct / target_sum)
            deficits[b] = max(0.0, target_val - bucket_totals_thb[b])
        total_deficit = sum(deficits.values())
        if total_deficit > 0:
            for b in VALID_WEALTH_BUCKETS:
                next_dca_by_bucket[b] = round(
                    total_discretionary_dca_thb * (deficits[b] / total_deficit), 2
                )
        else:
            for b in VALID_WEALTH_BUCKETS:
                t_pct = float(targets[b] or 0.0)
                next_dca_by_bucket[b] = round(
                    total_discretionary_dca_thb * (t_pct / target_sum), 2
                )
    else:
        for b in VALID_WEALTH_BUCKETS:
            next_dca_by_bucket[b] = round(
                float((bucket_config.get(b) or {}).get("monthly_dca_thb", 0.0)), 2
            )

    rows: List[Dict[str, Any]] = []
    for b in VALID_WEALTH_BUCKETS:
        t_pct = targets[b]
        drift = round(current_pcts[b] - float(t_pct), 2) if t_pct is not None else None
        status = "unconfigured"
        if drift is not None:
            if drift <= -3.0:
                status = "underweight"
            elif drift >= 3.0:
                status = "overweight"
            else:
                status = "on_target"
        rows.append(
            {
                "bucket": b,
                "label": BUCKET_DISPLAY_META[b]["label"],
                "short_label": BUCKET_DISPLAY_META[b]["short_label"],
                "value_thb": round(bucket_totals_thb[b], 2),
                "current_pct": current_pcts[b],
                "target_pct": t_pct,
                "drift_pct": drift,
                "status": status,
                "configured_monthly_dca_thb": round(
                    float((bucket_config.get(b) or {}).get("monthly_dca_thb", 0.0)), 2
                ),
                "suggested_next_dca_thb": next_dca_by_bucket[b],
            }
        )

    return {
        "has_valid_targets": has_valid_targets,
        "target_sum_pct": target_sum,
        "total_monthly_dca_thb": round(total_discretionary_dca_thb, 2),
        "buckets": rows,
    }


def build_money_plan_dashboard(
    profile: Dict[str, Any],
    accounts: List[Dict[str, Any]],
    us_portfolio_summary: Dict[str, Any],
    fx_info: Dict[str, Any],
    snapshots: List[Dict[str, Any]],
    digests: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Assemble the complete live Money Plan state (Net Worth, Buckets, Trajectory, Allocation, Tax)."""
    now_dt = datetime.now(timezone.utc)
    fx_rate = float(fx_info.get("rate") or 34.5)
    if fx_rate <= 0:
        fx_rate = 34.5

    # 1. Live US Portfolio value in USD & THB
    us_total_usd = float(
        us_portfolio_summary.get("total_capital_usd")
        if us_portfolio_summary.get("total_capital_usd") is not None
        else (
            float(us_portfolio_summary.get("total_market_value_usd") or 0.0)
            + float(us_portfolio_summary.get("available_cash_usd") or 0.0)
        )
    )
    us_total_thb = round(us_total_usd * fx_rate, 2)

    # 2. Aggregate manual accounts into buckets with staleness metadata
    bucket_totals_thb: Dict[str, float] = {
        "us_portfolio": us_total_thb,
        "cash_emergency": 0.0,
        "thai_retirement": 0.0,
        "gold_crypto": 0.0,
    }
    liquid_thb = us_total_thb
    retirement_locked_thb = 0.0
    enriched_accounts: List[Dict[str, Any]] = []
    stale_accounts_count = 0
    oldest_checkin_days: Optional[int] = None

    for acc in accounts:
        bal = float(acc.get("balance") or 0.0)
        curr = (acc.get("currency") or "THB").upper()
        bal_thb = round(bal * fx_rate, 2) if curr == "USD" else round(bal, 2)
        bal_usd = round(bal, 2) if curr == "USD" else round(bal / fx_rate, 2)
        b_id = acc["bucket"]
        if b_id in bucket_totals_thb:
            bucket_totals_thb[b_id] = round(bucket_totals_thb[b_id] + bal_thb, 2)

        is_liquid = bool(acc.get("is_liquid", b_id != "thai_retirement"))
        if is_liquid:
            liquid_thb = round(liquid_thb + bal_thb, 2)
        else:
            retirement_locked_thb = round(retirement_locked_thb + bal_thb, 2)

        days_ago = _parse_iso_days_ago(acc.get("last_checked_at"), now_dt)
        is_stale = days_ago is not None and days_ago >= STALE_CHECKIN_DAYS
        if is_stale:
            stale_accounts_count += 1
        if days_ago is not None:
            oldest_checkin_days = (
                days_ago if oldest_checkin_days is None else max(oldest_checkin_days, days_ago)
            )

        enriched_accounts.append(
            {
                **acc,
                "balance_thb": bal_thb,
                "balance_usd": bal_usd,
                "days_since_checkin": days_ago,
                "is_stale": is_stale,
            }
        )

    total_net_worth_thb = round(sum(bucket_totals_thb.values()), 2)
    total_net_worth_usd = round(total_net_worth_thb / fx_rate, 2)

    # 3. Thai Tax & Cashflow Summary
    tax_summary = calculate_thai_tax_summary(
        monthly_gross_salary_thb=profile["monthly_gross_salary_thb"],
        annual_bonus_thb=profile["annual_bonus_thb"],
        pvd_employee_pct=profile["pvd_employee_pct"],
        pvd_employer_pct=profile["pvd_employer_pct"],
        annual_rmf_thb=profile["annual_rmf_thb"],
        annual_thai_esg_thb=profile["annual_thai_esg_thb"],
        other_tax_deductions_thb=profile["other_tax_deductions_thb"],
        sso_annual_thb=profile["sso_annual_thb"],
    )

    # 4. Guardrails & North-Star Metrics
    target_nw = max(1.0, float(profile["target_net_worth_thb"]))
    goal_progress_pct = round((total_net_worth_thb / target_nw) * 100.0, 2)
    gap_to_goal_thb = round(max(0.0, target_nw - total_net_worth_thb), 2)

    monthly_burn = max(0.0, float(profile["monthly_living_burn_thb"]))
    target_runway_months = max(1.0, float(profile["emergency_target_months"]))
    emergency_cash_thb = bucket_totals_thb["cash_emergency"]
    runway_months = (
        round(emergency_cash_thb / monthly_burn, 2) if monthly_burn > 0 else 0.0
    )
    emergency_target_thb = round(monthly_burn * target_runway_months, 2)
    emergency_gap_thb = round(max(0.0, emergency_target_thb - emergency_cash_thb), 2)
    if monthly_burn <= 0:
        runway_status = "unset"
    elif runway_months >= target_runway_months:
        runway_status = "healthy"
    elif runway_months >= target_runway_months * 0.5:
        runway_status = "building"
    else:
        runway_status = "low"

    bucket_cfg = profile["bucket_config"]
    discretionary_dca_by_bucket = {
        b: max(0.0, float((bucket_cfg.get(b) or {}).get("monthly_dca_thb", 0.0)))
        for b in VALID_WEALTH_BUCKETS
    }
    total_discretionary_dca_thb = round(sum(discretionary_dca_by_bucket.values()), 2)

    # Automatic retirement flows (Employee PVD + Employer PVD + prorated RMF/Thai ESG)
    auto_retirement_monthly_thb = round(
        (
            tax_summary["pvd"]["combined_annual_thb"]
            + tax_summary["deductions"]["rmf_thb"]
            + tax_summary["deductions"]["thai_esg_thb"]
        )
        / 12.0,
        2,
    )
    total_monthly_wealth_building_thb = round(
        total_discretionary_dca_thb + auto_retirement_monthly_thb, 2
    )

    monthly_take_home = tax_summary["monthly_take_home_ex_bonus_thb"]
    monthly_investable_surplus = round(monthly_take_home - monthly_burn, 2)
    monthly_unallocated_cashflow = round(
        monthly_investable_surplus - total_discretionary_dca_thb, 2
    )

    # Total savings rate = (discretionary DCA + employee PVD + RMF/ESG monthly) / (take_home + employee PVD)
    monthly_employee_comp_after_tax = (
        monthly_take_home + tax_summary["pvd"]["employee_monthly_thb"]
    )
    monthly_employee_saved = (
        total_discretionary_dca_thb
        + tax_summary["pvd"]["employee_monthly_thb"]
        + (tax_summary["deductions"]["rmf_thb"] + tax_summary["deductions"]["thai_esg_thb"]) / 12.0
    )
    savings_rate_pct = (
        round((monthly_employee_saved / monthly_employee_comp_after_tax) * 100.0, 1)
        if monthly_employee_comp_after_tax > 0
        else 0.0
    )

    # 5. Multi-Bucket Trajectory Simulator (Nominal & Inflation-Adjusted, Bear / Base / Bull)
    current_age = int(profile["current_age"])
    target_age = int(profile["target_age"])
    years = max(1, target_age - current_age)

    annual_returns = {
        b: float((bucket_cfg.get(b) or {}).get("expected_return_pct", 6.0))
        for b in VALID_WEALTH_BUCKETS
    }
    monthly_inflows = {
        b: discretionary_dca_by_bucket[b]
        + (auto_retirement_monthly_thb if b == "thai_retirement" else 0.0)
        for b in VALID_WEALTH_BUCKETS
    }

    # Proportions for bonus & required-DCA solver
    if total_discretionary_dca_thb > 0:
        dca_weights = {
            b: discretionary_dca_by_bucket[b] / total_discretionary_dca_thb
            for b in VALID_WEALTH_BUCKETS
        }
    else:
        dca_weights = {
            "us_portfolio": 1.0,
            "cash_emergency": 0.0,
            "thai_retirement": 0.0,
            "gold_crypto": 0.0,
        }

    # Net annual bonus after marginal tax rate
    marginal_r = float(tax_summary["marginal_tax_bracket_pct"]) / 100.0
    annual_bonus_net_thb = max(0.0, float(profile["annual_bonus_thb"]) * (1.0 - marginal_r))
    growth_pct = float(profile["annual_income_growth_pct"])
    inflation_pct = float(profile["inflation_rate_pct"])
    life_phases = profile.get("life_phases") or []

    nom_bear = _simulate_multi_bucket_path(
        bucket_totals_thb, monthly_inflows, annual_returns, annual_bonus_net_thb,
        dca_weights, growth_pct, years, inflation_pct=0.0, rate_shift_pct=-2.0,
        current_age=current_age, life_phases=life_phases,
        auto_retirement_monthly_thb=auto_retirement_monthly_thb,
    )
    nom_base = _simulate_multi_bucket_path(
        bucket_totals_thb, monthly_inflows, annual_returns, annual_bonus_net_thb,
        dca_weights, growth_pct, years, inflation_pct=0.0, rate_shift_pct=0.0,
        current_age=current_age, life_phases=life_phases,
        auto_retirement_monthly_thb=auto_retirement_monthly_thb,
    )
    nom_bull = _simulate_multi_bucket_path(
        bucket_totals_thb, monthly_inflows, annual_returns, annual_bonus_net_thb,
        dca_weights, growth_pct, years, inflation_pct=0.0, rate_shift_pct=2.0,
        current_age=current_age, life_phases=life_phases,
        auto_retirement_monthly_thb=auto_retirement_monthly_thb,
    )

    real_bear = _simulate_multi_bucket_path(
        bucket_totals_thb, monthly_inflows, annual_returns, annual_bonus_net_thb,
        dca_weights, growth_pct, years, inflation_pct=inflation_pct, rate_shift_pct=-2.0,
        current_age=current_age, life_phases=life_phases,
        auto_retirement_monthly_thb=auto_retirement_monthly_thb,
    )
    real_base = _simulate_multi_bucket_path(
        bucket_totals_thb, monthly_inflows, annual_returns, annual_bonus_net_thb,
        dca_weights, growth_pct, years, inflation_pct=inflation_pct, rate_shift_pct=0.0,
        current_age=current_age, life_phases=life_phases,
        auto_retirement_monthly_thb=auto_retirement_monthly_thb,
    )
    real_bull = _simulate_multi_bucket_path(
        bucket_totals_thb, monthly_inflows, annual_returns, annual_bonus_net_thb,
        dca_weights, growth_pct, years, inflation_pct=inflation_pct, rate_shift_pct=2.0,
        current_age=current_age, life_phases=life_phases,
        auto_retirement_monthly_thb=auto_retirement_monthly_thb,
    )

    # Reverse-engineered Paths to Goal & Milestone Staircase
    current_year = now_dt.year
    eta_age, milestones = _compute_eta_and_milestones(
        target_net_worth_thb=target_nw,
        current_net_worth_thb=total_net_worth_thb,
        start_balances=bucket_totals_thb,
        monthly_inflows=monthly_inflows,
        annual_returns_pct=annual_returns,
        annual_bonus_net_thb=annual_bonus_net_thb,
        bonus_weights=dca_weights,
        annual_growth_pct=growth_pct,
        current_age=current_age,
        current_year=current_year,
        life_phases=life_phases,
        auto_retirement_monthly_thb=auto_retirement_monthly_thb,
    )
    required_ramp_pct = _solve_required_annual_ramp_pct(
        target_net_worth_thb=target_nw,
        start_balances=bucket_totals_thb,
        monthly_inflows=monthly_inflows,
        annual_returns_pct=annual_returns,
        annual_bonus_net_thb=annual_bonus_net_thb,
        bonus_weights=dca_weights,
        years=years,
    )
    trading_profile = _compute_trading_profile_summary(
        profile=profile,
        us_portfolio_summary=us_portfolio_summary,
        us_total_usd=us_total_usd,
        fx_rate=fx_rate,
    )

    # Required discretionary DCA to hit target_net_worth_thb at Base CAGR
    required_discretionary_dca_thb = _solve_required_extra_monthly_dca(
        target_net_worth_thb=target_nw,
        start_balances=bucket_totals_thb,
        fixed_retirement_monthly_thb=auto_retirement_monthly_thb,
        dca_weights=dca_weights,
        annual_returns_pct=annual_returns,
        annual_bonus_net_thb=annual_bonus_net_thb,
        bonus_weights=dca_weights,
        annual_growth_pct=growth_pct,
        years=years,
    )

    # Build target-path checkpoints using required DCA so milestones follow realistic compounding
    req_inflows = {
        b: required_discretionary_dca_thb * dca_weights[b]
        + (auto_retirement_monthly_thb if b == "thai_retirement" else 0.0)
        for b in VALID_WEALTH_BUCKETS
    }
    target_path = _simulate_multi_bucket_path(
        bucket_totals_thb, req_inflows, annual_returns, annual_bonus_net_thb,
        dca_weights, growth_pct, years, inflation_pct=0.0, rate_shift_pct=0.0,
    )

    trajectory_points: List[Dict[str, Any]] = []
    for idx in range(years + 1):
        trajectory_points.append(
            {
                "year_offset": idx,
                "calendar_year": current_year + idx,
                "age": current_age + idx,
                "nominal_bear_thb": nom_bear[idx]["total_thb"],
                "nominal_base_thb": nom_base[idx]["total_thb"],
                "nominal_bull_thb": nom_bull[idx]["total_thb"],
                "real_bear_thb": real_bear[idx]["total_thb"],
                "real_base_thb": real_base[idx]["total_thb"],
                "real_bull_thb": real_bull[idx]["total_thb"],
                "checkpoint_target_thb": target_path[idx]["total_thb"],
            }
        )

    projected_base_at_target = nom_base[-1]["total_thb"]
    projected_real_at_target = real_base[-1]["total_thb"]
    projected_gap_at_target = round(projected_base_at_target - target_nw, 2)
    on_track = projected_base_at_target >= target_nw
    monthly_dca_gap_thb = round(required_discretionary_dca_thb - total_discretionary_dca_thb, 2)

    # Weighted expected CAGR based on current wealth (fallback to DCA weights)
    if total_net_worth_thb > 0:
        blended_cagr_pct = round(
            sum((bucket_totals_thb[b] / total_net_worth_thb) * annual_returns[b] for b in VALID_WEALTH_BUCKETS),
            2,
        )
    else:
        blended_cagr_pct = round(
            sum(dca_weights[b] * annual_returns[b] for b in VALID_WEALTH_BUCKETS),
            2,
        )

    # 6. Allocation Drift & Next DCA Guide
    allocation = _compute_allocation_and_next_dca(
        bucket_totals_thb=bucket_totals_thb,
        total_net_worth_thb=total_net_worth_thb,
        bucket_config=bucket_cfg,
        total_discretionary_dca_thb=total_discretionary_dca_thb,
    )

    # 7. Bucket Cards Summary
    buckets_detail: List[Dict[str, Any]] = []
    for b in VALID_WEALTH_BUCKETS:
        meta = BUCKET_DISPLAY_META[b]
        cfg = bucket_cfg.get(b) or {}
        b_accounts = [a for a in enriched_accounts if a["bucket"] == b]
        b_thb = bucket_totals_thb[b]
        buckets_detail.append(
            {
                **meta,
                "value_thb": b_thb,
                "value_usd": round(b_thb / fx_rate, 2),
                "weight_pct": round((b_thb / total_net_worth_thb) * 100.0, 2)
                if total_net_worth_thb > 0
                else 0.0,
                "expected_return_pct": float(cfg.get("expected_return_pct", 6.0)),
                "monthly_dca_thb": float(cfg.get("monthly_dca_thb", 0.0)),
                "target_allocation_pct": cfg.get("target_allocation_pct"),
                "accounts": b_accounts,
                "account_count": (
                    int(us_portfolio_summary.get("holding_count") or 0)
                    if b == "us_portfolio"
                    else len(b_accounts)
                ),
            }
        )

    return {
        "fx": fx_info,
        "profile": profile,
        "summary": {
            "total_net_worth_thb": total_net_worth_thb,
            "total_net_worth_usd": total_net_worth_usd,
            "liquid_net_worth_thb": liquid_thb,
            "liquid_net_worth_usd": round(liquid_thb / fx_rate, 2),
            "retirement_locked_thb": retirement_locked_thb,
            "retirement_locked_usd": round(retirement_locked_thb / fx_rate, 2),
            "liquid_pct": round((liquid_thb / total_net_worth_thb) * 100.0, 1)
            if total_net_worth_thb > 0
            else 0.0,
            "us_portfolio_thb": us_total_thb,
            "us_portfolio_usd": round(us_total_usd, 2),
            "target_net_worth_thb": target_nw,
            "goal_progress_pct": goal_progress_pct,
            "gap_to_goal_thb": gap_to_goal_thb,
            "years_to_target": years,
            "on_track": on_track,
            "projected_base_at_target_thb": projected_base_at_target,
            "projected_real_at_target_thb": projected_real_at_target,
            "projected_gap_at_target_thb": projected_gap_at_target,
            "blended_cagr_pct": blended_cagr_pct,
            "emergency_cash_thb": emergency_cash_thb,
            "emergency_target_thb": emergency_target_thb,
            "emergency_gap_thb": emergency_gap_thb,
            "runway_months": runway_months,
            "target_runway_months": target_runway_months,
            "runway_status": runway_status,
            "stale_accounts_count": stale_accounts_count,
            "oldest_checkin_days": oldest_checkin_days,
        },
        "cashflow": {
            "monthly_gross_salary_thb": float(profile["monthly_gross_salary_thb"]),
            "monthly_take_home_ex_bonus_thb": monthly_take_home,
            "monthly_living_burn_thb": monthly_burn,
            "monthly_investable_surplus_thb": monthly_investable_surplus,
            "total_discretionary_dca_thb": total_discretionary_dca_thb,
            "auto_retirement_monthly_thb": auto_retirement_monthly_thb,
            "total_monthly_wealth_building_thb": total_monthly_wealth_building_thb,
            "monthly_unallocated_cashflow_thb": monthly_unallocated_cashflow,
            "required_discretionary_dca_thb": required_discretionary_dca_thb,
            "monthly_dca_gap_thb": monthly_dca_gap_thb,
            "savings_rate_pct": savings_rate_pct,
            "annual_bonus_gross_thb": float(profile["annual_bonus_thb"]),
            "annual_bonus_net_est_thb": round(annual_bonus_net_thb, 2),
        },
        "buckets": buckets_detail,
        "accounts": enriched_accounts,
        "allocation": allocation,
        "trajectory": {
            "current_age": current_age,
            "target_age": target_age,
            "years": years,
            "inflation_rate_pct": inflation_pct,
            "annual_income_growth_pct": growth_pct,
            "uses_life_phases": len(life_phases) > 0,
            "eta_age_at_current_pace": eta_age,
            "required_annual_dca_ramp_pct": required_ramp_pct,
            "projected_bear_at_target_thb": nom_bear[-1]["total_thb"],
            "projected_base_at_target_thb": nom_base[-1]["total_thb"],
            "projected_bull_at_target_thb": nom_bull[-1]["total_thb"],
            "projected_real_base_at_target_thb": real_base[-1]["total_thb"],
            "points": trajectory_points,
        },
        "milestones": milestones,
        "trading_profile": trading_profile,
        "tax": tax_summary,
        "snapshots": snapshots,
        "digests": digests or [],
    }
