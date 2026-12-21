import asyncio
import json
from typing import AsyncIterator, Optional, Tuple

from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from app.database import get_env_var, is_auth_enabled, sync_admin_password_from_env, verify_auth_token
from app.routers.auth import COOKIE_NAME, require_auth
from app.services.concurrency import (
    get_live_runtime_snapshot,
    get_sse_shutdown_event,
    subscribe_sse,
)

router = APIRouter(prefix="/api", tags=["events"])

# 2KB comment padding forces reverse proxies / CDNs to flush SSE chunks immediately
_SSE_FLUSH_PAD = ":" + (" " * 2048) + "\n\n"


def _is_allowed_ws_origin(websocket: WebSocket) -> bool:
    origin = (websocket.headers.get("origin") or "").strip().rstrip("/")
    if not origin:
        return True  # Non-browser clients / TestClient
    parsed_origin = urlparse(origin)
    origin_host = (parsed_origin.netloc or "").lower()
    req_host = (
        websocket.headers.get("x-forwarded-host")
        or websocket.headers.get("host")
        or ""
    ).split(",")[0].strip().lower()
    if req_host and origin_host == req_host:
        return True
    if origin_host in ("localhost:5173", "127.0.0.1:5173", "localhost:8000", "127.0.0.1:8000"):
        return True
    pub_url = get_env_var("STONKS_PUBLIC_APP_URL").rstrip("/")
    if pub_url and origin.lower() == pub_url.lower():
        return True
    return False


def _verify_ws_credentials(websocket: WebSocket) -> Tuple[bool, Optional[int], str]:
    """
    Validate WebSocket handshake Origin + credentials (`stonks_session` cookie or `?token=...`).
    Returns `(allowed, auth_session_id, raw_token)`.
    """
    if not _is_allowed_ws_origin(websocket):
        return False, None, ""
    sync_admin_password_from_env()
    if not is_auth_enabled():
        return True, None, ""
    raw_token = (
        websocket.cookies.get(COOKIE_NAME)
        or websocket.query_params.get("token")
        or ""
    ).strip()
    session = verify_auth_token(raw_token, touch_last_seen=False)
    if not session:
        return False, None, raw_token
    return True, int(session["id"]), raw_token


@router.websocket("/ws")
async def live_events_websocket(websocket: WebSocket) -> None:
    """
    Primary real-time synchronization channel over WebSockets (`/api/ws`).
    Works unbuffered (<30ms latency) across local HTTP, Nginx, and Cloudflare Tunnels:
    - Pushes immediate `snapshot` state on connect
    - Broadcasts briefing/news spinners & completion, FIFO chat queue state & messages,
      portfolio/watchlist/cash updates, settings updates, and real-time session revocation
    """
    allowed, auth_session_id, raw_token = _verify_ws_credentials(websocket)
    await websocket.accept()
    if not allowed:
        await websocket.close(code=4401, reason="Authentication required")
        return

    shutdown_ev = get_sse_shutdown_event()
    with subscribe_sse() as queue:
        try:
            await websocket.send_json({"type": "snapshot", **get_live_runtime_snapshot()})
        except Exception:
            return

        recv_task: Optional[asyncio.Task[str]] = asyncio.create_task(websocket.receive_text())
        try:
            while not shutdown_ev.is_set():
                get_task = asyncio.create_task(queue.get())
                stop_task = asyncio.create_task(shutdown_ev.wait())
                ping_task = asyncio.create_task(asyncio.sleep(20.0))
                assert recv_task is not None

                try:
                    done, _ = await asyncio.wait(
                        {get_task, recv_task, stop_task, ping_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if stop_task in done:
                        break

                    if recv_task in done:
                        try:
                            client_text = await recv_task
                        except (WebSocketDisconnect, Exception):
                            recv_task = None
                            break
                        recv_task = asyncio.create_task(websocket.receive_text())
                        if client_text.strip() == "ping":
                            await websocket.send_json({"type": "pong"})

                    if get_task in done and not get_task.cancelled():
                        pending_events = [await get_task]
                        while not queue.empty():
                            pending_events.append(queue.get_nowait())

                        revoked = False
                        for evt in pending_events:
                            if evt.get("type") == "auth_sessions_changed":
                                sync_admin_password_from_env()
                                if is_auth_enabled():
                                    if (
                                        evt.get("revoked_all")
                                        or (
                                            auth_session_id is not None
                                            and evt.get("revoked_session_id") == auth_session_id
                                        )
                                        or not verify_auth_token(raw_token, touch_last_seen=False)
                                    ):
                                        await websocket.send_json({"type": "auth_revoked"})
                                        await websocket.close(code=4401, reason="Session revoked")
                                        revoked = True
                                        break
                            await websocket.send_json(evt)
                        if revoked:
                            break
                    elif ping_task in done:
                        sync_admin_password_from_env()
                        if is_auth_enabled() and not verify_auth_token(raw_token, touch_last_seen=False):
                            await websocket.send_json({"type": "auth_revoked"})
                            await websocket.close(code=4401, reason="Session expired")
                            break
                        await websocket.send_json({"type": "ping"})
                except (WebSocketDisconnect, Exception):
                    break
                finally:
                    for t in (get_task, stop_task, ping_task):
                        if not t.done():
                            t.cancel()
                            try:
                                await t
                            except (asyncio.CancelledError, Exception):
                                pass
        finally:
            if recv_task is not None and not recv_task.done():
                recv_task.cancel()
                try:
                    await recv_task
                except (asyncio.CancelledError, Exception):
                    pass


@router.get("/events", dependencies=[Depends(require_auth)])
async def live_events_stream(
    request: Request,
    once: bool = Query(
        False, description="Emit only the initial snapshot event and close (used for health/tests)"
    ),
) -> StreamingResponse:
    """SSE stream fallback (padded to bypass CDN chunk buffering)."""

    async def _event_generator() -> AsyncIterator[str]:
        shutdown_ev = get_sse_shutdown_event()
        with subscribe_sse() as queue:
            initial = {"type": "snapshot", **get_live_runtime_snapshot()}
            yield f"data: {json.dumps(initial)}\n\n" + ("" if once else _SSE_FLUSH_PAD)
            if once:
                return

            while not shutdown_ev.is_set():
                if await request.is_disconnected():
                    break

                get_task = asyncio.create_task(queue.get())
                stop_task = asyncio.create_task(shutdown_ev.wait())
                heartbeat_task = asyncio.create_task(asyncio.sleep(15.0))
                try:
                    done, _ = await asyncio.wait(
                        {get_task, stop_task, heartbeat_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if stop_task in done:
                        break
                    if get_task in done and not get_task.cancelled():
                        evt = await get_task
                        yield f"data: {json.dumps(evt)}\n\n" + _SSE_FLUSH_PAD
                        while not queue.empty():
                            burst_evt = queue.get_nowait()
                            yield f"data: {json.dumps(burst_evt)}\n\n" + _SSE_FLUSH_PAD
                    else:
                        if await request.is_disconnected():
                            break
                        yield ": keepalive\n\n"
                finally:
                    for t in (get_task, stop_task, heartbeat_task):
                        if not t.done():
                            t.cancel()
                            try:
                                await t
                            except (asyncio.CancelledError, Exception):
                                pass

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
