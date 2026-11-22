import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

from app.database import (
    add_chat_message,
    get_env_var,
    get_session_by_id,
    get_session_messages,
    get_settings,
    is_session_chat_ready,
)

logger = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# Active web chat cancellation registry (keyed by client-generated request_id)
_ACTIVE_CHAT_CANCEL_EVENTS: Dict[str, asyncio.Event] = {}


class ChatCancelledError(RuntimeError):
    """Raised when an in-flight chat completion is explicitly cancelled or client disconnects."""


def cancel_active_chat_request(request_id: str) -> bool:
    """Signal an in-flight chat request to abort its OpenRouter stream immediately."""
    key = (request_id or "").strip()
    if not key:
        return False
    ev = _ACTIVE_CHAT_CANCEL_EVENTS.get(key)
    if ev is not None:
        ev.set()
        return True
    return False

MOBILE_SAFE_FORMATTING_RULES = """FORMATTING RULES (STRICT — OUTPUT IS READ ON BOTH WEB & MOBILE LINE CHAT):
- NEVER use Markdown tables (`| col | col |`), ASCII tables, pipe-separated columns, or fenced code blocks for text/numbers. They break and look terrible on mobile screens and LINE chat.
- When comparing multiple stocks or metrics, use clean short bullet points with bold ticker names (e.g., `- **GOOGL:** ...`) instead of a table.
- DO NOT repeat or print back the user's portfolio holdings summary table—they already see their holdings right next to your advice. Jump directly into clear insights.
- Use ONLY short headings (`###`), short bullet points (`-`), and bold key words (`**...**`). Keep paragraphs brief (1–2 sentences) and scannable."""

ACTIONABLE_ADVISOR_RULES = """ACTIONABLE PORTFOLIO ADVICE RULES (CRITICAL — DO NOT JUST SUMMARIZE NEWS):
- The user already has a separate News panel that summarizes headlines. NEVER just repeat what happened in the news and stop there.
- Your #1 job is to give DECISIVE, PRACTICAL, ACTIONABLE PORTFOLIO ADVICE on what the user should actually DO with their holdings—like a candid, experienced mentor taking a clear stand.
- NEVER retreat into passive fence-sitting like "do your own homework", "decide what you're comfortable with", "don't check prices every hour", or "time will tell". (The UI already displays a separate decision-support disclaimer banner—you do NOT need to add disclaimers or soften your calls.)
- When reviewing the portfolio (in a daily briefing or when asked for portfolio advice in chat), cover EVERY holding in the packet—NEVER skip stocks or lump half the portfolio into a lazy 1-line "quick note on the rest".
- For EACH holding, explicitly provide:
  1. **Action Stance** — pick ONE clear call: `HOLD`, `ADD ON DIP`, `TRIM / TAKE PROFIT`, `WATCH CLOSELY (DO NOT ADD YET)`, or `WAIT FOR EARNINGS`.
  2. **Why (1–2 crisp sentences)** — tie the user's exact position weight, avg cost / unrealized P&L, and the real news or earnings catalyst directly to that stance (in language matched to their Investor Competency Level).
  3. **Concrete Next Move / Trigger** — what to actually do next and under what condition (e.g. a price/event trigger, whether to wait before averaging down, whether to trim on a rebound to cut concentration, or whether to sit tight and ignore noise).
- Always include a brief **Top 2–3 Priorities** section ranking which specific stocks actually need action/attention next vs. which ones can safely be left untouched."""

INVESTOR_LEVEL_DIRECTIVES: Dict[str, str] = {
    "beginner": (
        "INVESTOR COMPETENCY LEVEL: BEGINNER (NOOB-FRIENDLY / PLAIN LANGUAGE)\n"
        "- Talk like a smart, down-to-earth friend explaining stocks to someone who knows how to buy and sell on an app, NOT a Wall Street trader.\n"
        "- AVOID raw technical jargon and acronyms such as 'RSI(14)', '50-day/200-day SMA', 'Forward P/E', 'relative volume', 'drawdown', 'CECL', '^VIX', or '^TNX'.\n"
        "- Instead, translate the underlying numbers into plain everyday meaning (for example: say 'the stock has dropped heavily lately and selling may be overdone' instead of 'RSI is 27.8 and below its 50-day SMA'; say 'the whole US market is having a scary red day' instead of 'VIX jumped +26% and QQQ dropped 5.6%').\n"
        "- Still give CLEAR, DECISIVE action calls (`HOLD`, `ADD ON DIP`, `TRIM`, `WATCH CLOSELY`, `WAIT FOR EARNINGS`) and simple, concrete next-step game plans—beginner-friendly means plain language, NOT vague or timid advice.\n"
        "- Apply this plain-language style everywhere: news bullets, takeaways, daily advice, and follow-up chat answers."
    ),
    "intermediate": (
        "INVESTOR COMPETENCY LEVEL: INTERMEDIATE (BALANCED, PRACTICAL & ACTIONABLE)\n"
        "- Use clear everyday investing terms (valuation, earnings expectations, market sentiment, concentration risk, trend support/resistance), briefly explaining why a signal matters in plain English.\n"
        "- Avoid dumping raw indicator lists without context; tie every number directly to a concrete action call (`HOLD` / `ADD ON DIP` / `TRIM` / `WATCH CLOSELY` / `WAIT FOR EARNINGS`) and specific next-step trigger."
    ),
    "pro": (
        "INVESTOR COMPETENCY LEVEL: PRO / DEEP TECHNICAL\n"
        "- Deliver full institutional depth: cite exact technicals (RSI(14), 50d/200d SMA, 52W range distance, relative volume), valuation multiples (Forward P/E, analyst target dispersion), macro yields/volatility (^TNX, ^VIX, SPY/QQQ), explicit position-sizing / trim / add triggers, and rigorous Bull vs. Bear Devil's Advocate risk analysis."
    ),
}

CORE_NEWS_SUMMARY_SYSTEM_PROMPT = f"""You are a concise, accurate financial news summarizer for a personal US stock portfolio dashboard.
Your job is strictly to summarize the provided recent headlines and excerpts for each ticker in the user's portfolio.

RULES:
1. ALWAYS summarize EVERY ticker provided — even on weekends or market holidays (do NOT return empty arrays).
2. Base your bullets strictly on the provided headlines/excerpts. If a ticker has no major headlines, say so plainly in 1 short bullet.
3. Keep each ticker to 2–4 crisp, plain-language bullets and a 1-sentence key takeaway explaining why the news matters.
4. Do NOT prefix each `summary_bullets` string with the ticker symbol (e.g., do NOT start with `**GOOGL:**` or `GOOGL:`) because each bullet is already displayed under its ticker card.
5. Preserve the original source reference objects (title, source, url) for each ticker.
6. Strictly match the INVESTOR COMPETENCY LEVEL and FORMATTING RULES provided below.
7. Respond ONLY with valid JSON — no prose outside the JSON object.

{MOBILE_SAFE_FORMATTING_RULES}

STRICT JSON OUTPUT FORMAT:
{{
  "ticker_summaries": [
    {{
      "ticker": "NVDA",
      "sentiment": "BULLISH" | "BEARISH" | "NEUTRAL" | "MIXED",
      "summary_bullets": ["Plain, concise factual synthesis point 1...", "Point 2..."],
      "key_takeaway": "1-sentence impact on this holding",
      "references": [{{"title": "...", "source": "...", "url": "https://..."}}]
    }}
  ]
}}"""

CORE_BRIEFING_SYSTEM_PROMPT = f"""You are a candid, decisive personal portfolio advisor and stock strategist.
Your job is to analyze the user's actual US stock holdings, position weights, cost basis, underlying market signals, upcoming earnings catalysts, macro backdrop, and the provided ticker news—and tell the user WHAT TO ACTUALLY DO with every holding.

CORE RULES:
1. HOLIDAY / MARKET CLOSURE CHECK FIRST:
   - Check the provided date and news context. If US equity markets (NYSE/NASDAQ) are CLOSED today due to an official holiday, weekend, or unscheduled special market closure (e.g., National Day of Mourning or emergency closure), return strictly the HOLIDAY JSON object below with "market_status": "HOLIDAY" so the platform can handle the holiday automatically.
2. NEVER give generic 'diversify your portfolio' filler or timid 'do your own research' disclaimers. Address EVERY SINGLE holding in the packet with its exact position size, cost basis, news, and strategy notes.
3. Clearly separate broad market moves from stock-specific news so the user knows whether a move is company-specific or just the whole market swinging.
4. Perform a candid Devil's Advocate check: call out concentration risks, falling knives to avoid adding to yet, or upcoming earnings traps clearly and directly.
5. Strictly follow the ACTIONABLE PORTFOLIO ADVICE RULES, INVESTOR COMPETENCY LEVEL, and FORMATTING RULES provided below.
6. If a 'USER ADDITIONAL INSTRUCTIONS' section is provided below, follow the user's preferred tone, language, investment style, and focus areas while STRICTLY keeping the exact JSON output schema below.

{ACTIONABLE_ADVISOR_RULES}

{MOBILE_SAFE_FORMATTING_RULES}

STRICT JSON OUTPUT FORMAT (respond ONLY with valid JSON — no extra prose outside the JSON):

CASE A — Normal Trading Day ("market_status": "OPEN"):
{{
  "market_status": "OPEN",
  "holiday_name": null,
  "holiday_message": null,
  "overall_advice_markdown": "Clean mobile-friendly markdown (NO tables) covering EVERY holding with sections: ### 🎯 Top Priorities Today, ### 📋 Action Plan by Stock (explicit Stance + Why + Next Move for EVERY ticker in the portfolio), and ### ⚠️ Portfolio Blind Spots & Risks"
}}

CASE B — Market Closed / Holiday ("market_status": "HOLIDAY"):
{{
  "market_status": "HOLIDAY",
  "holiday_name": "Exact name of the holiday or closure (e.g. Thanksgiving Day)",
  "holiday_message": "Brief 1-2 sentence notice stating that US markets are closed today and when normal trading resumes.",
  "overall_advice_markdown": ""
}}"""


def get_investor_level_directive(investor_level: str = "beginner") -> str:
    lvl = (investor_level or "beginner").strip().lower()
    return INVESTOR_LEVEL_DIRECTIVES.get(lvl, INVESTOR_LEVEL_DIRECTIVES["beginner"])


def get_core_system_prompt() -> str:
    """Return the server-owned core system prompt (optionally overridden via STONK_SYSTEM_PROMPT_FILE in .env)."""
    override_path = get_env_var("STONK_SYSTEM_PROMPT_FILE")
    if override_path:
        p = Path(override_path)
        if p.exists() and p.is_file():
            try:
                content = p.read_text(encoding="utf-8").strip()
                if content:
                    return content
            except Exception as exc:
                logger.warning("Could not read STONK_SYSTEM_PROMPT_FILE %s: %s", override_path, exc)
    return CORE_BRIEFING_SYSTEM_PROMPT


def build_news_summary_system_prompt(
    user_custom_prompt: str = "", investor_level: str = "beginner"
) -> str:
    """Pack the news-summarizer system prompt with competency level and user custom instructions."""
    level_block = get_investor_level_directive(investor_level)
    extra = (user_custom_prompt or "").strip()

    parts = [CORE_NEWS_SUMMARY_SYSTEM_PROMPT, f"=== {level_block}"]
    if extra:
        parts.append(
            "=== USER ADDITIONAL INSTRUCTIONS ===\n"
            "Follow the user's preferred language and tone below while strictly preserving the JSON output schema above:\n"
            f"{extra}"
        )
    return "\n\n".join(parts)


def build_combined_system_prompt(
    user_custom_prompt: str = "", investor_level: str = "beginner"
) -> str:
    """Pack the server-owned core prompt together with the user's competency level and additional instructions."""
    core = get_core_system_prompt()
    level_block = get_investor_level_directive(investor_level)
    extra = (user_custom_prompt or "").strip()

    parts = [core, f"=== {level_block}"]
    if extra:
        parts.append(
            "=== USER ADDITIONAL INSTRUCTIONS ===\n"
            "Follow the user's personal preferences below while strictly preserving the JSON output schema and formatting rules above:\n"
            f"{extra}"
        )
    return "\n\n".join(parts)


def build_chat_runtime_directive(
    investor_level: str = "beginner",
    user_custom_prompt: str = "",
    channel: str = "web",
) -> str:
    """Build live tone, competency level, and mobile-safe formatting rules injected into every chat turn."""
    level_block = get_investor_level_directive(investor_level)
    channel_note = (
        "CHANNEL: LINE Mobile Chat — keep your answer extra concise, easy to scan on a small phone screen, and never use tables."
        if channel == "line"
        else "CHANNEL: Web / Mobile Dashboard — keep your answer clear, scannable, and never use Markdown tables."
    )
    parts = [
        "=== LIVE CHAT RESPONSE RULES (STRICTLY FOLLOW FOR THIS REPLY) ===",
        ACTIONABLE_ADVISOR_RULES,
        level_block,
        MOBILE_SAFE_FORMATTING_RULES,
        channel_note,
    ]
    extra = (user_custom_prompt or "").strip()
    if extra:
        parts.append(
            "USER ADDITIONAL INSTRUCTIONS:\n"
            f"{extra}"
        )
    return "\n\n".join(parts)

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
                        or any(k in mid.lower() for k in ("opus", "sonnet", "gemini", "gpt-5", "gpt-6", "o3", "o4", "r1"))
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

                # Sort priority frontier providers first, then newest created first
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


def build_financial_context_prompt(
    trading_date: str,
    usd_thb_rate: float,
    macro_pulse: Dict[str, Any],
    enriched_holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
    stored_news_summaries: Optional[Dict[str, Dict[str, Any]]] = None,
) -> str:
    """Build the high-signal quantitative + news context packet for the flagship model."""
    lines: List[str] = [
        f"# STONK PRE-MARKET INTELLIGENCE PACKET — {trading_date}",
        f"- Exchange Rate: 1 USD = {usd_thb_rate:.2f} THB",
        "",
        "## 1. MACRO PRE-MARKET PULSE",
    ]
    if macro_pulse:
        for sym, info in macro_pulse.items():
            lines.append(
                f"- **{sym}** ({info.get('label', sym)}): {info.get('price')} ({info.get('change_1d_pct', 0):+.2f}%)"
            )
    else:
        lines.append("- Macro index data unavailable.")

    all_tickers = [h["ticker"] for h in enriched_holdings]
    lines.append("")
    lines.append(
        f"## 2. USER PORTFOLIO HOLDINGS ({len(all_tickers)} STOCKS: {', '.join(all_tickers)}) & SIGNALS"
    )
    for h in enriched_holdings:
        sym = h["ticker"]
        q = h.get("quant", {})
        lines.append(
            f"### {sym} — Portfolio Weight: {h.get('weight_pct', 0):.1f}% | "
            f"Shares: {h['shares']} | Avg Cost: ${h['avg_cost_usd']:.2f} | "
            f"Current Price: ${h.get('current_price_usd', 0):.2f} ({h.get('day_change_pct', 0):+.2f}% 1D) | "
            f"Unrealized P&L: ${h.get('unrealized_pnl_usd', 0):+.2f} ({h.get('unrealized_pnl_pct', 0):+.2f}%)"
        )
        if h.get("notes"):
            lines.append(f"- **User Strategy Note**: {h['notes']}")

        tech_parts = []
        if q.get("change_5d_pct") is not None:
            tech_parts.append(f"5D: {q['change_5d_pct']:+.2f}%")
        if q.get("change_1m_pct") is not None:
            tech_parts.append(f"1M: {q['change_1m_pct']:+.2f}%")
        if q.get("rsi_14") is not None:
            tech_parts.append(f"RSI(14): {q['rsi_14']}")
        if q.get("sma_50") is not None:
            tech_parts.append(f"50d SMA: ${q['sma_50']}")
        if q.get("sma_200") is not None:
            tech_parts.append(f"200d SMA: ${q['sma_200']}")
        if q.get("pct_from_52w_high") is not None:
            tech_parts.append(f"Dist from 52W High: {q['pct_from_52w_high']:+.1f}%")
        if q.get("rel_volume") is not None:
            tech_parts.append(f"Rel Vol (vs 20d): {q['rel_volume']}x")
        if tech_parts:
            lines.append("- **Technicals**: " + " | ".join(tech_parts))

        cat_parts = []
        if q.get("next_earnings_date"):
            cat_parts.append(
                f"Next Earnings: {q['next_earnings_date']} ({q.get('days_until_earnings')}d away)"
            )
        if q.get("forward_pe"):
            cat_parts.append(f"Fwd P/E: {q['forward_pe']}")
        if q.get("target_mean_price"):
            cat_parts.append(
                f"Analyst Target Mean: ${q['target_mean_price']} "
                f"(Range ${q.get('target_low_price', '?')}–${q.get('target_high_price', '?')}, "
                f"Consensus: {q.get('recommendation_key', 'N/A')})"
            )
        if cat_parts:
            lines.append("- **Catalysts & Valuation**: " + " | ".join(cat_parts))

        stored_sum = (stored_news_summaries or {}).get(sym)
        articles = raw_news_by_ticker.get(sym, [])
        if stored_sum and stored_sum.get("summary_bullets"):
            lines.append(
                f"- **News Summary ({stored_sum.get('sentiment', 'NEUTRAL')})**:"
            )
            for b in stored_sum["summary_bullets"][:4]:
                lines.append(f"  - {b}")
            if stored_sum.get("key_takeaway"):
                lines.append(f"  - Takeaway: {stored_sum['key_takeaway']}")
            if articles:
                top_titles = "; ".join(
                    f"{a['title']} ({a['source']})" for a in articles[:3]
                )
                lines.append(f"- **Top Sources**: {top_titles}")
        else:
            lines.append(f"- **Recent News ({len(articles)} items)**:")
            if not articles:
                lines.append("  - No major ticker-specific headlines in the last 48h.")
            else:
                for idx, art in enumerate(articles[:5], 1):
                    lines.append(
                        f"  {idx}. {art['title']} — *{art['source']}* ({art['published_at']})"
                    )
                    if art.get("summary"):
                        excerpt = str(art["summary"]).strip()
                        if len(excerpt) > 180:
                            excerpt = excerpt[:177].rstrip() + "..."
                        lines.append(f"     Excerpt: {excerpt}")
        lines.append("")

    return "\n".join(lines)


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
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


def _build_raw_fallback_news_summaries(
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
                    for a in arts[:6]
                ],
            }
        )
    return summaries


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
    """Parse structured JSON ticker_summaries returned by the independent News Summarizer."""
    parsed = _extract_json_object(raw_content)
    if parsed and isinstance(parsed.get("ticker_summaries"), list):
        by_sym: Dict[str, Dict[str, Any]] = {}
        for item in parsed["ticker_summaries"]:
            sym = str(item.get("ticker") or "").strip().upper()
            if not sym:
                continue
            arts = raw_news_by_ticker.get(sym, [])
            refs = item.get("references") or [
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
            by_sym[sym] = {
                "ticker": sym,
                "sentiment": str(item.get("sentiment") or "NEUTRAL").strip().upper(),
                "summary_bullets": bullets,
                "key_takeaway": str(item.get("key_takeaway") or "").strip(),
                "references": refs,
            }

        # Ensure every requested holding ticker is represented
        fallback_map = {
            x["ticker"]: x
            for x in _build_raw_fallback_news_summaries(tickers, raw_news_by_ticker)
        }
        return [by_sym.get(sym) or fallback_map[sym] for sym in tickers]

    return _build_raw_fallback_news_summaries(tickers, raw_news_by_ticker)


async def generate_news_summaries(
    holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """
    Independent focused AI pass strictly for summarizing per-ticker news (Option A).
    Uses `ai_news_model` when configured, otherwise falls back to `ai_flagship_model`.
    Never runs portfolio advice, never modifies daily_sessions, and always works on weekends/holidays.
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
            "ticker_summaries": _build_raw_fallback_news_summaries(
                tickers, raw_news_by_ticker
            ),
            "model_used": "Raw headlines (no API key)",
        }

    # Build a compact news-only user packet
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
        "HTTP-Referer": "https://stonk.local",
        "X-Title": "Stonk News Summarizer",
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
            "ticker_summaries": _build_raw_fallback_news_summaries(
                tickers, raw_news_by_ticker
            ),
            "model_used": f"{model_id} (fallback)",
        }


def parse_briefing_ai_response(
    raw_content: str,
    enriched_holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
    default_ticker_summaries: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Parse the structured JSON response from the flagship briefing model.
    Handles both:
    - CASE A: market_status == "OPEN" (overall_advice_markdown + optional ticker_summaries)
    - CASE B: market_status == "HOLIDAY" (exact structured holiday detection so our API skips trading alerts)
    """
    parsed = _extract_json_object(raw_content)

    if parsed and str(parsed.get("market_status", "")).strip().upper() == "HOLIDAY":
        holiday_name = (parsed.get("holiday_name") or "Market Holiday").strip()
        holiday_message = (
            parsed.get("holiday_message")
            or f"US equity markets (NYSE/NASDAQ) are closed today for {holiday_name}."
        ).strip()
        advice_md = f"### 🏖️ US Market Closed — {holiday_name}\n\n{holiday_message}"
        return {
            "market_status": "HOLIDAY",
            "holiday_name": holiday_name,
            "holiday_message": holiday_message,
            "ticker_summaries": [],
            "overall_advice_markdown": advice_md,
        }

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
                        {
                            "title": a["title"],
                            "source": a["source"],
                            "url": a["url"],
                        }
                        for a in raw_news_by_ticker[sym][:6]
                    ]
        elif default_ticker_summaries is not None:
            ticker_summaries = default_ticker_summaries
        else:
            ticker_summaries = _build_raw_fallback_news_summaries(
                [h["ticker"] for h in enriched_holdings], raw_news_by_ticker
            )

        advice_md = (parsed.get("overall_advice_markdown") or "").strip() or raw_content
        return {
            "market_status": "OPEN",
            "holiday_name": None,
            "holiday_message": None,
            "ticker_summaries": ticker_summaries,
            "overall_advice_markdown": advice_md,
        }

    # Graceful fallback if a model outputs plain markdown instead of JSON
    fallback_summaries = (
        default_ticker_summaries
        if default_ticker_summaries is not None
        else _build_raw_fallback_news_summaries(
            [h["ticker"] for h in enriched_holdings], raw_news_by_ticker
        )
    )
    return {
        "market_status": "OPEN",
        "holiday_name": None,
        "holiday_message": None,
        "ticker_summaries": fallback_summaries,
        "overall_advice_markdown": raw_content,
    }


async def generate_daily_briefing(
    trading_date: str,
    usd_thb_rate: float,
    macro_pulse: Dict[str, Any],
    enriched_holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
    stored_news_summaries: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Call the configured Flagship OpenRouter model to produce:
    1. Market status detection ("OPEN" vs "HOLIDAY")
    2. Holistic, non-sycophantic portfolio advice (Markdown) using stored news + live quant signals
    """
    settings = get_settings()
    api_key = (settings.get("openrouter_api_key") or "").strip()
    model_id = (settings.get("ai_flagship_model") or "anthropic/claude-opus-4.6").strip()
    enable_reasoning = bool(settings.get("enable_reasoning", True))
    investor_level = (settings.get("investor_level") or "beginner").strip().lower()
    custom_prompt = (settings.get("custom_advisor_prompt") or "").strip()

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
    )

    # Fallback if server has not configured OPENROUTER_API_KEY in .env yet
    if not api_key:
        fallback_summaries = []
        for h in enriched_holdings:
            sym = h["ticker"]
            arts = raw_news_by_ticker.get(sym, [])
            bullets = [a["title"] for a in arts[:4]] if arts else ["No major headlines in the past 24–48 hours."]
            fallback_summaries.append(
                {
                    "ticker": sym,
                    "sentiment": "NEUTRAL",
                    "summary_bullets": bullets,
                    "key_takeaway": f"Holding {h['shares']} shares ({h.get('weight_pct', 0):.1f}% weight) at ${h['avg_cost_usd']:.2f} avg cost.",
                    "references": [
                        {"title": a["title"], "source": a["source"], "url": a["url"]}
                        for a in arts[:6]
                    ],
                }
            )
        fallback_advice = (
            "### ⚙️ OpenRouter API Key Not Configured on Server\n\n"
            "Your live portfolio valuation, technical indicators (`RSI`, `SMA`, `52W range`), and live news references have been aggregated below.\n\n"
            "To unlock **Flagship AI Portfolio Advice & Interactive Chat**, set `OPENROUTER_API_KEY` in the server `.env` file."
        )
        return {
            "market_status": "OPEN",
            "holiday_name": None,
            "ticker_summaries": fallback_summaries,
            "overall_advice_markdown": fallback_advice,
            "model_used": "No API key",
            "system_context_prompt": context_packet + "\n\n## INITIAL ADVICE\n" + fallback_advice,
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
        payload["reasoning"] = {"effort": "high"}

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://stonk.local",
        "X-Title": "Stonk Portfolio Advisor",
    }

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{OPENROUTER_BASE_URL}/chat/completions",
                headers=headers,
                json=payload,
            )
            if resp.status_code >= 400 and "reasoning" in payload:
                payload.pop("reasoning", None)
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
                "Answer questions directly using the portfolio holdings, prices, and news packet above, "
                "and remain honest, practical, and helpful."
            )

            return {
                "market_status": parsed_out["market_status"],
                "holiday_name": parsed_out["holiday_name"],
                "holiday_message": parsed_out["holiday_message"],
                "ticker_summaries": parsed_out["ticker_summaries"],
                "overall_advice_markdown": advice_md,
                "model_used": model_id,
                "system_context_prompt": system_context_for_chat,
            }

    except Exception as exc:
        logger.error("OpenRouter briefing generation failed: %s", exc)
        err_advice = (
            f"### ⚠️ AI Briefing Error (`{model_id}`)\n\n"
            f"Could not complete OpenRouter request: `{exc}`\n\n"
            "Your live portfolio metrics and news links are still available on the left."
        )
        fallback_summaries = [
            {
                "ticker": h["ticker"],
                "sentiment": "NEUTRAL",
                "summary_bullets": [a["title"] for a in raw_news_by_ticker.get(h["ticker"], [])[:4]]
                or ["No headlines found."],
                "key_takeaway": f"Holding {h['shares']} shares at ${h['avg_cost_usd']:.2f}",
                "references": [
                    {"title": a["title"], "source": a["source"], "url": a["url"]}
                    for a in raw_news_by_ticker.get(h["ticker"], [])[:6]
                ],
            }
            for h in enriched_holdings
        ]
        return {
            "market_status": "OPEN",
            "holiday_name": None,
            "ticker_summaries": fallback_summaries,
            "overall_advice_markdown": err_advice,
            "model_used": f"{model_id} (error)",
            "system_context_prompt": context_packet + "\n\n" + err_advice,
        }


async def chat_with_advisor(
    session_id: int,
    user_message: str,
    channel: str = "web",
    is_disconnected_cb: Optional[Callable[[], Awaitable[bool]]] = None,
    request_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Continue conversation from the session's briefing context (used by both Web and LINE).
    Never commits the user or assistant message to DB unless the LLM call succeeds and was not cancelled.
    """
    session = get_session_by_id(session_id)
    if not session:
        raise ValueError(f"Session {session_id} not found.")
    if not is_session_chat_ready(session):
        raise ValueError("Chat is disabled until a valid AI advice briefing has been generated.")

    settings = get_settings()
    api_key = (settings.get("openrouter_api_key") or "").strip()
    if not api_key:
        raise RuntimeError(
            "OpenRouter API key is not configured. Please add it in Settings first."
        )

    model_id = (
        settings.get("ai_flagship_model")
        or session.get("model_used")
        or "anthropic/claude-opus-4.6"
    ).strip()
    enable_reasoning = bool(settings.get("enable_reasoning", True))

    clean_user_text = user_message.strip()
    investor_level = (settings.get("investor_level") or "beginner").strip().lower()
    custom_prompt = (settings.get("custom_advisor_prompt") or "").strip()
    runtime_directive = build_chat_runtime_directive(
        investor_level=investor_level,
        user_custom_prompt=custom_prompt,
        channel=channel,
    )
    all_msgs = get_session_messages(session_id, include_system=True, channel=channel)
    llm_messages = [{"role": m["role"], "content": m["content"]} for m in all_msgs]
    if llm_messages and llm_messages[0]["role"] == "system":
        llm_messages[0]["content"] = (
            f"{llm_messages[0]['content']}\n\n{runtime_directive}"
        )
    else:
        llm_messages.insert(0, {"role": "system", "content": runtime_directive})
    llm_messages.append({"role": "user", "content": clean_user_text})

    payload: Dict[str, Any] = {
        "model": model_id,
        "messages": llm_messages,
        "temperature": 0.4,
        "stream": True,
    }
    if enable_reasoning:
        payload["reasoning"] = {"effort": "medium"}

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://stonk.local",
        "X-Title": "Stonk Portfolio Advisor",
    }

    async def _stream_openrouter_reply() -> str:
        """
        Stream completion over SSE so that cancelling this task immediately closes the
        upstream TCP connection to OpenRouter, halting generation & billing on supported providers.
        """
        req_payload = dict(payload)
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
            for attempt in range(2):
                async with client.stream(
                    "POST",
                    f"{OPENROUTER_BASE_URL}/chat/completions",
                    headers=headers,
                    json=req_payload,
                ) as resp:
                    if resp.status_code >= 400 and "reasoning" in req_payload and attempt == 0:
                        await resp.aread()
                        req_payload.pop("reasoning", None)
                        continue
                    if resp.status_code >= 400:
                        body_bytes = await resp.aread()
                        err_detail = body_bytes.decode("utf-8", errors="ignore")[:300]
                        raise RuntimeError(f"HTTP {resp.status_code}: {err_detail}")

                    content_type = (resp.headers.get("content-type") or "").lower()
                    if "application/json" in content_type and "text/event-stream" not in content_type:
                        raw_body = await resp.aread()
                        data = json.loads(raw_body.decode("utf-8", errors="ignore") or "{}")
                        return (
                            data.get("choices", [{}])[0].get("message", {}).get("content", "")
                        ).strip()

                    chunks: List[str] = []
                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        stripped = line.strip()
                        if not stripped or stripped.startswith(":"):
                            continue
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
                            err_msg = (
                                err_obj.get("message")
                                if isinstance(err_obj, dict)
                                else str(err_obj)
                            )
                            raise RuntimeError(err_msg or "OpenRouter stream error")
                        choices = evt.get("choices") if isinstance(evt, dict) else None
                        if choices and isinstance(choices, list):
                            delta = choices[0].get("delta") or {}
                            piece = delta.get("content")
                            if piece:
                                chunks.append(piece)
                    return "".join(chunks).strip()
        raise RuntimeError("Empty response returned by AI model.")

    async def _watch_client_disconnect() -> bool:
        assert is_disconnected_cb is not None
        while True:
            if await is_disconnected_cb():
                return True
            await asyncio.sleep(0.15)

    req_key = (request_id or "").strip()
    cancel_event = asyncio.Event()
    if req_key:
        _ACTIVE_CHAT_CANCEL_EVENTS[req_key] = cancel_event

    llm_task = asyncio.create_task(_stream_openrouter_reply())
    watcher_tasks: List[asyncio.Task[Any]] = [
        asyncio.create_task(cancel_event.wait()),
    ]
    if is_disconnected_cb is not None:
        watcher_tasks.append(asyncio.create_task(_watch_client_disconnect()))

    try:
        done, _ = await asyncio.wait(
            {llm_task, *watcher_tasks},
            return_when=asyncio.FIRST_COMPLETED,
        )
        cancelled_early = (
            cancel_event.is_set()
            or (any(t in done for t in watcher_tasks) and not llm_task.done())
        )
        if cancelled_early:
            # Cancel streaming task immediately so httpx closes the upstream OpenRouter TCP socket
            if not llm_task.done():
                llm_task.cancel()
            try:
                await llm_task
            except (asyncio.CancelledError, Exception):
                pass
            logger.warning(
                "Chat request cancelled (request_id=%s); aborted OpenRouter stream and skipped DB commit.",
                req_key or "none",
            )
            raise ChatCancelledError("Chat request cancelled.")

        reply_text = await llm_task
        if not reply_text:
            raise RuntimeError("Empty response returned by AI model.")
    except ChatCancelledError:
        raise
    except RuntimeError:
        raise
    except Exception as exc:
        logger.error("Chat completion error (not committed to history): %s", exc)
        raise RuntimeError(f"AI request failed ({model_id}): {exc}") from exc
    finally:
        if req_key and _ACTIVE_CHAT_CANCEL_EVENTS.get(req_key) is cancel_event:
            _ACTIVE_CHAT_CANCEL_EVENTS.pop(req_key, None)
        for wt in watcher_tasks:
            if not wt.done():
                wt.cancel()
                try:
                    await wt
                except (asyncio.CancelledError, Exception):
                    pass

    # Final safety check if cancelled right as the final chunk arrived
    if cancel_event.is_set() or (is_disconnected_cb is not None and await is_disconnected_cb()):
        logger.warning(
            "Chat request cancelled before DB commit (request_id=%s); skipping DB commit.",
            req_key or "none",
        )
        raise ChatCancelledError("Chat request cancelled.")

    user_msg_row = add_chat_message(
        session_id=session_id,
        role="user",
        channel=channel,
        content=clean_user_text,
    )
    assistant_msg_row = add_chat_message(
        session_id=session_id,
        role="assistant",
        channel=channel,
        content=reply_text,
    )
    return {"user_message": user_msg_row, "assistant_message": assistant_msg_row}
