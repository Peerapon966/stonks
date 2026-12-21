"""In-process async concurrency primitives, live job states, chat registry, and bounded SSE/WS bus."""

import asyncio
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
import itertools
from typing import Any, Awaitable, Callable, Dict, Iterator, List, Optional, Set, Tuple
import weakref


class ChatCancelledError(RuntimeError):
    """Raised when an in-flight or queued chat completion is cancelled by the user or disconnects."""


class SessionConflictError(RuntimeError):
    """Raised when a chat conflicts with an active or completed briefing reset on the same session."""


class BriefingInProgressError(RuntimeError):
    """Raised when a daily briefing is already running and a duplicate run is requested."""


class NewsRefreshInProgressError(RuntimeError):
    """Raised when a news refresh is already running and a duplicate run is requested."""


class CfoReviewInProgressError(RuntimeError):
    """Raised when a Money Plan AI CFO review / weekly digest is already running."""


_ENTRY_SEQ = itertools.count(1)
MAX_SSE_SUBSCRIBERS = 64
MAX_SESSION_LOCKS = 128


@dataclass(eq=False)
class ChatExecutionEntry:
    session_id: int
    channel: str
    request_id: str = ""
    public_id: str = ""
    order_seq: int = 0
    mode: str = "chat"  # "chat" | "scout"
    status: str = "queued"  # "prep" | "queued" | "active"
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    cancel_reason: Optional[str] = None  # "user" | "briefing_reset"


@dataclass
class _LoopState:
    session_locks: "OrderedDict[Tuple[int, str], asyncio.Lock]" = field(default_factory=OrderedDict)
    briefing_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    news_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    cfo_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    sse_subscribers: Set[asyncio.Queue[Dict[str, Any]]] = field(default_factory=set)
    shutdown_event: asyncio.Event = field(default_factory=asyncio.Event)


_LOOP_STATES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _LoopState]" = (
    weakref.WeakKeyDictionary()
)

_CHAT_ENTRIES_BY_REQ_ID: Dict[str, ChatExecutionEntry] = {}
_CHAT_ENTRIES_BY_SESSION: Dict[int, Set[ChatExecutionEntry]] = {}

_ACTIVE_BRIEFING_TRADING_DATE: Optional[str] = None
_ACTIVE_BRIEFING_META: Optional[Dict[str, Any]] = None
_ACTIVE_NEWS_REFRESH: bool = False
_ACTIVE_CFO_REVIEW: bool = False
_ACTIVE_CFO_SOURCE: Optional[str] = None


def _state() -> _LoopState:
    loop = asyncio.get_running_loop()
    st = _LOOP_STATES.get(loop)
    if st is None:
        st = _LoopState()
        _LOOP_STATES[loop] = st
    return st


def get_session_chat_lock(session_id: int, channel: str) -> asyncio.Lock:
    locks = _state().session_locks
    key = (int(session_id), (channel or "web").strip().lower())
    lock = locks.get(key)
    if lock is not None:
        locks.move_to_end(key)
        return lock
    lock = asyncio.Lock()
    locks[key] = lock
    # Evict oldest unlocked session locks so long-running servers never leak memory
    if len(locks) > MAX_SESSION_LOCKS:
        for old_k, old_l in list(locks.items()):
            if old_k != key and not old_l.locked():
                locks.pop(old_k, None)
                if len(locks) <= MAX_SESSION_LOCKS:
                    break
    return lock


def get_briefing_lock() -> asyncio.Lock:
    return _state().briefing_lock


def get_news_lock() -> asyncio.Lock:
    return _state().news_lock


def get_cfo_lock() -> asyncio.Lock:
    return _state().cfo_lock


def get_sse_shutdown_event() -> asyncio.Event:
    return _state().shutdown_event


def reset_sse_shutdown() -> None:
    for st in list(_LOOP_STATES.values()):
        st.shutdown_event.clear()


def signal_sse_shutdown() -> None:
    for st in list(_LOOP_STATES.values()):
        st.shutdown_event.set()


@contextmanager
def subscribe_sse() -> Iterator[asyncio.Queue[Dict[str, Any]]]:
    """Subscribe an async queue to live SSE/WS broadcasts (bounded subscriber cap)."""
    subs = _state().sse_subscribers
    if len(subs) >= MAX_SSE_SUBSCRIBERS:
        raise RuntimeError("Too many active real-time connections.")
    q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=128)
    subs.add(q)
    try:
        yield q
    finally:
        subs.discard(q)


def broadcast_event(event_type: str, payload: Optional[Dict[str, Any]] = None) -> int:
    """Non-blocking broadcast of a live state event to all connected clients on this loop."""
    try:
        subs = _state().sse_subscribers
    except RuntimeError:
        return 0
    if not subs:
        return 0
    msg: Dict[str, Any] = {"type": event_type}
    if payload:
        msg.update(payload)
    delivered = 0
    for q in list(subs):
        if q.full():
            try:
                dropped = q.get_nowait()
                # Preserve auth revocation frames even under backpressure
                if dropped.get("type") == "auth_sessions_changed" and event_type != "auth_sessions_changed":
                    q.put_nowait(dropped)
                    continue
            except (asyncio.QueueEmpty, asyncio.QueueFull):
                pass
        try:
            q.put_nowait(msg)
            delivered += 1
        except asyncio.QueueFull:
            pass
    return delivered


def _is_locked(getter: Callable[[], asyncio.Lock]) -> bool:
    try:
        return getter().locked()
    except RuntimeError:
        return False


def get_active_briefing_trading_date() -> Optional[str]:
    return _ACTIVE_BRIEFING_TRADING_DATE


def set_active_briefing_trading_date(trading_date: Optional[str]) -> None:
    set_active_briefing_state(trading_date=trading_date)


def set_active_briefing_state(
    trading_date: Optional[str],
    refresh_news: bool = False,
    source: str = "manual",
) -> None:
    global _ACTIVE_BRIEFING_TRADING_DATE, _ACTIVE_BRIEFING_META
    _ACTIVE_BRIEFING_TRADING_DATE = trading_date
    if trading_date is None:
        _ACTIVE_BRIEFING_META = None
        payload = {"running": False, "trading_date": None, "refresh_news": False, "source": None}
    else:
        _ACTIVE_BRIEFING_META = {"trading_date": trading_date, "refresh_news": bool(refresh_news), "source": source}
        payload = {"running": True, **_ACTIVE_BRIEFING_META}
    broadcast_event("briefing_status", payload)


def get_active_briefing_state() -> Dict[str, Any]:
    if not is_briefing_running():
        return {"running": False, "trading_date": None, "refresh_news": False, "source": None}
    meta = _ACTIVE_BRIEFING_META or {}
    return {
        "running": True,
        "trading_date": meta.get("trading_date", _ACTIVE_BRIEFING_TRADING_DATE),
        "refresh_news": bool(meta.get("refresh_news", False)),
        "source": meta.get("source") or "manual",
    }


def is_briefing_running(trading_date: Optional[str] = None) -> bool:
    if trading_date is None:
        return _is_locked(get_briefing_lock) or (_ACTIVE_BRIEFING_TRADING_DATE is not None)
    return _ACTIVE_BRIEFING_TRADING_DATE == trading_date


def set_active_news_refresh(running: bool) -> None:
    global _ACTIVE_NEWS_REFRESH
    _ACTIVE_NEWS_REFRESH = bool(running)
    broadcast_event("news_status", {"running": _ACTIVE_NEWS_REFRESH})


def is_news_refresh_running() -> bool:
    return _is_locked(get_news_lock) or _ACTIVE_NEWS_REFRESH


def set_active_cfo_review(running: bool, source: Optional[str] = None) -> None:
    global _ACTIVE_CFO_REVIEW, _ACTIVE_CFO_SOURCE
    _ACTIVE_CFO_REVIEW = bool(running)
    _ACTIVE_CFO_SOURCE = source if running else None
    broadcast_event("money_plan_digest_status", {"running": _ACTIVE_CFO_REVIEW, "source": _ACTIVE_CFO_SOURCE})


def is_cfo_review_running() -> bool:
    return _is_locked(get_cfo_lock) or _ACTIVE_CFO_REVIEW


def get_web_session_chat_state(session_id: int) -> Dict[str, Any]:
    sid = int(session_id)
    entries = sorted(
        (e for e in _CHAT_ENTRIES_BY_SESSION.get(sid, set()) if e.channel == "web" and not e.cancel_event.is_set()),
        key=lambda x: x.order_seq,
    )
    active_id: Optional[str] = None
    active_mode: Optional[str] = None
    queued_ids: List[str] = []
    for e in entries:
        if e.status == "active" and active_id is None:
            active_id, active_mode = e.public_id, e.mode
        elif e.status == "queued":
            queued_ids.append(e.public_id)
    scouting_prep = any(e.mode == "scout" and e.status == "prep" for e in entries)
    scouting_active = scouting_prep or any(e.mode == "scout" for e in entries)
    return {
        "session_id": sid,
        "active_request_id": active_id,
        "active_mode": active_mode or ("scout" if scouting_active else None),
        "queued_request_ids": queued_ids,
        "scouting_prep": scouting_prep,
        "scouting_active": scouting_active,
    }


def is_web_scout_running(session_id: int) -> bool:
    return any(
        e.channel == "web" and e.mode == "scout" and not e.cancel_event.is_set()
        for e in _CHAT_ENTRIES_BY_SESSION.get(int(session_id), set())
    )


def get_live_runtime_snapshot() -> Dict[str, Any]:
    web_chats = {
        str(sid): st
        for sid in list(_CHAT_ENTRIES_BY_SESSION.keys())
        if (st := get_web_session_chat_state(sid))
        and (st["active_request_id"] or st["queued_request_ids"] or st["scouting_active"])
    }
    return {
        "briefing": get_active_briefing_state(),
        "news_refreshing": is_news_refresh_running(),
        "cfo_review_running": is_cfo_review_running(),
        "web_chats": web_chats,
    }


def _broadcast_web_chat_state(session_id: int) -> None:
    broadcast_event("chat_state", get_web_session_chat_state(session_id))


def register_chat_entry(
    session_id: int,
    channel: str,
    request_id: Optional[str] = None,
    mode: str = "chat",
    initial_status: str = "queued",
) -> ChatExecutionEntry:
    seq = next(_ENTRY_SEQ)
    req_key = (request_id or "").strip()
    norm_channel = (channel or "web").strip().lower()
    entry = ChatExecutionEntry(
        session_id=int(session_id),
        channel=norm_channel,
        request_id=req_key,
        public_id=req_key or f"anon-{seq}",
        order_seq=seq,
        mode=mode,
        status=initial_status,
    )
    if req_key and req_key not in _CHAT_ENTRIES_BY_REQ_ID:
        _CHAT_ENTRIES_BY_REQ_ID[req_key] = entry
    _CHAT_ENTRIES_BY_SESSION.setdefault(int(session_id), set()).add(entry)
    if norm_channel == "web" and (
        _is_locked(lambda: get_session_chat_lock(session_id, norm_channel))
        or initial_status == "prep"
        or mode == "scout"
    ):
        _broadcast_web_chat_state(int(session_id))
    return entry


def mark_chat_entry_queued(entry: ChatExecutionEntry) -> None:
    entry.status = "queued"
    if entry.channel == "web" and (
        _is_locked(lambda: get_session_chat_lock(entry.session_id, entry.channel))
        or entry.mode == "scout"
    ):
        _broadcast_web_chat_state(entry.session_id)


def mark_chat_entry_active(entry: ChatExecutionEntry) -> None:
    entry.status = "active"
    if entry.channel == "web":
        _broadcast_web_chat_state(entry.session_id)


def unregister_chat_entry(entry: ChatExecutionEntry) -> None:
    removed = False
    if entry.request_id and _CHAT_ENTRIES_BY_REQ_ID.get(entry.request_id) is entry:
        _CHAT_ENTRIES_BY_REQ_ID.pop(entry.request_id, None)
        removed = True
    sess_set = _CHAT_ENTRIES_BY_SESSION.get(entry.session_id)
    if sess_set is not None and entry in sess_set:
        sess_set.discard(entry)
        removed = True
        if not sess_set:
            _CHAT_ENTRIES_BY_SESSION.pop(entry.session_id, None)
    if removed and entry.channel == "web":
        _broadcast_web_chat_state(entry.session_id)


def cancel_active_chat_request(request_id: str) -> bool:
    entry = _CHAT_ENTRIES_BY_REQ_ID.get((request_id or "").strip())
    if entry is None:
        return False
    entry.cancel_reason = entry.cancel_reason or "user"
    entry.cancel_event.set()
    if entry.channel == "web":
        _broadcast_web_chat_state(entry.session_id)
    return True


def cancel_chats_for_session(session_id: int, reason: str = "briefing_reset") -> int:
    entries = list(_CHAT_ENTRIES_BY_SESSION.get(int(session_id), set()))
    has_web = False
    for entry in entries:
        entry.cancel_reason = entry.cancel_reason or reason
        entry.cancel_event.set()
        has_web = has_web or (entry.channel == "web")
    if has_web:
        _broadcast_web_chat_state(int(session_id))
    return len(entries)


async def acquire_lock_cancellable(
    lock: asyncio.Lock,
    cancel_event: asyncio.Event,
    is_disconnected_cb: Optional[Callable[[], Awaitable[bool]]] = None,
) -> bool:
    """Acquire an asyncio.Lock in FIFO order while allowing immediate cancellation."""
    async def _cancelled() -> bool:
        return cancel_event.is_set() or (is_disconnected_cb is not None and await is_disconnected_cb())

    if await _cancelled():
        return False

    if not lock.locked():
        await lock.acquire()
        if await _cancelled():
            lock.release()
            return False
        return True

    async def _watch_disconnect() -> bool:
        assert is_disconnected_cb is not None
        while not await is_disconnected_cb():
            await asyncio.sleep(0.25)
        return True

    acq = asyncio.create_task(lock.acquire())
    watchers = [asyncio.create_task(cancel_event.wait())]
    if is_disconnected_cb is not None:
        watchers.append(asyncio.create_task(_watch_disconnect()))

    acquired = False
    try:
        done, _ = await asyncio.wait({acq, *watchers}, return_when=asyncio.FIRST_COMPLETED)
        if acq in done and not acq.cancelled():
            await acq
            acquired = True
        else:
            acq.cancel()
            try:
                await acq
            except asyncio.CancelledError:
                pass
            else:
                acquired = True
    except BaseException:
        if acquired:
            lock.release()
        elif not acq.done():
            acq.cancel()
            try:
                await acq
            except asyncio.CancelledError:
                pass
            else:
                lock.release()
        raise
    finally:
        for w in watchers:
            if not w.done():
                w.cancel()
                try:
                    await w
                except (asyncio.CancelledError, Exception):
                    pass

    if acquired and await _cancelled():
        lock.release()
        return False
    return acquired
