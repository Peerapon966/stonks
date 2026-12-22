import asyncio, logging
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

from app.database import add_chat_turn_atomic, get_session_by_id, get_session_messages, is_session_chat_ready
from app.services.ai_news import (
    append_untrusted_market_context, build_multimodal_user_content, build_raw_fallback_news_summaries,
    extract_json_object, fetch_openrouter_models, format_chat_history_messages, generate_news_summaries,
    parse_news_summaries_ai_response, post_openrouter_chat_with_retry, prepare_chat_turn_input,
    resolve_ai_runtime, stream_openrouter_chat,  # noqa: F401
)
from app.services.ai_prompts import (
    build_chat_runtime_directive, build_combined_system_prompt, build_financial_context_prompt,
    build_scout_directive, format_scout_candidate_block, get_core_system_prompt,  # noqa: F401
)
from app.services.concurrency import (
    ChatCancelledError, ChatExecutionEntry, SessionConflictError, acquire_lock_cancellable,
    broadcast_event, cancel_active_chat_request, get_session_chat_lock, is_briefing_running,
    mark_chat_entry_active, mark_chat_entry_queued, register_chat_entry, run_cancellable_task,
    unregister_chat_entry,  # noqa: F401
)
from app.services.security import redact_url_secrets

logger = logging.getLogger(__name__)
_REAL_HTTPX_ASYNC_CLIENT = httpx.AsyncClient
_BRIEFING_REFRESH_ERR = "Today's briefing was refreshed while your reply was generating. Reloading the latest briefing."


def parse_briefing_ai_response(raw_content: str, enriched_holdings: List[Dict[str, Any]], raw_news_by_ticker: Dict[str, List[Dict[str, Any]]], default_ticker_summaries: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    parsed = extract_json_object(raw_content)
    if parsed and str(parsed.get("market_status", "")).strip().upper() == "HOLIDAY":
        hname = (parsed.get("holiday_name") or "Market Holiday").strip()
        hmsg = (parsed.get("holiday_message") or f"US equity markets (NYSE/NASDAQ) are closed today for {hname}.").strip()
        return {"market_status": "HOLIDAY", "holiday_name": hname, "holiday_message": hmsg, "ticker_summaries": [], "overall_advice_markdown": f"### 🏖️ US Market Closed — {hname}\n\n{hmsg}"}

    ticker_summaries, advice_md = None, raw_content
    if parsed and (isinstance(parsed.get("overall_advice_markdown"), str) or isinstance(parsed.get("ticker_summaries"), list)):
        if isinstance(parsed.get("ticker_summaries"), list) and parsed["ticker_summaries"]:
            ticker_summaries = parsed["ticker_summaries"]
            for item in ticker_summaries:
                if not item.get("references") and (sym := item.get("ticker", "")) in raw_news_by_ticker:
                    item["references"] = [{"title": a["title"], "source": a["source"], "url": a["url"]} for a in raw_news_by_ticker[sym][:6]]
        advice_md = (parsed.get("overall_advice_markdown") or "").strip() or raw_content

    if ticker_summaries is None:
        ticker_summaries = default_ticker_summaries if default_ticker_summaries is not None else build_raw_fallback_news_summaries([h["ticker"] for h in enriched_holdings], raw_news_by_ticker)
    return {"market_status": "OPEN", "holiday_name": None, "holiday_message": None, "ticker_summaries": ticker_summaries, "overall_advice_markdown": advice_md}


async def generate_daily_briefing(
    trading_date: str, usd_thb_rate: float, macro_pulse: Dict[str, Any], enriched_holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]], stored_news_summaries: Optional[List[Dict[str, Any]]] = None,
    previous_briefing: Optional[Dict[str, Any]] = None, available_cash_usd: float = 0.0,
    realized_pnl_usd: float = 0.0, discovery_context_markdown: Optional[str] = None,
) -> Dict[str, Any]:
    rt = resolve_ai_runtime(app_title="Stonks Portfolio Advisor")
    stored_map = {str(i["ticker"]).upper(): i for i in (stored_news_summaries or []) if i.get("ticker")}
    context_packet = build_financial_context_prompt(
        trading_date=trading_date, usd_thb_rate=usd_thb_rate, macro_pulse=macro_pulse, enriched_holdings=enriched_holdings,
        raw_news_by_ticker=raw_news_by_ticker, stored_news_summaries=stored_map, previous_briefing=previous_briefing,
        available_cash_usd=available_cash_usd, realized_pnl_usd=realized_pnl_usd, discovery_context_markdown=discovery_context_markdown,
    )
    tickers = [h["ticker"] for h in enriched_holdings]
    if not rt["api_key"] or not rt["base_url"]:
        fb_advice = f"### ⚙️ {rt['provider_label']} API Key Not Configured\n\nYour live portfolio valuation, technical indicators (`RSI`, `SMA`, `52W range`), and live news references have been aggregated below.\n\nConfigure your AI provider credentials in Settings to enable AI briefings and chat."
        return {"market_status": "OPEN", "holiday_name": None, "ticker_summaries": build_raw_fallback_news_summaries(tickers, raw_news_by_ticker), "overall_advice_markdown": fb_advice, "model_used": "No API key", "system_context_prompt": f"{context_packet}\n\n## INITIAL ADVICE\n{fb_advice}", "ai_failed": False}

    sys_inst = build_combined_system_prompt(user_custom_prompt=rt["custom_prompt"], investor_level=rt["investor_level"])
    payload: Dict[str, Any] = {"model": rt["model_id"], "messages": [{"role": "system", "content": sys_inst}, {"role": "user", "content": context_packet}], "temperature": 0.3}
    if rt["enable_reasoning"]: payload["reasoning"] = {"effort": "medium"}
    try:
        raw = await post_openrouter_chat_with_retry(payload=payload, headers=rt["headers"], timeout=120.0, label=f"Daily briefing ({rt['model_id']})", base_url=rt["base_url"])
        out = parse_briefing_ai_response(raw, enriched_holdings, raw_news_by_ticker, stored_news_summaries)
        advice_md = out["overall_advice_markdown"]
        chat_sys = f"{context_packet}\n\n## YOUR GENERATED DAILY BRIEFING & ADVICE\n{advice_md}\n\nYou are now in interactive follow-up conversation with the portfolio owner. Help them manage existing holdings AND discover the wider stock/ETF market beyond what they own, explaining unfamiliar tickers in plain English."
        return {**out, "model_used": rt["model_id"], "system_context_prompt": chat_sys, "ai_failed": False}
    except Exception as exc:
        logger.error("AI briefing generation failed after retries: %s", redact_url_secrets(exc))
        err_md = f"### ⚠️ AI Briefing Error (`{rt['model_id']}`)\n\nCould not complete AI provider request after automatic retries.\n\nNo LINE alert was sent — Stonks will keep retrying automatically in the background until it succeeds."
        return {"market_status": "OPEN", "holiday_name": None, "ticker_summaries": build_raw_fallback_news_summaries(tickers, raw_news_by_ticker), "overall_advice_markdown": err_md, "model_used": f"{rt['model_id']} (error)", "system_context_prompt": f"{context_packet}\n\n{err_md}", "ai_failed": True}


async def chat_with_advisor(
    session_id: int, user_message: str, channel: str = "web",
    is_disconnected_cb: Optional[Callable[[], Awaitable[bool]]] = None, request_id: Optional[str] = None,
    display_user_message: Optional[str] = None, extra_system_instruction: Optional[str] = None,
    mode: str = "chat", pre_registered_entry: Optional[ChatExecutionEntry] = None, images: Optional[List[str]] = None,
) -> Dict[str, Any]:
    session = get_session_by_id(session_id)
    if not session: raise ValueError(f"Session {session_id} not found.")
    if not is_session_chat_ready(session): raise ValueError("Chat is disabled until a valid AI advice briefing has been generated.")
    clean_text, valid_imgs, persisted_text = prepare_chat_turn_input(user_message, images, display_user_message=display_user_message)
    init_created, tdate = session["created_at"], session["trading_date"]
    if is_briefing_running(trading_date=tdate):
        raise SessionConflictError("Today's daily briefing is currently refreshing. Please wait a moment for the new briefing to finish.")
    pre_rt = resolve_ai_runtime(app_title="Stonks Portfolio Advisor")
    if not pre_rt["api_key"] or not pre_rt["base_url"]:
        raise RuntimeError(f"{pre_rt['provider_label']} credentials are not configured yet. Configure them in Settings.")

    entry = pre_registered_entry if pre_registered_entry is not None else register_chat_entry(session_id=session_id, channel=channel, request_id=request_id, mode=mode)
    if pre_registered_entry is not None: mark_chat_entry_queued(entry)
    session_lock, lock_acquired = get_session_chat_lock(session_id=session_id, channel=channel), False

    try:
        lock_acquired = await acquire_lock_cancellable(session_lock, entry.cancel_event, is_disconnected_cb=is_disconnected_cb)
        if not lock_acquired:
            if entry.cancel_reason == "briefing_reset": raise SessionConflictError("Today's briefing was refreshed while your message was waiting in queue. Please review the new briefing and retry.")
            raise ChatCancelledError("Chat request cancelled while queued.")
        mark_chat_entry_active(entry)
        if is_briefing_running(trading_date=tdate):
            raise SessionConflictError("Today's daily briefing is currently refreshing. Please wait a moment for the new briefing to finish.")
        fresh = get_session_by_id(session_id)
        if not fresh or fresh["created_at"] != init_created:
            raise SessionConflictError("Today's briefing was refreshed while your message was waiting. Please review the new briefing and retry.")
        if not is_session_chat_ready(fresh): raise ValueError("Chat is disabled until a valid AI advice briefing has been generated.")

        rt = resolve_ai_runtime(app_title="Stonks Portfolio Advisor", fallback_model=fresh.get("model_used") or "anthropic/claude-opus-4.6")
        if not rt["api_key"] or not rt["base_url"]: raise RuntimeError(f"{rt['provider_label']} credentials are not configured yet. Configure them in Settings.")

        directive = build_chat_runtime_directive(rt["investor_level"], rt["custom_prompt"], channel)
        if mode == "chat":
            from app.services.ai_cfo import build_chat_money_plan_context
            if mp_ctx := build_chat_money_plan_context(): directive = f"{directive}\n\n{mp_ctx}"
        if extra_system_instruction: directive = f"{directive}\n\n{extra_system_instruction.strip()}"

        all_msgs = get_session_messages(session_id, include_system=True, channel=channel)
        sys_msgs, conv_msgs = [m for m in all_msgs if m["role"] == "system"], [m for m in all_msgs if m["role"] != "system"][-24:]
        llm_msgs = format_chat_history_messages([*sys_msgs[:1], *conv_msgs])
        existing_sys = llm_msgs[0]["content"] if (llm_msgs and llm_msgs[0]["role"] == "system") else ""
        if llm_msgs and llm_msgs[0]["role"] == "system": llm_msgs[0]["content"] = f"{existing_sys}\n\n{directive}"
        else: llm_msgs.insert(0, {"role": "system", "content": directive})
        llm_msgs.append({"role": "user", "content": build_multimodal_user_content(clean_text, valid_imgs, "Analyze this attached chart/image in the context of my portfolio and current strategy.")})

        payload: Dict[str, Any] = {"model": rt["model_id"], "messages": llm_msgs, "temperature": 0.4, "stream": True}
        if rt["enable_reasoning"]: payload["reasoning"] = {"effort": "medium"}
        finnhub_key = (rt["settings"].get("finnhub_api_key") or "").strip()

        async def _run_stream() -> str:
            req_p = dict(payload)
            if mode == "chat" and clean_text and httpx.AsyncClient is _REAL_HTTPX_ASYNC_CLIENT:
                try:
                    from app.services.market_discovery import build_chat_market_enrichment
                    if live := await asyncio.wait_for(build_chat_market_enrichment(clean_text, existing_sys, finnhub_key), timeout=10.0):
                        um = [dict(m) for m in llm_msgs]
                        um[-1]["content"] = append_untrusted_market_context(um[-1]["content"], [live])
                        req_p["messages"] = um
                except asyncio.CancelledError: raise
                except Exception as ex: logger.debug("Optional live chat market enrichment skipped: %s", ex)
            return await stream_openrouter_chat(req_p, rt["headers"], rt["base_url"], has_images=bool(valid_imgs))

        try:
            completed, reply_text = await run_cancellable_task(_run_stream(), entry.cancel_event, is_disconnected_cb=is_disconnected_cb, poll_interval=0.15)
            if not completed:
                if entry.cancel_reason == "briefing_reset": raise SessionConflictError(_BRIEFING_REFRESH_ERR)
                raise ChatCancelledError("Chat request cancelled.")
            if not reply_text: raise RuntimeError("Empty response returned by AI model.")
        except (ChatCancelledError, SessionConflictError, RuntimeError): raise
        except Exception as exc:
            logger.error("Chat completion error (not committed to history): %s", exc)
            raise RuntimeError(f"AI request failed ({rt['model_id']}): {exc}") from exc

        if entry.cancel_reason == "briefing_reset": raise SessionConflictError(_BRIEFING_REFRESH_ERR)
        if entry.cancel_event.is_set() or (is_disconnected_cb is not None and await is_disconnected_cb()): raise ChatCancelledError("Chat request cancelled.")

        committed = add_chat_turn_atomic(session_id, channel, persisted_text, reply_text, init_created, valid_imgs)
        if not committed: raise SessionConflictError(_BRIEFING_REFRESH_ERR)
        if (channel or "web").strip().lower() == "web" and (upd := get_session_by_id(session_id, channel="web")):
            broadcast_event("chat_session_updated", {"session_id": int(session_id), "reason": "turn_committed", "completed_request_id": entry.public_id, "session": upd})
        return committed
    finally:
        unregister_chat_entry(entry)
        if lock_acquired: session_lock.release()
