import hmac
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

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
from app.services.concurrency import broadcast_event
from app.services.event_notifier import dispatch_event_notification
from app.services.security import get_client_ip, is_https_request, rate_limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])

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


def _get_client_ip(request: Request) -> str:
    return get_client_ip(request)


def _parse_device_name(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    if "line/" in ua or "liff" in ua:
        browser = "LINE In-App Browser"
    elif "edg/" in ua:
        browser = "Edge"
    elif "chrome/" in ua and "safari/" in ua:
        browser = "Chrome"
    elif "firefox/" in ua:
        browser = "Firefox"
    elif "safari/" in ua:
        browser = "Safari"
    else:
        browser = "Web Browser"

    if "iphone" in ua or "ipad" in ua:
        os_name = "iOS"
    elif "android" in ua:
        os_name = "Android"
    elif "windows" in ua:
        os_name = "Windows"
    elif "mac os" in ua or "macintosh" in ua:
        os_name = "macOS"
    elif "linux" in ua:
        os_name = "Linux"
    else:
        os_name = "Device"

    return f"{browser} on {os_name}"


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


class LoginPayload(BaseModel):
    password: str = Field(..., min_length=1)


class LineTicketPayload(BaseModel):
    ticket: str = Field(..., min_length=10)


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
async def login_endpoint(
    payload: LoginPayload, request: Request, response: Response
) -> Dict[str, Any]:
    client_ip = _get_client_ip(request)
    if not rate_limiter.allow(f"login:{client_ip}", limit=12, window_seconds=60.0):
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please wait a minute and try again.",
        )

    sync_admin_password_from_env()
    admin_pwd = get_current_admin_password()
    device = _parse_device_name(request.headers.get("User-Agent", ""))

    if not admin_pwd:
        return {
            "ok": True,
            "auth_enabled": False,
            "authenticated": True,
        }

    if not hmac.compare_digest(payload.password.strip(), admin_pwd):
        if rate_limiter.allow(f"login_fail_alert:{client_ip}", limit=3, window_seconds=300.0):
            await dispatch_event_notification(
                event_id="login_failed",
                title="Failed Login Attempt",
                details=f"• Device: {device}\n• IP: {client_ip}",
            )
        raise HTTPException(status_code=401, detail="Invalid admin password.")

    session_info = create_auth_session(device_name=device, ip_address=client_ip)
    raw_token = session_info.pop("raw_token")

    response.set_cookie(
        key=COOKIE_NAME,
        value=raw_token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        secure=is_https_request(request),
        samesite="lax",
        path="/",
    )

    await dispatch_event_notification(
        event_id="login_success",
        title="New Device Login",
        details=f"• Device: {device}\n• IP: {client_ip}",
    )
    broadcast_event("auth_sessions_changed", {"reason": "login"})

    return {
        "ok": True,
        "auth_enabled": True,
        "authenticated": True,
        "token": raw_token,
        "session": session_info,
    }


@router.post("/line-ticket")
async def exchange_line_ticket_endpoint(
    payload: LineTicketPayload, request: Request, response: Response
) -> Dict[str, Any]:
    """Exchange a 5-minute single-use LINE magic ticket for an authenticated session cookie."""
    client_ip = _get_client_ip(request)
    if not rate_limiter.allow(f"ticket:{client_ip}", limit=15, window_seconds=60.0):
        raise HTTPException(status_code=429, detail="Too many ticket attempts. Try again shortly.")

    valid = consume_line_magic_ticket(payload.ticket)
    if not valid:
        raise HTTPException(
            status_code=401,
            detail="This 5-minute LINE portfolio form link has expired or was already used. Tap 'Update Port' in LINE again.",
        )

    device = "LINE In-App Browser (Magic Link)"
    session_info = create_auth_session(device_name=device, ip_address=client_ip, ttl_days=7)
    raw_token = session_info.pop("raw_token")

    response.set_cookie(
        key=COOKIE_NAME,
        value=raw_token,
        max_age=7 * 24 * 3600,
        httponly=True,
        secure=is_https_request(request),
        samesite="lax",
        path="/",
    )

    await dispatch_event_notification(
        event_id="login_success",
        title="LINE Form Ticket Authenticated",
        details=f"• Device: {device}\n• IP: {client_ip}",
    )
    broadcast_event("auth_sessions_changed", {"reason": "line_ticket"})

    return {
        "ok": True,
        "authenticated": True,
        "token": raw_token,
        "session": session_info,
    }


@router.post("/logout")
async def logout_endpoint(request: Request, response: Response) -> Dict[str, Any]:
    raw_token = _extract_raw_token(request)
    verified = verify_auth_token(raw_token)
    revoke_auth_token(raw_token)
    response.delete_cookie(key=COOKIE_NAME, path="/")
    broadcast_event(
        "auth_sessions_changed",
        {
            "reason": "logout",
            "revoked_session_id": int(verified["id"]) if verified else None,
        },
    )
    return {"ok": True}


@router.get("/sessions", dependencies=[Depends(require_auth)])
async def list_sessions_endpoint(request: Request) -> Dict[str, Any]:
    raw_token = _extract_raw_token(request)
    return {
        "auth_enabled": is_auth_enabled(),
        "sessions": list_auth_sessions(current_raw_token=raw_token),
    }


@router.delete("/sessions/{session_id}", dependencies=[Depends(require_auth)])
async def revoke_session_endpoint(session_id: int, request: Request) -> Dict[str, Any]:
    revoked = revoke_auth_session_by_id(session_id)
    if not revoked:
        raise HTTPException(status_code=404, detail="Session not found")

    broadcast_event(
        "auth_sessions_changed",
        {"reason": "revoked", "revoked_session_id": int(session_id)},
    )
    client_ip = _get_client_ip(request)
    await dispatch_event_notification(
        event_id="session_revoked",
        title="Device Session Revoked",
        details=f"• Session ID #{session_id} was revoked from IP {client_ip}",
    )
    raw_token = _extract_raw_token(request)
    return {
        "revoked": True,
        "sessions": list_auth_sessions(current_raw_token=raw_token),
    }


@router.post("/logout-all", dependencies=[Depends(require_auth)])
async def logout_all_devices_endpoint(
    request: Request, response: Response
) -> Dict[str, Any]:
    count = revoke_all_auth_sessions()
    response.delete_cookie(key=COOKIE_NAME, path="/")
    broadcast_event("auth_sessions_changed", {"reason": "logout_all", "revoked_all": True})

    client_ip = _get_client_ip(request)
    await dispatch_event_notification(
        event_id="session_revoked",
        title="All Devices Logged Out",
        details=f"• Revoked {count} active session(s) across all devices (triggered from IP {client_ip})",
    )
    return {"ok": True, "revoked_count": count}
