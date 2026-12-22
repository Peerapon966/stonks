from typing import Any, Dict, List, Optional, Tuple

THAI_TAX_BRACKETS: List[Tuple[float, Optional[float], float]] = [
    (0.0, 150_000.0, 0.00), (150_000.0, 300_000.0, 0.05), (300_000.0, 500_000.0, 0.10),
    (500_000.0, 750_000.0, 0.15), (750_000.0, 1_000_000.0, 0.20), (1_000_000.0, 2_000_000.0, 0.25),
    (2_000_000.0, 5_000_000.0, 0.30), (5_000_000.0, None, 0.35),
]
STANDARD_EXPENSE_RATE, STANDARD_EXPENSE_CAP = 0.50, 100_000.0
PERSONAL_ALLOWANCE, SSO_MAX_DEDUCTION = 60_000.0, 9_000.0
RETIREMENT_COMBINED_CAP, THAI_ESG_CAP = 500_000.0, 300_000.0


def compute_progressive_thai_tax(net_taxable_income_thb: float) -> Dict[str, Any]:
    taxable = max(0.0, float(net_taxable_income_thb))
    total_tax = marginal_rate = 0.0
    next_threshold: Optional[float] = 150_000.0
    next_rate: Optional[float] = 5.0
    breakdown: List[Dict[str, Any]] = []

    for idx, (low, high, rate) in enumerate(THAI_TAX_BRACKETS):
        band_income = 0.0 if taxable <= low else (taxable - low if high is None else min(taxable, high) - low)
        band_tax = band_income * rate
        total_tax += band_tax
        is_curr = (taxable > low) if high is None else (taxable <= high if low == 0.0 else low < taxable <= high)
        if is_curr:
            marginal_rate = rate * 100.0
            if idx + 1 < len(THAI_TAX_BRACKETS):
                next_threshold, next_rate = THAI_TAX_BRACKETS[idx + 1][0], THAI_TAX_BRACKETS[idx + 1][2] * 100.0
            else:
                next_threshold = next_rate = None
        breakdown.append({
            "min_thb": low, "max_thb": high, "rate_pct": round(rate * 100.0, 1),
            "taxable_in_band_thb": round(band_income, 2), "tax_in_band_thb": round(band_tax, 2), "is_current_band": is_curr,
        })

    return {
        "net_taxable_income_thb": round(taxable, 2), "estimated_annual_tax_thb": round(total_tax, 2),
        "marginal_tax_bracket_pct": round(marginal_rate, 1), "next_bracket_threshold_thb": next_threshold,
        "next_bracket_rate_pct": next_rate,
        "headroom_to_next_bracket_thb": max(0.0, round(next_threshold - taxable, 2)) if next_threshold is not None else None,
        "brackets": breakdown,
    }


def calculate_thai_tax_summary(
    monthly_gross_salary_thb: float, annual_bonus_thb: float = 0.0,
    pvd_employee_pct: float = 0.0, pvd_employer_pct: float = 0.0,
    annual_rmf_thb: float = 0.0, annual_thai_esg_thb: float = 0.0,
    other_tax_deductions_thb: float = 0.0, sso_annual_thb: float = 9_000.0,
) -> Dict[str, Any]:
    monthly_salary = max(0.0, float(monthly_gross_salary_thb))
    annual_salary, bonus = monthly_salary * 12.0, max(0.0, float(annual_bonus_thb))
    annual_gross = annual_salary + bonus
    emp_pct, er_pct = max(0.0, min(15.0, float(pvd_employee_pct))), max(0.0, min(15.0, float(pvd_employer_pct)))

    expense_ded = min(annual_gross * STANDARD_EXPENSE_RATE, STANDARD_EXPENSE_CAP)
    sso_ded = min(max(0.0, float(sso_annual_thb)), SSO_MAX_DEDUCTION)
    pvd_emp_ann = annual_salary * (emp_pct / 100.0)
    pvd_emp_ded = min(pvd_emp_ann, annual_salary * 0.15, RETIREMENT_COMBINED_CAP)
    pvd_er_ann = annual_salary * (er_pct / 100.0)

    rmf_ded = min(max(0.0, float(annual_rmf_thb)), annual_gross * 0.30, max(0.0, RETIREMENT_COMBINED_CAP - pvd_emp_ded))
    ret_used = pvd_emp_ded + rmf_ded
    ret_cap = min(RETIREMENT_COMBINED_CAP, max(pvd_emp_ded, annual_gross * 0.30))
    ret_rem = max(0.0, min(RETIREMENT_COMBINED_CAP - ret_used, max(0.0, annual_gross * 0.30 - rmf_ded)))

    esg_cap = min(annual_gross * 0.30, THAI_ESG_CAP)
    esg_ded = min(max(0.0, float(annual_thai_esg_thb)), esg_cap)
    other_ded = max(0.0, float(other_tax_deductions_thb))

    total_ded = expense_ded + PERSONAL_ALLOWANCE + sso_ded + pvd_emp_ded + rmf_ded + esg_ded + other_ded
    prog = compute_progressive_thai_tax(max(0.0, annual_gross - total_ded))
    annual_tax = prog["estimated_annual_tax_thb"]
    m_pvd_emp, m_pvd_er, m_tax = pvd_emp_ann / 12.0, pvd_er_ann / 12.0, annual_tax / 12.0
    amount_in_top = next((b["taxable_in_band_thb"] for b in prog["brackets"] if b["is_current_band"] and b["rate_pct"] > 0), 0.0)

    return {
        "annual_salary_thb": round(annual_salary, 2), "annual_bonus_thb": round(bonus, 2), "annual_gross_thb": round(annual_gross, 2),
        "deductions": {
            "expense_deduction_thb": round(expense_ded, 2), "personal_allowance_thb": round(PERSONAL_ALLOWANCE, 2),
            "sso_thb": round(sso_ded, 2), "pvd_employee_thb": round(pvd_emp_ded, 2),
            "rmf_thb": round(rmf_ded, 2), "thai_esg_thb": round(esg_ded, 2),
            "other_thb": round(other_ded, 2), "total_deductions_thb": round(total_ded, 2),
        },
        "pvd": {
            "employee_pct": round(emp_pct, 2), "employer_pct": round(er_pct, 2),
            "employee_monthly_thb": round(m_pvd_emp, 2), "employer_monthly_thb": round(m_pvd_er, 2),
            "employee_annual_thb": round(pvd_emp_ann, 2), "employer_annual_thb": round(pvd_er_ann, 2),
            "combined_annual_thb": round(pvd_emp_ann + pvd_er_ann, 2),
        },
        "quotas": {
            "retirement_used_thb": round(ret_used, 2), "retirement_cap_thb": round(ret_cap, 2),
            "remaining_retirement_quota_thb": round(ret_rem, 2), "thai_esg_used_thb": round(esg_ded, 2),
            "thai_esg_cap_thb": round(esg_cap, 2), "remaining_thai_esg_quota_thb": round(max(0.0, esg_cap - esg_ded), 2),
        },
        "net_taxable_income_thb": prog["net_taxable_income_thb"], "estimated_annual_tax_thb": annual_tax,
        "estimated_monthly_tax_thb": round(m_tax, 2),
        "effective_tax_rate_pct": round((annual_tax / annual_gross * 100.0) if annual_gross > 0 else 0.0, 2),
        "marginal_tax_bracket_pct": prog["marginal_tax_bracket_pct"],
        "next_bracket_threshold_thb": prog["next_bracket_threshold_thb"],
        "next_bracket_rate_pct": prog["next_bracket_rate_pct"],
        "headroom_to_next_bracket_thb": prog["headroom_to_next_bracket_thb"],
        "amount_in_top_band_thb": round(amount_in_top, 2),
        "monthly_take_home_ex_bonus_thb": round(max(0.0, monthly_salary - m_pvd_emp - sso_ded / 12.0 - m_tax), 2),
        "annual_net_cash_incl_bonus_thb": round(max(0.0, annual_gross - pvd_emp_ann - sso_ded - annual_tax), 2),
        "brackets": prog["brackets"],
    }


def annual_compounding_factors(annual_return_pct: float, inflation_pct: float = 0.0) -> Tuple[float, float]:
    nom_r, infl = float(annual_return_pct) / 100.0, max(0.0, float(inflation_pct)) / 100.0
    eff_r = ((1.0 + nom_r) / (1.0 + infl) - 1.0) if infl > 0 else nom_r
    r_m = (1.0 + eff_r) ** (1.0 / 12.0) - 1.0
    a = (1.0 + r_m) ** 12
    return a, (((a - 1.0) / r_m) if abs(r_m) > 1e-12 else 12.0)


def calculate_thai_tax_from_profile(profile: Dict[str, Any], **overrides: Any) -> Dict[str, Any]:
    keys = ("monthly_gross_salary_thb", "annual_bonus_thb", "pvd_employee_pct", "pvd_employer_pct", "annual_rmf_thb", "annual_thai_esg_thb", "other_tax_deductions_thb", "sso_annual_thb")
    return calculate_thai_tax_summary(**{k: (overrides[k] if overrides.get(k) is not None else profile[k]) for k in keys})


def _future_value_growing_monthly(monthly_contrib: float, annual_return_pct: float, annual_growth_pct: float, years: int) -> float:
    if years <= 0 or monthly_contrib == 0: return 0.0
    a, k = annual_compounding_factors(annual_return_pct)
    g = 1.0 + annual_growth_pct / 100.0
    geom = years * (a ** (years - 1)) if abs(a - g) < 1e-12 else (a ** years - g ** years) / (a - g)
    return monthly_contrib * k * geom


def simulate_pvd_tax_tradeoff(
    profile: Dict[str, Any], candidate_pvd_employee_pct: float,
    candidate_pvd_employer_pct: Optional[float] = None, candidate_annual_rmf_thb: Optional[float] = None,
    candidate_annual_thai_esg_thb: Optional[float] = None, redirect_return_pct: Optional[float] = None,
    pvd_return_pct: Optional[float] = None, precomputed_baseline: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    baseline = precomputed_baseline or calculate_thai_tax_from_profile(profile)
    candidate = calculate_thai_tax_from_profile(
        profile,
        pvd_employee_pct=candidate_pvd_employee_pct,
        pvd_employer_pct=float(candidate_pvd_employer_pct) if candidate_pvd_employer_pct is not None else None,
        annual_rmf_thb=max(0.0, float(candidate_annual_rmf_thb)) if candidate_annual_rmf_thb is not None else None,
        annual_thai_esg_thb=max(0.0, float(candidate_annual_thai_esg_thb)) if candidate_annual_thai_esg_thb is not None else None,
    )
    bcfg = profile.get("bucket_config") or {}
    ret_pvd = float(pvd_return_pct) if pvd_return_pct is not None else float((bcfg.get("thai_retirement") or {}).get("expected_return_pct", 6.0))
    ret_red = float(redirect_return_pct) if redirect_return_pct is not None else float((bcfg.get("us_portfolio") or {}).get("expected_return_pct", 10.0))
    years, growth_pct = max(1, int(profile["target_age"]) - int(profile["current_age"])), float(profile.get("annual_income_growth_pct", 0.0))
    annual_tax_delta = candidate["estimated_annual_tax_thb"] - baseline["estimated_annual_tax_thb"]

    outflow = lambda s: s["pvd"]["employee_annual_thb"] + s["deductions"]["rmf_thb"] + s["deductions"]["thai_esg_thb"]  # noqa: E731
    ret_m = lambda s: (s["pvd"]["combined_annual_thb"] + s["deductions"]["rmf_thb"] + s["deductions"]["thai_esg_thb"]) / 12.0  # noqa: E731

    ann_liq_delta = (outflow(baseline) - outflow(candidate)) - annual_tax_delta
    m_liq_delta = ann_liq_delta / 12.0
    base_ret_m, cand_ret_m = ret_m(baseline), ret_m(candidate)
    base_liq_m, cand_liq_m = max(0.0, -m_liq_delta), max(0.0, m_liq_delta)

    base_fv = _future_value_growing_monthly(base_ret_m, ret_pvd, growth_pct, years) + _future_value_growing_monthly(base_liq_m, ret_red, growth_pct, years)
    cand_fv = _future_value_growing_monthly(cand_ret_m, ret_pvd, growth_pct, years) + _future_value_growing_monthly(cand_liq_m, ret_red, growth_pct, years)
    fv_delta = cand_fv - base_fv

    breakeven_year: Optional[int] = None
    if annual_tax_delta > 0 and cand_liq_m > 0:
        a_pvd, k_pvd = annual_compounding_factors(ret_pvd)
        a_red, k_red = annual_compounding_factors(ret_red)
        g_mult, b_bal, c_pvd, c_red, step = 1.0 + growth_pct / 100.0, 0.0, 0.0, 0.0, 1.0
        for y in range(1, max(years, 25) + 1):
            b_bal = b_bal * a_pvd + (base_ret_m * step) * k_pvd
            c_pvd = c_pvd * a_pvd + (cand_ret_m * step) * k_pvd
            c_red = c_red * a_red + (cand_liq_m * step) * k_red
            if (c_pvd + c_red) >= b_bal:
                breakeven_year = y
                break
            step *= g_mult

    crossed = candidate["marginal_tax_bracket_pct"] > baseline["marginal_tax_bracket_pct"]
    esg_cliff = min(candidate["amount_in_top_band_thb"], candidate["quotas"]["remaining_thai_esg_quota_thb"]) if crossed else 0.0

    return {
        "years_to_target": years, "pvd_return_pct": round(ret_pvd, 2), "redirect_return_pct": round(ret_red, 2),
        "baseline": baseline, "candidate": candidate,
        "comparison": {
            "annual_tax_delta_thb": round(annual_tax_delta, 2), "monthly_liquid_cash_delta_thb": round(m_liq_delta, 2),
            "annual_liquid_cash_delta_thb": round(ann_liq_delta, 2), "baseline_marginal_pct": baseline["marginal_tax_bracket_pct"],
            "candidate_marginal_pct": candidate["marginal_tax_bracket_pct"], "crossed_higher_bracket": crossed,
            "thai_esg_to_stay_below_cliff_thb": round(esg_cliff, 2), "baseline_flow_fv_at_target_thb": round(base_fv, 2),
            "candidate_flow_fv_at_target_thb": round(cand_fv, 2), "net_wealth_delta_at_target_thb": round(fv_delta, 2),
            "breakeven_years": breakeven_year, "winner": "candidate" if fv_delta > 0 else ("baseline" if fv_delta < 0 else "tie"),
        },
    }
