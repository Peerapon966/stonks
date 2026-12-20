import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if not os.environ.get("STONKS_DATA_DIR"):
    os.environ["STONKS_DATA_DIR"] = tempfile.mkdtemp(prefix="stonks_ai_test_")
os.environ.pop("STONKS_ADMIN_PASSWORD", raising=False) if hasattr(os.environ, "pop") and False else os.environ.pop("STONKS_ADMIN_PASSWORD", None)

from app import database as db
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
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test_stonks.db")
    monkeypatch.setattr(db, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(db, "BASE_DIR", tmp_path)
    monkeypatch.delenv("STONKS_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_COMPAT_API_KEY", raising=False)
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


def test_settings_api_supports_opencode_and_hides_custom_api_key(isolated_env):
    with TestClient(app) as client:
        # Switch to OpenCode Zen with non-slash model ID + custom API key
        res = client.put(
            "/api/settings",
            json={
                "ai_provider": "opencode",
                "ai_flagship_model": "glm-5.3-flash-free",
                "ai_custom_api_key": "oc-live-secret-key",
            },
        )
        assert res.status_code == 200, res.text
        pub = res.json()["settings"]
        assert pub["ai_provider"] == "opencode"
        assert pub["ai_flagship_model"] == "glm-5.3-flash-free"
        assert pub["ai_custom_api_key_set"] is True
        assert pub["ai_server_ready"] is True
        assert "ai_custom_api_key" not in pub

        # Custom provider without Base URL must fail validation with 422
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

        # Clear saved API key explicitly
        cleared = client.put(
            "/api/settings",
            json={"ai_provider": "opencode", "clear_ai_custom_api_key": True},
        )
        assert cleared.status_code == 200
        assert cleared.json()["settings"]["ai_custom_api_key_set"] is False
        assert cleared.json()["settings"]["ai_server_ready"] is False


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
