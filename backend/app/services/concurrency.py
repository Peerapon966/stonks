import asyncio
from contextlib import contextmanager
import itertools
import weakref
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Iterator, List, Optional, Set, Tuple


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


# Per-event-loop locks & SSE subscriber queues (WeakKeyDictionary avoids cross-loop leakage
# across pytest runs while sharing one table inside uvicorn's main event loop).
_LOOP_SESSION_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[Tuple[int, str], asyncio.Lock]]" = (
    weakref.WeakKeyDictionary()
)
_LOOP_BRIEFING_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = (
    weakref.WeakKeyDictionary()
)
_LOOP_NEWS_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = (
    weakref.WeakKeyDictionary()
)
_LOOP_CFO_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = (
    weakref.WeakKeyDictionary()
)
_LOOP_SSE_SUBSCRIBERS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Set[asyncio.Queue[Dict[str, Any]]]]" = (
    weakref.WeakKeyDictionary()
)
_LOOP_SHUTDOWN_EVENTS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Event]" = (
    weakref.WeakKeyDictionary()
)

# Active & queued chat tracking (keyed by client request_id and by session_id)
_CHAT_ENTRIES_BY_REQ_ID: Dict[str, ChatExecutionEntry] = {}
_CHAT_ENTRIES_BY_SESSION: Dict[int, Set[ChatExecutionEntry]] = {}
_SCOUTING_COUNTS_BY_SESSION: Dict[int, int] = {}

# Live runtime state for Briefing, News & Money Plan CFO pipelines
_ACTIVE_BRIEFING_TRADING_DATE: Optional[str] = None
_ACTIVE_BRIEFING_META: Optional[Dict[str, Any]] = None
_ACTIVE_NEWS_REFRESH: bool = False
_ACTIVE_CFO_REVIEW: bool = False
_ACTIVE_CFO_SOURCE: Optional[str] = None


def get_session_chat_lock(session_id: int, channel: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    table = _LOOP_SESSION_LOCKS.setdefault(loop, {})
    key = (int(session_id), (channel or "web").strip().lower())
    lock = table.get(key)
    if lock is None:
        lock = asyncio.Lock()
        table[key] = lock
    return lock


def get_briefing_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _LOOP_BRIEFING_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _LOOP_BRIEFING_LOCKS[loop] = lock
    return lock


def get_news_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _LOOP_NEWS_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _LOOP_NEWS_LOCKS[loop] = lock
    return lock


def get_cfo_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _LOOP_CFO_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _LOOP_CFO_LOCKS[loop] = lock
    return lock


def get_sse_shutdown_event() -> asyncio.Event:
    loop = asyncio.get_running_loop()
    ev = _LOOP_SHUTDOWN_EVENTS.get(loop)
    if ev is None:
        ev = asyncio.Event()
        _LOOP_SHUTDOWN_EVENTS[loop] = ev
    return ev


def reset_sse_shutdown() -> None:
    for ev in list(_LOOP_SHUTDOWN_EVENTS.values()):
        ev.clear()


def signal_sse_shutdown() -> None:
    for ev in list(_LOOP_SHUTDOWN_EVENTS.values()):
        ev.set()


@contextmanager
def subscribe_sse() -> Iterator[asyncio.Queue[Dict[str, Any]]]:
    """Subscribe an async queue to live SSE broadcast events on the current event loop."""
    loop = asyncio.get_running_loop()
    subs = _LOOP_SSE_SUBSCRIBERS.setdefault(loop, set())
    q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=128)
    subs.add(q)
    try:
        yield q
    finally:
        subs.discard(q)


def broadcast_event(event_type: str, payload: Optional[Dict[str, Any]] = None) -> int:
    """Non-blocking broadcast of a live state event to all connected SSE clients on this loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return 0
    subs = _LOOP_SSE_SUBSCRIBERS.get(loop)
    if not subs:
        return 0
    msg: Dict[str, Any] = {"type": event_type}
    if payload:
        msg.update(payload)
    delivered = 0
    for q in list(subs):
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(msg)
            delivered += 1
        except asyncio.QueueFull:
            pass
    return delivered


def get_active_briefing_trading_date() -> Optional[str]:
    return _ACTIVE_BRIEFING_TRADING_DATE


def set_active_briefing_trading_date(trading_date: Optional[str]) -> None:
    """Set or clear the active briefing trading date (backward-compatible helper)."""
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
        broadcast_event(
            "briefing_status",
            {
                "running": False,
                "trading_date": None,
                "refresh_news": False,
                "source": None,
            },
        )
    else:
        _ACTIVE_BRIEFING_META = {
            "trading_date": trading_date,
            "refresh_news": bool(refresh_news),
            "source": source,
        }
        broadcast_event(
            "briefing_status",
            {
                "running": True,
                "trading_date": trading_date,
                "refresh_news": bool(refresh_news),
                "source": source,
            },
        )


def get_active_briefing_state() -> Dict[str, Any]:
    meta = _ACTIVE_BRIEFING_META
    running = is_briefing_running()
    if running and meta:
        return {
            "running": True,
            "trading_date": meta.get("trading_date"),
            "refresh_news": bool(meta.get("refresh_news", False)),
            "source": meta.get("source") or "manual",
        }
    if running:
        return {
            "running": True,
            "trading_date": _ACTIVE_BRIEFING_TRADING_DATE,
            "refresh_news": False,
            "source": "manual",
        }
    return {
        "running": False,
        "trading_date": None,
        "refresh_news": False,
        "source": None,
    }


def set_active_news_refresh(running: bool) -> None:
    global _ACTIVE_NEWS_REFRESH
    _ACTIVE_NEWS_REFRESH = bool(running)
    broadcast_event("news_status", {"running": bool(running)})


def is_briefing_running(trading_date: Optional[str] = None) -> bool:
    try:
        locked = get_briefing_lock().locked()
    except RuntimeError:
        locked = False
    active_date = _ACTIVE_BRIEFING_TRADING_DATE
    if trading_date is None:
        return locked or (active_date is not None)
    return active_date == trading_date


def is_news_refresh_running() -> bool:
    try:
        locked = get_news_lock().locked()
    except RuntimeError:
        locked = False
    return locked or _ACTIVE_NEWS_REFRESH


def set_active_cfo_review(running: bool, source: Optional[str] = None) -> None:
    global _ACTIVE_CFO_REVIEW, _ACTIVE_CFO_SOURCE
    _ACTIVE_CFO_REVIEW = bool(running)
    _ACTIVE_CFO_SOURCE = source if running else None
    broadcast_event(
        "money_plan_digest_status",
        {"running": bool(running), "source": _ACTIVE_CFO_SOURCE},
    )


def is_cfo_review_running() -> bool:
    try:
        locked = get_cfo_lock().locked()
    except RuntimeError:
        locked = False
    return locked or _ACTIVE_CFO_REVIEW


def get_web_session_chat_state(session_id: int) -> Dict[str, Any]:
    sid = int(session_id)
    entries = [
        e
        for e in _CHAT_ENTRIES_BY_SESSION.get(sid, set())
        if e.channel == "web" and not e.cancel_event.is_set()
    ]
    entries.sort(key=lambda x: x.order_seq)
    active_id: Optional[str] = None
    active_mode: Optional[str] = None
    queued_ids: List[str] = []
    for e in entries:
        if e.status == "active" and active_id is None:
            active_id = e.public_id
            active_mode = e.mode
        elif e.status == "queued":
            queued_ids.append(e.public_id)
    scouting_prep = (_SCOUTING_COUNTS_BY_SESSION.get(sid, 0) > 0) or any(
        e.mode == "scout" and e.status == "prep" for e in entries
    )
    scouting_active = scouting_prep or any(e.mode == "scout" for e in entries)
    if active_mode is None and scouting_active:
        active_mode = "scout"
    return {
        "session_id": sid,
        "active_request_id": active_id,
        "active_mode": active_mode,
        "queued_request_ids": queued_ids,
        "scouting_prep": scouting_prep,
        "scouting_active": scouting_active,
    }


def is_web_scout_running(session_id: int) -> bool:
    sid = int(session_id)
    if _SCOUTING_COUNTS_BY_SESSION.get(sid, 0) > 0:
        return True
    return any(
        e.channel == "web" and e.mode == "scout" and not e.cancel_event.is_set()
        for e in _CHAT_ENTRIES_BY_SESSION.get(sid, set())
    )


def get_live_runtime_snapshot() -> Dict[str, Any]:
    web_chats: Dict[str, Dict[str, Any]] = {}
    session_ids = set(_CHAT_ENTRIES_BY_SESSION.keys()) | set(_SCOUTING_COUNTS_BY_SESSION.keys())
    for sid in session_ids:
        st = get_web_session_chat_state(sid)
        if (
            st["active_request_id"]
            or st["queued_request_ids"]
            or st["scouting_prep"]
            or st["scouting_active"]
        ):
            web_chats[str(sid)] = st
    return {
        "briefing": get_active_briefing_state(),
        "news_refreshing": is_news_refresh_running(),
        "cfo_review_running": is_cfo_review_running(),
        "web_chats": web_chats,
    }


def begin_web_scout_prep(session_id: int) -> None:
    sid = int(session_id)
    _SCOUTING_COUNTS_BY_SESSION[sid] = _SCOUTING_COUNTS_BY_SESSION.get(sid, 0) + 1
    _broadcast_web_chat_state(sid)


def end_web_scout_prep(session_id: int) -> None:
    sid = int(session_id)
    rem = _SCOUTING_COUNTS_BY_SESSION.get(sid, 0) - 1
    if rem <= 0:
        _SCOUTING_COUNTS_BY_SESSION.pop(sid, None)
    else:
        _SCOUTING_COUNTS_BY_SESSION[sid] = rem
    _broadcast_web_chat_state(sid)


def _broadcast_web_chat_state(session_id: int) -> None:
    st = get_web_session_chat_state(session_id)
    broadcast_event("chat_state", st)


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
    if req_key:
        _CHAT_ENTRIES_BY_REQ_ID[req_key] = entry
    _CHAT_ENTRIES_BY_SESSION.setdefault(int(session_id), set()).add(entry)

    if norm_channel == "web":
        try:
            contended = get_session_chat_lock(session_id, norm_channel).locked()
        except RuntimeError:
            contended = False
        if contended or initial_status == "prep" or mode == "scout":
            _broadcast_web_chat_state(int(session_id))
    return entry


def mark_chat_entry_queued(entry: ChatExecutionEntry) -> None:
    entry.status = "queued"
    if entry.channel == "web":
        try:
            contended = get_session_chat_lock(entry.session_id, entry.channel).locked()
        except RuntimeError:
            contended = False
        if contended or entry.mode == "scout":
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
    """
    Signal an active OR queued chat request to cancel immediately.
    Returns True if a matching in-flight or queued request was found and signalled.
    """
    key = (request_id or "").strip()
    if not key:
        return False
    entry = _CHAT_ENTRIES_BY_REQ_ID.get(key)
    if entry is not None:
        if entry.cancel_reason is None:
            entry.cancel_reason = "user"
        entry.cancel_event.set()
        if entry.channel == "web":
            _broadcast_web_chat_state(entry.session_id)
        return True
    return False


def cancel_chats_for_session(session_id: int, reason: str = "briefing_reset") -> int:
    """Cancel all active and queued chat requests targeting `session_id`."""
    entries = list(_CHAT_ENTRIES_BY_SESSION.get(int(session_id), set()))
    count = 0
    has_web = False
    for entry in entries:
        if entry.cancel_reason is None:
            entry.cancel_reason = reason
        entry.cancel_event.set()
        if entry.channel == "web":
            has_web = True
        count += 1
    if has_web:
        _broadcast_web_chat_state(int(session_id))
    return count


async def acquire_lock_cancellable(
    lock: asyncio.Lock,
    cancel_event: asyncio.Event,
    is_disconnected_cb: Optional[Callable[[], Awaitable[bool]]] = None,
) -> bool:
    """
    Acquire an asyncio.Lock in strict FIFO order while allowing immediate cancellation
    (via `cancel_event` or client disconnect) while waiting in the queue.
    Returns True if the lock was acquired (caller MUST release it), or False if cancelled.
    """
    if cancel_event.is_set():
        return False
    if is_disconnected_cb is not None and await is_disconnected_cb():
        return False

    # Fast path: uncontended lock
    if not lock.locked():
        await lock.acquire()
        try:
            if cancel_event.is_set() or (
                is_disconnected_cb is not None and await is_disconnected_cb()
            ):
                lock.release()
                return False
        except BaseException:
            lock.release()
            raise
        return True

    async def _watch_disconnect() -> bool:
        assert is_disconnected_cb is not None
        while True:
            if await is_disconnected_cb():
                return True
            await asyncio.sleep(0.15)

    acquire_task: asyncio.Task[Any] = asyncio.create_task(lock.acquire())
    watchers: list[asyncio.Task[Any]] = [asyncio.create_task(cancel_event.wait())]
    if is_disconnected_cb is not None:
        watchers.append(asyncio.create_task(_watch_disconnect()))

    acquired = False
    try:
        done, _ = await asyncio.wait(
            {acquire_task, *watchers},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if acquire_task in done and not acquire_task.cancelled():
            await acquire_task
            acquired = True
        else:
            acquire_task.cancel()
            try:
                await acquire_task
            except asyncio.CancelledError:
                pass
            else:
                # Edge case: lock acquisition resolved on the exact same tick as cancel
                acquired = True
    except BaseException:
        if not acquired:
            if not acquire_task.done():
                acquire_task.cancel()
            try:
                await acquire_task
            except asyncio.CancelledError:
                pass
            else:
                lock.release()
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

    try:
        if cancel_event.is_set() or (
            is_disconnected_cb is not None and await is_disconnected_cb()
        ):
            if acquired:
                lock.release()
            return False
    except BaseException:
        if acquired:
            lock.release()
        raise

    return acquired
