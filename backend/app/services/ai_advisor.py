import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

from app.database import (
    add_chat_turn_atomic,
    get_session_by_id,
    get_session_messages,
    is_session_chat_ready,
)
from app.services.ai_news import (
    append_untrusted_market_context,
    build_multimodal_user_content,
    build_raw_fallback_news_summaries,
    extract_json_object,
    fetch_openrouter_models,  # noqa: F401 (re-exported for callers/tests)
    format_chat_history_messages,
    generate_news_summaries,  # noqa: F401
    maybe_vision_unsupported_message,
    parse_news_summaries_ai_response,  # noqa: F401
    post_openrouter_chat_with_retry,
    prepare_chat_turn_input,
    provider_http_client,
    resolve_ai_runtime,
    sanitize_chat_images,
)
from app.services.ai_prompts import (
    build_chat_runtime_directive,
    build_combined_system_prompt,
    build_financial_context_prompt,
    build_scout_directive,  # noqa: F401
    format_scout_candidate_block,  # noqa: F401
    get_core_system_prompt,  # noqa: F401
)
from app.services.concurrency import (
    ChatCancelledError,
    ChatExecutionEntry,
    SessionConflictError,
    acquire_lock_cancellable,
    broadcast_event,
    cancel_active_chat_request,  # noqa: F401
    get_session_chat_lock,
    is_briefing_running,
    mark_chat_entry_active,
    mark_chat_entry_queued,
    register_chat_entry,
    run_cancellable_task,
    unregister_chat_entry,
)

logger = logging.getLogger(__name__)
_REAL_HTTPX_ASYNC_CLIENT = httpx.AsyncClient


def parse_briefing_ai_response(
    raw_content: str,
    enriched_holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
    default_ticker_summaries: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Parse structured JSON response from the flagship briefing model (OPEN vs HOLIDAY)."""
    parsed = extract_json_object(raw_content)

    if parsed and str(parsed.get("market_status", "")).strip().upper() == "HOLIDAY":
        holiday_name = (parsed.get("holiday_name") or "Market Holiday").strip()
        holiday_message = (
            parsed.get("holiday_message")
            or f"US equity markets (NYSE/NASDAQ) are closed today for {holiday_name}."
        ).strip()
        return {
            "market_status": "HOLIDAY",
            "holiday_name": holiday_name,
            "holiday_message": holiday_message,
            "ticker_summaries": [],
            "overall_advice_markdown": f"### 🏖️ US Market Closed — {holiday_name}\n\n{holiday_message}",
        }

    ticker_summaries: Optional[List[Dict[str, Any]]] = None
    advice_md = raw_content
    if parsed and (
        isinstance(parsed.get("overall_advice_markdown"), str)
        or isinstance(parsed.get("ticker_summaries"), list)
    ):
        if isinstance(parsed.get("ticker_summaries"), list) and parsed["ticker_summaries"]:
            ticker_summaries = parsed["ticker_summaries"]
            for item in ticker_summaries:
                sym = item.get("ticker", "")
                if not item.get("references") and sym in raw_news_by_ticker:
                    item["references"] = [
                        {"title": a["title"], "source": a["source"], "url": a["url"]}
                        for a in raw_news_by_ticker[sym][:6]
                    ]
        advice_md = (parsed.get("overall_advice_markdown") or "").strip() or raw_content

    if ticker_summaries is None:
        ticker_summaries = (
            default_ticker_summaries
            if default_ticker_summaries is not None
            else build_raw_fallback_news_summaries(
                [h["ticker"] for h in enriched_holdings], raw_news_by_ticker
            )
        )
    return {
        "market_status": "OPEN",
        "holiday_name": None,
        "holiday_message": None,
        "ticker_summaries": ticker_summaries,
        "overall_advice_markdown": advice_md,
    }


async def generate_daily_briefing(
    trading_date: str,
    usd_thb_rate: float,
    macro_pulse: Dict[str, Any],
    enriched_holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
    stored_news_summaries: Optional[List[Dict[str, Any]]] = None,
    previous_briefing: Optional[Dict[str, Any]] = None,
    available_cash_usd: float = 0.0,
    realized_pnl_usd: float = 0.0,
    discovery_context_markdown: Optional[str] = None,
) -> Dict[str, Any]:
    """Call the configured Flagship OpenRouter model to produce daily portfolio advice."""
    rt = resolve_ai_runtime(app_title="Stonks Portfolio Advisor")
    api_key, base_url, model_id = rt["api_key"], rt["base_url"], rt["model_id"]
    enable_reasoning = rt["enable_reasoning"]
    investor_level, custom_prompt = rt["investor_level"], rt["custom_prompt"]
    provider_cfg = rt["provider_cfg"]

    stored_summary_map = {
        str(item.get("ticker", "")).upper(): item
        for item in (stored_news_summaries or [])
        if item.get("ticker")
    }

    context_packet = build_financial_context_prompt(
        trading_date=trading_date,
        usd_thb_rate=usd_thb_rate,
        macro_pulse=macro_pulse,
        enriched_holdings=enriched_holdings,
        raw_news_by_ticker=raw_news_by_ticker,
        stored_news_summaries=stored_summary_map,
        previous_briefing=previous_briefing,
        available_cash_usd=available_cash_usd,
        realized_pnl_usd=realized_pnl_usd,
        discovery_context_markdown=discovery_context_markdown,
    )

    if not api_key or not base_url:
        fallback_summaries = build_raw_fallback_news_summaries(
            [h["ticker"] for h in enriched_holdings], raw_news_by_ticker
        )
        fallback_advice = (
            f"### ⚙️ {provider_cfg['provider_label']} API Key Not Configured\n\n"
            "Your live portfolio valuation, technical indicators (`RSI`, `SMA`, `52W range`), and live news references have been aggregated below.\n\n"
            "Configure your AI provider credentials in Settings to enable AI briefings and chat."
        )
        return {
            "market_status": "OPEN",
            "holiday_name": None,
            "ticker_summaries": fallback_summaries,
            "overall_advice_markdown": fallback_advice,
            "model_used": "No API key",
            "system_context_prompt": context_packet + "\n\n## INITIAL ADVICE\n" + fallback_advice,
            "ai_failed": False,
        }

    system_instruction = build_combined_system_prompt(
        user_custom_prompt=custom_prompt,
        investor_level=investor_level,
    )

    payload: Dict[str, Any] = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": context_packet},
        ],
        "temperature": 0.3,
    }
    if enable_reasoning:
        payload["reasoning"] = {"effort": "medium"}

    headers = provider_cfg["headers"]

    try:
        raw_content = await post_openrouter_chat_with_retry(
            payload=payload,
            headers=headers,
            timeout=120.0,
            label=f"Daily briefing ({model_id})",
            base_url=base_url,
        )
        parsed_out = parse_briefing_ai_response(
            raw_content=raw_content,
            enriched_holdings=enriched_holdings,
            raw_news_by_ticker=raw_news_by_ticker,
            default_ticker_summaries=stored_news_summaries,
        )

        advice_md = parsed_out["overall_advice_markdown"]
        system_context_for_chat = (
            f"{context_packet}\n\n"
            f"## YOUR GENERATED DAILY BRIEFING & ADVICE\n{advice_md}\n\n"
            "You are now in interactive follow-up conversation with the portfolio owner. "
            "Help them both manage their existing holdings AND discover the wider stock & ETF market "
            "beyond what they currently own (including new Long-Term CORE compounders, VOO complements/alternatives, "
            "portfolio diversification across missing sectors, and tactical setups), explaining unfamiliar tickers in plain English."
        )

        return {
            "market_status": parsed_out["market_status"],
            "holiday_name": parsed_out["holiday_name"],
            "holiday_message": parsed_out["holiday_message"],
            "ticker_summaries": parsed_out["ticker_summaries"],
            "overall_advice_markdown": advice_md,
            "model_used": model_id,
            "system_context_prompt": system_context_for_chat,
            "ai_failed": False,
        }

    except Exception as exc:
        from app.services.security import redact_url_secrets

        safe_err = redact_url_secrets(exc)
        logger.error("AI briefing generation failed after retries: %s", safe_err)
        err_advice = (
            f"### ⚠️ AI Briefing Error (`{model_id}`)\n\n"
            f"Could not complete AI provider request after automatic retries.\n\n"
            "No LINE alert was sent — Stonks will keep retrying automatically in the background until it succeeds."
        )
        fallback_summaries = build_raw_fallback_news_summaries(
            [h["ticker"] for h in enriched_holdings], raw_news_by_ticker
        )
        return {
            "market_status": "OPEN",
            "holiday_name": None,
            "ticker_summaries": fallback_summaries,
            "overall_advice_markdown": err_advice,
            "model_used": f"{model_id} (error)",
            "system_context_prompt": context_packet + "\n\n" + err_advice,
            "ai_failed": True,
        }


async def chat_with_advisor(
    session_id: int,
    user_message: str,
    channel: str = "web",
    is_disconnected_cb: Optional[Callable[[], Awaitable[bool]]] = None,
    request_id: Optional[str] = None,
    display_user_message: Optional[str] = None,
    extra_system_instruction: Optional[str] = None,
    mode: str = "chat",
    pre_registered_entry: Optional[ChatExecutionEntry] = None,
    images: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Continue conversation from the session's briefing context with FIFO queueing & atomic commit."""
    session = get_session_by_id(session_id)
    if not session:
        raise ValueError(f"Session {session_id} not found.")
    if not is_session_chat_ready(session):
        raise ValueError("Chat is disabled until a valid AI advice briefing has been generated.")

    clean_user_text, valid_images, persisted_user_text = prepare_chat_turn_input(
        user_message, images, display_user_message=display_user_message
    )

    initial_created_at = session["created_at"]
    session_trading_date = session["trading_date"]

    if is_briefing_running(trading_date=session_trading_date):
        raise SessionConflictError(
            "Today's daily briefing is currently refreshing. Please wait a moment for the new briefing to finish."
        )

    pre_rt = resolve_ai_runtime(app_title="Stonks Portfolio Advisor")
    if not pre_rt["api_key"] or not pre_rt["base_url"]:
        raise RuntimeError(
            f"{pre_rt['provider_label']} credentials are not configured yet. Configure them in Settings."
        )

    if pre_registered_entry is not None:
        entry = pre_registered_entry
        mark_chat_entry_queued(entry)
    else:
        entry = register_chat_entry(
            session_id=session_id, channel=channel, request_id=request_id, mode=mode
        )
    cancel_event = entry.cancel_event
    req_key = entry.request_id
    session_lock = get_session_chat_lock(session_id=session_id, channel=channel)
    lock_acquired = False

    try:
        lock_acquired = await acquire_lock_cancellable(
            lock=session_lock,
            cancel_event=cancel_event,
            is_disconnected_cb=is_disconnected_cb,
        )
        if not lock_acquired:
            if entry.cancel_reason == "briefing_reset":
                raise SessionConflictError(
                    "Today's briefing was refreshed while your message was waiting in queue. Please review the new briefing and retry."
                )
            logger.warning(
                "Queued chat request cancelled before execution (request_id=%s).",
                req_key or "none",
            )
            raise ChatCancelledError("Chat request cancelled while queued.")

        mark_chat_entry_active(entry)

        if is_briefing_running(trading_date=session_trading_date):
            raise SessionConflictError(
                "Today's daily briefing is currently refreshing. Please wait a moment for the new briefing to finish."
            )
        fresh_session = get_session_by_id(session_id)
        if not fresh_session or fresh_session["created_at"] != initial_created_at:
            raise SessionConflictError(
                "Today's briefing was refreshed while your message was waiting. Please review the new briefing and retry."
            )
        if not is_session_chat_ready(fresh_session):
            raise ValueError("Chat is disabled until a valid AI advice briefing has been generated.")

        rt = resolve_ai_runtime(
            app_title="Stonks Portfolio Advisor",
            fallback_model=fresh_session.get("model_used") or "anthropic/claude-opus-4.6",
        )
        api_key, base_url, model_id = rt["api_key"], rt["base_url"], rt["model_id"]
        if not api_key or not base_url:
            raise RuntimeError(
                f"{rt['provider_label']} credentials are not configured yet. Configure them in Settings."
            )
        enable_reasoning = rt["enable_reasoning"]
        runtime_directive = build_chat_runtime_directive(
            investor_level=rt["investor_level"],
            user_custom_prompt=rt["custom_prompt"],
            channel=channel,
        )
        if mode == "chat":
            from app.services.ai_cfo import build_chat_money_plan_context

            mp_ctx = build_chat_money_plan_context()
            if mp_ctx:
                runtime_directive = f"{runtime_directive}\n\n{mp_ctx}"
        if extra_system_instruction:
            runtime_directive = f"{runtime_directive}\n\n{extra_system_instruction.strip()}"

        all_msgs = get_session_messages(session_id, include_system=True, channel=channel)
        sys_msgs = [m for m in all_msgs if m["role"] == "system"]
        conv_msgs = [m for m in all_msgs if m["role"] != "system"][-24:]
        llm_messages = format_chat_history_messages([*sys_msgs[:1], *conv_msgs])
        existing_sys_prompt = llm_messages[0]["content"] if (llm_messages and llm_messages[0]["role"] == "system") else ""
        finnhub_key = (rt["settings"].get("finnhub_api_key") or "").strip()

        if llm_messages and llm_messages[0]["role"] == "system":
            llm_messages[0]["content"] = f"{llm_messages[0]['content']}\n\n{runtime_directive}"
        else:
            llm_messages.insert(0, {"role": "system", "content": runtime_directive})

        user_content = build_multimodal_user_content(
            text=clean_user_text,
            images=valid_images,
            default_image_prompt="Analyze this attached chart/image in the context of my portfolio and current strategy.",
        )
        llm_messages.append({"role": "user", "content": user_content})

        payload: Dict[str, Any] = {
            "model": model_id,
            "messages": llm_messages,
            "temperature": 0.4,
            "stream": True,
        }
        if enable_reasoning:
            payload["reasoning"] = {"effort": "medium"}

        headers = rt["headers"]

        async def _stream_openrouter_reply() -> str:
            req_payload = dict(payload)
            # Keep messages[0] static (preserves LLM prefix prompt caching & avoids system-role injection)
            if mode == "chat" and clean_user_text and httpx.AsyncClient is _REAL_HTTPX_ASYNC_CLIENT:
                try:
                    from app.services.market_discovery import build_chat_market_enrichment

                    live_enrichment = await asyncio.wait_for(
                        build_chat_market_enrichment(
                            user_message=clean_user_text,
                            session_system_prompt=existing_sys_prompt,
                            finnhub_api_key=finnhub_key,
                        ),
                        timeout=10.0,
                    )
                    if live_enrichment:
                        updated_msgs = [dict(m) for m in llm_messages]
                        updated_msgs[-1]["content"] = append_untrusted_market_context(
                            updated_msgs[-1]["content"], [live_enrichment]
                        )
                        req_payload["messages"] = updated_msgs
                except asyncio.CancelledError:
                    raise
                except Exception as enrich_exc:
                    logger.debug("Optional live chat market enrichment skipped: %s", enrich_exc)

            from app.services.security import redact_url_secrets

            stream_timeout = httpx.Timeout(90.0, connect=15.0)
            async with provider_http_client(timeout=stream_timeout) as (client, is_pooled):
                for attempt in range(2):
                    stream_kwargs = {"timeout": stream_timeout} if is_pooled else {}
                    async with client.stream(
                        "POST",
                        f"{base_url}/chat/completions",
                        headers=headers,
                        json=req_payload,
                        **stream_kwargs,
                    ) as resp:
                        if resp.status_code >= 400:
                            raw_err = (await resp.aread()).decode("utf-8", errors="ignore")
                            vision_msg = maybe_vision_unsupported_message(
                                model_id=model_id,
                                status_code=resp.status_code,
                                body_text=raw_err,
                                has_images=bool(valid_images),
                            )
                            if vision_msg:
                                raise RuntimeError(vision_msg)
                            if resp.status_code in (400, 422) and "reasoning" in req_payload and attempt == 0:
                                req_payload.pop("reasoning", None)
                                continue
                            raise RuntimeError(f"HTTP {resp.status_code}: {redact_url_secrets(raw_err[:300])}")

                        content_type = (resp.headers.get("content-type") or "").lower()
                        if "application/json" in content_type and "text/event-stream" not in content_type:
                            raw_body = await resp.aread()
                            data = json.loads(raw_body.decode("utf-8", errors="ignore") or "{}")
                            return (
                                data.get("choices", [{}])[0].get("message", {}).get("content", "")
                            ).strip()

                        chunks: List[str] = []
                        async for line in resp.aiter_lines():
                            stripped = line.strip() if line else ""
                            if not stripped.startswith("data:"):
                                continue
                            data_str = stripped[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                evt = json.loads(data_str)
                            except Exception:
                                continue
                            if isinstance(evt, dict) and evt.get("error"):
                                err_obj = evt["error"]
                                err_msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                                raise RuntimeError(err_msg or "OpenRouter stream error")
                            choices = evt.get("choices") if isinstance(evt, dict) else None
                            if choices and isinstance(choices, list):
                                piece = (choices[0].get("delta") or {}).get("content")
                                if piece:
                                    chunks.append(piece)
                        return "".join(chunks).strip()
            raise RuntimeError("Empty response returned by AI model.")

        try:
            completed, reply_text = await run_cancellable_task(
                _stream_openrouter_reply(),
                cancel_event,
                is_disconnected_cb=is_disconnected_cb,
                poll_interval=0.15,
            )
            if not completed:
                if entry.cancel_reason == "briefing_reset":
                    raise SessionConflictError(
                        "Today's briefing was refreshed while your reply was generating. Reloading the latest briefing."
                    )
                raise ChatCancelledError("Chat request cancelled.")
            if not reply_text:
                raise RuntimeError("Empty response returned by AI model.")
        except (ChatCancelledError, SessionConflictError, RuntimeError):
            raise
        except Exception as exc:
            logger.error("Chat completion error (not committed to history): %s", exc)
            raise RuntimeError(f"AI request failed ({model_id}): {exc}") from exc

        if entry.cancel_reason == "briefing_reset":
            raise SessionConflictError(
                "Today's briefing was refreshed while your reply was generating. Reloading the latest briefing."
            )
        if cancel_event.is_set() or (is_disconnected_cb is not None and await is_disconnected_cb()):
            raise ChatCancelledError("Chat request cancelled.")

        committed = add_chat_turn_atomic(
            session_id=session_id,
            channel=channel,
            user_content=persisted_user_text,
            assistant_content=reply_text,
            expected_session_created_at=initial_created_at,
            user_images=valid_images,
        )
        if not committed:
            raise SessionConflictError(
                "Today's briefing was refreshed while your reply was generating. Reloading the latest briefing."
            )

        if (channel or "web").strip().lower() == "web":
            updated_session = get_session_by_id(session_id, channel="web")
            if updated_session:
                broadcast_event(
                    "chat_session_updated",
                    {
                        "session_id": int(session_id),
                        "reason": "turn_committed",
                        "completed_request_id": entry.public_id,
                        "session": updated_session,
                    },
                )

        return committed
    finally:
        unregister_chat_entry(entry)
        if lock_acquired:
            session_lock.release()
