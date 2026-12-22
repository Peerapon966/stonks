"""In-process async concurrency primitives, live job states, chat registry, bounded WS bus & TTL cache."""

import asyncio, itertools, time, weakref
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Iterator, List, Optional, Set, Tuple


class ChatCancelledError(RuntimeError): pass
class SessionConflictError(RuntimeError): pass
class BriefingInProgressError(RuntimeError): pass
class NewsRefreshInProgressError(RuntimeError): pass
class CfoReviewInProgressError(RuntimeError): pass


class TTLCache:
    """Bounded LRU+TTL cache with optional per-key singleflight coalescing."""

    def __init__(self, ttl: float, max_size: int = 256):
        self.ttl, self.max_size = ttl, max_size
        self._data: "OrderedDict[str, Tuple[float, Any]]" = OrderedDict()
        self._inflight: Dict[str, asyncio.Task[Any]] = {}

    def get(self, key: str, *, allow_stale: bool = False) -> Tuple[bool, Any]:
        entry = self._data.get(key)
        if entry is None: return False, None
        if allow_stale or (time.time() - entry[0]) < self.ttl:
            self._data.move_to_end(key)
            return True, entry[1]
        return False, None

    def set(self, key: str, value: Any) -> None:
        self._data[key] = (time.time(), value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_size:
            self._data.popitem(last=False)

    def split(self, keys: List[str], force_refresh: bool = False) -> Tuple[Dict[str, Any], List[str]]:
        now = time.time()
        hits, misses = {}, []
        for k in keys:
            entry = self._data.get(k)
            if not force_refresh and entry is not None and (now - entry[0]) < self.ttl:
                self._data.move_to_end(k)
                hits[k] = entry[1]
            else:
                misses.append(k)
        return hits, misses

    async def get_or_fetch(self, key: str, fetcher: Callable[[], Awaitable[Any]], *, force_refresh: bool = False, should_cache: Callable[[Any], bool] = lambda v: bool(v)) -> Any:
        if not force_refresh:
            ok, val = self.get(key)
            if ok: return val
            if (existing := self._inflight.get(key)) is not None and not existing.done():
                return await existing
        task = asyncio.create_task(fetcher())
        self._inflight[key] = task
        try:
            res = await task
            if should_cache(res): self.set(key, res)
            return res
        finally:
            if self._inflight.get(key) is task:
                self._inflight.pop(key, None)


_ENTRY_SEQ = itertools.count(1)
MAX_SSE_SUBSCRIBERS, MAX_SESSION_LOCKS = 64, 128


@dataclass(eq=False)
class ChatExecutionEntry:
    session_id: int
    channel: str
    request_id: str = ""
    public_id: str = ""
    order_seq: int = 0
    mode: str = "chat"
    status: str = "queued"
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    cancel_reason: Optional[str] = None


@dataclass
class _LoopState:
    session_locks: "OrderedDict[Tuple[int, str], asyncio.Lock]" = field(default_factory=OrderedDict)
    briefing_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    news_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    cfo_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    sse_subscribers: Set[asyncio.Queue[Dict[str, Any]]] = field(default_factory=set)
    shutdown_event: asyncio.Event = field(default_factory=asyncio.Event)


_LOOP_STATES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _LoopState]" = weakref.WeakKeyDictionary()
_CHAT_ENTRIES_BY_REQ_ID: Dict[str, ChatExecutionEntry] = {}
_CHAT_ENTRIES_BY_SESSION: Dict[int, Set[ChatExecutionEntry]] = {}
_ACTIVE_BRIEFING_TRADING_DATE: Optional[str] = None
_ACTIVE_BRIEFING_META: Optional[Dict[str, Any]] = None
_ACTIVE_NEWS_REFRESH = False
_ACTIVE_CFO_REVIEW = False
_ACTIVE_CFO_SOURCE: Optional[str] = None


def _state() -> _LoopState:
    loop = asyncio.get_running_loop()
    if (st := _LOOP_STATES.get(loop)) is None:
        st = _LOOP_STATES[loop] = _LoopState()
    return st


def get_session_chat_lock(session_id: int, channel: str) -> asyncio.Lock:
    locks, key = _state().session_locks, (int(session_id), (channel or "web").strip().lower())
    if (lock := locks.get(key)) is not None:
        locks.move_to_end(key)
        return lock
    lock = locks[key] = asyncio.Lock()
    if len(locks) > MAX_SESSION_LOCKS:
        for old_k, old_l in list(locks.items()):
            if old_k != key and not old_l.locked():
                locks.pop(old_k, None)
                if len(locks) <= MAX_SESSION_LOCKS: break
    return lock


def get_briefing_lock() -> asyncio.Lock: return _state().briefing_lock
def get_news_lock() -> asyncio.Lock: return _state().news_lock
def get_cfo_lock() -> asyncio.Lock: return _state().cfo_lock
def get_sse_shutdown_event() -> asyncio.Event: return _state().shutdown_event
def reset_sse_shutdown() -> None:
    for st in list(_LOOP_STATES.values()): st.shutdown_event.clear()
def signal_sse_shutdown() -> None:
    for st in list(_LOOP_STATES.values()): st.shutdown_event.set()


@contextmanager
def subscribe_sse() -> Iterator[asyncio.Queue[Dict[str, Any]]]:
    subs = _state().sse_subscribers
    if len(subs) >= MAX_SSE_SUBSCRIBERS: raise RuntimeError("Too many active real-time connections.")
    q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=128)
    subs.add(q)
    try: yield q
    finally: subs.discard(q)


def broadcast_event(event_type: str, payload: Optional[Dict[str, Any]] = None) -> int:
    try: subs = _state().sse_subscribers
    except RuntimeError: return 0
    if not subs: return 0
    msg, delivered = {"type": event_type, **(payload or {})}, 0
    for q in list(subs):
        if q.full():
            try:
                dropped = q.get_nowait()
                if dropped.get("type") == "auth_sessions_changed" and event_type != "auth_sessions_changed":
                    q.put_nowait(dropped)
                    continue
            except (asyncio.QueueEmpty, asyncio.QueueFull): pass
        try:
            q.put_nowait(msg)
            delivered += 1
        except asyncio.QueueFull: pass
    return delivered


def _is_locked(getter: Callable[[], asyncio.Lock]) -> bool:
    try: return getter().locked()
    except RuntimeError: return False


def get_active_briefing_trading_date() -> Optional[str]: return _ACTIVE_BRIEFING_TRADING_DATE


def set_active_briefing_state(trading_date: Optional[str], refresh_news: bool = False, source: str = "manual") -> None:
    global _ACTIVE_BRIEFING_TRADING_DATE, _ACTIVE_BRIEFING_META
    _ACTIVE_BRIEFING_TRADING_DATE = trading_date
    _ACTIVE_BRIEFING_META = None if trading_date is None else {"trading_date": trading_date, "refresh_news": bool(refresh_news), "source": source}
    broadcast_event("briefing_status", {"running": False, "trading_date": None, "refresh_news": False, "source": None} if trading_date is None else {"running": True, **_ACTIVE_BRIEFING_META})


def get_active_briefing_state() -> Dict[str, Any]:
    if not is_briefing_running():
        return {"running": False, "trading_date": None, "refresh_news": False, "source": None}
    m = _ACTIVE_BRIEFING_META or {}
    return {"running": True, "trading_date": m.get("trading_date", _ACTIVE_BRIEFING_TRADING_DATE), "refresh_news": bool(m.get("refresh_news", False)), "source": m.get("source") or "manual"}


def is_briefing_running(trading_date: Optional[str] = None) -> bool:
    return (_is_locked(get_briefing_lock) or _ACTIVE_BRIEFING_TRADING_DATE is not None) if trading_date is None else (_ACTIVE_BRIEFING_TRADING_DATE == trading_date)


def set_active_news_refresh(running: bool) -> None:
    global _ACTIVE_NEWS_REFRESH
    _ACTIVE_NEWS_REFRESH = bool(running)
    broadcast_event("news_status", {"running": _ACTIVE_NEWS_REFRESH})


def is_news_refresh_running() -> bool: return _is_locked(get_news_lock) or _ACTIVE_NEWS_REFRESH


def set_active_cfo_review(running: bool, source: Optional[str] = None) -> None:
    global _ACTIVE_CFO_REVIEW, _ACTIVE_CFO_SOURCE
    _ACTIVE_CFO_REVIEW, _ACTIVE_CFO_SOURCE = bool(running), (source if running else None)
    broadcast_event("money_plan_digest_status", {"running": _ACTIVE_CFO_REVIEW, "source": _ACTIVE_CFO_SOURCE})


def is_cfo_review_running() -> bool: return _is_locked(get_cfo_lock) or _ACTIVE_CFO_REVIEW


def get_web_session_chat_state(session_id: int) -> Dict[str, Any]:
    sid = int(session_id)
    entries = sorted((e for e in _CHAT_ENTRIES_BY_SESSION.get(sid, set()) if e.channel == "web" and not e.cancel_event.is_set()), key=lambda x: x.order_seq)
    active_id = active_mode = None
    queued_ids: List[str] = []
    for e in entries:
        if e.status == "active" and active_id is None: active_id, active_mode = e.public_id, e.mode
        elif e.status == "queued": queued_ids.append(e.public_id)
    scouting_prep = any(e.mode == "scout" and e.status == "prep" for e in entries)
    scouting_active = scouting_prep or any(e.mode == "scout" for e in entries)
    return {"session_id": sid, "active_request_id": active_id, "active_mode": active_mode or ("scout" if scouting_active else None), "queued_request_ids": queued_ids, "scouting_prep": scouting_prep, "scouting_active": scouting_active}


def is_web_scout_running(session_id: int) -> bool:
    return any(e.channel == "web" and e.mode == "scout" and not e.cancel_event.is_set() for e in _CHAT_ENTRIES_BY_SESSION.get(int(session_id), set()))


def get_live_runtime_snapshot() -> Dict[str, Any]:
    web_chats = {str(sid): st for sid in list(_CHAT_ENTRIES_BY_SESSION) if (st := get_web_session_chat_state(sid)) and (st["active_request_id"] or st["queued_request_ids"] or st["scouting_active"])}
    return {"briefing": get_active_briefing_state(), "news_refreshing": is_news_refresh_running(), "cfo_review_running": is_cfo_review_running(), "web_chats": web_chats}


def _broadcast_web_chat_state(session_id: int) -> None: broadcast_event("chat_state", get_web_session_chat_state(session_id))


def register_chat_entry(session_id: int, channel: str, request_id: Optional[str] = None, mode: str = "chat", initial_status: str = "queued") -> ChatExecutionEntry:
    seq, req_key, norm_ch = next(_ENTRY_SEQ), (request_id or "").strip(), (channel or "web").strip().lower()
    entry = ChatExecutionEntry(session_id=int(session_id), channel=norm_ch, request_id=req_key, public_id=req_key or f"anon-{seq}", order_seq=seq, mode=mode, status=initial_status)
    if req_key and req_key not in _CHAT_ENTRIES_BY_REQ_ID: _CHAT_ENTRIES_BY_REQ_ID[req_key] = entry
    _CHAT_ENTRIES_BY_SESSION.setdefault(int(session_id), set()).add(entry)
    if norm_ch == "web" and (_is_locked(lambda: get_session_chat_lock(session_id, norm_ch)) or initial_status == "prep" or mode == "scout"):
        _broadcast_web_chat_state(int(session_id))
    return entry


def mark_chat_entry_queued(entry: ChatExecutionEntry) -> None:
    entry.status = "queued"
    if entry.channel == "web" and (_is_locked(lambda: get_session_chat_lock(entry.session_id, entry.channel)) or entry.mode == "scout"):
        _broadcast_web_chat_state(entry.session_id)


def mark_chat_entry_active(entry: ChatExecutionEntry) -> None:
    entry.status = "active"
    if entry.channel == "web": _broadcast_web_chat_state(entry.session_id)


def unregister_chat_entry(entry: ChatExecutionEntry) -> None:
    removed = False
    if entry.request_id and _CHAT_ENTRIES_BY_REQ_ID.get(entry.request_id) is entry:
        _CHAT_ENTRIES_BY_REQ_ID.pop(entry.request_id, None)
        removed = True
    if (ss := _CHAT_ENTRIES_BY_SESSION.get(entry.session_id)) is not None and entry in ss:
        ss.discard(entry)
        removed = True
        if not ss: _CHAT_ENTRIES_BY_SESSION.pop(entry.session_id, None)
    if removed and entry.channel == "web": _broadcast_web_chat_state(entry.session_id)


def cancel_active_chat_request(request_id: str) -> bool:
    if (entry := _CHAT_ENTRIES_BY_REQ_ID.get((request_id or "").strip())) is None: return False
    entry.cancel_reason = entry.cancel_reason or "user"
    entry.cancel_event.set()
    if entry.channel == "web": _broadcast_web_chat_state(entry.session_id)
    return True


def cancel_chats_for_session(session_id: int, reason: str = "briefing_reset") -> int:
    entries = list(_CHAT_ENTRIES_BY_SESSION.get(int(session_id), set()))
    for e in entries:
        e.cancel_reason = e.cancel_reason or reason
        e.cancel_event.set()
    if any(e.channel == "web" for e in entries): _broadcast_web_chat_state(int(session_id))
    return len(entries)


async def run_cancellable_task(
    coro: Awaitable[Any], cancel_event: asyncio.Event,
    is_disconnected_cb: Optional[Callable[[], Awaitable[bool]]] = None,
    poll_interval: float = 0.2, on_cancelled_result: Optional[Callable[[Any], None]] = None,
) -> Tuple[bool, Any]:
    async def _watch_disconnect() -> bool:
        assert is_disconnected_cb is not None
        while not await is_disconnected_cb(): await asyncio.sleep(poll_interval)
        return True

    task = asyncio.create_task(coro)
    watchers: List[asyncio.Task[Any]] = [asyncio.create_task(cancel_event.wait())]
    if is_disconnected_cb is not None: watchers.append(asyncio.create_task(_watch_disconnect()))
    try:
        done, _ = await asyncio.wait({task, *watchers}, return_when=asyncio.FIRST_COMPLETED)
        if task in done and not task.cancelled() and not cancel_event.is_set():
            return True, await task
        if not task.done(): task.cancel()
        try: res = await task
        except (asyncio.CancelledError, Exception): return False, None
        if on_cancelled_result is not None: on_cancelled_result(res)
        return False, None
    except BaseException:
        if not task.done():
            task.cancel()
            try: res = await task
            except (asyncio.CancelledError, Exception): pass
            else:
                if on_cancelled_result is not None: on_cancelled_result(res)
        raise
    finally:
        for w in watchers:
            if not w.done():
                w.cancel()
                try: await w
                except (asyncio.CancelledError, Exception): pass


async def acquire_lock_cancellable(lock: asyncio.Lock, cancel_event: asyncio.Event, is_disconnected_cb: Optional[Callable[[], Awaitable[bool]]] = None) -> bool:
    async def _cancelled() -> bool: return cancel_event.is_set() or (is_disconnected_cb is not None and await is_disconnected_cb())
    if await _cancelled(): return False
    if not lock.locked():
        await lock.acquire()
        if await _cancelled():
            lock.release()
            return False
        return True
    completed, _ = await run_cancellable_task(lock.acquire(), cancel_event, is_disconnected_cb=is_disconnected_cb, poll_interval=0.25, on_cancelled_result=lambda res: lock.release() if res is True else None)
    if completed and await _cancelled():
        lock.release()
        return False
    return completed
