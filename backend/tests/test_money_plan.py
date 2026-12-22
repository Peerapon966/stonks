import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Ensure STONKS_DATA_DIR points to an isolated temp directory before importing app.database
if not os.environ.get("STONKS_DATA_DIR"):
    os.environ["STONKS_DATA_DIR"] = tempfile.mkdtemp(prefix="stonks_mp_test_")
os.environ.pop("STONKS_ADMIN_PASSWORD", None)
os.environ.pop("OPENROUTER_API_KEY", None)

import app.database as db_mod
import app.db.connection as conn_mod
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
    monkeypatch.setattr(conn_mod, "DB_PATH", db_file)
    monkeypatch.setattr(conn_mod, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(conn_mod, "BASE_DIR", tmp_path)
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


def test_money_plan_engine_trajectory_and_model_baselines():
    profile = db_mod.DEFAULT_MONEY_PLAN_PROFILE.copy()
    profile["current_age"] = 28
    profile["target_age"] = 40
    profile["target_net_worth_thb"] = 10_000_000.0
    profile["monthly_living_burn_thb"] = 25_000.0
    profile["emergency_target_months"] = 6.0
    profile["bucket_config"] = db_mod.normalize_bucket_config(
        {
            "us_portfolio": {"monthly_dca_thb": 15_000.0, "expected_return_pct": 999.0, "target_allocation_pct": 60.0},
            "cash_emergency": {"monthly_dca_thb": 3_000.0},
            "thai_retirement": {"monthly_dca_thb": 0.0},
            "gold_crypto": {"monthly_dca_thb": 2_000.0},
        }
    )
    # Internal baselines are locked regardless of arbitrary %growth / %target inputs
    assert profile["bucket_config"]["us_portfolio"]["expected_return_pct"] == 10.0
    assert profile["bucket_config"]["us_portfolio"]["target_allocation_pct"] is None

    accounts = [
        {
            "id": 1,
            "bucket": "cash_emergency",
            "asset_type": "CASH",
            "name": "KBank Savings",
            "currency": "THB",
            "balance": 200_000.0,
            "cost_basis": 200_000.0,
            "is_liquid": True,
            "notes": "",
            "last_checked_at": db_mod.now_iso(),
        },
        {
            "id": 2,
            "bucket": "thai_retirement",
            "asset_type": "PVD",
            "name": "Company PVD",
            "currency": "THB",
            "balance": 300_000.0,
            "cost_basis": 280_000.0,
            "is_liquid": False,
            "notes": "",
            "last_checked_at": db_mod.now_iso(),
        },
        {
            "id": 3,
            "bucket": "gold_crypto",
            "asset_type": "CRYPTO",
            "name": "BTC Ledger",
            "currency": "USD",
            "balance": 1_000.0,  # 35,000 THB at 35 FX
            "cost_basis": 1_200.0,  # -200 USD (-7,000 THB) drawdown
            "is_liquid": True,
            "notes": "",
            "last_checked_at": db_mod.now_iso(),
        },
    ]

    dash = build_money_plan_dashboard(
        profile=profile,
        accounts=accounts,
        us_portfolio_summary={
            "total_capital_usd": 10_000.0,
            "net_contributed_capital_usd": 8_000.0,
            "total_unrealized_pnl_usd": 2_000.0,
            "all_time_pnl_usd": 2_000.0,
            "all_time_return_pct": 25.0,
            "holding_count": 8,
        },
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

    # Actual vs. Expected Performance checks
    perf = dash["performance"]
    assert perf["buckets"]["us_portfolio"]["status"] == "outperforming"
    assert perf["buckets"]["gold_crypto"]["status"] == "underperforming"
    assert perf["buckets"]["cash_emergency"]["status"] == "safety_net"
    assert round(sum(r["configured_monthly_dca_thb"] for r in dash["allocation"]["buckets"]), 1) == 20_000.0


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


def test_cfo_review_endpoint_and_context_dossier(isolated_db):
    from app.services.ai_cfo import build_cfo_context_packet, build_chat_money_plan_context

    mock_port = {
        "fx": {"rate": 35.0, "updated_at": "2026-12-14T00:00:00Z", "source": "mock"},
        "summary": {"total_capital_usd": 20_000.0, "holding_count": 2},
        "holdings": [
            {"ticker": "VOO", "weight_pct": 60.0},
            {"ticker": "MSFT", "weight_pct": 40.0},
        ],
    }
    client = TestClient(app)

    with patch(
        "app.services.ai_cfo.get_enriched_portfolio",
        new=AsyncMock(return_value=mock_port),
    ), patch(
        "app.routers.money_plan.get_enriched_portfolio",
        new=AsyncMock(return_value=mock_port),
    ):
        db_mod.upsert_money_plan_profile(
            {
                "current_age": 28,
                "target_age": 40,
                "target_net_worth_thb": 40_000_000.0,
                "monthly_gross_salary_thb": 57_000.0,
                "annual_bonus_thb": 57_000.0,
                "pvd_employee_pct": 15.0,
                "pvd_employer_pct": 7.0,
            }
        )
        db_mod.create_wealth_account(
            bucket="cash_emergency", name="KBank Emergency", currency="THB", balance=200_000.0
        )

        # 1. Fallback CFO review (when OPENROUTER_API_KEY is unset)
        res = client.post("/api/money-plan/cfo-review")
        assert res.status_code == 200
        payload = res.json()
        assert payload["digest"]["digest_type"] == "on_demand"
        assert payload["digest"]["total_net_worth_thb"] == 900_000.0
        assert "North-Star Trajectory Verdict" in payload["digest"]["markdown_content"]

        # 2. Mocked LLM CFO review
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), patch(
            "app.services.ai_cfo._call_openrouter_cfo",
            new=AsyncMock(return_value="### 🎯 North-Star Trajectory Verdict\n- **LLM Call:** Keep 7% match and add Thai ESG."),
        ):
            res2 = client.post("/api/money-plan/cfo-review")
            assert res2.status_code == 200
            assert "Keep 7% match" in res2.json()["digest"]["markdown_content"]

        # 3. Digests listing & context builders
        list_res = client.get("/api/money-plan/digests")
        assert list_res.status_code == 200
        assert len(list_res.json()["digests"]) == 2

        dossier = build_cfo_context_packet(res2.json()["money_plan"], mock_port["holdings"])
        assert "Pre-Computed What-If (15.0% Employee PVD vs 3.0% Employee PVD" in dossier
        assert "VOO [UNTAGGED] 60.0%" in dossier

        chat_ctx = build_chat_money_plan_context()
        assert "BACKGROUND PERSONAL CFO & MONEY PLAN CONTEXT" in chat_ctx
        assert "Employee PVD 15.0% + Employer Match 7.0%" in chat_ctx


def test_weekly_digest_scheduler_settings_and_stale_nudge(isolated_db):
    import asyncio
    from datetime import datetime, timedelta, timezone
    from app.scheduler import get_scheduler_status
    from app.services.ai_cfo import run_money_plan_cfo_review

    client = TestClient(app)

    # 1. Default schedule is Sunday 19:00 Asia/Bangkok
    sched = get_scheduler_status()
    mp_sched = sched["money_plan_digest"]
    assert mp_sched["enabled"] is True
    assert mp_sched["day_of_week"] == "sun"
    assert mp_sched["hour"] == 19
    assert mp_sched["minute"] == 0
    assert mp_sched["timezone"] == "Asia/Bangkok"
    assert mp_sched["next_run_iso"] is not None

    # 2. Server-side settings validation rejects invalid day/hour and accepts valid change
    bad_res = client.put("/api/settings", json={"money_plan_weekly_day": "funday"})
    assert bad_res.status_code == 422

    with patch(
        "app.routers.settings.fetch_openrouter_models",
        new=AsyncMock(return_value=[]),
    ):
        ok_res = client.put(
            "/api/settings",
            json={
                "money_plan_weekly_day": "mon",
                "money_plan_weekly_hour": 8,
                "money_plan_weekly_minute": 30,
                "money_plan_timezone": "Asia/Bangkok",
            },
        )
        assert ok_res.status_code == 200
        updated_mp = ok_res.json()["scheduler"]["money_plan_digest"]
        assert updated_mp["day_of_week"] == "mon"
        assert updated_mp["hour"] == 8
        assert updated_mp["minute"] == 30

    # 3. Stale >30d account triggers Monthly Check-In Nudge & snapshot in weekly digest
    acc = db_mod.create_wealth_account(
        bucket="cash_emergency", name="Old Account", currency="THB", balance=100_000.0
    )
    stale_iso = (datetime.now(timezone.utc) - timedelta(days=35)).isoformat()
    with db_mod.get_db() as conn:
        conn.execute(
            "UPDATE wealth_accounts SET last_checked_at = ? WHERE id = ?",
            (stale_iso, acc["id"]),
        )

    mock_port = {
        "fx": {"rate": 35.0, "updated_at": "2026-12-14T00:00:00Z", "source": "mock"},
        "summary": {"total_capital_usd": 10_000.0, "holding_count": 1},
        "holdings": [],
    }
    with patch(
        "app.services.ai_cfo.get_enriched_portfolio",
        new=AsyncMock(return_value=mock_port),
    ):
        weekly_out = asyncio.run(
            run_money_plan_cfo_review(digest_type="weekly", send_line=False)
        )
        assert "Monthly Check-In Nudge" in weekly_out["digest"]["markdown_content"]
        assert len(weekly_out["money_plan"]["snapshots"]) == 1
        assert weekly_out["money_plan"]["snapshots"][0]["source"] == "weekly_digest"


def test_line_plan_command_webhook(isolated_db):
    from app.plugins.line_plugin import line_plugin

    valid_uid = "U" + ("a" * 32)
    db_mod.update_settings({"line_user_id": valid_uid, "line_enabled": True})

    mock_port = {
        "fx": {"rate": 35.0, "updated_at": "2026-12-14T00:00:00Z", "source": "mock"},
        "summary": {"total_capital_usd": 10_000.0, "holding_count": 1},
        "holdings": [],
    }
    fake_events = [
        {
            "user_id": valid_uid,
            "reply_token": "tok_plan_123",
            "event_type": "text",
            "text": "!plan",
        }
    ]
    client = TestClient(app)

    with patch.object(
        line_plugin, "verify_and_parse_webhook", return_value=fake_events
    ), patch.object(
        line_plugin, "send_message_objects", new=AsyncMock(return_value=True)
    ) as mock_send, patch(
        "app.services.ai_cfo.get_enriched_portfolio",
        new=AsyncMock(return_value=mock_port),
    ):
        resp = client.post(
            "/api/webhooks/line",
            content=b"{}",
            headers={"X-Line-Signature": "sig"},
        )
        assert resp.status_code == 200
        assert resp.json()["processed"] == 1
        mock_send.assert_called_once()
        sent_msgs = mock_send.call_args[0][2]
        assert "PERSONAL CFO PLAN REVIEW" in sent_msgs[0]["text"]


def test_life_phases_milestones_and_trading_profile(isolated_db):
    mock_port = {
        "fx": {"rate": 35.0, "updated_at": "2026-12-14T00:00:00Z", "source": "mock"},
        "summary": {
            "total_capital_usd": 20_000.0,
            "available_cash_usd": 500.0,  # 2.5% cash -> below 10% target => build_cash
            "holding_count": 5,
            "bucket_allocation": {
                "core": {"market_value_usd": 17_500.0},
                "satellite": {"market_value_usd": 0.0},
                "trade": {"market_value_usd": 2_000.0},  # 10% actual vs 25% target
            },
        },
        "holdings": [],
    }
    client = TestClient(app)

    with patch(
        "app.routers.money_plan.get_enriched_portfolio",
        new=AsyncMock(return_value=mock_port),
    ):
        res = client.put(
            "/api/money-plan/profile",
            json={
                "current_age": 27,
                "target_age": 40,
                "target_net_worth_thb": 40_000_000,
                "trading_sleeve_pct": 25.0,
                "max_single_swing_pct": 10.0,
                "swing_horizon": "1-4w",
                "target_dry_powder_pct": 10.0,
                "life_phases": [
                    {
                        "id": "p1",
                        "label": "Base",
                        "start_age": 27,
                        "end_age": 29,
                        "monthly_dca_thb": 25_000,
                        "annual_bonus_thb": 0,
                    },
                    {
                        "id": "p2",
                        "label": "Scale",
                        "start_age": 30,
                        "end_age": 40,
                        "monthly_dca_thb": 250_000,
                        "annual_bonus_thb": 500_000,
                    },
                ],
            },
        )
        assert res.status_code == 200
        d = res.json()
        assert d["trajectory"]["uses_life_phases"] is True
        assert d["trajectory"]["projected_base_at_target_thb"] > 40_000_000.0
        assert d["summary"]["on_track"] is True
        assert any(m["is_next"] for m in d["milestones"])
        tp = d["trading_profile"]
        assert tp["max_single_swing_usd"] == 2_000.0
        assert tp["actual_trading_sleeve_pct"] == 10.0
        assert tp["dry_powder_status"] == "build_cash"


def test_cfo_copilot_chat_and_line_plan_question(isolated_db):
    from app.plugins.line_plugin import line_plugin

    valid_uid = "U" + ("b" * 32)
    db_mod.update_settings({"line_user_id": valid_uid, "line_enabled": True})

    mock_port = {
        "fx": {"rate": 35.0, "updated_at": "2026-12-14T00:00:00Z", "source": "mock"},
        "summary": {"total_capital_usd": 15_000.0, "available_cash_usd": 2_000.0, "holding_count": 1},
        "holdings": [{"ticker": "GOOGL", "weight_pct": 100.0, "strategy_tag": "core", "unrealized_pnl_pct": 12.0}],
        "watchlist": [],
    }
    client = TestClient(app)

    with patch(
        "app.services.ai_cfo.get_enriched_portfolio",
        new=AsyncMock(return_value=mock_port),
    ):
        # 1. Web Co-Pilot chat works even with 0 daily briefings
        r_post = client.post(
            "/api/money-plan/chat",
            json={"message": "How do I plan my path to 40M?"},
        )
        assert r_post.status_code == 200
        assert len(r_post.json()["messages"]) == 2

        r_get = client.get("/api/money-plan/chat")
        assert r_get.status_code == 200
        assert len(r_get.json()["messages"]) == 2

        # 2. LINE "!plan <question>" routes to Co-Pilot strategist
        fake_events = [
            {
                "user_id": valid_uid,
                "reply_token": "tok_q_123",
                "event_type": "text",
                "text": "!plan should I drop PVD to 3%?",
            }
        ]
        with patch.object(
            line_plugin, "verify_and_parse_webhook", return_value=fake_events
        ), patch.object(
            line_plugin, "send_chat_reply", new=AsyncMock(return_value=True)
        ) as mock_reply:
            resp = client.post(
                "/api/webhooks/line",
                content=b"{}",
                headers={"X-Line-Signature": "sig"},
            )
            assert resp.status_code == 200
            mock_reply.assert_called_once()

        # 3. Clear chat resets history cleanly
        r_del = client.delete("/api/money-plan/chat")
        assert r_del.status_code == 200
        assert r_del.json()["messages"] == []


def test_daily_line_digest_drops_news_dump_and_sends_advice_only():
    from app.plugins.line_plugin import line_plugin

    chunks = line_plugin.format_session_digest_chunks(
        {
            "trading_date": "2026-12-14",
            "usd_thb_rate_at_gen": 35.0,
            "portfolio_snapshot": [
                {"ticker": "GOOGL", "market_value_usd": 5000.0, "net_cost_usd": 4500.0}
            ],
            "ticker_summaries": [
                {
                    "ticker": "GOOGL",
                    "sentiment": "BEARISH",
                    "summary_bullets": ["NOISY NEWS HEADLINE SHOULD NOT APPEAR ON LINE"],
                    "references": [{"source": "Reuters", "url": "https://example.com/news"}],
                }
            ],
            "overall_advice_markdown": "### 👀 Portfolio Alerts\n- **GOOGL:** Dipping hard — clean add zone.",
        }
    )
    joined = "\n".join(chunks)
    assert "STONKS DAILY GAME PLAN" in joined
    assert "GOOGL: Dipping hard" in joined
    assert "NOISY NEWS HEADLINE SHOULD NOT APPEAR ON LINE" not in joined
    assert "https://example.com/news" not in joined


def test_auditable_wealth_ledger_pnl_undo_and_auto_ytd_tax(isolated_db):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.services.ai_cfo import build_cfo_context_packet

    curr_year = datetime.now(ZoneInfo("Asia/Bangkok")).year
    mock_port = {
        "fx": {"rate": 35.0, "updated_at": f"{curr_year}-12-14T00:00:00Z", "source": "mock"},
        "summary": {
            "total_capital_usd": 12_000.0,
            "net_contributed_capital_usd": 10_000.0,
            "total_unrealized_pnl_usd": 2_000.0,
            "all_time_pnl_usd": 2_000.0,
            "all_time_return_pct": 20.0,
            "holding_count": 1,
        },
        "holdings": [
            {
                "ticker": "GOOGL",
                "weight_pct": 100.0,
                "strategy_tag": "core",
                "unrealized_pnl_usd": 2_000.0,
                "unrealized_pnl_pct": 20.0,
            }
        ],
        "recent_transactions": [],
    }
    client = TestClient(app)

    with patch(
        "app.routers.money_plan.get_enriched_portfolio",
        new=AsyncMock(return_value=mock_port),
    ):
        # 1. Configure salary so tax savings are measurable (57k/mo + 3% PVD => taxable 494,480)
        client.put(
            "/api/money-plan/profile",
            json={
                "monthly_gross_salary_thb": 57_000,
                "pvd_employee_pct": 3.0,
                "pvd_employer_pct": 7.0,
            },
        )
        base_tax = client.get("/api/money-plan").json()["tax"]["estimated_annual_tax_thb"]

        # 2. Prior-year INIT RMF balance must NOT falsely deduct current-year tax
        r_old_rmf = client.post(
            "/api/money-plan/accounts",
            json={
                "bucket": "thai_retirement",
                "asset_type": "RMF",
                "name": "Prior RMF",
                "currency": "THB",
                "balance": 100_000,
                "initial_event_type": "INIT",
            },
        )
        assert r_old_rmf.status_code == 200
        rmf_id = r_old_rmf.json()["account"]["id"]
        assert r_old_rmf.json()["money_plan"]["tax"]["estimated_annual_tax_thb"] == base_tax

        # 3. Log a current-year BUY of 50,000 THB into Thai ESG -> auto-deducts 2026 tax!
        r_esg = client.post(
            "/api/money-plan/accounts",
            json={
                "bucket": "thai_retirement",
                "asset_type": "THAI_ESG",
                "name": "KKP Thai ESG",
                "currency": "THB",
                "balance": 50_000,
                "initial_event_type": "BUY",
                "tx_date": f"{curr_year}-11-20",
            },
        )
        assert r_esg.status_code == 200
        mp_after_esg = r_esg.json()["money_plan"]
        assert mp_after_esg["tax"]["ytd_ledger"]["thai_esg_bought_thb"] == 50_000.0
        assert mp_after_esg["tax"]["deductions"]["thai_esg_thb"] == 50_000.0
        assert mp_after_esg["tax"]["estimated_annual_tax_thb"] < base_tax

        # 4. Log a current-year BUY of 20,000 THB on existing RMF account + test UNDO
        r_rmf_buy = client.post(
            "/api/money-plan/transactions",
            json={
                "account_id": rmf_id,
                "event_type": "BUY",
                "amount": 20_000,
                "tx_date": f"{curr_year}-12-01",
                "notes": "Year-end RMF DCA",
            },
        )
        assert r_rmf_buy.status_code == 200
        assert r_rmf_buy.json()["money_plan"]["tax"]["ytd_ledger"]["rmf_bought_thb"] == 20_000.0

        r_undo = client.delete("/api/money-plan/transactions/last")
        assert r_undo.status_code == 200
        assert r_undo.json()["money_plan"]["tax"]["ytd_ledger"]["rmf_bought_thb"] == 0.0

        # 5. Gold BUY -> VALUATION mark-to-market -> partial SELL with exact realized win P&L
        r_gold = client.post(
            "/api/money-plan/accounts",
            json={
                "bucket": "gold_crypto",
                "asset_type": "GOLD",
                "name": "Hua Seng Heng",
                "currency": "THB",
                "balance": 50_000,
                "initial_event_type": "BUY",
                "tx_date": f"{curr_year}-06-01",
            },
        )
        gold_id = r_gold.json()["account"]["id"]

        # Mark gold down to 45,000 (-10% drawdown -> underperforming)
        r_mark = client.post(
            "/api/money-plan/transactions",
            json={
                "account_id": gold_id,
                "event_type": "VALUATION",
                "amount": 45_000,
                "tx_date": f"{curr_year}-12-10",
            },
        )
        assert r_mark.status_code == 200
        mp_marked = r_mark.json()["money_plan"]
        assert mp_marked["performance"]["buckets"]["gold_crypto"]["status"] == "underperforming"
        assert mp_marked["performance"]["buckets"]["us_portfolio"]["status"] == "outperforming"

        # Sell all Gold at 42,000 (remaining_balance = 0) -> Realized loss of -8,000 THB!
        r_sell = client.post(
            "/api/money-plan/transactions",
            json={
                "account_id": gold_id,
                "event_type": "SELL",
                "amount": 42_000,
                "remaining_balance": 0,
                "tx_date": f"{curr_year}-12-12",
                "notes": "Cut gold position",
            },
        )
        assert r_sell.status_code == 200
        assert r_sell.json()["transaction"]["realized_pnl"] == -8_000.0
        final_mp = r_sell.json()["money_plan"]
        assert final_mp["performance"]["closed_loss_count"] == 1

        # 6. Verify CFO dossier includes Actual Performance Audit & YTD Tax Buys
        dossier = build_cfo_context_packet(final_mp, mock_port["holdings"], [])
        assert "ACTUAL PERFORMANCE AUDIT, WINNERS/LOSERS & RECENT TRANSACTIONS" in dossier
        assert "OUTPERFORMING" in dossier
        assert "This Year's Auditable Tax-Deductible Buys" in dossier
        assert "GOLD SELL Hua Seng Heng" in dossier


def test_openrouter_retry_and_no_line_notification_on_failure(isolated_db):
    import asyncio
    import httpx
    from app.plugins.line_plugin import line_plugin
    from app.services.ai_cfo import run_money_plan_cfo_review
    from app.services.ai_news import post_openrouter_chat_with_retry
    from app.services.pipeline import run_daily_briefing_pipeline
    from app.scheduler import _scheduled_weekly_digest_task

    # 1. Transient 503 -> 503 -> 200 succeeds via automatic retry
    call_count = 0

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                return httpx.Response(503, text="Service Unavailable", request=httpx.Request("POST", url))
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "Recovered AI advice"}}]},
                request=httpx.Request("POST", url),
            )

    with patch("app.services.ai_news.httpx.AsyncClient", _FakeAsyncClient):
        out = asyncio.run(
            post_openrouter_chat_with_retry(
                payload={"model": "test/model", "messages": []},
                headers={},
                retry_delays=(0.0, 0.0, 0.0),
                label="test",
            )
        )
    assert out == "Recovered AI advice"
    assert call_count == 3

    # 2. Failed Daily Briefing: ZERO LINE push + queues retry job
    mock_port = {
        "fx": {"rate": 35.0, "updated_at": "2026-12-15T00:00:00Z", "source": "mock"},
        "summary": {"total_capital_usd": 10_000.0, "available_cash_usd": 500.0, "realized_pnl_usd": 0.0},
        "holdings": [],
        "watchlist": [],
    }
    fake_plugin = type("FakePlugin", (), {"plugin_id": "line", "send_daily_digest": AsyncMock(return_value={"ok": True})})()

    with patch("app.services.pipeline.get_enriched_portfolio", new=AsyncMock(return_value=mock_port)), \
         patch("app.services.pipeline.fetch_macro_pulse", new=AsyncMock(return_value={})), \
         patch("app.services.pipeline.get_deep_catalysts_for_tickers", new=AsyncMock(return_value={})), \
         patch("app.services.pipeline.build_briefing_discovery_context", new=AsyncMock(return_value=None)), \
         patch("app.services.pipeline.line_plugin", fake_plugin), \
         patch(
             "app.services.pipeline.generate_daily_briefing",
             new=AsyncMock(
                 return_value={
                     "market_status": "OPEN",
                     "holiday_name": None,
                     "ticker_summaries": [],
                     "overall_advice_markdown": "### ⚠️ AI Briefing Error",
                     "model_used": "test/free (error)",
                     "system_context_prompt": "",
                     "ai_failed": True,
                 }
             ),
         ), \
         patch("app.scheduler.schedule_briefing_retry") as mock_sched_retry:
        res_fail = asyncio.run(
            run_daily_briefing_pipeline(send_notification=True, source="cron")
        )
        assert res_fail["ai_failed"] is True
        fake_plugin.send_daily_digest.assert_not_called()
        mock_sched_retry.assert_called_once()

    # 3. Failed Weekly Money Plan Digest: ZERO LINE push, no broken digest saved, queues retry
    with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}), \
         patch("app.services.ai_cfo.get_enriched_portfolio", new=AsyncMock(return_value=mock_port)), \
         patch("app.services.ai_cfo._call_openrouter_cfo", new=AsyncMock(side_effect=RuntimeError("HTTP 503"))), \
         patch.object(line_plugin, "send_cfo_digest", new=AsyncMock(return_value={"ok": True})) as mock_line_cfo, \
         patch("app.scheduler.schedule_weekly_digest_retry") as mock_weekly_retry:
        asyncio.run(_scheduled_weekly_digest_task())
        mock_line_cfo.assert_not_called()
        mock_weekly_retry.assert_called_once_with(attempt=1)
        assert len(db_mod.list_money_plan_digests(limit=10)) == 0


def test_us_market_status_sessions_and_holidays():
    """Verify NYSE/NASDAQ open, pre-market, after-hours, weekend, and holiday detection."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.services.market_calendar import get_us_market_status

    ny = ZoneInfo("America/New_York")

    # Tuesday 2026-12-15 10:30 EST -> Regular session Open
    st_open = get_us_market_status(datetime(2026, 12, 15, 10, 30, tzinfo=ny))
    assert st_open["state"] == "open"
    assert st_open["is_open"] is True
    assert st_open["closes_at_iso"] is not None

    # Tuesday 2026-12-15 08:00 EST -> Pre-Market
    st_pre = get_us_market_status(datetime(2026, 12, 15, 8, 0, tzinfo=ny))
    assert st_pre["state"] == "pre_market"
    assert st_pre["is_open"] is False

    # Tuesday 2026-12-15 17:30 EST -> After-Hours
    st_after = get_us_market_status(datetime(2026, 12, 15, 17, 30, tzinfo=ny))
    assert st_after["state"] == "after_hours"
    assert st_after["is_open"] is False

    # Saturday 2026-12-19 12:00 EST -> Weekend Closed
    st_wknd = get_us_market_status(datetime(2026, 12, 19, 12, 0, tzinfo=ny))
    assert st_wknd["state"] == "closed"
    assert st_wknd["reason"] == "Weekend"

    # Friday 2026-12-25 11:00 EST -> Christmas Day Holiday Closed
    st_hol = get_us_market_status(datetime(2026, 12, 25, 11, 0, tzinfo=ny))
    assert st_hol["state"] == "closed"
    assert st_hol["holiday_name"] == "Christmas Day"
    assert st_hol["reason"] == "Christmas Day"

    # Yahoo Finance exchange -> TradingView Superchart exchange mapping
    from app.services.market_data import _map_yf_exchange_to_tv

    assert _map_yf_exchange_to_tv("NMS") == "NASDAQ"
    assert _map_yf_exchange_to_tv("NYQ") == "NYSE"
    assert _map_yf_exchange_to_tv("PCX") == "AMEX"
    assert _map_yf_exchange_to_tv(None) is None
