import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Point DB & .env lookup to an isolated temporary directory during tests
_tmp_dir = tempfile.mkdtemp(prefix="stonks_test_")
os.environ["STONKS_DATA_DIR"] = _tmp_dir
os.environ.pop("STONKS_ADMIN_PASSWORD", None)
os.environ.pop("OPENROUTER_API_KEY", None)

from fastapi.testclient import TestClient

import app.database as _db_mod

_db_mod.ROOT_DIR = Path(_tmp_dir)
_db_mod.BASE_DIR = Path(_tmp_dir)

from app.database import (
    add_chat_message,
    apply_transaction,
    create_daily_session,
    create_line_magic_ticket,
    get_db,
    get_session_messages,
    init_db,
    list_holdings,
    override_holding,
    preview_transaction,
    purge_old_sessions,
    search_sessions_and_chats,
)
from app.main import app

# Ensure app.main's load_dotenv() never leaks host/container .env secrets into isolated unit tests
os.environ.pop("STONKS_ADMIN_PASSWORD", None)
os.environ.pop("OPENROUTER_API_KEY", None)


def test_transaction_math_and_manual_override():
    init_db()

    # 1. Buy 10 NVDA at $100 with explicit strategy tag
    r1 = apply_transaction("NVDA", "BUY", 10, 100.0, strategy_tag="core", notes="Core AI position")
    assert r1["new_shares"] == 10.0
    assert r1["new_avg_cost_usd"] == 100.0
    assert r1["new_net_cost_usd"] == 1000.0
    assert r1["strategy_tag"] == "core"

    # 2. Preview buying 10 more NVDA at $150 -> avg should be $125, net $2500
    prev = preview_transaction("NVDA", "BUY", 10, 150.0)
    assert prev["new_shares"] == 20.0
    assert prev["new_avg_cost_usd"] == 125.0
    assert prev["new_net_cost_usd"] == 2500.0

    # 3. Apply the second BUY
    r2 = apply_transaction("NVDA", "BUY", 10, 150.0)
    assert r2["new_shares"] == 20.0
    assert r2["new_avg_cost_usd"] == 125.0

    # 4. Sell 5 shares at $180 -> remaining 15 shares, avg cost stays $125.0
    r3 = apply_transaction("NVDA", "SELL", 5, 180.0)
    assert r3["new_shares"] == 15.0
    assert r3["new_avg_cost_usd"] == 125.0
    assert r3["new_net_cost_usd"] == 1875.0

    # 5. Direct manual override if broker fee made net cost $1890 for 15 shares -> avg = $126.0
    ov = override_holding("NVDA", shares=15.0, net_cost_usd=1890.0, notes="Adjusted for broker fee")
    assert ov["shares"] == 15.0
    assert ov["avg_cost_usd"] == 126.0
    assert ov["net_cost_usd"] == 1890.0
    assert ov["notes"] == "Adjusted for broker fee"

    holdings = list_holdings()
    assert len(holdings) == 1
    assert holdings[0]["ticker"] == "NVDA"


def test_7_day_session_retention_and_search():
    init_db()

    # Create a fresh session
    s_new = create_daily_session(
        trading_date="2026-11-17",
        usd_thb_rate=34.65,
        macro_snapshot={"SPY": {"price": 600.0, "change_1d_pct": 0.45}},
        portfolio_snapshot=[{"ticker": "NVDA", "shares": 15, "avg_cost_usd": 126.0}],
        ticker_summaries=[
            {
                "ticker": "NVDA",
                "sentiment": "BULLISH",
                "summary_bullets": ["Blackwell rack shipments accelerating in Q4"],
                "references": [{"title": "Reuters NVDA", "source": "Reuters", "url": "https://reuters.com/nvda"}],
            }
        ],
        overall_advice_markdown="### Executive Pulse\nWatch NVDA concentration into earnings.",
        model_used="anthropic/claude-opus-4",
        system_context_prompt="System context",
    )
    add_chat_message(s_new["id"], "user", "web", "Should I trim 3 shares before earnings?")
    add_chat_message(s_new["id"], "assistant", "web", "Trimming 3 shares locks in gains while keeping 12 core shares.")

    # Insert an 9-day old session manually and verify purge_old_sessions(7) removes it
    old_ts = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO daily_sessions (
                trading_date, created_at, usd_thb_rate_at_gen,
                macro_snapshot_json, portfolio_snapshot_json,
                ticker_summaries_json, overall_advice_markdown, model_used
            ) VALUES ('2026-11-01', ?, 34.2, '{}', '[]', '[]', 'Old expired advice', 'old-model')
            """,
            (old_ts,),
        )

    purged = purge_old_sessions(days=7)
    assert purged >= 1

    # Search for "Blackwell" or "3 shares"
    res1 = search_sessions_and_chats("Blackwell")
    assert len(res1) == 1
    assert res1[0]["session_id"] == s_new["id"]

    res2 = search_sessions_and_chats("3 shares")
    assert len(res2) == 1
    assert len(res2[0]["matching_messages"]) == 2


def test_fastapi_endpoints():
    with TestClient(app) as client:
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        s = client.get("/api/settings")
        assert s.status_code == 200
        settings_data = s.json()["settings"]
        assert "ai_flagship_model" in settings_data
        assert settings_data["user_timezone"] == "UTC"

        b = client.get("/api/briefing/latest")
        assert b.status_code == 200
        latest = b.json()["latest_session"]
        assert latest is not None
        assert latest["chat_ready"] is True

        # Attempting to chat without an OpenRouter API key should fail (502) and NOT commit the message to DB
        msg_count_before = len(latest["messages"])
        chat_fail = client.post("/api/chat", json={"message": "Will this broken message be saved?", "session_id": latest["id"]})
        assert chat_fail.status_code == 502

        b_after = client.get(f"/api/briefing/sessions/{latest['id']}")
        assert len(b_after.json()["session"]["messages"]) == msg_count_before

        # Deleting a chat turn removes both the user message and paired assistant reply
        first_msg_id = b_after.json()["session"]["messages"][0]["id"]
        del_res = client.delete(f"/api/chat/sessions/{latest['id']}/messages/{first_msg_id}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted_count"] == 2
        assert len(del_res.json()["session"]["messages"]) == 0

        # Ticker search endpoint
        t_search = client.get("/api/portfolio/tickers/search?q=MELI")
        assert t_search.status_code == 200
        symbols = [item["symbol"] for item in t_search.json()["results"]]
        assert "MELI" in symbols


def test_auth_rotation_line_ticket_and_channel_separation():
    init_db()
    s = create_daily_session(
        trading_date="2026-11-19",
        usd_thb_rate=34.0,
        macro_snapshot={},
        portfolio_snapshot=[],
        ticker_summaries=[],
        overall_advice_markdown="### Advice\nShared advice.",
        model_used="anthropic/claude-opus-4",
        system_context_prompt="Shared system context",
    )
    sid = s["id"]
    add_chat_message(sid, "user", "web", "Web-only question")
    add_chat_message(sid, "assistant", "web", "Web-only answer")
    add_chat_message(sid, "user", "line", "LINE-only question")
    add_chat_message(sid, "assistant", "line", "LINE-only answer")

    web_msgs = get_session_messages(sid, include_system=False, channel="web")
    line_msgs = get_session_messages(sid, include_system=False, channel="line")
    assert len(web_msgs) == 2
    assert all(m["channel"] == "web" for m in web_msgs)
    assert len(line_msgs) == 2
    assert all(m["channel"] == "line" for m in line_msgs)

    # Test Stateful Multi-Device Auth & Live Password Rotation
    os.environ["STONKS_ADMIN_PASSWORD"] = "initial-secret-123"
    try:
        with TestClient(app) as client:
            # Unauthenticated request to /api/portfolio must return 401
            unauth = client.get("/api/portfolio")
            assert unauth.status_code == 401

            # Login with wrong password returns 401
            bad_login = client.post("/api/auth/login", json={"password": "wrong"})
            assert bad_login.status_code == 401

            # Login with correct password issues session token
            good_login = client.post("/api/auth/login", json={"password": "initial-secret-123"})
            assert good_login.status_code == 200
            token = good_login.json()["token"]

            authed = client.get("/api/settings", headers={"Authorization": f"Bearer {token}"})
            assert authed.status_code == 200

            # Rotate STONKS_ADMIN_PASSWORD in env -> next request automatically revokes all tokens!
            os.environ["STONKS_ADMIN_PASSWORD"] = "rotated-secret-456"
            revoked_check = client.get("/api/settings", headers={"Authorization": f"Bearer {token}"})
            assert revoked_check.status_code == 401

            # Test 5-minute single-use LINE magic ticket exchange
            ticket = create_line_magic_ticket(ttl_minutes=5)
            t_res = client.post("/api/auth/line-ticket", json={"ticket": ticket})
            assert t_res.status_code == 200
            assert t_res.json()["authenticated"] is True

            # Reusing the same 1-time ticket must fail with 401
            t_reuse = client.post("/api/auth/line-ticket", json={"ticket": ticket})
            assert t_reuse.status_code == 401

            # Mandatory LINE webhook signature verification test (Central LINE OA secret lives in server env)
            os.environ.pop("LINE_CHANNEL_SECRET", None)
            # 1. Fails when LINE_CHANNEL_SECRET is not configured in server env
            w_no_secret = client.post(
                "/api/webhooks/line",
                json={"events": []},
                headers={"X-Line-Signature": "fake-sig"},
            )
            assert w_no_secret.status_code == 401

            # 2. Configure LINE_CHANNEL_SECRET in server env and verify invalid signature is rejected with 401
            os.environ["LINE_CHANNEL_SECRET"] = "test_line_secret_999"
            w_bad_sig = client.post(
                "/api/webhooks/line",
                json={"events": []},
                headers={"X-Line-Signature": "wrong-signature"},
            )
            assert w_bad_sig.status_code == 401

            # 3. Valid HMAC-SHA256 signature succeeds with 200
            import base64, hashlib, hmac
            raw_body = b'{"events":[]}'
            valid_sig = base64.b64encode(
                hmac.new(b"test_line_secret_999", raw_body, hashlib.sha256).digest()
            ).decode("utf-8")
            w_ok = client.post(
                "/api/webhooks/line",
                content=raw_body,
                headers={"X-Line-Signature": valid_sig, "Content-Type": "application/json"},
            )
            assert w_ok.status_code == 200

            # 4. Strict USER CONFIG vs SYSTEM CONFIG boundary test:
            # GET/PUT /api/settings must NEVER return or accept system secrets (OPENROUTER_API_KEY, FINNHUB_API_KEY, LINE_CHANNEL_SECRET, etc.)
            from app.database import get_settings
            relogin = client.post("/api/auth/login", json={"password": "rotated-secret-456"})
            tok2 = relogin.json()["token"]
            auth_h2 = {"Authorization": f"Bearer {tok2}"}

            os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-system-env-key"
            get_res = client.get("/api/settings", headers=auth_h2)
            assert get_res.status_code == 200
            pub_settings = get_res.json()["settings"]
            assert "openrouter_api_key" not in pub_settings
            assert "finnhub_api_key" not in pub_settings
            assert "line_channel_secret" not in pub_settings
            assert "line_channel_access_token" not in pub_settings
            assert "public_app_url" not in pub_settings
            assert pub_settings["ai_server_ready"] is True
            assert get_settings(include_raw_secrets=True)["openrouter_api_key"] == "sk-or-v1-system-env-key"

            # 5. Per-market briefing schedule math (0m .. 23h 55m, 5-min step, midnight day wrap-around)
            from app.scheduler import compute_market_cron_spec
            s_0 = compute_market_cron_spec("US", 0)
            assert (s_0["hour"], s_0["minute"], s_0["day_of_week"], s_0["wraps_previous_day"]) == (9, 30, "mon-fri", False)

            s_30 = compute_market_cron_spec("US", 30)
            assert (s_30["hour"], s_30["minute"], s_30["day_of_week"], s_30["wraps_previous_day"]) == (9, 0, "mon-fri", False)

            s_midnight = compute_market_cron_spec("US", 570)  # 9h 30m before 09:30 = 00:00 mon-fri
            assert (s_midnight["hour"], s_midnight["minute"], s_midnight["day_of_week"], s_midnight["wraps_previous_day"]) == (0, 0, "mon-fri", False)

            s_wrap = compute_market_cron_spec("US", 575)  # 9h 35m before 09:30 = 23:55 sun-thu
            assert (s_wrap["hour"], s_wrap["minute"], s_wrap["day_of_week"], s_wrap["wraps_previous_day"]) == (23, 55, "mon-thu,sun", True)

            s_max = compute_market_cron_spec("US", 1435)  # 23h 55m before 09:30 = 09:35 sun-thu
            assert (s_max["hour"], s_max["minute"], s_max["day_of_week"], s_max["wraps_previous_day"]) == (9, 35, "mon-thu,sun", True)

            # Strict schedule validation via PUT /api/settings (non-5-min step rejected with 422, valid 1435m accepted)
            put_bad_sched = client.put(
                "/api/settings",
                json={
                    "user_timezone": "Asia/Bangkok",
                    "market_schedules": {"US": {"enabled": True, "offset_minutes": 1433}},
                },
                headers=auth_h2,
            )
            assert put_bad_sched.status_code == 422
            assert "market_schedules" in put_bad_sched.json()["detail"]["field_errors"]

            put_sched = client.put(
                "/api/settings",
                json={
                    "user_timezone": "Asia/Bangkok",
                    "market_schedules": {"US": {"enabled": True, "offset_minutes": 1435}},
                },
                headers=auth_h2,
            )
            assert put_sched.status_code == 200
            sched_resp = put_sched.json()["scheduler"]
            assert sched_resp["markets"][0]["offset_minutes"] == 1435
            assert sched_resp["markets"][0]["wraps_previous_day"] is True
            assert sched_resp["markets"][0]["day_of_week"] == "mon-thu,sun"

            # 6. NYSE Holiday Calendar + AI Structured HOLIDAY JSON + Custom User Prompt Packing
            from datetime import date
            from app.services.market_calendar import get_nyse_holiday_name, is_nyse_trading_day
            from app.services.ai_advisor import (
                build_combined_system_prompt,
                parse_briefing_ai_response,
            )

            assert get_nyse_holiday_name(date(2026, 11, 26)) == "Thanksgiving Day"
            assert get_nyse_holiday_name(date(2026, 12, 25)) == "Christmas Day"
            assert get_nyse_holiday_name(date(2026, 4, 3)) == "Good Friday"
            assert get_nyse_holiday_name(date(2026, 7, 3)) == "Independence Day"  # Observed Friday
            assert is_nyse_trading_day(date(2026, 11, 25)) is True
            assert is_nyse_trading_day(date(2026, 11, 26)) is False

            # Test structured HOLIDAY JSON parsing
            holiday_json = '{"market_status": "HOLIDAY", "holiday_name": "National Day of Mourning", "holiday_message": "US markets are closed today.", "ticker_summaries": [], "overall_advice_markdown": ""}'
            parsed_hol = parse_briefing_ai_response(holiday_json, [], {})
            assert parsed_hol["market_status"] == "HOLIDAY"
            assert parsed_hol["holiday_name"] == "National Day of Mourning"
            assert parsed_hol["ticker_summaries"] == []
            assert "National Day of Mourning" in parsed_hol["overall_advice_markdown"]

            # Test user custom prompt + investor competency level saved via PUT /api/settings + read-only core_system_prompt
            from app.services.ai_advisor import build_chat_runtime_directive

            assert pub_settings["investor_level"] == "beginner"

            put_prompt = client.put(
                "/api/settings",
                json={
                    "investor_level": "pro",
                    "custom_advisor_prompt": "Focus on 5-year FCF compounding and speak concisely.",
                },
                headers=auth_h2,
            )
            assert put_prompt.status_code == 200
            assert "core_system_prompt" in put_prompt.json()
            assert "HOLIDAY" in put_prompt.json()["core_system_prompt"]
            assert "NEVER use Markdown tables" in put_prompt.json()["core_system_prompt"]
            assert put_prompt.json()["settings"]["investor_level"] == "pro"
            assert (
                put_prompt.json()["settings"]["custom_advisor_prompt"]
                == "Focus on 5-year FCF compounding and speak concisely."
            )

            # Invalid investor_level is strictly rejected server-side with 422
            put_bad_lvl = client.put(
                "/api/settings",
                json={"investor_level": "unknown-tier"},
                headers=auth_h2,
            )
            assert put_bad_lvl.status_code == 422
            assert "investor_level" in put_bad_lvl.json()["detail"]["field_errors"]

            combined_beginner = build_combined_system_prompt(
                "Focus on 5-year FCF compounding and speak concisely.",
                investor_level="beginner",
            )
            assert "BEGINNER (NOOB-FRIENDLY / PLAIN LANGUAGE)" in combined_beginner
            assert "ACTIONABLE PORTFOLIO ADVICE RULES" in combined_beginner
            assert "NEVER use Markdown tables" in combined_beginner
            assert "USER ADDITIONAL INSTRUCTIONS" in combined_beginner
            assert "Focus on 5-year FCF compounding" in combined_beginner

            combined_pro = build_combined_system_prompt("", investor_level="pro")
            assert "PRO / DEEP TECHNICAL" in combined_pro

            chat_dir_line = build_chat_runtime_directive(
                investor_level="beginner",
                user_custom_prompt="Speak Thai.",
                channel="line",
            )
            assert "BEGINNER (NOOB-FRIENDLY / PLAIN LANGUAGE)" in chat_dir_line
            assert "ACTIONABLE PORTFOLIO ADVICE RULES" in chat_dir_line
            assert "NEVER use Markdown tables" in chat_dir_line
            assert "LINE Mobile Chat" in chat_dir_line
            assert "Speak Thai." in chat_dir_line
    finally:
        os.environ.pop("STONKS_ADMIN_PASSWORD", None)
        os.environ.pop("LINE_CHANNEL_SECRET", None)
        os.environ.pop("OPENROUTER_API_KEY", None)


def test_session_deduplication_and_7_session_cap():
    from app.database import (
        deduplicate_daily_sessions,
        get_latest_session,
        list_recent_sessions,
    )

    init_db()
    with get_db() as conn:
        conn.execute("DELETE FROM daily_sessions")

    # 1. Re-running create_daily_session on the SAME trading_date overwrites in place & resets chat (Option 2 clean slate)
    s1 = create_daily_session(
        trading_date="2026-11-21",
        usd_thb_rate=34.5,
        macro_snapshot={},
        portfolio_snapshot=[],
        ticker_summaries=[],
        overall_advice_markdown="First advice for Nov 21",
        model_used="test/model",
        system_context_prompt="System v1",
    )
    add_chat_message(s1["id"], "user", "web", "Can you comment on my port?")
    add_chat_message(s1["id"], "assistant", "web", "Sure, here is a plain-language summary.")

    s2 = create_daily_session(
        trading_date="2026-11-21",
        usd_thb_rate=34.6,
        macro_snapshot={},
        portfolio_snapshot=[],
        ticker_summaries=[],
        overall_advice_markdown="Refreshed advice for Nov 21",
        model_used="test/model-v2",
        system_context_prompt="System v2",
        reset_chat=True,
    )
    assert s2["id"] == s1["id"]
    assert s2["overall_advice_markdown"] == "Refreshed advice for Nov 21"
    assert len(s2["messages"]) == 0  # Clean slate overwrite cleared prior day's chat

    sys_msgs = [
        m for m in get_session_messages(s2["id"], include_system=True, channel="web")
        if m["role"] == "system"
    ]
    assert len(sys_msgs) == 1
    assert sys_msgs[0]["content"] == "System v2"

    # Re-add chat messages to verify legacy duplicate merging still preserves chat on existing duplicate DBs
    add_chat_message(s2["id"], "user", "web", "Follow-up after refresh")
    add_chat_message(s2["id"], "assistant", "web", "Plain answer after refresh")

    # 2. Legacy duplicate rows in SQLite for the same trading_date are automatically merged preserving chat
    now_str = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        cur_dup = conn.execute(
            """
            INSERT INTO daily_sessions (
                trading_date, created_at, usd_thb_rate_at_gen,
                macro_snapshot_json, portfolio_snapshot_json,
                ticker_summaries_json, overall_advice_markdown, model_used
            ) VALUES ('2026-11-21', ?, 34.7, '{}', '[]', '[]', 'Newer duplicate row', 'test/model-v3')
            """,
            (now_str,),
        )
        newer_dup_id = cur_dup.lastrowid
        conn.execute(
            "INSERT INTO chat_messages (session_id, role, channel, content, created_at) VALUES (?, 'system', 'system', 'System v3', ?)",
            (newer_dup_id, now_str),
        )

    removed = deduplicate_daily_sessions()
    assert removed == 1
    recent_after_merge = list_recent_sessions(days=7)
    assert len(recent_after_merge) == 1
    assert recent_after_merge[0]["id"] == newer_dup_id
    latest_merged = get_latest_session(channel="web")
    assert latest_merged is not None
    assert latest_merged["id"] == newer_dup_id
    assert len(latest_merged["messages"]) == 2
    assert latest_merged["messages"][0]["content"] == "Follow-up after refresh"

    # 3. Strictly at most 7 sessions total (Latest + 6 previous distinct trading dates)
    for day_num in range(13, 22):  # 9 distinct days: 2026-11-13 .. 2026-11-21
        create_daily_session(
            trading_date=f"2026-11-{day_num:02d}",
            usd_thb_rate=34.5,
            macro_snapshot={},
            portfolio_snapshot=[],
            ticker_summaries=[],
            overall_advice_markdown=f"Advice for Nov {day_num}",
            model_used="test/model",
            system_context_prompt=f"System {day_num}",
        )

    recent_capped = list_recent_sessions(days=7)
    assert len(recent_capped) == 7
    assert [r["trading_date"] for r in recent_capped] == [
        "2026-11-21",
        "2026-11-20",
        "2026-11-19",
        "2026-11-18",
        "2026-11-17",
        "2026-11-16",
        "2026-11-15",
    ]


def test_independent_news_store_and_decoupled_parsers():
    from app.database import get_news_snapshots, save_news_snapshots
    from app.services.ai_advisor import (
        parse_briefing_ai_response,
        parse_news_summaries_ai_response,
    )

    init_db()
    override_holding("GOOGL", shares=6.0, avg_cost_usd=279.68, strategy_tag="core", notes="Long-term core")

    raw_articles = {
        "GOOGL": [
            {
                "title": "Alphabet unveils next-gen cloud AI chips",
                "source": "Reuters",
                "url": "https://reuters.com/googl-ai",
                "published_at": "2026-11-22T10:00:00Z",
                "summary": "Cloud demand continues to grow strongly.",
            }
        ]
    }

    # 1. Parse AI-summarized news response (Option A) & verify redundant '**GOOGL:** ' bullet prefixes are stripped
    news_json = (
        '{"ticker_summaries": [{"ticker": "GOOGL", "sentiment": "BULLISH", '
        '"summary_bullets": ["**GOOGL:** Alphabet launched new AI cloud chips with strong customer demand."], '
        '"key_takeaway": "Positive momentum for **Google Cloud** growth.", '
        '"references": [{"title": "Alphabet unveils next-gen cloud AI chips", "source": "Reuters", "url": "https://reuters.com/googl-ai"}]}]}'
    )
    parsed_news = parse_news_summaries_ai_response(news_json, ["GOOGL"], raw_articles)
    assert len(parsed_news) == 1
    assert parsed_news[0]["ticker"] == "GOOGL"
    assert parsed_news[0]["sentiment"] == "BULLISH"
    assert parsed_news[0]["summary_bullets"][0] == "Alphabet launched new AI cloud chips with strong customer demand."

    # 1b. Also verify 1-to-1 paired `items` format aligns summary_bullets[i] with references[i]
    paired_json = (
        '{"ticker_summaries": [{"ticker": "GOOGL", "sentiment": "BULLISH", '
        '"key_takeaway": "Cloud momentum.", '
        '"items": [{"bullet": "Alphabet unveiled new AI chips.", '
        '"reference": {"title": "Alphabet unveils next-gen cloud AI chips", "source": "Reuters", "url": "https://reuters.com/googl-ai"}}]}]}'
    )
    parsed_paired = parse_news_summaries_ai_response(paired_json, ["GOOGL"], raw_articles)
    assert parsed_paired[0]["summary_bullets"] == ["Alphabet unveiled new AI chips."]
    assert parsed_paired[0]["references"][0]["url"] == "https://reuters.com/googl-ai"

    # 2. Save independently into ticker_news_snapshots without affecting daily_sessions
    saved = save_news_snapshots(
        summaries=parsed_news,
        raw_articles_by_ticker=raw_articles,
        model_used="test/news-model",
        active_tickers=["GOOGL"],
    )
    assert saved["updated_at"] is not None
    assert saved["model_used"] == "test/news-model"
    assert len(saved["items"]) == 1
    assert saved["items"][0]["ticker"] == "GOOGL"

    stored_full = get_news_snapshots(tickers=["GOOGL"], include_raw_articles=True)
    assert len(stored_full["items"][0]["raw_articles"]) == 1

    # 3. Streamlined briefing JSON (no ticker_summaries field) cleanly preserves stored news summaries
    briefing_json = '{"market_status": "OPEN", "holiday_name": null, "holiday_message": null, "overall_advice_markdown": "### 🎯 What Matters Today\\n- **GOOGL:** Cloud demand looks solid."}'
    parsed_brief = parse_briefing_ai_response(
        briefing_json,
        [{"ticker": "GOOGL", "shares": 6, "weight_pct": 100.0, "unrealized_pnl_pct": 4.4}],
        raw_articles,
        default_ticker_summaries=saved["items"],
    )
    assert parsed_brief["market_status"] == "OPEN"
    assert "What Matters Today" in parsed_brief["overall_advice_markdown"]
    assert len(parsed_brief["ticker_summaries"]) == 1
    assert parsed_brief["ticker_summaries"][0]["sentiment"] == "BULLISH"

    # 4. API endpoints: GET /api/news, separate ai_news_model setting, and GET /api/briefing/latest (current_trading_date)
    from unittest.mock import AsyncMock, patch

    mock_catalog = [
        {"id": "anthropic/claude-opus-4.6", "name": "Claude Opus 4.6"},
        {"id": "google/gemini-2.5-flash", "name": "Gemini 2.5 Flash"},
    ]
    with patch(
        "app.routers.settings.fetch_openrouter_models",
        new=AsyncMock(return_value=mock_catalog),
    ):
        with TestClient(app) as client:
            n_res = client.get("/api/news")
            assert n_res.status_code == 200
            assert len(n_res.json()["items"]) == 1
            assert n_res.json()["items"][0]["ticker"] == "GOOGL"

            s_put = client.put(
                "/api/settings",
                json={
                    "ai_flagship_model": "anthropic/claude-opus-4.6",
                    "ai_news_model": "google/gemini-2.5-flash",
                },
            )
            assert s_put.status_code == 200
            assert s_put.json()["settings"]["ai_flagship_model"] == "anthropic/claude-opus-4.6"
            assert s_put.json()["settings"]["ai_news_model"] == "google/gemini-2.5-flash"

            b_res = client.get("/api/briefing/latest")
            assert b_res.status_code == 200
            assert "current_trading_date" in b_res.json()
            assert len(b_res.json()["current_trading_date"]) == 10


def test_explicit_chat_cancellation_aborts_stream_immediately():
    import asyncio
    import time
    from unittest.mock import patch

    import httpx

    from app.services.ai_advisor import (
        ChatCancelledError,
        cancel_active_chat_request,
        chat_with_advisor,
    )

    init_db()
    sess = create_daily_session(
        trading_date="2026-11-23",
        usd_thb_rate=34.5,
        macro_snapshot={},
        portfolio_snapshot=[],
        ticker_summaries=[],
        overall_advice_markdown="### Advice\nReady for chat.",
        model_used="test/model",
        system_context_prompt="System context",
        reset_chat=True,
    )

    stream_closed = {"closed": False}

    class FakeSlowStreamResponse:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            stream_closed["closed"] = True
            return False

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"Partial..."}}]}'
            await asyncio.sleep(10.0)
            yield "data: [DONE]"

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return FakeSlowStreamResponse()

    async def _run():
        req_id = "cancel-test-req-123"
        t0 = time.monotonic()

        async def _trigger_cancel():
            await asyncio.sleep(0.1)
            assert cancel_active_chat_request(req_id) is True

        os.environ["OPENROUTER_API_KEY"] = "sk-or-test-key"
        try:
            with patch.object(httpx, "AsyncClient", FakeAsyncClient):
                cancel_task = asyncio.create_task(_trigger_cancel())
                raised_cancel = False
                try:
                    await chat_with_advisor(
                        session_id=sess["id"],
                        user_message="Should I sell ORCL?",
                        channel="web",
                        request_id=req_id,
                    )
                except ChatCancelledError:
                    raised_cancel = True
                await cancel_task
                elapsed = time.monotonic() - t0
                assert raised_cancel is True
                assert stream_closed["closed"] is True
                assert elapsed < 2.0  # Aborted immediately instead of waiting 10s
        finally:
            os.environ.pop("OPENROUTER_API_KEY", None)

    asyncio.run(_run())
    # Verify cancelled turn was NOT committed to SQLite
    assert len(get_session_messages(sess["id"], include_system=False, channel="web")) == 0

    # Also test POST /api/chat/cancel endpoint cleanly returns ok
    with TestClient(app) as client:
        c_res = client.post("/api/chat/cancel", json={"request_id": "non-existent-id"})
        assert c_res.status_code == 200
        assert c_res.json() == {"ok": True, "cancelled": False}


def test_server_side_settings_validation():
    from unittest.mock import AsyncMock, patch

    from app.database import get_settings, update_settings

    init_db()

    # Verify legacy DB normalization: line_enabled=True with empty line_user_id resets to False on init_db()
    update_settings({"line_enabled": True, "line_user_id": ""})
    init_db()
    assert get_settings(include_raw_secrets=False)["line_enabled"] is False

    mock_catalog = [
        {"id": "anthropic/claude-opus-4.6", "name": "Claude Opus 4.6"},
        {"id": "google/gemini-2.5-flash", "name": "Gemini 2.5 Flash"},
        {"id": "nvidia/nemotron-3.5-super-vl:free", "name": "Nemotron 3.5"},
    ]

    with patch(
        "app.routers.settings.fetch_openrouter_models",
        new=AsyncMock(return_value=mock_catalog),
    ):
        with TestClient(app) as client:
            before = client.get("/api/settings").json()["settings"]

            # 1. Random bogus flagship model name & empty flagship model rejected with 422
            r_bad_model = client.put(
                "/api/settings", json={"ai_flagship_model": "random-bs-model"}
            )
            assert r_bad_model.status_code == 422
            assert "ai_flagship_model" in r_bad_model.json()["detail"]["field_errors"]

            r_empty_model = client.put("/api/settings", json={"ai_flagship_model": "   "})
            assert r_empty_model.status_code == 422
            assert "ai_flagship_model" in r_empty_model.json()["detail"]["field_errors"]

            # 2. Fake provider/model not in live OpenRouter catalog rejected with 422
            r_fake_model = client.put(
                "/api/settings", json={"ai_flagship_model": "fakevendor/nonexistent-bs-999"}
            )
            assert r_fake_model.status_code == 422
            assert "ai_flagship_model" in r_fake_model.json()["detail"]["field_errors"]

            # 3. Fake news model rejected with 422; valid catalog model & empty string succeed
            r_fake_news = client.put(
                "/api/settings", json={"ai_news_model": "fakevendor/nonexistent-news-999"}
            )
            assert r_fake_news.status_code == 422
            assert "ai_news_model" in r_fake_news.json()["detail"]["field_errors"]

            r_good_models = client.put(
                "/api/settings",
                json={
                    "ai_flagship_model": "nvidia/nemotron-3.5-super-vl:free",
                    "ai_news_model": "google/gemini-2.5-flash",
                },
            )
            assert r_good_models.status_code == 200
            assert (
                r_good_models.json()["settings"]["ai_flagship_model"]
                == "nvidia/nemotron-3.5-super-vl:free"
            )

            r_clear_news = client.put("/api/settings", json={"ai_news_model": ""})
            assert r_clear_news.status_code == 200
            assert r_clear_news.json()["settings"]["ai_news_model"] == ""

            # Restore original flagship model so final equality check stays clean
            assert (
                client.put(
                    "/api/settings",
                    json={"ai_flagship_model": before["ai_flagship_model"]},
                ).status_code
                == 200
            )

            # 4. Enabling LINE without a LINE User ID rejected with 422
            r_line_empty = client.put(
                "/api/settings", json={"line_enabled": True, "line_user_id": ""}
            )
            assert r_line_empty.status_code == 422
            assert "line_user_id" in r_line_empty.json()["detail"]["field_errors"]

            # 5. Malformed LINE User ID rejected with 422 (even when disabled)
            r_line_bad = client.put(
                "/api/settings",
                json={"line_enabled": False, "line_user_id": "not-a-valid-line-id"},
            )
            assert r_line_bad.status_code == 422
            assert "line_user_id" in r_line_bad.json()["detail"]["field_errors"]

            # 6. Valid LINE User ID + enabled succeeds; later clearing user ID while enabled fails with 422
            valid_uid = "U" + "a1b2c3d4" * 4
            r_line_ok = client.put(
                "/api/settings", json={"line_enabled": True, "line_user_id": valid_uid}
            )
            assert r_line_ok.status_code == 200
            assert r_line_ok.json()["settings"]["line_enabled"] is True
            assert r_line_ok.json()["settings"]["line_user_id"] == valid_uid

            r_line_clear_while_on = client.put(
                "/api/settings", json={"line_user_id": ""}
            )
            assert r_line_clear_while_on.status_code == 422
            assert "line_user_id" in r_line_clear_while_on.json()["detail"]["field_errors"]

            # 7. Invalid currency, level, reasoning type, timezone, prompt length, schedules, events/channels rejected
            r_multi_bad = client.put(
                "/api/settings",
                json={
                    "display_currency": "EUR",
                    "investor_level": "guru",
                    "enable_reasoning": "yes",
                    "user_timezone": "Mars/Olympus_Mons",
                    "custom_advisor_prompt": "x" * 4005,
                    "market_schedules": {"US": {"enabled": True, "offset_minutes": -5}},
                    "event_channels": ["telegram_fake"],
                    "subscribed_events": ["unknown_evt"],
                },
            )
            assert r_multi_bad.status_code == 422
            errs = r_multi_bad.json()["detail"]["field_errors"]
            assert "display_currency" in errs
            assert "investor_level" in errs
            assert "enable_reasoning" in errs
            assert "user_timezone" in errs
            assert "custom_advisor_prompt" in errs
            assert "market_schedules" in errs
            assert "event_channels" in errs
            assert "subscribed_events" in errs

            # 8. Boolean disguised as int for offset_minutes & non-5-minute steps rejected
            r_bool_off = client.put(
                "/api/settings",
                json={"market_schedules": {"US": {"enabled": True, "offset_minutes": True}}},
            )
            assert r_bool_off.status_code == 422
            assert "market_schedules" in r_bool_off.json()["detail"]["field_errors"]

            r_step_off = client.put(
                "/api/settings",
                json={"market_schedules": {"US": {"enabled": True, "offset_minutes": 7}}},
            )
            assert r_step_off.status_code == 422
            assert "market_schedules" in r_step_off.json()["detail"]["field_errors"]

            # 9. Spoofing server-managed line_link_code via PUT /api/settings is stripped
            r_spoof = client.put(
                "/api/settings",
                json={"display_currency": "USD", "line_link_code": "999999"},
            )
            assert r_spoof.status_code == 200
            assert r_spoof.json()["settings"]["line_link_code"] == ""

            # Verify rejected payloads did NOT mutate persisted values
            after = client.get("/api/settings").json()["settings"]
            assert after["ai_flagship_model"] == before["ai_flagship_model"]
            assert after["user_timezone"] == before["user_timezone"]
            assert after["line_user_id"] == valid_uid


def test_required_strategy_tag_enforcement_and_ai_context():
    from app.services.ai_advisor import build_financial_context_prompt

    init_db()
    with TestClient(app) as client:
        # 1. Buying a brand-new stock without a strategy_tag MUST fail with 422 (no default allowed)
        r_no_tag = client.post(
            "/api/portfolio/transactions",
            json={"ticker": "TSLA", "side": "BUY", "shares": 2, "price_usd": 250.0},
        )
        assert r_no_tag.status_code == 422
        assert "strategy_tag" in r_no_tag.json()["detail"]["field_errors"]

        # 2. Invalid strategy tag rejected with 422
        r_bad_tag = client.post(
            "/api/portfolio/transactions",
            json={
                "ticker": "TSLA",
                "side": "BUY",
                "shares": 2,
                "price_usd": 250.0,
                "strategy_tag": "yolo",
            },
        )
        assert r_bad_tag.status_code == 422

        # 3. Buying with explicit valid tag succeeds
        r_ok = client.post(
            "/api/portfolio/transactions",
            json={
                "ticker": "TSLA",
                "side": "BUY",
                "shares": 2,
                "price_usd": 250.0,
                "strategy_tag": "trade",
                "notes": "Short-term catalyst swing",
            },
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["transaction_result"]["strategy_tag"] == "trade"

        # 4. Follow-up BUY on existing holding preserves tag when omitted
        r_add = client.post(
            "/api/portfolio/transactions",
            json={"ticker": "TSLA", "side": "BUY", "shares": 1, "price_usd": 240.0},
        )
        assert r_add.status_code == 200
        assert r_add.json()["transaction_result"]["strategy_tag"] == "trade"

        # 5. Manual override rejects blank strategy_tag with 422, allows valid reclassification
        r_clear_tag = client.put(
            "/api/portfolio/holdings/TSLA",
            json={"shares": 3, "avg_cost_usd": 246.67, "strategy_tag": ""},
        )
        assert r_clear_tag.status_code == 422

        r_reclass = client.put(
            "/api/portfolio/holdings/TSLA",
            json={"shares": 3, "avg_cost_usd": 246.67, "strategy_tag": "satellite"},
        )
        assert r_reclass.status_code == 200
        assert r_reclass.json()["holding"]["strategy_tag"] == "satellite"

        # 5b. Cash Ledger DEPOSIT reconciles negative cash from prior BUYs & updates capital ratio
        r_zero_dep = client.post(
            "/api/portfolio/transactions",
            json={"side": "DEPOSIT", "amount_usd": 0},
        )
        assert r_zero_dep.status_code == 400

        r_dep = client.post(
            "/api/portfolio/transactions",
            json={"side": "DEPOSIT", "amount_usd": 4500.0, "notes": "Initial funding"},
        )
        assert r_dep.status_code == 200
        port_sum = r_dep.json()["portfolio"]["summary"]
        assert port_sum["is_cash_negative"] is False
        assert port_sum["available_cash_usd"] > 0
        assert port_sum["total_capital_usd"] >= port_sum["available_cash_usd"]
        assert port_sum["cash_pct_of_capital"] > 0

    # 6. Verify AI financial context packet includes Available Cash, Strategy Bucket Mix & per-stock tags
    ctx = build_financial_context_prompt(
        trading_date="2026-11-24",
        usd_thb_rate=34.5,
        macro_pulse={},
        enriched_holdings=[
            {
                "ticker": "MSFT",
                "shares": 3,
                "avg_cost_usd": 421.0,
                "current_price_usd": 430.0,
                "market_value_usd": 1290.0,
                "day_change_pct": 0.5,
                "unrealized_pnl_usd": 27.0,
                "unrealized_pnl_pct": 2.1,
                "weight_pct": 55.0,
                "strategy_tag": "core",
                "notes": "",
                "quant": {},
            },
            {
                "ticker": "MELI",
                "shares": 3.75,
                "avg_cost_usd": 1772.0,
                "current_price_usd": 1800.0,
                "market_value_usd": 6750.0,
                "day_change_pct": 1.2,
                "unrealized_pnl_usd": 105.0,
                "unrealized_pnl_pct": 1.5,
                "weight_pct": 35.0,
                "strategy_tag": "satellite",
                "notes": "LatAm fintech growth",
                "quant": {
                    "sector": "Consumer Cyclical",
                    "revenue_growth_pct": 45.1,
                    "operating_margin_pct": 7.4,
                    "free_cashflow_usd": -2570000000.0,
                    "debt_to_equity": 197.4,
                    "peg_ratio": 0.74,
                    "beta": 1.39,
                    "short_pct_float": 2.03,
                    "earnings_surprises": [-3.6, 0.4, 3.4, -4.8],
                    "recent_analyst_actions": [
                        {
                            "date": "2026-11-19",
                            "firm": "B of A Securities",
                            "to_grade": "Buy",
                            "from_grade": "Buy",
                            "pt_action": "Lowers",
                            "target_curr": 2000.0,
                            "target_prior": 2400.0,
                        }
                    ],
                },
            },
            {
                "ticker": "ORCL",
                "shares": 5,
                "avg_cost_usd": 177.0,
                "current_price_usd": 170.0,
                "market_value_usd": 850.0,
                "day_change_pct": -1.5,
                "unrealized_pnl_usd": -35.0,
                "unrealized_pnl_pct": -3.9,
                "weight_pct": 10.0,
                "strategy_tag": "trade",
                "notes": "",
                "quant": {},
            },
        ],
        raw_news_by_ticker={},
        previous_briefing={
            "trading_date": "2026-11-23",
            "overall_advice_markdown": "### Top Priorities\n- MELI: HOLD for now.",
        },
        available_cash_usd=2500.0,
    )
    assert "Available Cash (Dry Powder):** $2,500.00" in ctx
    assert "Strategy Bucket Mix" in ctx
    assert "### MSFT [CORE (Long-Term)]" in ctx
    assert "### MELI [SATELLITE (Medium-Term)]" in ctx
    assert "### ORCL [TRADE (Short-Term)]" in ctx
    assert "CORE (Long-Term): 55.0%" in ctx
    assert "SATELLITE (Medium-Term): 35.0%" in ctx
    assert "TRADE (Short-Term): 10.0%" in ctx
    assert "Rev YoY: +45.1%" in ctx
    assert "FCF: -$2.57B" in ctx
    assert "Beta: 1.39" in ctx
    assert "**Quarterly EPS Surprises (oldest→latest)**: -3.6%, +0.4%, +3.4%, -4.8%" in ctx
    assert "B of A Securities (Buy, Lowers $2400→$2000)" in ctx
    assert "PREVIOUS BRIEFING MEMORY (2026-11-23)" in ctx


def test_watchlist_crud_validation_and_scout_dossier():
    from app.services.ai_advisor import format_scout_candidate_block

    init_db()
    with TestClient(app) as client:
        # 1. Invalid ticker rejected with 422
        r_bad = client.post("/api/portfolio/watchlist", json={"ticker": "BAD TICKER!!", "notes": ""})
        assert r_bad.status_code == 422

        # 2. Valid ticker added & listed
        r_add = client.post(
            "/api/portfolio/watchlist",
            json={"ticker": "nvda", "notes": "Wait for pullback to 50d SMA"},
        )
        assert r_add.status_code == 200
        assert r_add.json()["item"]["ticker"] == "NVDA"
        assert len(r_add.json()["items"]) == 1

        # 3. Updating note on same ticker upserts cleanly
        r_upd = client.post(
            "/api/portfolio/watchlist",
            json={"ticker": "NVDA", "notes": "Entry under $130"},
        )
        assert r_upd.status_code == 200
        assert r_upd.json()["item"]["notes"] == "Entry under $130"
        assert len(r_upd.json()["items"]) == 1

        # 4. Delete removes cleanly
        r_del = client.delete("/api/portfolio/watchlist/NVDA")
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True
        assert r_del.json()["items"] == []

    block = format_scout_candidate_block(
        label="Watchlist",
        ticker="NVDA",
        q={
            "price": 132.5,
            "change_1d_pct": -1.2,
            "rsi_14": 44.5,
            "sma_50": 130.0,
            "sector": "Technology",
            "revenue_growth_pct": 62.0,
        },
        setup_type="PULLBACK TO 50D SMA",
        user_note="Entry under $130",
    )
    assert "### NVDA [Watchlist] — Setup: PULLBACK TO 50D SMA | Price: $132.50" in block
    assert "Entry under $130" in block
    assert "Rev YoY: +62.0%" in block


def test_chat_fifo_queue_cancel_in_queue_and_briefing_guards():
    import asyncio
    import json
    import time
    from unittest.mock import AsyncMock, patch

    import httpx

    from app.scheduler import _scheduled_briefing_task
    from app.services.ai_advisor import (
        ChatCancelledError,
        SessionConflictError,
        cancel_active_chat_request,
        chat_with_advisor,
    )
    from app.services.concurrency import (
        BriefingInProgressError,
        NewsRefreshInProgressError,
        cancel_chats_for_session,
        get_briefing_lock,
        get_news_lock,
        set_active_briefing_trading_date,
    )
    from app.services.pipeline import (
        run_daily_briefing_pipeline,
        run_news_refresh_pipeline,
    )

    init_db()

    # 0. Verify SQLite WAL mode is enabled
    with get_db() as conn:
        jm = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(jm).lower() == "wal"

    sess_today = create_daily_session(
        trading_date="2026-11-29",
        usd_thb_rate=34.5,
        macro_snapshot={},
        portfolio_snapshot=[],
        ticker_summaries=[],
        overall_advice_markdown="### Advice\nToday's session ready.",
        model_used="test/model",
        system_context_prompt="Today system context",
        reset_chat=True,
    )
    sess_past = create_daily_session(
        trading_date="2026-11-28",
        usd_thb_rate=34.5,
        macro_snapshot={},
        portfolio_snapshot=[],
        ticker_summaries=[],
        overall_advice_markdown="### Advice\nYesterday's session ready.",
        model_used="test/model",
        system_context_prompt="Yesterday system context",
        reset_chat=True,
    )

    def _make_mock_client(calls_log, delay_by_msg, on_stream_start=None, closed_flags=None):
        class FakeStreamResponse:
            status_code = 200
            headers = {"content-type": "text/event-stream"}

            def __init__(self, payload_json):
                self._payload = payload_json
                self._user_msg = payload_json["messages"][-1]["content"]

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                if closed_flags is not None:
                    closed_flags.append(self._user_msg)
                return False

            async def aiter_lines(self):
                start_t = time.monotonic()
                rec = {
                    "user_msg": self._user_msg,
                    "messages": list(self._payload["messages"]),
                    "start_t": start_t,
                    "end_t": None,
                }
                calls_log.append(rec)
                if on_stream_start is not None:
                    await on_stream_start(self._user_msg)
                delay = float(delay_by_msg.get(self._user_msg, 0.04))
                chunk = json.dumps(
                    {"choices": [{"delta": {"content": f"Reply to: {self._user_msg}"}}]}
                )
                yield f"data: {chunk}"
                if delay > 0:
                    await asyncio.sleep(delay)
                rec["end_t"] = time.monotonic()
                yield "data: [DONE]"

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def stream(self, method, url, headers=None, json=None):
                return FakeStreamResponse(json)

        return FakeAsyncClient

    async def _run_all():
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test-key"
        try:
            # 1. PC + Mobile concurrent chats on same (session_id, "web") serialize in strict FIFO order
            #    and Mobile sees PC's committed turn in its OpenRouter context.
            calls_fifo = []
            client_fifo = _make_mock_client(
                calls_fifo, {"PC question": 0.25, "Mobile question": 0.04}
            )
            with patch.object(httpx, "AsyncClient", client_fifo):
                task_pc = asyncio.create_task(
                    chat_with_advisor(
                        session_id=sess_today["id"],
                        user_message="PC question",
                        channel="web",
                        request_id="req-pc",
                    )
                )
                await asyncio.sleep(0.05)
                task_mobile = asyncio.create_task(
                    chat_with_advisor(
                        session_id=sess_today["id"],
                        user_message="Mobile question",
                        channel="web",
                        request_id="req-mobile",
                    )
                )
                res_pc, res_mobile = await asyncio.gather(task_pc, task_mobile)

            assert res_pc["assistant_message"]["content"] == "Reply to: PC question"
            assert res_mobile["assistant_message"]["content"] == "Reply to: Mobile question"
            assert [c["user_msg"] for c in calls_fifo] == ["PC question", "Mobile question"]
            assert calls_fifo[1]["start_t"] >= calls_fifo[0]["end_t"] - 0.005
            mobile_ctx_contents = [m["content"] for m in calls_fifo[1]["messages"]]
            assert "PC question" in mobile_ctx_contents
            assert "Reply to: PC question" in mobile_ctx_contents

            db_msgs = get_session_messages(sess_today["id"], include_system=False, channel="web")
            assert [m["content"] for m in db_msgs] == [
                "PC question",
                "Reply to: PC question",
                "Mobile question",
                "Reply to: Mobile question",
            ]

            # 2. Cancel-in-queue: A holds lock, B and C queue behind A; cancelling B immediately
            #    exits queue without calling OpenRouter and lets C execute right after A.
            calls_q = []
            client_q = _make_mock_client(calls_q, {"Msg A": 0.30, "Msg B": 0.05, "Msg C": 0.04})
            with patch.object(httpx, "AsyncClient", client_q):
                task_a = asyncio.create_task(
                    chat_with_advisor(
                        session_id=sess_past["id"],
                        user_message="Msg A",
                        channel="web",
                        request_id="queued-req-a",
                    )
                )
                await asyncio.sleep(0.04)
                t_b_start = time.monotonic()
                task_b = asyncio.create_task(
                    chat_with_advisor(
                        session_id=sess_past["id"],
                        user_message="Msg B",
                        channel="web",
                        request_id="queued-req-b",
                    )
                )
                await asyncio.sleep(0.03)
                task_c = asyncio.create_task(
                    chat_with_advisor(
                        session_id=sess_past["id"],
                        user_message="Msg C",
                        channel="web",
                        request_id="queued-req-c",
                    )
                )
                await asyncio.sleep(0.04)
                assert cancel_active_chat_request("queued-req-b") is True

                b_cancelled = False
                try:
                    await task_b
                except ChatCancelledError:
                    b_cancelled = True
                b_elapsed = time.monotonic() - t_b_start
                assert b_cancelled is True
                assert b_elapsed < 0.25  # Cancelled while queued, did not wait for A's 0.30s stream

                res_a, res_c = await asyncio.gather(task_a, task_c)
                assert res_a["assistant_message"]["content"] == "Reply to: Msg A"
                assert res_c["assistant_message"]["content"] == "Reply to: Msg C"

            assert [c["user_msg"] for c in calls_q] == ["Msg A", "Msg C"]
            c_ctx_contents = [m["content"] for m in calls_q[1]["messages"]]
            assert "Msg A" in c_ctx_contents
            assert "Msg B" not in c_ctx_contents
            past_msgs = get_session_messages(sess_past["id"], include_system=False, channel="web")
            assert [m["content"] for m in past_msgs] == [
                "Msg A",
                "Reply to: Msg A",
                "Msg C",
                "Reply to: Msg C",
            ]

            # 3. Active briefing guard: blocks today's session with SessionConflictError,
            #    while still allowing chats on past days' sessions.
            calls_guard = []
            client_guard = _make_mock_client(calls_guard, {"Past chat ok": 0.02})
            set_active_briefing_trading_date("2026-11-29")
            try:
                with patch.object(httpx, "AsyncClient", client_guard):
                    conflict_today = False
                    try:
                        await chat_with_advisor(
                            session_id=sess_today["id"],
                            user_message="Blocked on today",
                            channel="web",
                        )
                    except SessionConflictError:
                        conflict_today = True
                    assert conflict_today is True

                    res_past = await chat_with_advisor(
                        session_id=sess_past["id"],
                        user_message="Past chat ok",
                        channel="web",
                    )
                    assert res_past["assistant_message"]["content"] == "Reply to: Past chat ok"
            finally:
                set_active_briefing_trading_date(None)

            # 4a. In-flight chat is immediately aborted with SessionConflictError on briefing reset
            before_count = len(get_session_messages(sess_today["id"], include_system=False, channel="web"))
            calls_reset = []
            closed_flags = []
            client_reset = _make_mock_client(
                calls_reset, {"Mid-stream reset": 5.0}, closed_flags=closed_flags
            )
            with patch.object(httpx, "AsyncClient", client_reset):
                t0 = time.monotonic()
                task_slow = asyncio.create_task(
                    chat_with_advisor(
                        session_id=sess_today["id"],
                        user_message="Mid-stream reset",
                        channel="web",
                        request_id="req-reset-midstream",
                    )
                )
                await asyncio.sleep(0.08)
                cancelled_cnt = cancel_chats_for_session(sess_today["id"], reason="briefing_reset")
                assert cancelled_cnt == 1
                got_conflict = False
                try:
                    await task_slow
                except SessionConflictError:
                    got_conflict = True
                assert got_conflict is True
                assert time.monotonic() - t0 < 1.5
                assert "Mid-stream reset" in closed_flags
            assert (
                len(get_session_messages(sess_today["id"], include_system=False, channel="web"))
                == before_count
            )

            # 4b. Atomic optimistic created_at guard rejects stale commit if session was overwritten mid-stream
            async def _mutate_created_at(_msg):
                with get_db() as conn:
                    conn.execute(
                        "UPDATE daily_sessions SET created_at = '2099-01-01T00:00:00+00:00' WHERE id = ?",
                        (sess_today["id"],),
                    )

            calls_opt = []
            client_opt = _make_mock_client(
                calls_opt, {"Stale commit": 0.03}, on_stream_start=_mutate_created_at
            )
            with patch.object(httpx, "AsyncClient", client_opt):
                got_stale_conflict = False
                try:
                    await chat_with_advisor(
                        session_id=sess_today["id"],
                        user_message="Stale commit",
                        channel="web",
                    )
                except SessionConflictError:
                    got_stale_conflict = True
                assert got_stale_conflict is True
            assert (
                len(get_session_messages(sess_today["id"], include_system=False, channel="web"))
                == before_count
            )

            # 5. Global briefing & news mutexes prevent overlapping runs (and scheduler skips cleanly)
            async with get_briefing_lock():
                got_briefing_busy = False
                try:
                    await run_daily_briefing_pipeline(send_notification=False)
                except BriefingInProgressError:
                    got_briefing_busy = True
                assert got_briefing_busy is True

                with patch("app.scheduler.get_nyse_holiday_name", return_value=None):
                    # Must skip cleanly without raising BriefingInProgressError
                    await _scheduled_briefing_task(market_id="US")

            async with get_news_lock():
                got_news_busy = False
                try:
                    await run_news_refresh_pipeline()
                except NewsRefreshInProgressError:
                    got_news_busy = True
                assert got_news_busy is True
        finally:
            set_active_briefing_trading_date(None)
            os.environ.pop("OPENROUTER_API_KEY", None)

    asyncio.run(_run_all())

    # 6. Verify HTTP 409 responses on /api/chat and /api/chat/scout when today's briefing is active
    os.environ["OPENROUTER_API_KEY"] = "sk-or-test-key"
    set_active_briefing_trading_date("2026-11-29")
    try:
        with TestClient(app) as client:
            r_chat_409 = client.post(
                "/api/chat",
                json={"session_id": sess_today["id"], "message": "Hello during briefing"},
            )
            assert r_chat_409.status_code == 409

            r_scout_409 = client.post(
                "/api/chat/scout",
                json={"session_id": sess_today["id"]},
            )
            assert r_scout_409.status_code == 409

            with patch(
                "app.routers.briefing.run_daily_briefing_pipeline",
                new=AsyncMock(side_effect=BriefingInProgressError("Briefing busy")),
            ):
                r_brief_409 = client.post("/api/briefing/run")
                assert r_brief_409.status_code == 409

            with patch(
                "app.routers.news.run_news_refresh_pipeline",
                new=AsyncMock(side_effect=NewsRefreshInProgressError("News busy")),
            ):
                r_news_409 = client.post("/api/news/refresh")
                assert r_news_409.status_code == 409
    finally:
        set_active_briefing_trading_date(None)
        os.environ.pop("OPENROUTER_API_KEY", None)


def test_live_sse_events_snapshot_and_broadcast_sync():
    import asyncio
    import json
    from unittest.mock import patch

    import httpx

    from app.services.ai_advisor import chat_with_advisor
    from app.services.concurrency import (
        register_chat_entry,
        set_active_briefing_state,
        subscribe_sse,
        unregister_chat_entry,
    )

    init_db()
    sess = create_daily_session(
        trading_date="2026-11-30",
        usd_thb_rate=34.5,
        macro_snapshot={},
        portfolio_snapshot=[],
        ticker_summaries=[],
        overall_advice_markdown="### Advice\nLive SSE session ready.",
        model_used="test/model",
        system_context_prompt="SSE system context",
        reset_chat=True,
    )

    # 1. Verify GET /api/events?once=true emits immediate snapshot (idle + active briefing)
    with TestClient(app) as client:
        r_idle = client.get("/api/events?once=true")
        assert r_idle.status_code == 200
        assert "text/event-stream" in r_idle.headers.get("content-type", "")
        idle_lines = [ln for ln in r_idle.text.splitlines() if ln.startswith("data:")]
        assert len(idle_lines) == 1
        snap_idle = json.loads(idle_lines[0][5:].strip())
        assert snap_idle["type"] == "snapshot"
        assert snap_idle["briefing"]["running"] is False

        set_active_briefing_state("2026-11-30", refresh_news=True, source="cron")
        try:
            r_busy = client.get("/api/events?once=true")
            snap_busy = json.loads(
                [ln for ln in r_busy.text.splitlines() if ln.startswith("data:")][0][5:].strip()
            )
            assert snap_busy["briefing"] == {
                "running": True,
                "trading_date": "2026-11-30",
                "refresh_news": True,
                "source": "cron",
            }
        finally:
            set_active_briefing_state(None)

        # 1b. Verify primary /api/ws WebSocket stream delivers unbuffered snapshot, ping/pong,
        #     portfolio_updated, settings_updated, and briefing_status frames in real time!
        with client.websocket_connect("/api/ws") as ws:
            ws_snap = ws.receive_json()
            assert ws_snap["type"] == "snapshot"
            assert ws_snap["briefing"]["running"] is False

            ws.send_text("ping")
            assert ws.receive_json() == {"type": "pong"}

            # Mutating watchlist / cash / settings from Session 1 pushes live frames to Session 2 WS
            r_wl = client.post("/api/portfolio/watchlist", json={"ticker": "AAPL", "notes": "Watch"})
            assert r_wl.status_code == 200
            ws_port_evt = ws.receive_json()
            assert ws_port_evt["type"] == "portfolio_updated"
            assert ws_port_evt["reason"] == "watchlist_updated"

            r_tz = client.put("/api/settings", json={"user_timezone": "Asia/Bangkok"})
            assert r_tz.status_code == 200
            ws_set_evt = ws.receive_json()
            assert ws_set_evt["type"] == "settings_updated"
            assert ws_set_evt["settings"]["user_timezone"] == "Asia/Bangkok"

            client.delete("/api/portfolio/watchlist/AAPL")
            assert ws.receive_json()["type"] == "portfolio_updated"

            # Opportunity Scout: broadcasts scouting_active=True immediately (even during market scan prep),
            # blocks duplicate Scout Ideas with 409, and supports instant cancel during prep
            scout_e = register_chat_entry(
                session_id=sess["id"],
                channel="web",
                request_id="scout-prep-1",
                mode="scout",
                initial_status="prep",
            )
            try:
                r_dup_scout = client.post("/api/chat/scout", json={"session_id": sess["id"]})
                assert r_dup_scout.status_code == 409
                assert "already running" in r_dup_scout.json()["detail"].lower()

                r_cancel_prep = client.post("/api/chat/cancel", json={"request_id": "scout-prep-1"})
                assert r_cancel_prep.status_code == 200
                assert r_cancel_prep.json()["cancelled"] is True
                assert scout_e.cancel_event.is_set() is True
            finally:
                unregister_chat_entry(scout_e)

    # 2. Verify live queue state transitions & cross-session chat_session_updated broadcasts
    class FakeSSEChatStream:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        def __init__(self, msg: str, delay: float):
            self._msg = msg
            self._delay = delay

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aiter_lines(self):
            chunk = json.dumps({"choices": [{"delta": {"content": f"Ans: {self._msg}"}}]})
            yield f"data: {chunk}"
            await asyncio.sleep(self._delay)
            yield "data: [DONE]"

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method, url, headers=None, json=None):
            user_msg = json["messages"][-1]["content"]
            return FakeSSEChatStream(user_msg, 0.20 if user_msg == "Turn 1" else 0.04)

    async def _run_sse_chat_flow():
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test-key"
        try:
            with subscribe_sse() as queue:
                with patch.object(httpx, "AsyncClient", FakeClient):
                    t1 = asyncio.create_task(
                        chat_with_advisor(
                            session_id=sess["id"],
                            user_message="Turn 1",
                            channel="web",
                            request_id="sse-req-1",
                        )
                    )
                    await asyncio.sleep(0.05)
                    t2 = asyncio.create_task(
                        chat_with_advisor(
                            session_id=sess["id"],
                            user_message="Turn 2",
                            channel="web",
                            request_id="sse-req-2",
                        )
                    )
                    await asyncio.gather(t1, t2)

                events = []
                while not queue.empty():
                    events.append(queue.get_nowait())

                chat_states = [
                    (e["active_request_id"], e["queued_request_ids"])
                    for e in events
                    if e["type"] == "chat_state" and e["session_id"] == sess["id"]
                ]
                # Must observe: req-1 active -> req-2 queued behind req-1 -> req-2 active -> idle
                assert ("sse-req-1", []) in chat_states
                assert ("sse-req-1", ["sse-req-2"]) in chat_states
                assert ("sse-req-2", []) in chat_states
                assert chat_states[-1] == (None, [])

                updates = [e for e in events if e["type"] == "chat_session_updated"]
                assert len(updates) == 2
                assert updates[0]["completed_request_id"] == "sse-req-1"
                assert len(updates[0]["session"]["messages"]) == 2
                assert updates[1]["completed_request_id"] == "sse-req-2"
                assert len(updates[1]["session"]["messages"]) == 4
        finally:
            os.environ.pop("OPENROUTER_API_KEY", None)

    asyncio.run(_run_sse_chat_flow())


def test_unified_cash_ledger_realized_pnl_negative_alert_and_undo():
    """
    Verify Unified Asset & Cash Ledger accounting identity:
    Total Capital (Stocks + Cash) == Net Contributed Capital + Unrealized P&L + Realized P&L + Dividends,
    plus negative-cash invalid portfolio flag and lossless Undo Last Transaction.
    """
    with get_db() as conn:
        conn.execute("DELETE FROM portfolio_holdings")
        conn.execute("DELETE FROM portfolio_transactions")
        conn.execute("DELETE FROM portfolio_equity_snapshots")
        conn.execute("DELETE FROM settings WHERE key LIKE '_%' OR key = 'available_cash_usd'")
    init_db()

    with TestClient(app) as client:
        # 1. Buy 10 AAPL @ $200 (+ $2 fee) BEFORE depositing cash -> allowed, flags negative cash (-$2002)
        r_buy = client.post(
            "/api/portfolio/transactions",
            json={
                "side": "BUY",
                "ticker": "AAPL",
                "shares": 10,
                "price_usd": 200.0,
                "fee_usd": 2.0,
                "strategy_tag": "trade",
                "notes": "Breakout swing",
            },
        )
        assert r_buy.status_code == 200
        sum1 = r_buy.json()["portfolio"]["summary"]
        assert sum1["available_cash_usd"] == -2002.0
        assert sum1["is_cash_negative"] is True
        assert sum1["cash_deficit_usd"] == 2002.0

        # 2. Register missing DEPOSIT of $3,000 -> cash becomes +$998.00, negative alert clears
        r_dep = client.post(
            "/api/portfolio/transactions",
            json={"side": "DEPOSIT", "amount_usd": 3000.0, "notes": "Wire deposit"},
        )
        assert r_dep.status_code == 200
        sum2 = r_dep.json()["portfolio"]["summary"]
        assert sum2["available_cash_usd"] == 998.0
        assert sum2["is_cash_negative"] is False
        assert sum2["net_contributed_capital_usd"] == 3000.0

        # 3. Sell 4 AAPL @ $230 (+ $1 fee): avg_cost was $200.20 -> realized P&L = (230 - 200.20)*4 - 1 = +$118.20
        r_sell = client.post(
            "/api/portfolio/transactions",
            json={
                "side": "SELL",
                "ticker": "AAPL",
                "shares": 4,
                "price_usd": 230.0,
                "fee_usd": 1.0,
                "notes": "Trimmed into strength",
            },
        )
        assert r_sell.status_code == 200
        tx_res = r_sell.json()["transaction_result"]
        assert round(tx_res["realized_pnl_usd"], 2) == 118.20
        sum3 = r_sell.json()["portfolio"]["summary"]
        # Cash: 998 + (4*230 - 1) = 998 + 919 = $1917.00
        assert sum3["available_cash_usd"] == 1917.0
        assert sum3["realized_pnl_usd"] == 118.20
        assert sum3["closed_trade_stats"]["closed_count"] == 1
        assert sum3["closed_trade_stats"]["win_count"] == 1
        assert sum3["closed_trade_stats"]["win_rate_pct"] == 100.0
        assert sum3["bucket_allocation"]["trade"]["realized_pnl_usd"] == 118.20

        # 4. Log a $15.50 DIVIDEND and a $200 WITHDRAWAL
        r_div = client.post(
            "/api/portfolio/transactions",
            json={"side": "DIVIDEND", "ticker": "AAPL", "amount_usd": 15.50},
        )
        assert r_div.status_code == 200
        r_wd = client.post(
            "/api/portfolio/transactions",
            json={"side": "WITHDRAW", "amount_usd": 200.0},
        )
        assert r_wd.status_code == 200
        sum4 = r_wd.json()["portfolio"]["summary"]
        assert sum4["available_cash_usd"] == 1732.50
        assert sum4["dividends_usd"] == 15.50
        assert sum4["net_contributed_capital_usd"] == 2800.0
        # Exact Accounting Identity check!
        lhs = round(sum4["total_capital_usd"], 2)
        rhs = round(
            sum4["net_contributed_capital_usd"]
            + sum4["total_unrealized_pnl_usd"]
            + sum4["realized_pnl_usd"]
            + sum4["dividends_usd"],
            2,
        )
        assert abs(lhs - rhs) <= 0.02

        # 5. Undo Last (undoes WITHDRAW $200) + Undo Last (undoes DIVIDEND $15.50) + Undo Last (undoes SELL 4 AAPL!)
        u1 = client.delete("/api/portfolio/transactions/last")
        assert u1.status_code == 200
        assert u1.json()["portfolio"]["summary"]["available_cash_usd"] == 1932.50

        u2 = client.delete("/api/portfolio/transactions/last")
        assert u2.status_code == 200
        assert u2.json()["portfolio"]["summary"]["dividends_usd"] == 0.0

        u3 = client.delete("/api/portfolio/transactions/last")
        assert u3.status_code == 200
        port_after_undo = u3.json()["portfolio"]
        assert port_after_undo["summary"]["available_cash_usd"] == 998.0
        assert port_after_undo["summary"]["realized_pnl_usd"] == 0.0
        aapl_holding = next(h for h in port_after_undo["holdings"] if h["ticker"] == "AAPL")
        assert aapl_holding["shares"] == 10.0
        assert round(aapl_holding["avg_cost_usd"], 2) == 200.20


def test_v1_database_upgrade_migration_to_v2_ledger():
    """Ensure existing v1 SQLite DBs (without event_type column) upgrade cleanly on init_db()."""
    import sqlite3

    v1_db = Path(_tmp_dir) / "legacy_v1_upgrade.db"
    conn = sqlite3.connect(str(v1_db))
    conn.executescript(
        """
        CREATE TABLE portfolio_holdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL UNIQUE,
            shares REAL NOT NULL,
            avg_cost_usd REAL NOT NULL,
            strategy_tag TEXT NOT NULL DEFAULT '',
            notes TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );
        CREATE TABLE portfolio_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
            shares REAL NOT NULL,
            price_usd REAL NOT NULL,
            resulting_shares REAL NOT NULL,
            resulting_avg_cost_usd REAL NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL
        );
        INSERT INTO portfolio_holdings (ticker, shares, avg_cost_usd, strategy_tag, notes, updated_at)
        VALUES ('VOO', 3.0, 644.847, 'core', '', '2026-12-01T00:00:00+00:00');
        INSERT INTO settings (key, value_json) VALUES ('available_cash_usd', '1738.64');
        """
    )
    conn.commit()
    conn.close()

    old_path = _db_mod.DB_PATH
    try:
        _db_mod.DB_PATH = v1_db
        init_db()
        from app.database import get_ledger_performance_stats

        stats = get_ledger_performance_stats()
        assert stats["available_cash_usd"] == 1738.64
        assert stats["is_cash_negative"] is False
        assert round(stats["net_contributed_capital_usd"], 2) == round(3 * 644.847 + 1738.64, 2)
        dep = apply_transaction(side="DEPOSIT", amount_usd=261.36)
        assert round(dep["new_cash_usd"], 2) == 2000.0
    finally:
        _db_mod.DB_PATH = old_path


