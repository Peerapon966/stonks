from typing import Any, Dict, List, Optional, Tuple

THAI_TAX_BRACKETS: List[Tuple[float, Optional[float], float]] = [
    (0.0, 150_000.0, 0.00),
    (150_000.0, 300_000.0, 0.05),
    (300_000.0, 500_000.0, 0.10),
    (500_000.0, 750_000.0, 0.15),
    (750_000.0, 1_000_000.0, 0.20),
    (1_000_000.0, 2_000_000.0, 0.25),
    (2_000_000.0, 5_000_000.0, 0.30),
    (5_000_000.0, None, 0.35),
]

STANDARD_EXPENSE_RATE = 0.50
STANDARD_EXPENSE_CAP = 100_000.0
PERSONAL_ALLOWANCE = 60_000.0
SSO_MAX_DEDUCTION = 9_000.0
RETIREMENT_COMBINED_CAP = 500_000.0
THAI_ESG_CAP = 300_000.0


def compute_progressive_thai_tax(net_taxable_income_thb: float) -> Dict[str, Any]:
    """Compute exact progressive Thai personal income tax and bracket breakdown."""
    taxable = max(0.0, float(net_taxable_income_thb))
    total_tax = 0.0
    marginal_rate = 0.0
    next_threshold: Optional[float] = 150_000.0
    next_rate: Optional[float] = 5.0
    breakdown: List[Dict[str, Any]] = []

    for idx, (low, high, rate) in enumerate(THAI_TAX_BRACKETS):
        if taxable <= low:
            band_income = 0.0
        elif high is None:
            band_income = taxable - low
        else:
            band_income = min(taxable, high) - low

        band_tax = band_income * rate
        total_tax += band_tax

        is_current_band = False
        if high is None:
            is_current_band = taxable > low
        elif low == 0.0:
            is_current_band = taxable <= high
        else:
            is_current_band = low < taxable <= high

        if is_current_band:
            marginal_rate = rate * 100.0
            if idx + 1 < len(THAI_TAX_BRACKETS):
                next_threshold = THAI_TAX_BRACKETS[idx + 1][0]
                next_rate = THAI_TAX_BRACKETS[idx + 1][2] * 100.0
            else:
                next_threshold = None
                next_rate = None

        breakdown.append(
            {
                "min_thb": low,
                "max_thb": high,
                "rate_pct": round(rate * 100.0, 1),
                "taxable_in_band_thb": round(band_income, 2),
                "tax_in_band_thb": round(band_tax, 2),
                "is_current_band": is_current_band,
            }
        )

    headroom = (
        max(0.0, round(next_threshold - taxable, 2))
        if next_threshold is not None
        else None
    )

    return {
        "net_taxable_income_thb": round(taxable, 2),
        "estimated_annual_tax_thb": round(total_tax, 2),
        "marginal_tax_bracket_pct": round(marginal_rate, 1),
        "next_bracket_threshold_thb": next_threshold,
        "next_bracket_rate_pct": next_rate,
        "headroom_to_next_bracket_thb": headroom,
        "brackets": breakdown,
    }


def calculate_thai_tax_summary(
    monthly_gross_salary_thb: float,
    annual_bonus_thb: float = 0.0,
    pvd_employee_pct: float = 0.0,
    pvd_employer_pct: float = 0.0,
    annual_rmf_thb: float = 0.0,
    annual_thai_esg_thb: float = 0.0,
    other_tax_deductions_thb: float = 0.0,
    sso_annual_thb: float = 9_000.0,
) -> Dict[str, Any]:
    """
    Calculate annual Thai Personal Income Tax, deduction utilization, employer PVD match,
    and realistic monthly take-home cashflow.
    """
    monthly_salary = max(0.0, float(monthly_gross_salary_thb))
    annual_salary = monthly_salary * 12.0
    bonus = max(0.0, float(annual_bonus_thb))
    annual_gross = annual_salary + bonus

    emp_pct = max(0.0, min(15.0, float(pvd_employee_pct)))
    er_pct = max(0.0, min(15.0, float(pvd_employer_pct)))

    expense_deduction = min(annual_gross * STANDARD_EXPENSE_RATE, STANDARD_EXPENSE_CAP)
    personal_allowance = PERSONAL_ALLOWANCE
    sso_deduction = min(max(0.0, float(sso_annual_thb)), SSO_MAX_DEDUCTION)

    # Employee PVD contribution (deductible up to 15% of salary and 500k combined cap)
    pvd_employee_annual = annual_salary * (emp_pct / 100.0)
    pvd_employee_deductible = min(
        pvd_employee_annual,
        annual_salary * 0.15,
        RETIREMENT_COMBINED_CAP,
    )

    # Employer PVD match (tax-free wealth inflow; does not consume employee tax cap)
    pvd_employer_annual = annual_salary * (er_pct / 100.0)

    # RMF shares the 500k combined retirement ceiling with Employee PVD (and max 30% income)
    rmf_cap_by_income = annual_gross * 0.30
    rmf_remaining_cap = max(0.0, RETIREMENT_COMBINED_CAP - pvd_employee_deductible)
    rmf_deductible = min(max(0.0, float(annual_rmf_thb)), rmf_cap_by_income, rmf_remaining_cap)

    retirement_deduction_used = pvd_employee_deductible + rmf_deductible
    retirement_effective_cap = min(
        RETIREMENT_COMBINED_CAP,
        max(pvd_employee_deductible, annual_gross * 0.30),
    )
    remaining_retirement_quota = max(
        0.0,
        min(RETIREMENT_COMBINED_CAP - retirement_deduction_used, max(0.0, annual_gross * 0.30 - rmf_deductible)),
    )

    # Thai ESG has its own 30% / 300k ceiling separate from PVD/RMF
    thai_esg_max_eligible = min(annual_gross * 0.30, THAI_ESG_CAP)
    thai_esg_deductible = min(max(0.0, float(annual_thai_esg_thb)), thai_esg_max_eligible)
    remaining_thai_esg_quota = max(0.0, thai_esg_max_eligible - thai_esg_deductible)

    other_deductions = max(0.0, float(other_tax_deductions_thb))

    total_deductions = (
        expense_deduction
        + personal_allowance
        + sso_deduction
        + pvd_employee_deductible
        + rmf_deductible
        + thai_esg_deductible
        + other_deductions
    )

    net_taxable = max(0.0, annual_gross - total_deductions)
    prog = compute_progressive_thai_tax(net_taxable)

    annual_tax = prog["estimated_annual_tax_thb"]
    effective_rate_pct = (annual_tax / annual_gross * 100.0) if annual_gross > 0 else 0.0

    # Monthly take-home cash (excluding bonus, after employee PVD, SSO, and prorated monthly tax)
    monthly_pvd_employee = pvd_employee_annual / 12.0
    monthly_pvd_employer = pvd_employer_annual / 12.0
    monthly_sso = sso_deduction / 12.0
    monthly_tax_avg = annual_tax / 12.0
    monthly_take_home_ex_bonus = max(
        0.0, monthly_salary - monthly_pvd_employee - monthly_sso - monthly_tax_avg
    )
    annual_net_cash_incl_bonus = max(
        0.0, annual_gross - pvd_employee_annual - sso_deduction - annual_tax
    )

    # How much extra deduction would drop the user down to the bracket floor below current marginal rate
    amount_in_top_band = 0.0
    for b in prog["brackets"]:
        if b["is_current_band"] and b["rate_pct"] > 0:
            amount_in_top_band = b["taxable_in_band_thb"]
            break

    return {
        "annual_salary_thb": round(annual_salary, 2),
        "annual_bonus_thb": round(bonus, 2),
        "annual_gross_thb": round(annual_gross, 2),
        "deductions": {
            "expense_deduction_thb": round(expense_deduction, 2),
            "personal_allowance_thb": round(personal_allowance, 2),
            "sso_thb": round(sso_deduction, 2),
            "pvd_employee_thb": round(pvd_employee_deductible, 2),
            "rmf_thb": round(rmf_deductible, 2),
            "thai_esg_thb": round(thai_esg_deductible, 2),
            "other_thb": round(other_deductions, 2),
            "total_deductions_thb": round(total_deductions, 2),
        },
        "pvd": {
            "employee_pct": round(emp_pct, 2),
            "employer_pct": round(er_pct, 2),
            "employee_monthly_thb": round(monthly_pvd_employee, 2),
            "employer_monthly_thb": round(monthly_pvd_employer, 2),
            "employee_annual_thb": round(pvd_employee_annual, 2),
            "employer_annual_thb": round(pvd_employer_annual, 2),
            "combined_annual_thb": round(pvd_employee_annual + pvd_employer_annual, 2),
        },
        "quotas": {
            "retirement_used_thb": round(retirement_deduction_used, 2),
            "retirement_cap_thb": round(retirement_effective_cap, 2),
            "remaining_retirement_quota_thb": round(remaining_retirement_quota, 2),
            "thai_esg_used_thb": round(thai_esg_deductible, 2),
            "thai_esg_cap_thb": round(thai_esg_max_eligible, 2),
            "remaining_thai_esg_quota_thb": round(remaining_thai_esg_quota, 2),
        },
        "net_taxable_income_thb": prog["net_taxable_income_thb"],
        "estimated_annual_tax_thb": annual_tax,
        "estimated_monthly_tax_thb": round(monthly_tax_avg, 2),
        "effective_tax_rate_pct": round(effective_rate_pct, 2),
        "marginal_tax_bracket_pct": prog["marginal_tax_bracket_pct"],
        "next_bracket_threshold_thb": prog["next_bracket_threshold_thb"],
        "next_bracket_rate_pct": prog["next_bracket_rate_pct"],
        "headroom_to_next_bracket_thb": prog["headroom_to_next_bracket_thb"],
        "amount_in_top_band_thb": round(amount_in_top_band, 2),
        "monthly_take_home_ex_bonus_thb": round(monthly_take_home_ex_bonus, 2),
        "annual_net_cash_incl_bonus_thb": round(annual_net_cash_incl_bonus, 2),
        "brackets": prog["brackets"],
    }


def _future_value_growing_monthly(
    monthly_contrib: float,
    annual_return_pct: float,
    annual_growth_pct: float,
    years: int,
) -> float:
    """Closed-form O(1) future value of a monthly contribution stepping up annually by annual_growth_pct."""
    if years <= 0 or monthly_contrib == 0:
        return 0.0
    r_m = (1.0 + annual_return_pct / 100.0) ** (1.0 / 12.0) - 1.0
    a = (1.0 + r_m) ** 12
    k = ((a - 1.0) / r_m) if abs(r_m) > 1e-12 else 12.0
    g = 1.0 + annual_growth_pct / 100.0
    if abs(a - g) < 1e-12:
        geom = years * (a ** (years - 1))
    else:
        geom = (a ** years - g ** years) / (a - g)
    return monthly_contrib * k * geom


def simulate_pvd_tax_tradeoff(
    profile: Dict[str, Any],
    candidate_pvd_employee_pct: float,
    candidate_pvd_employer_pct: Optional[float] = None,
    candidate_annual_rmf_thb: Optional[float] = None,
    candidate_annual_thai_esg_thb: Optional[float] = None,
    redirect_return_pct: Optional[float] = None,
    pvd_return_pct: Optional[float] = None,
    precomputed_baseline: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Compare current baseline PVD/RMF/Thai ESG setup against a candidate scenario
    (e.g., dropping Employee PVD from 15% -> 3% while keeping 7% Employer Match,
    and investing the after-tax freed cash into US stocks or Thai ESG).
    """
    baseline = precomputed_baseline or calculate_thai_tax_summary(
        monthly_gross_salary_thb=profile["monthly_gross_salary_thb"],
        annual_bonus_thb=profile["annual_bonus_thb"],
        pvd_employee_pct=profile["pvd_employee_pct"],
        pvd_employer_pct=profile["pvd_employer_pct"],
        annual_rmf_thb=profile["annual_rmf_thb"],
        annual_thai_esg_thb=profile["annual_thai_esg_thb"],
        other_tax_deductions_thb=profile["other_tax_deductions_thb"],
        sso_annual_thb=profile["sso_annual_thb"],
    )

    cand_er_pct = (
        profile["pvd_employer_pct"]
        if candidate_pvd_employer_pct is None
        else float(candidate_pvd_employer_pct)
    )
    cand_rmf = (
        profile["annual_rmf_thb"]
        if candidate_annual_rmf_thb is None
        else max(0.0, float(candidate_annual_rmf_thb))
    )
    cand_esg = (
        profile["annual_thai_esg_thb"]
        if candidate_annual_thai_esg_thb is None
        else max(0.0, float(candidate_annual_thai_esg_thb))
    )

    candidate = calculate_thai_tax_summary(
        monthly_gross_salary_thb=profile["monthly_gross_salary_thb"],
        annual_bonus_thb=profile["annual_bonus_thb"],
        pvd_employee_pct=candidate_pvd_employee_pct,
        pvd_employer_pct=cand_er_pct,
        annual_rmf_thb=cand_rmf,
        annual_thai_esg_thb=cand_esg,
        other_tax_deductions_thb=profile["other_tax_deductions_thb"],
        sso_annual_thb=profile["sso_annual_thb"],
    )

    bucket_cfg = profile.get("bucket_config") or {}
    ret_pvd = (
        float(pvd_return_pct)
        if pvd_return_pct is not None
        else float((bucket_cfg.get("thai_retirement") or {}).get("expected_return_pct", 6.0))
    )
    ret_redirect = (
        float(redirect_return_pct)
        if redirect_return_pct is not None
        else float((bucket_cfg.get("us_portfolio") or {}).get("expected_return_pct", 10.0))
    )

    years = max(1, int(profile["target_age"]) - int(profile["current_age"]))
    growth_pct = float(profile.get("annual_income_growth_pct", 0.0))

    annual_tax_delta = candidate["estimated_annual_tax_thb"] - baseline["estimated_annual_tax_thb"]
    # Net cash freed (or absorbed) each year after PVD, RMF, Thai ESG, and Tax changes
    base_tax_advantaged_outflow = (
        baseline["pvd"]["employee_annual_thb"]
        + baseline["deductions"]["rmf_thb"]
        + baseline["deductions"]["thai_esg_thb"]
    )
    cand_tax_advantaged_outflow = (
        candidate["pvd"]["employee_annual_thb"]
        + candidate["deductions"]["rmf_thb"]
        + candidate["deductions"]["thai_esg_thb"]
    )
    annual_liquid_cash_delta = (
        (base_tax_advantaged_outflow - cand_tax_advantaged_outflow) - annual_tax_delta
    )
    monthly_liquid_cash_delta = annual_liquid_cash_delta / 12.0

    # Compare future value of the *total wealth flows* under baseline vs candidate over `years`
    # Flow 1: Tax-advantaged retirement inflows (Employee PVD + Employer PVD + RMF + Thai ESG) compounding at ret_pvd
    base_ret_monthly = (
        baseline["pvd"]["combined_annual_thb"]
        + baseline["deductions"]["rmf_thb"]
        + baseline["deductions"]["thai_esg_thb"]
    ) / 12.0
    cand_ret_monthly = (
        candidate["pvd"]["combined_annual_thb"]
        + candidate["deductions"]["rmf_thb"]
        + candidate["deductions"]["thai_esg_thb"]
    ) / 12.0

    # Flow 2: Whatever extra after-tax liquid cash is freed in the candidate goes into redirect bucket (or vice versa)
    base_liquid_extra_m = max(0.0, -monthly_liquid_cash_delta)
    cand_liquid_extra_m = max(0.0, monthly_liquid_cash_delta)

    base_fv = _future_value_growing_monthly(base_ret_monthly, ret_pvd, growth_pct, years) + (
        _future_value_growing_monthly(base_liquid_extra_m, ret_redirect, growth_pct, years)
    )
    cand_fv = _future_value_growing_monthly(cand_ret_monthly, ret_pvd, growth_pct, years) + (
        _future_value_growing_monthly(cand_liquid_extra_m, ret_redirect, growth_pct, years)
    )
    fv_delta = cand_fv - base_fv

    # O(Y) incremental crossover/break-even scan (replaces O(Y^2 * 12) loop)
    breakeven_year: Optional[int] = None
    if annual_tax_delta > 0 and cand_liquid_extra_m > 0:
        r_pvd_m = (1.0 + ret_pvd / 100.0) ** (1.0 / 12.0) - 1.0
        a_pvd = (1.0 + r_pvd_m) ** 12
        k_pvd = ((a_pvd - 1.0) / r_pvd_m) if abs(r_pvd_m) > 1e-12 else 12.0

        r_red_m = (1.0 + ret_redirect / 100.0) ** (1.0 / 12.0) - 1.0
        a_red = (1.0 + r_red_m) ** 12
        k_red = ((a_red - 1.0) / r_red_m) if abs(r_red_m) > 1e-12 else 12.0

        g_mult = 1.0 + growth_pct / 100.0
        b_bal = 0.0
        c_pvd = 0.0
        c_red = 0.0
        step = 1.0
        for y in range(1, max(years, 25) + 1):
            b_bal = b_bal * a_pvd + (base_ret_monthly * step) * k_pvd
            c_pvd = c_pvd * a_pvd + (cand_ret_monthly * step) * k_pvd
            c_red = c_red * a_red + (cand_liquid_extra_m * step) * k_red
            if (c_pvd + c_red) >= b_bal:
                breakeven_year = y
                break
            step *= g_mult

    crossed_higher_bracket = (
        candidate["marginal_tax_bracket_pct"] > baseline["marginal_tax_bracket_pct"]
    )
    thai_esg_to_avoid_cliff = 0.0
    if crossed_higher_bracket:
        # Amount in candidate's top band capped by remaining Thai ESG quota
        thai_esg_to_avoid_cliff = min(
            candidate["amount_in_top_band_thb"],
            candidate["quotas"]["remaining_thai_esg_quota_thb"],
        )

    return {
        "years_to_target": years,
        "pvd_return_pct": round(ret_pvd, 2),
        "redirect_return_pct": round(ret_redirect, 2),
        "baseline": baseline,
        "candidate": candidate,
        "comparison": {
            "annual_tax_delta_thb": round(annual_tax_delta, 2),
            "monthly_liquid_cash_delta_thb": round(monthly_liquid_cash_delta, 2),
            "annual_liquid_cash_delta_thb": round(annual_liquid_cash_delta, 2),
            "baseline_marginal_pct": baseline["marginal_tax_bracket_pct"],
            "candidate_marginal_pct": candidate["marginal_tax_bracket_pct"],
            "crossed_higher_bracket": crossed_higher_bracket,
            "thai_esg_to_stay_below_cliff_thb": round(thai_esg_to_avoid_cliff, 2),
            "baseline_flow_fv_at_target_thb": round(base_fv, 2),
            "candidate_flow_fv_at_target_thb": round(cand_fv, 2),
            "net_wealth_delta_at_target_thb": round(fv_delta, 2),
            "breakeven_years": breakeven_year,
            "winner": "candidate" if fv_delta > 0 else ("baseline" if fv_delta < 0 else "tie"),
        },
    }
