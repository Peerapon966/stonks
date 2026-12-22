import base64
import hashlib
import hmac
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

import pytest
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if not os.environ.get("STONKS_DATA_DIR"):
    os.environ["STONKS_DATA_DIR"] = tempfile.mkdtemp(prefix="stonks_sec_test_")

from app import database as db
from app.db import connection as conn_mod
from app.main import app
from app.plugins.line_plugin import consume_trade_confirm_nonce, issue_trade_confirm_nonce
from app.services.ai_news import resolve_ai_provider_config, sanitize_chat_images
from app.services.security import is_safe_http_url, rate_limiter, validate_safe_external_url


@pytest.fixture()
def sec_env(tmp_path, monkeypatch):
    monkeypatch.setattr(conn_mod, "DB_PATH", tmp_path / "test_sec.db")
    monkeypatch.setattr(conn_mod, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(conn_mod, "BASE_DIR", tmp_path)
    monkeypatch.delenv("STONKS_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("CUSTOM_AI_API_KEY", raising=False)
    monkeypatch.delenv("LINE_CHANNEL_SECRET", raising=False)
    rate_limiter._buckets.clear()
    db.init_db()
    return tmp_path


def test_c1_spa_path_traversal_blocked(sec_env, tmp_path):
    """C1: _resolve_spa_file must never resolve files outside dist_root."""
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    (dist_dir / "robots.txt").write_text("User-agent: *", encoding="utf-8")
    (tmp_path / "secret.env").write_text("TOP_SECRET=12345", encoding="utf-8")

    from app.main import _resolve_spa_file

    root = dist_dir.resolve()
    assert _resolve_spa_file(root, "robots.txt") == (root / "robots.txt")
    for attempt in (
        "../secret.env",
        "../../secret.env",
        "..\\secret.env",
        "/etc/passwd",
        "sub/../../secret.env",
    ):
        assert _resolve_spa_file(root, attempt) is None


def test_c3_ssrf_and_custom_key_isolation(sec_env, monkeypatch):
    """C3: private/loopback/metadata URLs must be rejected and OPENROUTER_API_KEY never leaked to custom."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret-do-not-leak")
    cfg = resolve_ai_provider_config(
        {
            "ai_provider": "custom",
            "ai_custom_base_url": "https://api.example.com/v1",
            "ai_custom_api_key": "",
        }
    )
    assert cfg["api_key"] == ""

    for bad_url in (
        "http://127.0.0.1:8000/v1",
        "https://127.0.0.1:8000/v1",
        "http://169.254.169.254/latest/meta-data",
        "https://169.254.169.254/latest/meta-data",
        "https://localhost:11434/v1",
        "https://10.0.0.1/v1",
        "https://[::1]:8080/v1",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ):
        with pytest.raises(ValueError):
            validate_safe_external_url(bad_url)

    with TestClient(app) as client:
        res_put = client.put(
            "/api/settings",
            json={
                "ai_provider": "custom",
                "ai_custom_base_url": "http://169.254.169.254/latest/meta-data",
                "ai_flagship_model": "gpt-4o-mini",
            },
        )
        assert res_put.status_code == 422

        res_models = client.get(
            "/api/settings/models",
            params={"provider": "custom", "base_url": "http://127.0.0.1:9000/v1"},
        )
        assert res_models.status_code == 422

        res_test = client.post(
            "/api/settings/test-ai",
            json={
                "ai_provider": "custom",
                "ai_custom_base_url": "http://127.0.0.1:9000/v1",
                "ai_flagship_model": "gpt-4o-mini",
            },
        )
        assert res_test.status_code == 200
        assert res_test.json()["ok"] is False
        assert res_test.json()["field"] == "ai_custom_base_url"


def test_c4_cors_blocks_untrusted_origin(sec_env):
    """C4: untrusted Origin must not be echoed in Access-Control-Allow-Origin."""
    with TestClient(app) as client:
        resp = client.get(
            "/api/health",
            headers={"Origin": "https://evil.attacker.example"},
        )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") != "https://evil.attacker.example"


def test_c6_login_rate_limiting(sec_env, monkeypatch):
    """C6: repeated failed login attempts trigger HTTP 429."""
    monkeypatch.setenv("STONKS_ADMIN_PASSWORD", "correct-horse-battery-staple")
    with TestClient(app) as client:
        statuses = []
        for _ in range(14):
            r = client.post("/api/auth/login", json={"password": "wrong"})
            statuses.append(r.status_code)
        assert 401 in statuses
        assert 429 in statuses


def test_c6_line_link_code_lockout_and_h5_nonce_replay(sec_env, monkeypatch):
    """C6/H5: 5 failed LINE LINK attempts clear link code; confirm_trade nonce is single-use."""
    secret = "test-line-secret"
    monkeypatch.setenv("LINE_CHANNEL_SECRET", secret)
    db.update_settings({"line_link_code": "123456", "line_link_code_expires_at": "2099-01-01T00:00:00+00:00"})

    # Single-use nonce test
    nonce = issue_trade_confirm_nonce()
    assert consume_trade_confirm_nonce(nonce) is True
    assert consume_trade_confirm_nonce(nonce) is False
    assert consume_trade_confirm_nonce("nonexistent-nonce") is False

    from app.routers import chat as chat_router

    chat_router._LINE_LINK_FAIL_COUNT = 0
    chat_router._SEEN_LINE_EVENT_IDS.clear()

    async def _noop_reply(*args, **kwargs):
        return True

    monkeypatch.setattr(chat_router.line_plugin, "send_chat_reply", _noop_reply)

    with TestClient(app) as client:
        uid = "U" + "1" * 32
        for i in range(5):
            payload = json.dumps(
                {
                    "events": [
                        {
                            "webhookEventId": f"evt-link-{i}",
                            "type": "message",
                            "replyToken": f"tok-{i}",
                            "source": {"userId": uid},
                            "message": {"type": "text", "text": "LINK 000000"},
                        }
                    ]
                }
            ).encode("utf-8")
            sig = base64.b64encode(hmac.new(secret.encode(), payload, hashlib.sha256).digest()).decode()
            resp = client.post(
                "/api/webhooks/line",
                content=payload,
                headers={"X-Line-Signature": sig, "Content-Type": "application/json"},
            )
            assert resp.status_code == 200

        # After 5 failed attempts, link code must be invalidated
        assert db.get_settings().get("line_link_code", "") == ""

        # Whitelist user and verify duplicate webhookEventId is skipped
        db.update_settings({"line_user_id": uid, "line_enabled": True})
        dup_payload = json.dumps(
            {
                "events": [
                    {
                        "webhookEventId": "evt-dup-1",
                        "type": "message",
                        "replyToken": "tok-dup",
                        "source": {"userId": uid},
                        "message": {"type": "text", "text": "!port"},
                    }
                ]
            }
        ).encode("utf-8")
        dup_sig = base64.b64encode(hmac.new(secret.encode(), dup_payload, hashlib.sha256).digest()).decode()
        r1 = client.post(
            "/api/webhooks/line",
            content=dup_payload,
            headers={"X-Line-Signature": dup_sig, "Content-Type": "application/json"},
        )
        r2 = client.post(
            "/api/webhooks/line",
            content=dup_payload,
            headers={"X-Line-Signature": dup_sig, "Content-Type": "application/json"},
        )
        assert r1.json()["processed"] == 1
        assert r2.json()["processed"] == 0


def test_h1_news_url_sanitization_and_h9_image_magic_bytes(sec_env):
    """H1: javascript:/data: links stripped from news references; H9: fake PNG bytes rejected."""
    assert is_safe_http_url("https://finance.yahoo.com/news/test") is True
    assert is_safe_http_url("javascript:alert(1)") is False
    assert is_safe_http_url("data:text/html,<script>alert(1)</script>") is False

    db.save_news_snapshots(
        summaries=[
            {
                "ticker": "AAPL",
                "summary_bullets": ["Strong quarter"],
                "sentiment": "BULLISH",
                "key_takeaway": "Beat estimates",
                "references": [
                    {"title": "XSS", "source": "Bad", "url": "javascript:alert(1)"},
                    {"title": "Legit", "source": "Reuters", "url": "https://reuters.com/aapl"},
                ],
            }
        ],
        raw_articles_by_ticker={"AAPL": [{"title": "Raw", "url": "https://reuters.com/aapl"}]},
        model_used="test",
        active_tickers=["AAPL"],
    )
    feed = db.get_news_snapshots(tickers=["AAPL"], include_raw_articles=False)
    items = feed["items"]
    assert len(items) == 1
    assert [r["url"] for r in items[0]["references"]] == ["https://reuters.com/aapl"]
    assert "raw_articles" not in items[0]

    # Fake PNG (actually HTML/JS disguised as PNG data URI) must be rejected
    fake_png_b64 = base64.b64encode(b"<svg onload=alert(1)>").decode()
    with pytest.raises(ValueError):
        sanitize_chat_images([f"data:image/png;base64,{fake_png_b64}"])
