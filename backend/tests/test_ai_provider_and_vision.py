import os
import sys
import tempfile
from pathlib import Path

import pytest
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if not os.environ.get("STONKS_DATA_DIR"):
    os.environ["STONKS_DATA_DIR"] = tempfile.mkdtemp(prefix="stonks_ai_test_")
os.environ.pop("STONKS_ADMIN_PASSWORD", raising=False) if hasattr(os.environ, "pop") and False else os.environ.pop("STONKS_ADMIN_PASSWORD", None)

from app import database as db
from app.db import connection as conn_mod
from app.main import app
from app.services.ai_cfo import build_chat_money_plan_context
from app.services.ai_news import (
    OPENCODE_BASE_URL,
    OPENROUTER_BASE_URL,
    build_multimodal_user_content,
    maybe_vision_unsupported_message,
    resolve_ai_provider_config,
    sanitize_chat_images,
)
from app.services.ai_prompts import (
    CORE_BRIEFING_SYSTEM_PROMPT,
    CORE_CFO_CHAT_SYSTEM_PROMPT,
    CORE_CFO_REVIEW_SYSTEM_PROMPT,
    SCOUT_OPPORTUNITIES_DIRECTIVE,
    build_scout_directive,
)

TINY_PNG_URI = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setattr(conn_mod, "DB_PATH", tmp_path / "test_stonks.db")
    monkeypatch.setattr(conn_mod, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(conn_mod, "BASE_DIR", tmp_path)
    monkeypatch.delenv("STONKS_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("CUSTOM_AI_API_KEY", raising=False)
    db.init_db()
    return tmp_path


def test_prompts_have_no_hardcoded_40m_goal_and_include_swing_discipline(isolated_env):
    for prompt_txt in (CORE_CFO_REVIEW_SYSTEM_PROMPT, CORE_CFO_CHAT_SYSTEM_PROMPT):
        assert "40M" not in prompt_txt
        assert "by 40" not in prompt_txt

    db.upsert_money_plan_profile(
        {
            "current_age": 27,
            "target_age": 42,
            "target_net_worth_thb": 50_000_000.0,
        }
    )
    compact_ctx = build_chat_money_plan_context()
    assert "40M" not in compact_ctx
    assert "50,000,000" in compact_ctx
    assert "Age 42" in compact_ctx

    assert "1.8R" in CORE_BRIEFING_SYSTEM_PROMPT
    assert "Daily-Close" in CORE_BRIEFING_SYSTEM_PROMPT
    assert "Earnings-Inside-Window" in CORE_BRIEFING_SYSTEM_PROMPT
    assert "±3%" in CORE_BRIEFING_SYSTEM_PROMPT
    assert "1.8R" in SCOUT_OPPORTUNITIES_DIRECTIVE
    assert "1.8R" in build_scout_directive("trades")
    assert "1.8R" in CORE_CFO_CHAT_SYSTEM_PROMPT


def test_resolve_ai_provider_config_openrouter_opencode_and_custom():
    or_cfg = resolve_ai_provider_config(
        {"ai_provider": "openrouter", "openrouter_api_key": "sk-or-test"}
    )
    assert or_cfg["provider"] == "openrouter"
    assert or_cfg["base_url"] == OPENROUTER_BASE_URL
    assert or_cfg["api_key"] == "sk-or-test"
    assert "HTTP-Referer" in or_cfg["headers"]

    oc_cfg = resolve_ai_provider_config(
        {"ai_provider": "opencode", "ai_custom_api_key": "oc-key-123"}
    )
    assert oc_cfg["provider"] == "opencode"
    assert oc_cfg["base_url"] == OPENCODE_BASE_URL
    assert oc_cfg["api_key"] == "oc-key-123"
    assert "HTTP-Referer" not in oc_cfg["headers"]

    custom_cfg = resolve_ai_provider_config(
        {
            "ai_provider": "custom",
            "ai_custom_base_url": "https://api.example.com/v1/chat/completions",
            "ai_custom_api_key": "cust-secret",
        }
    )
    assert custom_cfg["provider"] == "custom"
    assert custom_cfg["base_url"] == "https://api.example.com/v1"
    assert custom_cfg["api_key"] == "cust-secret"


def test_settings_api_supports_opencode_and_hides_custom_api_key(isolated_env, monkeypatch):
    from app.routers import settings as settings_router

    async def fake_verify(provider, base_url, api_key, model_id=""):
        if api_key == "bad-invalid-key":
            return {
                "ok": False,
                "field": "ai_custom_api_key",
                "error": "Invalid API key: Invalid credential",
            }
        return {"ok": True, "message": f"{provider} key verified."}

    monkeypatch.setattr(settings_router, "verify_ai_provider_connection", fake_verify)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-server-env-key")

    with TestClient(app) as client:
        # 1. Invalid new API key must be rejected BEFORE saving
        rejected = client.put(
            "/api/settings",
            json={
                "ai_provider": "opencode",
                "ai_flagship_model": "glm-5.3-flash",
                "ai_custom_api_key": "bad-invalid-key",
            },
        )
        assert rejected.status_code == 422
        assert "ai_custom_api_key" in rejected.json()["detail"]["field_errors"]

        # 2. Valid OpenCode Zen key passes verification and saves independently of OpenRouter
        res = client.put(
            "/api/settings",
            json={
                "ai_provider": "opencode",
                "ai_flagship_model": "glm-5.3-flash",
                "ai_custom_api_key": "oc-live-secret-key",
            },
        )
        assert res.status_code == 200, res.text
        pub = res.json()["settings"]
        assert pub["ai_provider"] == "opencode"
        assert pub["ai_flagship_model"] == "glm-5.3-flash"
        assert pub["ai_custom_api_key_set"] is True
        assert pub["ai_server_ready"] is True
        assert pub["ai_provider_key_status"]["openrouter"]["active"] is True
        assert pub["ai_provider_key_status"]["openrouter"]["has_server_key"] is True
        assert pub["ai_provider_key_status"]["opencode"]["active"] is True
        assert pub["ai_provider_key_status"]["opencode"]["has_saved_override"] is True
        assert "ai_custom_api_key" not in pub
        assert "ai_provider_keys" not in pub

        # 3. POST /api/settings/test-ai verifies active saved key and rejects bad candidate key
        ok_test = client.post("/api/settings/test-ai", json={"ai_provider": "opencode"})
        assert ok_test.status_code == 200
        assert ok_test.json()["ok"] is True

        bad_test = client.post(
            "/api/settings/test-ai",
            json={"ai_provider": "openrouter", "ai_custom_api_key": "bad-invalid-key"},
        )
        assert bad_test.status_code == 200
        assert bad_test.json()["ok"] is False

        # 4. Custom provider without Base URL must fail validation with 422
        bad = client.put(
            "/api/settings",
            json={
                "ai_provider": "custom",
                "ai_custom_base_url": "",
                "ai_flagship_model": "glm-5.4",
            },
        )
        assert bad.status_code == 422
        assert "ai_custom_base_url" in bad.json()["detail"]["field_errors"]

        # 5. Per-provider models are remembered independently across OpenRouter, OpenCode, and Custom
        db.update_settings(
            {
                "ai_provider": "openrouter",
                "ai_flagship_model": "nvidia/nemotron-3-ultra-550b-a55b:free",
                "ai_news_model": "google/gemini-2.5-flash",
            }
        )
        db.update_settings(
            {
                "ai_provider": "opencode",
                "ai_flagship_model": "glm-5.3-flash",
                "ai_news_model": "",
            }
        )
        db.update_settings(
            {
                "ai_provider": "custom",
                "ai_custom_base_url": "https://api.example.com/v1",
                "ai_flagship_model": "my-custom-model",
                "ai_news_model": "my-fast-model",
            }
        )
        pub_models = db.get_public_settings()["ai_provider_models"]
        assert pub_models["openrouter"] == {
            "flagship": "nvidia/nemotron-3-ultra-550b-a55b:free",
            "news": "google/gemini-2.5-flash",
        }
        assert pub_models["opencode"] == {"flagship": "glm-5.3-flash", "news": ""}
        assert pub_models["custom"] == {
            "flagship": "my-custom-model",
            "news": "my-fast-model",
        }

        # 5b. Historical recovery: if ai_provider_models['openrouter'] was empty after switching to opencode,
        # get_public_settings() recovers the user's real OpenRouter model from recent digests/sessions!
        db.save_money_plan_digest(
            digest_type="on_demand",
            total_net_worth_thb=100000.0,
            goal_progress_pct=1.0,
            runway_months=6.0,
            markdown_content="test",
            model_used="nvidia/nemotron-3-ultra-550b-a55b:free",
            sent_to_line=False,
        )
        with db.get_db() as conn:
            conn.execute(
                "UPDATE settings SET value_json = ? WHERE key = 'ai_provider_models'",
                ('{"openrouter":{"flagship":"","news":""},"opencode":{"flagship":"glm-5.3-flash","news":""},"custom":{"flagship":"","news":""}}',),
            )
        recovered = db.get_public_settings()["ai_provider_models"]
        assert recovered["openrouter"]["flagship"] == "nvidia/nemotron-3-ultra-550b-a55b:free"
        assert recovered["opencode"]["flagship"] == "glm-5.3-flash"

        # 6. Clearing OpenCode saved key does NOT affect OpenRouter server key
        cleared = client.put(
            "/api/settings",
            json={"ai_provider": "opencode", "clear_ai_custom_api_key": True},
        )
        assert cleared.status_code == 200
        pub_c = cleared.json()["settings"]
        assert pub_c["ai_custom_api_key_set"] is False
        assert pub_c["ai_server_ready"] is False
        assert pub_c["ai_provider_key_status"]["openrouter"]["active"] is True

        # 7. Invalid .env server key cannot bypass validation on provider switch or test-ai
        monkeypatch.setenv("OPENCODE_API_KEY", "bad-invalid-key")
        db.update_settings({"ai_provider": "openrouter"})
        bad_env_switch = client.put(
            "/api/settings",
            json={"ai_provider": "opencode", "ai_flagship_model": "glm-5.3-flash"},
        )
        assert bad_env_switch.status_code == 422
        assert "Server .env API key" in bad_env_switch.json()["detail"]["field_errors"]["ai_custom_api_key"]

        bad_env_test = client.post("/api/settings/test-ai", json={"ai_provider": "opencode"})
        assert bad_env_test.status_code == 200
        assert bad_env_test.json()["ok"] is False

        # Reverting a valid UI override back to an invalid .env key must also fail validation
        saved_ok = client.put(
            "/api/settings",
            json={
                "ai_provider": "opencode",
                "ai_flagship_model": "glm-5.3-flash",
                "ai_custom_api_key": "oc-live-secret-key",
            },
        )
        assert saved_ok.status_code == 200
        bad_revert = client.put(
            "/api/settings",
            json={"ai_provider": "opencode", "clear_ai_custom_api_key": True},
        )
        assert bad_revert.status_code == 422
        assert "Server .env API key" in bad_revert.json()["detail"]["field_errors"]["ai_custom_api_key"]


def test_multimodal_image_validation_and_persistence(isolated_env):
    valid = sanitize_chat_images([TINY_PNG_URI, TINY_PNG_URI, TINY_PNG_URI, TINY_PNG_URI])
    assert len(valid) == 3

    with pytest.raises(ValueError):
        sanitize_chat_images(["https://evil.example.com/chart.png"])

    content = build_multimodal_user_content("Check this chart", [TINY_PNG_URI])
    assert isinstance(content, list)
    assert content[0] == {"type": "text", "text": "Check this chart"}
    assert content[1] == {"type": "image_url", "image_url": {"url": TINY_PNG_URI}}

    err_msg = maybe_vision_unsupported_message(
        model_id="nvidia/nemotron-3-ultra-550b-a55b:free",
        status_code=400,
        body_text='{"error": "Model does not support image_url inputs"}',
        has_images=True,
    )
    assert err_msg and "vision-capable" in err_msg

    # Persist images in US Portfolio chat & CFO chat
    sess = db.create_daily_session(
        trading_date="2026-12-21",
        usd_thb_rate=34.5,
        macro_snapshot={},
        portfolio_snapshot=[],
        ticker_summaries=[],
        overall_advice_markdown="### Advice",
        model_used="glm-5.3-flash",
        system_context_prompt="ctx",
    )
    turn = db.add_chat_turn_atomic(
        session_id=sess["id"],
        channel="web",
        user_content="Look at GOOGL chart",
        assistant_content="Clean support at $180",
        expected_session_created_at=sess["created_at"],
        user_images=[TINY_PNG_URI],
    )
    assert turn is not None
    assert turn["user_message"]["images"] == [TINY_PNG_URI]
    assert turn["assistant_message"]["images"] == []

    reloaded = db.get_session_by_id(sess["id"], channel="web")
    assert reloaded["messages"][0]["images"] == [TINY_PNG_URI]

    cfo_turn = db.add_cfo_chat_turn(
        user_content="Rate this setup",
        assistant_content="2.4R setup looks solid",
        channel="web",
        user_images=[TINY_PNG_URI],
    )
    assert cfo_turn["user_message"]["images"] == [TINY_PNG_URI]
    cfo_msgs = db.list_cfo_chat_messages(limit=10)
    assert cfo_msgs[0]["images"] == [TINY_PNG_URI]


def test_model_agnostic_key_verification_cascade(monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    import httpx
    from app.services import ai_news

    # Bypass DNS check for synthetic https://api.mock-provider.example/v1
    monkeypatch.setattr(ai_news, "validate_safe_external_url", lambda url, allow_http=False: url)

    def make_client(handler):
        class FakeClient:
            async def get(self, url, headers=None, **kwargs):
                return handler("GET", url, headers or {}, None)

            async def post(self, url, headers=None, json=None, **kwargs):
                return handler("POST", url, headers or {}, json)

        @asynccontextmanager
        async def fake_ctx(**kwargs):
            yield FakeClient(), False

        return fake_ctx

    # Case 1: Auth-gated GET /models (OpenAI / DeepSeek / Groq style) -> 0 tokens, no /chat/completions call!
    calls_1 = []

    def handler_auth_models(method, url, headers, body):
        calls_1.append((method, url, bool(headers.get("Authorization"))))
        if url.endswith("/models"):
            if headers.get("Authorization") == "Bearer valid-key":
                return httpx.Response(200, json={"data": [{"id": "deepseek-chat"}]})
            return httpx.Response(401, json={"error": {"message": "Unauthorized"}})
        raise AssertionError(f"Should not call {url} when /models already verified auth")

    monkeypatch.setattr(ai_news, "provider_http_client", make_client(handler_auth_models))
    res_ok = asyncio.run(
        ai_news.verify_ai_provider_connection("custom", "https://api.mock-provider.example/v1", "valid-key")
    )
    assert res_ok["ok"] is True
    res_bad = asyncio.run(
        ai_news.verify_ai_provider_connection("custom", "https://api.mock-provider.example/v1", "bad-key")
    )
    assert res_bad["ok"] is False
    assert res_bad["field"] == "ai_custom_api_key"

    # Case 2: Public /models + auth-before-model sentinel (OpenCode Zen style) -> 0 tokens, immune to model rate limits!
    def handler_public_models_sentinel(method, url, headers, body):
        if url.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "glm-5.3-flash"}]})
        if url.endswith("/chat/completions"):
            assert body["model"] == ai_news._KEY_PROBE_SENTINEL_MODEL
            if headers.get("Authorization") == "Bearer valid-oc-key":
                return httpx.Response(404, json={"error": {"message": "Model not found"}})
            return httpx.Response(401, json={"error": {"message": "Invalid credential"}})
        return httpx.Response(500)

    monkeypatch.setattr(ai_news, "provider_http_client", make_client(handler_public_models_sentinel))
    oc_ok = asyncio.run(
        ai_news.verify_ai_provider_connection("opencode", ai_news.OPENCODE_BASE_URL, "valid-oc-key")
    )
    assert oc_ok["ok"] is True
    oc_bad = asyncio.run(
        ai_news.verify_ai_provider_connection("opencode", ai_news.OPENCODE_BASE_URL, "wrong-oc-key")
    )
    assert oc_bad["ok"] is False
    assert oc_bad["field"] == "ai_custom_api_key"

    # Case 3: Rare gateway checking model-name BEFORE auth -> negative control catches bad key instead of false positive!
    def handler_model_before_auth(method, url, headers, body):
        if url.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "real-model-1"}]})
        if url.endswith("/chat/completions"):
            if body["model"] == ai_news._KEY_PROBE_SENTINEL_MODEL:
                return httpx.Response(400, json={"error": {"message": "Unknown model"}})
            if headers.get("Authorization") == "Bearer real-good-key":
                return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
            return httpx.Response(401, json={"error": {"message": "Invalid key"}})
        return httpx.Response(500)

    monkeypatch.setattr(ai_news, "provider_http_client", make_client(handler_model_before_auth))
    mba_bad = asyncio.run(
        ai_news.verify_ai_provider_connection("custom", "https://api.mock-provider.example/v1", "fake-bad-key")
    )
    assert mba_bad["ok"] is False
    mba_ok = asyncio.run(
        ai_news.verify_ai_provider_connection("custom", "https://api.mock-provider.example/v1", "real-good-key")
    )
    assert mba_ok["ok"] is True
