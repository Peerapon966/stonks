import asyncio
from typing import Optional, Tuple
from urllib.parse import urlparse

from starlette.websockets import WebSocket, WebSocketDisconnect

from app.database import get_env_var, is_auth_enabled, sync_admin_password_from_env, verify_auth_token
from app.http import Router
from app.routers.auth import COOKIE_NAME
from app.services.concurrency import get_live_runtime_snapshot, get_sse_shutdown_event, subscribe_sse

router = Router(prefix="/api")


async def _cancel_tasks(*tasks: Optional[asyncio.Task]) -> None:
    for t in tasks:
        if t is not None and not t.done():
            t.cancel()
            try: await t
            except (asyncio.CancelledError, Exception): pass


def _verify_ws_credentials(ws: WebSocket) -> Tuple[bool, Optional[int], str]:
    origin = (ws.headers.get("origin") or "").strip().rstrip("/")
    if origin:
        oh = (urlparse(origin).netloc or "").lower()
        rh = (ws.headers.get("x-forwarded-host") or ws.headers.get("host") or "").split(",")[0].strip().lower()
        pub = get_env_var("STONKS_PUBLIC_APP_URL").rstrip("/")
        if not ((rh and oh == rh) or oh in ("localhost:5173", "127.0.0.1:5173", "localhost:8000", "127.0.0.1:8000") or (pub and origin.lower() == pub.lower())):
            return False, None, ""
    sync_admin_password_from_env()
    if not is_auth_enabled(): return True, None, ""
    raw = (ws.cookies.get(COOKIE_NAME) or ws.query_params.get("token") or "").strip()
    sess = verify_auth_token(raw, touch_last_seen=False)
    return (True, int(sess["id"]), raw) if sess else (False, None, raw)


@router.websocket("/ws")
async def live_events_websocket(ws: WebSocket) -> None:
    allowed, auth_sid, raw_token = _verify_ws_credentials(ws)
    await ws.accept()
    if not allowed:
        await ws.close(code=4401, reason="Authentication required")
        return
    shutdown_ev = get_sse_shutdown_event()
    with subscribe_sse() as queue:
        try: await ws.send_json({"type": "snapshot", **get_live_runtime_snapshot()})
        except Exception: return
        recv_task: Optional[asyncio.Task[str]] = asyncio.create_task(ws.receive_text())
        try:
            while not shutdown_ev.is_set():
                get_t, stop_t, ping_t = asyncio.create_task(queue.get()), asyncio.create_task(shutdown_ev.wait()), asyncio.create_task(asyncio.sleep(20.0))
                assert recv_task is not None
                try:
                    done, _ = await asyncio.wait({get_t, recv_task, stop_t, ping_t}, return_when=asyncio.FIRST_COMPLETED)
                    if stop_t in done: break
                    if recv_task in done:
                        try: txt = await recv_task
                        except (WebSocketDisconnect, Exception):
                            recv_task = None
                            break
                        recv_task = asyncio.create_task(ws.receive_text())
                        if txt.strip() == "ping": await ws.send_json({"type": "pong"})
                    if get_t in done and not get_t.cancelled():
                        evts = [await get_t]
                        while not queue.empty(): evts.append(queue.get_nowait())
                        revoked = False
                        for evt in evts:
                            if evt.get("type") == "auth_sessions_changed":
                                sync_admin_password_from_env()
                                if is_auth_enabled() and (evt.get("revoked_all") or (auth_sid is not None and evt.get("revoked_session_id") == auth_sid) or not verify_auth_token(raw_token, touch_last_seen=False)):
                                    await ws.send_json({"type": "auth_revoked"})
                                    await ws.close(code=4401, reason="Session revoked")
                                    revoked = True
                                    break
                            await ws.send_json(evt)
                        if revoked: break
                    elif ping_t in done:
                        sync_admin_password_from_env()
                        if is_auth_enabled() and not verify_auth_token(raw_token, touch_last_seen=False):
                            await ws.send_json({"type": "auth_revoked"})
                            await ws.close(code=4401, reason="Session expired")
                            break
                        await ws.send_json({"type": "ping"})
                except (WebSocketDisconnect, Exception): break
                finally: await _cancel_tasks(get_t, stop_t, ping_t)
        finally:
            await _cancel_tasks(recv_task)
