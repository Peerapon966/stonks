import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Ensure STONKS_DATA_DIR points to an isolated temp directory before importing app.database
if not os.environ.get("STONKS_DATA_DIR"):
    os.environ["STONKS_DATA_DIR"] = tempfile.mkdtemp(prefix="stonks_mp_test_")
os.environ.pop("STONKS_ADMIN_PASSWORD", None)
os.environ.pop("OPENROUTER_API_KEY", None)

import app.database as db_mod
from app.main import app
from app.services.money_plan_engine import build_money_plan_dashboard
from app.services.thai_tax_engine import (
    calculate_thai_tax_summary,
    compute_progressive_thai_tax,
    simulate_pvd_tax_tradeoff,
)

os.environ.pop("STONKS_ADMIN_PASSWORD", None)
os.environ.pop("OPENROUTER_API_KEY", None)


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    db_file = tmp_path / "money_plan_test.db"
    monkeypatch.setattr(db_mod, "DB_PATH", db_file)
    monkeypatch.setattr(db_mod, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(db_mod, "BASE_DIR", tmp_path)
    monkeypatch.delenv("STONKS_ADMIN_PASSWORD", raising=False)
    db_mod.init_db()
    return db_file


def test_thai_progressive_brackets():
    assert compute_progressive_thai_tax(150_000)["estimated_annual_tax_thb"] == 0.0
    assert compute_progressive_thai_tax(300_000)["estimated_annual_tax_thb"] == 7_500.0
    assert compute_progressive_thai_tax(500_000)["estimated_annual_tax_thb"] == 27_500.0
    r_550k = compute_progressive_thai_tax(550_000)
    assert r_550k["estimated_annual_tax_thb"] == 35_000.0
    assert r_550k["marginal_tax_bracket_pct"] == 15.0
    assert r_550k["next_bracket_threshold_thb"] == 750_000.0
    assert r_550k["headroom_to_next_bracket_thb"] == 200_000.0


def test_57k_salary_pvd_15_vs_3_tradeoff_and_cliff():
    # Exact real-world scenario: 57k/mo + 1-month bonus, 15% PVD + 7% employer match vs 3% PVD + 7% match
    profile = {
        "current_age": 28,
        "target_age": 40,
        "monthly_gross_salary_thb": 57_000.0,
        "annual_bonus_thb": 57_000.0,
        "pvd_employee_pct": 15.0,
        "pvd_employer_pct": 7.0,
        "annual_rmf_thb": 0.0,
        "annual_thai_esg_thb": 0.0,
        "other_tax_deductions_thb": 0.0,
        "sso_annual_thb": 9_000.0,
        "annual_income_growth_pct": 5.0,
        "bucket_config": {
            "thai_retirement": {"expected_return_pct": 5.0},
            "us_portfolio": {"expected_return_pct": 10.0},
        },
    }

    sim = simulate_pvd_tax_tradeoff(profile, candidate_pvd_employee_pct=3.0)
    base = sim["baseline"]
    cand = sim["candidate"]
    comp = sim["comparison"]

    # Annual gross = 684,000 + 57,000 = 741,000
    assert base["annual_gross_thb"] == 741_000.0
    # Base deductions: 100k expense + 60k personal + 9k SSO + 102,600 PVD = 271,600 -> taxable 469,400 (10% band)
    assert base["net_taxable_income_thb"] == 469_400.0
    assert base["marginal_tax_bracket_pct"] == 10.0
    # Candidate deductions: 169,000 + 20,520 = 189,520 -> taxable 551,480 (crosses 500k cliff into 15% band!)
    assert cand["net_taxable_income_thb"] == 551_480.0
    assert cand["marginal_tax_bracket_pct"] == 15.0
    assert comp["crossed_higher_bracket"] is True
    assert comp["thai_esg_to_stay_below_cliff_thb"] == 51_480.0
    # Employer match remains intact at 7% of 684,000 = 47,880/yr in both scenarios
    assert base["pvd"]["employer_annual_thb"] == 47_880.0
    assert cand["pvd"]["employer_annual_thb"] == 47_880.0
    # Higher compounding (10% vs 5%) over 12 years should overcome the upfront tax delta
    assert comp["annual_tax_delta_thb"] > 0
    assert comp["monthly_liquid_cash_delta_thb"] > 0
    assert comp["net_wealth_delta_at_target_thb"] > 0
    assert comp["breakeven_years"] is not None
    assert comp["breakeven_years"] < 12


def test_rmf_and_thai_esg_separate_statutory_caps():
    summary = calculate_thai_tax_summary(
        monthly_gross_salary_thb=200_000.0,  # 2.4M/yr
        pvd_employee_pct=15.0,  # 360k PVD
        pvd_employer_pct=10.0,
        annual_rmf_thb=300_000.0,  # capped at 500k - 360k = 140k!
        annual_thai_esg_thb=350_000.0,  # separate 300k cap!
    )
    assert summary["deductions"]["pvd_employee_thb"] == 360_000.0
    assert summary["deductions"]["rmf_thb"] == 140_000.0
    assert summary["deductions"]["thai_esg_thb"] == 300_000.0
    assert summary["quotas"]["remaining_retirement_quota_thb"] == 0.0
    assert summary["quotas"]["remaining_thai_esg_quota_thb"] == 0.0


def test_money_plan_engine_trajectory_and_rebalance_guide():
    profile = db_mod.DEFAULT_MONEY_PLAN_PROFILE.copy()
    profile["current_age"] = 28
    profile["target_age"] = 40
    profile["target_net_worth_thb"] = 10_000_000.0
    profile["monthly_living_burn_thb"] = 25_000.0
    profile["emergency_target_months"] = 6.0
    profile["bucket_config"] = {
        "us_portfolio": {
            "label": "US Portfolio",
            "expected_return_pct": 10.0,
            "monthly_dca_thb": 15_000.0,
            "target_allocation_pct": 60.0,
            "is_liquid": True,
        },
        "cash_emergency": {
            "label": "Cash & Emergency Fund",
            "expected_return_pct": 2.0,
            "monthly_dca_thb": 3_000.0,
            "target_allocation_pct": 15.0,
            "is_liquid": True,
        },
        "thai_retirement": {
            "label": "Thai Retirement",
            "expected_return_pct": 6.0,
            "monthly_dca_thb": 0.0,
            "target_allocation_pct": 15.0,
            "is_liquid": False,
        },
        "gold_crypto": {
            "label": "Gold & Crypto",
            "expected_return_pct": 8.0,
            "monthly_dca_thb": 2_000.0,
            "target_allocation_pct": 10.0,
            "is_liquid": True,
        },
    }

    accounts = [
        {
            "id": 1,
            "bucket": "cash_emergency",
            "name": "KBank Savings",
            "currency": "THB",
            "balance": 200_000.0,
            "is_liquid": True,
            "notes": "",
            "last_checked_at": db_mod.now_iso(),
        },
        {
            "id": 2,
            "bucket": "thai_retirement",
            "name": "Company PVD",
            "currency": "THB",
            "balance": 300_000.0,
            "is_liquid": False,
            "notes": "",
            "last_checked_at": db_mod.now_iso(),
        },
        {
            "id": 3,
            "bucket": "gold_crypto",
            "name": "BTC Ledger",
            "currency": "USD",
            "balance": 1_000.0,  # 35,000 THB at 35 FX
            "is_liquid": True,
            "notes": "",
            "last_checked_at": db_mod.now_iso(),
        },
    ]

    dash = build_money_plan_dashboard(
        profile=profile,
        accounts=accounts,
        us_portfolio_summary={"total_capital_usd": 10_000.0, "holding_count": 8},
        fx_info={"rate": 35.0, "updated_at": db_mod.now_iso(), "source": "test"},
        snapshots=[],
    )

    # US = 350k, Cash = 200k, Retirement = 300k, Gold/Crypto = 35k => Total = 885k
    assert dash["summary"]["total_net_worth_thb"] == 885_000.0
    assert dash["summary"]["liquid_net_worth_thb"] == 585_000.0
    assert dash["summary"]["retirement_locked_thb"] == 300_000.0
    assert dash["summary"]["runway_months"] == 8.0
    assert dash["summary"]["runway_status"] == "healthy"

    # Trajectory ordering: Bear < Base < Bull and Real < Nominal
    traj = dash["trajectory"]
    assert traj["projected_bear_at_target_thb"] < traj["projected_base_at_target_thb"]
    assert traj["projected_base_at_target_thb"] < traj["projected_bull_at_target_thb"]
    assert traj["projected_real_base_at_target_thb"] < traj["projected_base_at_target_thb"]
    assert len(traj["points"]) == 13  # ages 28..40 inclusive

    # Allocation Next DCA should steer the 20,000 THB DCA into underweight US Stocks & Gold/Crypto
    alloc = dash["allocation"]
    assert alloc["has_valid_targets"] is True
    by_b = {row["bucket"]: row for row in alloc["buckets"]}
    assert by_b["us_portfolio"]["suggested_next_dca_thb"] > 10_000.0
    assert by_b["cash_emergency"]["suggested_next_dca_thb"] == 0.0  # overweight (22.6% vs 15%)
    assert round(sum(r["suggested_next_dca_thb"] for r in alloc["buckets"]), 1) == 20_000.0


def test_money_plan_api_crud_and_checkin(isolated_db):
    mock_port = {
        "fx": {"rate": 35.0, "updated_at": "2026-12-14T00:00:00Z", "source": "mock"},
        "summary": {"total_capital_usd": 20_000.0, "holding_count": 8},
        "holdings": [],
    }
    client = TestClient(app)

    with patch(
        "app.routers.money_plan.get_enriched_portfolio",
        new=AsyncMock(return_value=mock_port),
    ):
        # 1. GET initial money plan
        r0 = client.get("/api/money-plan")
        assert r0.status_code == 200
        d0 = r0.json()
        assert d0["summary"]["us_portfolio_thb"] == 700_000.0

        # 2. Update profile
        r1 = client.put(
            "/api/money-plan/profile",
            json={
                "current_age": 29,
                "target_age": 40,
                "target_net_worth_thb": 40_000_000,
                "monthly_gross_salary_thb": 57_000,
                "pvd_employee_pct": 15,
                "pvd_employer_pct": 7,
                "monthly_living_burn_thb": 22_000,
            },
        )
        assert r1.status_code == 200
        assert r1.json()["profile"]["setup_completed"] is True
        assert r1.json()["profile"]["current_age"] == 29

        # 3. Create accounts
        r_acc1 = client.post(
            "/api/money-plan/accounts",
            json={
                "bucket": "cash_emergency",
                "name": "Kept Emergency",
                "currency": "THB",
                "balance": 150_000,
            },
        )
        assert r_acc1.status_code == 200
        acc1_id = r_acc1.json()["account"]["id"]
        assert r_acc1.json()["money_plan"]["summary"]["total_net_worth_thb"] == 850_000.0

        # 4. Monthly Check-In updates balance + records net_worth_snapshots
        r_ci = client.post(
            "/api/money-plan/checkin",
            json={
                "accounts": [{"account_id": acc1_id, "balance": 180_000}],
                "snapshot_date": "2026-12-14",
            },
        )
        assert r_ci.status_code == 200
        assert r_ci.json()["snapshot"]["total_net_worth_thb"] == 880_000.0
        assert len(r_ci.json()["money_plan"]["snapshots"]) == 1

        # 5. Tax What-If endpoint
        r_wi = client.post(
            "/api/money-plan/tax-whatif",
            json={"candidate_pvd_employee_pct": 3.0},
        )
        assert r_wi.status_code == 200
        assert r_wi.json()["candidate"]["pvd"]["employee_pct"] == 3.0

        # 6. Delete account
        r_del = client.delete(f"/api/money-plan/accounts/{acc1_id}")
        assert r_del.status_code == 200
        assert r_del.json()["money_plan"]["summary"]["total_net_worth_thb"] == 700_000.0
