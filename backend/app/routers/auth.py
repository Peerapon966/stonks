import hmac
from typing import Any, Dict, Optional

from app.database import (
    consume_line_magic_ticket, create_auth_session, get_current_admin_password, is_auth_enabled,
    list_auth_sessions, revoke_all_auth_sessions, revoke_auth_session_by_id, revoke_auth_token,
    sync_admin_password_from_env, verify_auth_token,
)
from app.http import Field, HTTPException, JSONResponse, Request, Response, Router, parse_validated, path_int
from app.services.concurrency import broadcast_event
from app.services.event_notifier import dispatch_event_notification
from app.services.security import get_client_ip, is_https_request, rate_limiter

router = Router(prefix="/api/auth")
COOKIE_NAME, COOKIE_MAX_AGE = "stonks_session", 30 * 24 * 3600
_BROWSER_RULES = ((("line/", "liff"), "LINE In-App Browser"), (("edg/",), "Edge"), (("firefox/",), "Firefox"))
_OS_RULES = ((("iphone", "ipad"), "iOS"), (("android",), "Android"), (("windows",), "Windows"), (("mac os", "macintosh"), "macOS"), (("linux",), "Linux"))
_LOGIN_SCHEMA, _LINE_TICKET_SCHEMA = {"password": Field("str", required=True, min_len=1)}, {"ticket": Field("str", required=True, min_len=10)}


def _extract_raw_token(request: Request) -> Optional[str]:
    if tok := request.cookies.get(COOKIE_NAME): return tok.strip()
    auth = request.headers.get("Authorization") or ""
    return auth[7:].strip() if auth.lower().startswith("bearer ") else None


def _parse_device_name(ua: str) -> str:
    low = (ua or "").lower()
    br = next((lbl for kws, lbl in _BROWSER_RULES if any(k in low for k in kws)), None) or ("Chrome" if ("chrome/" in low and "safari/" in low) else ("Safari" if "safari/" in low else "Web Browser"))
    return f"{br} on {next((lbl for kws, lbl in _OS_RULES if any(k in low for k in kws)), 'Device')}"


async def _issue_session_response(request: Request, device: str, client_ip: str, ttl_days: int, reason: str, alert_title: str, extra: Optional[Dict[str, Any]] = None) -> Response:
    info = create_auth_session(device, client_ip, ttl_days=ttl_days)
    raw_token = info.pop("raw_token")
    await dispatch_event_notification("login_success", alert_title, f"• Device: {device}\n• IP: {client_ip}")
    broadcast_event("auth_sessions_changed", {"reason": reason})
    resp = JSONResponse({"ok": True, "authenticated": True, "token": raw_token, "session": info, **(extra or {})})
    resp.set_cookie(key=COOKIE_NAME, value=raw_token, max_age=ttl_days * 86400, httponly=True, secure=is_https_request(request), samesite="lax", path="/")
    return resp


async def require_auth(request: Request) -> Optional[Dict[str, Any]]:
    sync_admin_password_from_env()
    if not is_auth_enabled(): return None
    if not (session := verify_auth_token(_extract_raw_token(request))):
        raise HTTPException(status_code=401, detail="Authentication required. Please log in.")
    return session


@router.get("/status")
async def auth_status_endpoint(request: Request) -> Dict[str, Any]:
    sync_admin_password_from_env()
    if not is_auth_enabled(): return {"auth_enabled": False, "authenticated": True, "session": None}
    session = verify_auth_token(_extract_raw_token(request))
    return {"auth_enabled": True, "authenticated": session is not None, "session": session}


@router.post("/login")
async def login_endpoint(request: Request) -> Response:
    payload = await parse_validated(request, _LOGIN_SCHEMA)
    ip = get_client_ip(request)
    if not rate_limiter.allow(f"login:{ip}", limit=12, window_seconds=60.0):
        raise HTTPException(status_code=429, detail="Too many login attempts. Please wait a minute and try again.")
    sync_admin_password_from_env()
    admin_pwd = get_current_admin_password()
    if not admin_pwd: return JSONResponse({"ok": True, "auth_enabled": False, "authenticated": True})
    device = _parse_device_name(request.headers.get("User-Agent", ""))
    if not hmac.compare_digest(payload["password"].strip(), admin_pwd):
        if rate_limiter.allow(f"login_fail_alert:{ip}", limit=3, window_seconds=300.0):
            await dispatch_event_notification("login_failed", "Failed Login Attempt", f"• Device: {device}\n• IP: {ip}")
        raise HTTPException(status_code=401, detail="Invalid admin password.")
    return await _issue_session_response(request, device, ip, 30, "login", "New Device Login", {"auth_enabled": True})


@router.post("/line-ticket")
async def exchange_line_ticket_endpoint(request: Request) -> Response:
    payload = await parse_validated(request, _LINE_TICKET_SCHEMA)
    ip = get_client_ip(request)
    if not rate_limiter.allow(f"ticket:{ip}", limit=15, window_seconds=60.0):
        raise HTTPException(status_code=429, detail="Too many ticket attempts. Try again shortly.")
    if not consume_line_magic_ticket(payload["ticket"]):
        raise HTTPException(status_code=401, detail="This 5-minute LINE portfolio form link has expired or was already used. Tap 'Update Port' in LINE again.")
    return await _issue_session_response(request, "LINE In-App Browser (Magic Link)", ip, 7, "line_ticket", "LINE Form Ticket Authenticated")


@router.post("/logout")
async def logout_endpoint(request: Request) -> Response:
    raw = _extract_raw_token(request)
    verified = verify_auth_token(raw)
    revoke_auth_token(raw)
    broadcast_event("auth_sessions_changed", {"reason": "logout", "revoked_session_id": int(verified["id"]) if verified else None})
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(key=COOKIE_NAME, path="/")
    return resp


@router.get("/sessions", auth_dep=require_auth)
async def list_sessions_endpoint(request: Request) -> Dict[str, Any]:
    return {"auth_enabled": is_auth_enabled(), "sessions": list_auth_sessions(_extract_raw_token(request))}


@router.delete("/sessions/{session_id}", auth_dep=require_auth)
async def revoke_session_endpoint(request: Request) -> Dict[str, Any]:
    sid = path_int(request, "session_id")
    if not revoke_auth_session_by_id(sid): raise HTTPException(status_code=404, detail="Session not found")
    broadcast_event("auth_sessions_changed", {"reason": "revoked", "revoked_session_id": sid})
    await dispatch_event_notification("session_revoked", "Device Session Revoked", f"• Session ID #{sid} was revoked from IP {get_client_ip(request)}")
    return {"revoked": True, "sessions": list_auth_sessions(_extract_raw_token(request))}


@router.post("/logout-all", auth_dep=require_auth)
async def logout_all_devices_endpoint(request: Request) -> Response:
    count = revoke_all_auth_sessions()
    broadcast_event("auth_sessions_changed", {"reason": "logout_all", "revoked_all": True})
    await dispatch_event_notification("session_revoked", "All Devices Logged Out", f"• Revoked {count} active session(s) across all devices (triggered from IP {get_client_ip(request)})")
    resp = JSONResponse({"ok": True, "revoked_count": count})
    resp.delete_cookie(key=COOKIE_NAME, path="/")
    return resp
