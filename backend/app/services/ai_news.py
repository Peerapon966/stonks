import asyncio
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.database import get_settings
from app.services.ai_prompts import build_news_summary_system_prompt

logger = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
RETRYABLE_HTTP_STATUS_CODES = {408, 429, 500, 502, 503, 504}
DEFAULT_OPENROUTER_RETRY_DELAYS: Tuple[float, ...] = (3.0, 6.0, 12.0)


async def post_openrouter_chat_with_retry(
    payload: Dict[str, Any],
    headers: Dict[str, str],
    timeout: Any = 120.0,
    retry_delays: Tuple[float, ...] = DEFAULT_OPENROUTER_RETRY_DELAYS,
    label: str = "OpenRouter",
) -> str:
    """
    POST to OpenRouter /chat/completions with automatic retries + backoff for transient
    provider errors (408/429/500/502/503/504, timeouts, network blips, empty responses),
    plus one-shot stripping of `reasoning` if a model rejects it (400/422).
    """
    req_payload = dict(payload)
    reasoning_stripped = False
    max_attempts = len(retry_delays) + 1
    last_exc: Optional[Exception] = None

    async with httpx.AsyncClient(timeout=timeout) as client:
        attempt = 0
        while attempt < max_attempts:
            try:
                resp = await client.post(
                    f"{OPENROUTER_BASE_URL}/chat/completions",
                    headers=headers,
                    json=req_payload,
                )
                if (
                    resp.status_code in (400, 422)
                    and "reasoning" in req_payload
                    and not reasoning_stripped
                ):
                    req_payload.pop("reasoning", None)
                    reasoning_stripped = True
                    continue

                if resp.status_code in RETRYABLE_HTTP_STATUS_CODES:
                    last_exc = RuntimeError(
                        f"Server error '{resp.status_code}' from OpenRouter: {resp.text[:240]}"
                    )
                else:
                    resp.raise_for_status()
                    data = resp.json()
                    content = (
                        (data.get("choices") or [{}])[0]
                        .get("message", {})
                        .get("content")
                        or ""
                    ).strip()
                    if content:
                        return content
                    last_exc = RuntimeError(f"Empty {label} response from OpenRouter.")
            except (
                httpx.TimeoutException,
                httpx.NetworkError,
                httpx.RemoteProtocolError,
            ) as exc:
                last_exc = exc
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in RETRYABLE_HTTP_STATUS_CODES:
                    last_exc = exc
                else:
                    raise

            attempt += 1
            if attempt < max_attempts:
                delay = retry_delays[attempt - 1]
                logger.warning(
                    "%s attempt %d/%d failed (%s) — retrying in %.1fs...",
                    label,
                    attempt,
                    max_attempts,
                    last_exc,
                    delay,
                )
                if delay > 0:
                    await asyncio.sleep(delay)

    raise last_exc or RuntimeError(f"{label} request failed after {max_attempts} attempts.")

_models_cache: List[Dict[str, Any]] = []
_models_cache_ts: float = 0.0
MODELS_CACHE_TTL = 900  # 15 minutes


async def fetch_openrouter_models(force_refresh: bool = False) -> List[Dict[str, Any]]:
    """Fetch live model catalog and $/1M token pricing directly from OpenRouter."""
    global _models_cache, _models_cache_ts
    now_ts = time.time()
    if not force_refresh and _models_cache and (now_ts - _models_cache_ts) < MODELS_CACHE_TTL:
        return _models_cache

    priority_prefixes = (
        "anthropic/claude",
        "google/gemini",
        "openai/gpt",
        "openai/o",
        "deepseek/deepseek",
        "x-ai/grok",
    )

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(f"{OPENROUTER_BASE_URL}/models")
            if resp.status_code == 200:
                raw_models = resp.json().get("data", [])
                parsed: List[Dict[str, Any]] = []
                for m in raw_models:
                    mid = m.get("id", "")
                    if not mid:
                        continue
                    pricing = m.get("pricing") or {}
                    try:
                        prompt_per_m = round(float(pricing.get("prompt", 0) or 0) * 1_000_000, 3)
                        comp_per_m = round(float(pricing.get("completion", 0) or 0) * 1_000_000, 3)
                    except Exception:
                        prompt_per_m = 0.0
                        comp_per_m = 0.0

                    supported_params = m.get("supported_parameters") or []
                    supports_reasoning = (
                        "reasoning" in supported_params
                        or "include_reasoning" in supported_params
                        or any(
                            k in mid.lower()
                            for k in ("opus", "sonnet", "gemini", "gpt-5", "gpt-6", "o3", "o4", "r1")
                        )
                    )
                    is_priority = mid.lower().startswith(priority_prefixes)

                    parsed.append(
                        {
                            "id": mid,
                            "name": m.get("name") or mid,
                            "context_length": m.get("context_length") or 128000,
                            "prompt_price_per_m": prompt_per_m,
                            "completion_price_per_m": comp_per_m,
                            "supports_reasoning": supports_reasoning,
                            "is_priority": is_priority,
                            "created": m.get("created") or 0,
                        }
                    )

                parsed.sort(
                    key=lambda x: (
                        0 if x["is_priority"] else 1,
                        -(x["created"] or 0),
                    )
                )
                _models_cache = parsed
                _models_cache_ts = now_ts
                return _models_cache
    except Exception as exc:
        logger.warning("Failed to fetch OpenRouter models catalog: %s", exc)

    return _models_cache


def extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Extract JSON object from LLM response even if wrapped in markdown fences."""
    if not raw_text:
        return None
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1)
    else:
        brace_start = text.find("{")
        brace_end = text.rfind("}")
        if brace_start != -1 and brace_end != -1 and brace_end > brace_start:
            text = text[brace_start : brace_end + 1]
    try:
        return json.loads(text)
    except Exception:
        return None


def build_raw_fallback_news_summaries(
    tickers: List[str],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    summaries: List[Dict[str, Any]] = []
    for sym in tickers:
        arts = raw_news_by_ticker.get(sym, [])
        bullets = (
            [a["title"] for a in arts[:4]]
            if arts
            else ["No major headlines found in the past 48 hours."]
        )
        summaries.append(
            {
                "ticker": sym,
                "sentiment": "NEUTRAL",
                "summary_bullets": bullets,
                "key_takeaway": (
                    f"{len(arts)} recent headline{'s' if len(arts) != 1 else ''} aggregated."
                    if arts
                    else "Quiet news cycle for this holding."
                ),
                "references": [
                    {"title": a["title"], "source": a["source"], "url": a["url"]}
                    for a in arts[:4]
                ],
            }
        )
    return summaries


def _tokenize_for_match(text: str, ticker: str = "") -> set[str]:
    stop = {
        "the", "and", "for", "with", "from", "that", "this", "into", "over",
        "after", "amid", "while", "its", "are", "was", "were", "has", "have",
        "had", "will", "new", "more", "stock", "stocks", "shares",
        (ticker or "").lower(),
    }
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(tok) >= 2 and tok not in stop
    }


def _align_refs_to_bullets(
    bullets: List[str],
    refs: List[Dict[str, Any]],
    ticker: str = "",
) -> List[Dict[str, Any]]:
    """Order references 1-to-1 with bullets so references[i] matches bullets[i]."""
    if not refs or not bullets:
        return refs
    bullet_tokens = [_tokenize_for_match(b, ticker) for b in bullets]
    ref_tokens = [_tokenize_for_match(r.get("title", ""), ticker) for r in refs]

    used_refs: set[int] = set()
    aligned: List[Optional[Dict[str, Any]]] = [None] * len(bullets)

    # Greedy highest-overlap pairing first
    candidates: List[tuple[int, int, int]] = []
    for b_idx, bt in enumerate(bullet_tokens):
        for r_idx, rt in enumerate(ref_tokens):
            score = len(bt & rt)
            if score > 0:
                candidates.append((score, -b_idx, r_idx))
    candidates.sort(reverse=True)

    for _, neg_b, r_idx in candidates:
        b_idx = -neg_b
        if aligned[b_idx] is None and r_idx not in used_refs:
            aligned[b_idx] = refs[r_idx]
            used_refs.add(r_idx)

    remaining = [r for idx, r in enumerate(refs) if idx not in used_refs]
    rem_iter = iter(remaining)
    final_refs: List[Dict[str, Any]] = []
    for item in aligned:
        if item is not None:
            final_refs.append(item)
        else:
            nxt = next(rem_iter, None)
            if nxt is not None:
                final_refs.append(nxt)
    return final_refs


def _clean_news_bullet(bullet: str, ticker: str) -> str:
    """Clean redundant leading markdown list markers or repeated ticker prefixes like '**GOOGL:** '."""
    text = str(bullet or "").strip()
    text = re.sub(r"^[-*•]\s+", "", text)
    if ticker:
        esc = re.escape(ticker.upper())
        text = re.sub(
            rf"^(?:\*\*\s*)?{esc}\s*(?:\*\*\s*)?[:\-–—]\s*(?:\*\*\s*)?",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
    return text


def parse_news_summaries_ai_response(
    raw_content: str,
    tickers: List[str],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Parse structured JSON ticker_summaries (supports both paired `items` and legacy `summary_bullets`)."""
    parsed = extract_json_object(raw_content)
    if parsed and isinstance(parsed.get("ticker_summaries"), list):
        by_sym: Dict[str, Dict[str, Any]] = {}
        for item in parsed["ticker_summaries"]:
            sym = str(item.get("ticker") or "").strip().upper()
            if not sym:
                continue
            arts = raw_news_by_ticker.get(sym, [])
            paired_items = item.get("items")

            if isinstance(paired_items, list) and paired_items:
                bullets: List[str] = []
                refs: List[Dict[str, Any]] = []
                for idx, entry in enumerate(paired_items):
                    if not isinstance(entry, dict):
                        continue
                    cleaned = _clean_news_bullet(entry.get("bullet", ""), sym)
                    if not cleaned:
                        continue
                    bullets.append(cleaned)
                    ref_obj = entry.get("reference")
                    if isinstance(ref_obj, dict) and ref_obj.get("url"):
                        refs.append(
                            {
                                "title": str(ref_obj.get("title") or cleaned),
                                "source": str(ref_obj.get("source") or "News"),
                                "url": str(ref_obj["url"]),
                            }
                        )
                    elif idx < len(arts):
                        refs.append(
                            {
                                "title": arts[idx]["title"],
                                "source": arts[idx]["source"],
                                "url": arts[idx]["url"],
                            }
                        )
                if not bullets:
                    bullets = ["No major headlines found in the past 48 hours."]
            else:
                raw_refs = item.get("references") or [
                    {"title": a["title"], "source": a["source"], "url": a["url"]}
                    for a in arts[:6]
                ]
                raw_bullets = item.get("summary_bullets") or (
                    [a["title"] for a in arts[:4]]
                    if arts
                    else ["No major headlines found in the past 48 hours."]
                )
                bullets = [
                    cleaned
                    for cleaned in (_clean_news_bullet(b, sym) for b in raw_bullets)
                    if cleaned
                ] or ["No major headlines found in the past 48 hours."]
                refs = _align_refs_to_bullets(bullets, raw_refs, sym)

            by_sym[sym] = {
                "ticker": sym,
                "sentiment": str(item.get("sentiment") or "NEUTRAL").strip().upper(),
                "summary_bullets": bullets,
                "key_takeaway": str(item.get("key_takeaway") or "").strip(),
                "references": refs,
            }

        fallback_map = {
            x["ticker"]: x
            for x in build_raw_fallback_news_summaries(tickers, raw_news_by_ticker)
        }
        return [by_sym.get(sym) or fallback_map[sym] for sym in tickers]

    return build_raw_fallback_news_summaries(tickers, raw_news_by_ticker)


async def generate_news_summaries(
    holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """
    Independent focused AI pass strictly for summarizing per-ticker news.
    Uses `ai_news_model` when configured, otherwise falls back to `ai_flagship_model`.
    """
    tickers = [h["ticker"] for h in holdings]
    if not tickers:
        return {"ticker_summaries": [], "model_used": ""}

    settings = get_settings()
    api_key = (settings.get("openrouter_api_key") or "").strip()
    model_id = (
        (settings.get("ai_news_model") or "").strip()
        or (settings.get("ai_flagship_model") or "anthropic/claude-opus-4.6").strip()
    )
    investor_level = (settings.get("investor_level") or "beginner").strip().lower()
    custom_prompt = (settings.get("custom_advisor_prompt") or "").strip()

    if not api_key:
        return {
            "ticker_summaries": build_raw_fallback_news_summaries(
                tickers, raw_news_by_ticker
            ),
            "model_used": "Raw headlines (no API key)",
        }

    lines: List[str] = ["# PORTFOLIO HEADLINES TO SUMMARIZE", ""]
    for h in holdings:
        sym = h["ticker"]
        arts = raw_news_by_ticker.get(sym, [])
        lines.append(f"## {sym}")
        if h.get("notes"):
            lines.append(f"- User Note: {h['notes']}")
        if not arts:
            lines.append("- No major headlines found in the past 48 hours.")
        else:
            for idx, art in enumerate(arts, 1):
                lines.append(
                    f"  {idx}. [{art['title']}]({art['url']}) — *{art['source']}* ({art['published_at']})"
                )
                if art.get("summary"):
                    lines.append(f"     Excerpt: {art['summary']}")
        lines.append("")

    news_packet = "\n".join(lines)
    system_instruction = build_news_summary_system_prompt(
        user_custom_prompt=custom_prompt,
        investor_level=investor_level,
    )

    payload: Dict[str, Any] = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": news_packet},
        ],
        "temperature": 0.2,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://stonks.local",
        "X-Title": "Stonks News Summarizer",
    }

    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(
                f"{OPENROUTER_BASE_URL}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            raw_content = (
                data.get("choices", [{}])[0].get("message", {}).get("content", "")
            )
            summaries = parse_news_summaries_ai_response(
                raw_content=raw_content,
                tickers=tickers,
                raw_news_by_ticker=raw_news_by_ticker,
            )
            return {"ticker_summaries": summaries, "model_used": model_id}
    except Exception as exc:
        logger.error("OpenRouter news summarization failed (falling back to raw headlines): %s", exc)
        return {
            "ticker_summaries": build_raw_fallback_news_summaries(
                tickers, raw_news_by_ticker
            ),
            "model_used": f"{model_id} (fallback)",
        }
