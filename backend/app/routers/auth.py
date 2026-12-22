import hmac
from typing import Any, Dict, Optional

from app.database import (
    consume_line_magic_ticket,
    create_auth_session,
    get_current_admin_password,
    is_auth_enabled,
    list_auth_sessions,
    revoke_all_auth_sessions,
    revoke_auth_session_by_id,
    revoke_auth_token,
    sync_admin_password_from_env,
    verify_auth_token,
)
from app.http import Field, HTTPException, JSONResponse, Request, Response, Router, parse_validated, path_int
from app.services.concurrency import broadcast_event
from app.services.event_notifier import dispatch_event_notification
from app.services.security import get_client_ip, is_https_request, rate_limiter

router = Router(prefix="/api/auth")

COOKIE_NAME = "stonks_session"
COOKIE_MAX_AGE = 30 * 24 * 3600  # 30 days


def _extract_raw_token(request: Request) -> Optional[str]:
    cookie_tok = request.cookies.get(COOKIE_NAME)
    if cookie_tok:
        return cookie_tok.strip()
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return None


_BROWSER_RULES = (
    (("line/", "liff"), "LINE In-App Browser"),
    (("edg/",), "Edge"),
    (("firefox/",), "Firefox"),
)
_OS_RULES = (
    (("iphone", "ipad"), "iOS"),
    (("android",), "Android"),
    (("windows",), "Windows"),
    (("mac os", "macintosh"), "macOS"),
    (("linux",), "Linux"),
)


def _parse_device_name(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    browser = next((lbl for kws, lbl in _BROWSER_RULES if any(k in ua for k in kws)), None)
    if browser is None:
        browser = "Chrome" if ("chrome/" in ua and "safari/" in ua) else ("Safari" if "safari/" in ua else "Web Browser")
    os_name = next((lbl for kws, lbl in _OS_RULES if any(k in ua for k in kws)), "Device")
    return f"{browser} on {os_name}"


def _set_session_cookie(response: Response, request: Request, raw_token: str, max_age: int) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=raw_token,
        max_age=max_age,
        httponly=True,
        secure=is_https_request(request),
        samesite="lax",
        path="/",
    )


async def require_auth(request: Request) -> Optional[Dict[str, Any]]:
    """
    FastAPI dependency to protect /api/* routes when STONKS_ADMIN_PASSWORD is set.
    Also runs sync_admin_password_from_env() so password changes in .env immediately
    invalidate all existing tokens.
    """
    sync_admin_password_from_env()
    if not is_auth_enabled():
        return None
    raw_token = _extract_raw_token(request)
    session = verify_auth_token(raw_token)
    if not session:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Please log in.",
        )
    return session


_LOGIN_SCHEMA = {"password": Field("str", required=True, min_len=1)}
_LINE_TICKET_SCHEMA = {"ticket": Field("str", required=True, min_len=10)}


@router.get("/status")
async def auth_status_endpoint(request: Request) -> Dict[str, Any]:
    sync_admin_password_from_env()
    enabled = is_auth_enabled()
    if not enabled:
        return {
            "auth_enabled": False,
            "authenticated": True,
            "session": None,
        }
    raw_token = _extract_raw_token(request)
    session = verify_auth_token(raw_token)
    return {
        "auth_enabled": True,
        "authenticated": session is not None,
        "session": session,
    }


@router.post("/login")
async def login_endpoint(request: Request) -> Response:
    payload = await parse_validated(request, _LOGIN_SCHEMA)
    client_ip = get_client_ip(request)
    if not rate_limiter.allow(f"login:{client_ip}", limit=12, window_seconds=60.0):
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please wait a minute and try again.",
        )

    sync_admin_password_from_env()
    admin_pwd = get_current_admin_password()
    device = _parse_device_name(request.headers.get("User-Agent", ""))

    if not admin_pwd:
        return JSONResponse({"ok": True, "auth_enabled": False, "authenticated": True})

    if not hmac.compare_digest(payload["password"].strip(), admin_pwd):
        if rate_limiter.allow(f"login_fail_alert:{client_ip}", limit=3, window_seconds=300.0):
            await dispatch_event_notification(
                event_id="login_failed",
                title="Failed Login Attempt",
                details=f"• Device: {device}\n• IP: {client_ip}",
            )
        raise HTTPException(status_code=401, detail="Invalid admin password.")

    session_info = create_auth_session(device_name=device, ip_address=client_ip)
    raw_token = session_info.pop("raw_token")
    await dispatch_event_notification(
        event_id="login_success",
        title="New Device Login",
        details=f"• Device: {device}\n• IP: {client_ip}",
    )
    broadcast_event("auth_sessions_changed", {"reason": "login"})
    resp = JSONResponse(
        {
            "ok": True,
            "auth_enabled": True,
            "authenticated": True,
            "token": raw_token,
            "session": session_info,
        }
    )
    _set_session_cookie(resp, request, raw_token, COOKIE_MAX_AGE)
    return resp


@router.post("/line-ticket")
async def exchange_line_ticket_endpoint(request: Request) -> Response:
    """Exchange a 5-minute single-use LINE magic ticket for an authenticated session cookie."""
    payload = await parse_validated(request, _LINE_TICKET_SCHEMA)
    client_ip = get_client_ip(request)
    if not rate_limiter.allow(f"ticket:{client_ip}", limit=15, window_seconds=60.0):
        raise HTTPException(status_code=429, detail="Too many ticket attempts. Try again shortly.")

    if not consume_line_magic_ticket(payload["ticket"]):
        raise HTTPException(
            status_code=401,
            detail="This 5-minute LINE portfolio form link has expired or was already used. Tap 'Update Port' in LINE again.",
        )

    device = "LINE In-App Browser (Magic Link)"
    session_info = create_auth_session(device_name=device, ip_address=client_ip, ttl_days=7)
    raw_token = session_info.pop("raw_token")
    await dispatch_event_notification(
        event_id="login_success",
        title="LINE Form Ticket Authenticated",
        details=f"• Device: {device}\n• IP: {client_ip}",
    )
    broadcast_event("auth_sessions_changed", {"reason": "line_ticket"})
    resp = JSONResponse({"ok": True, "authenticated": True, "token": raw_token, "session": session_info})
    _set_session_cookie(resp, request, raw_token, 7 * 24 * 3600)
    return resp


@router.post("/logout")
async def logout_endpoint(request: Request) -> Response:
    raw_token = _extract_raw_token(request)
    verified = verify_auth_token(raw_token)
    revoke_auth_token(raw_token)
    broadcast_event(
        "auth_sessions_changed",
        {
            "reason": "logout",
            "revoked_session_id": int(verified["id"]) if verified else None,
        },
    )
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(key=COOKIE_NAME, path="/")
    return resp


@router.get("/sessions", auth_dep=require_auth)
async def list_sessions_endpoint(request: Request) -> Dict[str, Any]:
    raw_token = _extract_raw_token(request)
    return {
        "auth_enabled": is_auth_enabled(),
        "sessions": list_auth_sessions(current_raw_token=raw_token),
    }


@router.delete("/sessions/{session_id}", auth_dep=require_auth)
async def revoke_session_endpoint(request: Request) -> Dict[str, Any]:
    session_id = path_int(request, "session_id")
    revoked = revoke_auth_session_by_id(session_id)
    if not revoked:
        raise HTTPException(status_code=404, detail="Session not found")

    broadcast_event(
        "auth_sessions_changed",
        {"reason": "revoked", "revoked_session_id": int(session_id)},
    )
    client_ip = get_client_ip(request)
    await dispatch_event_notification(
        event_id="session_revoked",
        title="Device Session Revoked",
        details=f"• Session ID #{session_id} was revoked from IP {client_ip}",
    )
    return {
        "revoked": True,
        "sessions": list_auth_sessions(current_raw_token=_extract_raw_token(request)),
    }


@router.post("/logout-all", auth_dep=require_auth)
async def logout_all_devices_endpoint(request: Request) -> Response:
    count = revoke_all_auth_sessions()
    broadcast_event("auth_sessions_changed", {"reason": "logout_all", "revoked_all": True})

    client_ip = get_client_ip(request)
    await dispatch_event_notification(
        event_id="session_revoked",
        title="All Devices Logged Out",
        details=f"• Revoked {count} active session(s) across all devices (triggered from IP {client_ip})",
    )
    resp = JSONResponse({"ok": True, "revoked_count": count})
    resp.delete_cookie(key=COOKIE_NAME, path="/")
    return resp
