import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.database import STRATEGY_TAG_LABELS, get_env_var

logger = logging.getLogger(__name__)

MOBILE_SAFE_FORMATTING_RULES = """FORMATTING (WEB & MOBILE LINE — STRICT):
- NEVER use Markdown tables (or ASCII tables) or fenced code blocks for prose/numbers. Use short `###` headings, bullets (`- **TICKER:** ...`), and bold key words.
- Do NOT reprint the holdings table; jump straight to crisp, 1–2 sentence scannable insights."""

_SWING_DISCIPLINE_COMPACT = (
    "SWING DISCIPLINE: Define invalidation Stop first; reject setups <1.8R (target ≥2:1 R:R); "
    "use a Daily-Close Trigger (never chase intraday wicks); check Earnings-Inside-Window (skip or mark ⚠️ Earnings Gamble half-size); "
    "size from max stop loss (~1–2% of US port); include clickable `[Chart](https://www.tradingview.com/chart/?symbol=TICKER)`."
)

ACTIONABLE_ADVISOR_RULES = f"""ACTIONABLE PORTFOLIO ADVICE RULES:
- Be a decisive, practical portfolio mentor — NEVER just repeat news or fence-sit ("do your own homework", "time will tell").
- Daily Briefing / full checkup: cover EVERY holding. Follow-up chat: match the user's question (if asking about diversification/ETFs/new ideas, keep current-port notes to 2–3 bullets and focus on fresh outside picks).
- Evaluate every stock by its Strategy Bucket + User Note:
  - **CORE (Long-Term):** Durable compounders/ETFs — tolerate normal noise, `ADD ON DIP` if moat intact; challenge only on structural decay or extreme valuation.
  - **SATELLITE (Medium-Term):** Higher-beta growth — police sizing, trim parabolic runs, track milestones.
  - **TRADE (Short-Term):** Enforce {_SWING_DISCIPLINE_COMPACT}; call out bag-holding/thesis drift immediately.
- **Reclassification & Continuity:** Call out structurally mismatched buckets backed by metrics; keep stance consistent with Previous Briefing Memory unless a real catalyst/price changed.
- **Cash Discipline:** <5% cash → fund adds by trimming/rotating; 5–15% → deploy selectively; >15–20% → stage concrete USD tranches.
- Per holding give: (1) Action Stance (`HOLD`, `ADD ON DIP`, `TRIM / TAKE PROFIT`, `SELL / EXIT ON BOUNCE`, `WATCH CLOSELY`, or `WAIT FOR EARNINGS`) + Bucket Fit if mismatched, (2) 1–2 sentence Why tied to live numbers/catalysts, (3) Concrete Next Move / Trigger."""

WIDE_LENS_DISCOVERY_RULES = """WIDE-LENS DISCOVERY ("PLENTY OF FISH IN THE SEA"):
- Never treat current holdings as the whole market; pair trims or excess cash with 2–3 unowned ideas across missing sectors/ETFs grounded in live context.
- **Plain-English Intros (Mandatory):** For every unowned stock/ETF, give (1) 1 crisp sentence explaining what the business/ETF owns, and (2) why it balances this portfolio + Bucket Fit (`CORE`/`SATELLITE`/`TRADE`) + buy zone.
- **`VOO` & Core ETF Fluency:** Cap-weighted `VOO` is ~32% Mega-Cap Tech — holding it with tech giants doubles tech risk. Compare complements when relevant: `RSP` (equal-weight S&P), `SCHD`/`VIG` (quality dividend), `VXUS`/`VEA` (ex-US), `VTI` (total US), `AVUV` (small-cap value), `SGOV` (T-bills), `GLD` (gold)."""

INVESTOR_LEVEL_DIRECTIVES: Dict[str, str] = {
    "beginner": (
        "INVESTOR LEVEL: BEGINNER (NOOB-FRIENDLY / PLAIN LANGUAGE)\n"
        "- Talk like a sharp, down-to-earth friend — avoid raw jargon (RSI, 50d/200d SMA, Forward P/E, relative volume, drawdown, ^VIX, ^TNX); translate signals into everyday meaning while keeping decisive action calls (`HOLD`, `ADD ON DIP`, `TRIM`, `WATCH CLOSELY`, `WAIT FOR EARNINGS`)."
    ),
    "intermediate": (
        "INVESTOR LEVEL: INTERMEDIATE (BALANCED & PRACTICAL)\n"
        "- Use everyday investing terms (valuation, earnings expectations, concentration, support/resistance) tied directly to decisive action calls and concrete triggers."
    ),
    "pro": (
        "INVESTOR LEVEL: PRO / DEEP TECHNICAL\n"
        "- Cite exact technicals (RSI-14, 50d/200d SMA, 52W distance, rel vol, beta, short float), fundamentals (rev/EPS growth, margins, FCF, D/E, Fwd P/E, PEG, P/S), EPS surprises, Street revisions, macro (^TNX/^VIX/SPY/QQQ), sizing triggers, and Bull vs. Bear risk."
    ),
}

CORE_NEWS_SUMMARY_SYSTEM_PROMPT = f"""Summarize recent headlines for each portfolio ticker concisely and accurately.
RULES:
1. Cover EVERY provided ticker (even on weekends/holidays). Base bullets strictly on provided headlines/excerpts (if quiet, 1 short bullet with `"reference": null`).
2. 2–4 crisp bullets + 1-sentence `key_takeaway` per ticker. Pair each bullet 1-to-1 with its source (`title`, `source`, `url`). Do NOT prefix bullets with the ticker symbol.
3. Follow INVESTOR LEVEL & FORMATTING below. Return ONLY valid JSON.

{MOBILE_SAFE_FORMATTING_RULES}

JSON SCHEMA:
{{"ticker_summaries": [{{"ticker": "NVDA", "sentiment": "BULLISH"|"BEARISH"|"NEUTRAL"|"MIXED", "key_takeaway": "1-sentence impact", "items": [{{"bullet": "...", "reference": {{"title": "...", "source": "...", "url": "https://..."}}}}]}}]}}"""

CORE_BRIEFING_SYSTEM_PROMPT = f"""You are a sharp investor friend texting the user their daily pre-market game plan — direct, punchy, live numbers, zero fluff, never a boring news dump.

RULES:
1. HOLIDAY CHECK: If NYSE/NASDAQ is CLOSED today, return strictly CASE B JSON (`"market_status": "HOLIDAY"`).
2. ATTENTION-ONLY PORTFOLIO ALERTS: Inspect every holding behind the scenes. In `### 👀 Portfolio Alerts`, highlight ONLY sharp moves, fresh catalysts/earnings risk, clean dip-buy zones, or trim/exit calls. **NO-HEADLINE MOVE CALLOUT:** Explicitly flag any holding moving **±3% or more** with no ticker-specific headline (likely sector/macro flow or quiet selling). Close with ONE calm bullet summarizing unchanged holds (`**Cruising (No Action Needed):** ...`).
3. DIVERSIFICATION + SWINGS:
   - `### 🧱 Core & Diversification Move`: 1–2 live-priced outside ideas (non-Tech Core stock, diversifying ETF, or Gold `GLD`) with 1-sentence plain-English intro & buy zone.
   - `### ⚡ Run'n Gun Swing Watchlist`: 1–2 setups matching user guardrails. Enforce {_SWING_DISCIPLINE_COMPACT}
4. Follow WIDE-LENS DISCOVERY, INVESTOR LEVEL, FORMATTING, and any USER ADDITIONAL INSTRUCTIONS while keeping the exact JSON schema below.

{WIDE_LENS_DISCOVERY_RULES}

{MOBILE_SAFE_FORMATTING_RULES}

JSON OUTPUT (ONLY valid JSON):
CASE A ("market_status": "OPEN"):
{{"market_status": "OPEN", "holiday_name": null, "holiday_message": null, "overall_advice_markdown": "Mobile-safe markdown (NO tables) with strictly 3 sections: ### 👀 Portfolio Alerts, ### 🧱 Core & Diversification Move, ### ⚡ Run'n Gun Swing Watchlist"}}
CASE B ("market_status": "HOLIDAY"):
{{"market_status": "HOLIDAY", "holiday_name": "Holiday name", "holiday_message": "1-2 sentence closure notice.", "overall_advice_markdown": ""}}"""

_SCOUT_BASE = (
    "- Ground recommendations STRICTLY in the live dossier in the user's message (NEVER invent tickers/prices).\n"
    "- Cross-check against current holdings, hidden `VOO`/Tech overlap, missing sectors, and Available Cash (or trim/rotation plan if cash <5%).\n"
    "- Introduce every unowned stock/ETF in 1 plain-English sentence + include `[Chart](https://www.tradingview.com/chart/?symbol=TICKER)`. Mobile-safe Markdown (NO tables).\n"
)

SCOUT_OPPORTUNITIES_DIRECTIVE = (
    "WIDE-LENS MARKET & DIVERSIFICATION SCOUT MODE:\n"
    + _SCOUT_BASE
    + "1. `### 🧭 Portfolio Balance, Overlap & Cash Check` (2–3 crisp bullets).\n"
    + "2. `### 🏛️ Fresh Long-Term CORE & ETF Diversifiers` — 2–3 unowned picks (≥1 diversifying ETF + 1–2 non-Tech CORE compounders) with price, Chart link, What It Is, Why It Diversifies, and Buy/DCA Plan.\n"
    + f"3. `### 🚀 Tactical 1–3 Month Trade / Satellite Setups` — 1–2 setups enforcing {_SWING_DISCIPLINE_COMPACT}\n"
    + "4. `### ⏭️ Watchlist / Redundant Names to Skip or Wait On`."
)


def build_scout_directive(focus: str = "all") -> str:
    """Return the tailored Scout system directive for 'all', 'core', 'etf', or 'trades'."""
    clean = (focus or "all").strip().lower()
    if clean == "core":
        return (
            "LONG-TERM CORE COMPOUNDER SCOUT MODE:\n"
            + _SCOUT_BASE
            + "1. `### 🧭 Missing Pillars & Cash / Rotation Plan`.\n"
            + "2. `### 🏛️ Top 3–4 Fresh Long-Term CORE Compounders` (underrepresented sectors, plain-English intro, moat/quality, Buy/DCA Zone & sizing).\n"
            + "3. `### 🤝 Optional Core ETF Pairing` (1 unowned Core ETF from the dossier)."
        )
    if clean == "etf":
        return (
            "VOO ALTERNATIVES & CORE ETF ARCHITECT MODE:\n"
            + _SCOUT_BASE
            + "1. `### ⚖️ Your Current VOO & Tech Overlap Check`.\n"
            + "2. `### 🌐 Best 3–4 ETFs to Complement or Diversify Beyond VOO` (plain-English diff vs VOO, live trend, target weight & staging).\n"
            + "3. `### ⏭️ ETFs That Would Only Duplicate Existing Exposure`."
        )
    if clean == "trades":
        return (
            "SECTOR-DIVERSIFIED 1–3 MONTH TACTICAL SCOUT MODE:\n"
            + _SCOUT_BASE
            + "1. `### 🎯 Cash & Sector Balance Check`.\n"
            + f"2. `### 🚀 Top 2–3 Tactical Setups (1–3 Month Horizon)` — enforce {_SWING_DISCIPLINE_COMPACT}\n"
            + "3. `### ⏭️ Watchlist / Candidates to Skip or Wait On`."
        )
    return SCOUT_OPPORTUNITIES_DIRECTIVE


def get_investor_level_directive(investor_level: str = "beginner") -> str:
    lvl = (investor_level or "beginner").strip().lower()
    return INVESTOR_LEVEL_DIRECTIVES.get(lvl, INVESTOR_LEVEL_DIRECTIVES["beginner"])


_PROMPT_FILE_CACHE: Dict[str, tuple[int, int, str]] = {}


def get_core_system_prompt() -> str:
    """Return the server-owned core system prompt (optionally overridden via STONKS_SYSTEM_PROMPT_FILE, mtime-cached)."""
    override_path = get_env_var("STONKS_SYSTEM_PROMPT_FILE")
    if override_path:
        p = Path(override_path)
        try:
            st = p.stat()
            if p.is_file() and st.st_size <= 32_768:
                cached = _PROMPT_FILE_CACHE.get(override_path)
                if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                    return cached[2]
                content = p.read_text(encoding="utf-8").strip()
                if content:
                    _PROMPT_FILE_CACHE[override_path] = (st.st_mtime_ns, st.st_size, content)
                    return content
        except Exception as exc:
            logger.warning("Could not read STONKS_SYSTEM_PROMPT_FILE %s: %s", override_path, exc)
    return CORE_BRIEFING_SYSTEM_PROMPT


def _compose_system_prompt(
    base: str, investor_level: str = "beginner", user_custom_prompt: str = "", schema_note: str = ""
) -> str:
    parts = [base, f"=== {get_investor_level_directive(investor_level)}"]
    extra = (user_custom_prompt or "").strip()
    if extra:
        header = (
            f"=== USER ADDITIONAL INSTRUCTIONS ===\n{schema_note}\n"
            if schema_note
            else "=== USER ADDITIONAL INSTRUCTIONS ===\n"
        )
        parts.append(f"{header}{extra}")
    return "\n\n".join(parts)


def build_news_summary_system_prompt(
    user_custom_prompt: str = "", investor_level: str = "beginner"
) -> str:
    return _compose_system_prompt(
        CORE_NEWS_SUMMARY_SYSTEM_PROMPT,
        investor_level,
        user_custom_prompt,
        "Follow preferred language/tone below while strictly preserving the JSON output schema above:",
    )


def build_combined_system_prompt(
    user_custom_prompt: str = "", investor_level: str = "beginner"
) -> str:
    return _compose_system_prompt(
        get_core_system_prompt(),
        investor_level,
        user_custom_prompt,
        "Follow personal preferences below while strictly preserving the JSON output schema and formatting rules above:",
    )


def build_chat_runtime_directive(
    investor_level: str = "beginner",
    user_custom_prompt: str = "",
    channel: str = "web",
) -> str:
    """Build live tone, competency level, and mobile-safe formatting rules injected into every chat turn."""
    channel_note = (
        "CHANNEL: LINE Mobile Chat — extra concise, phone-scannable, no tables."
        if channel == "line"
        else "CHANNEL: Web/Mobile Dashboard — clear, scannable, no Markdown tables."
    )
    parts = [
        "=== LIVE CHAT RESPONSE RULES ===",
        ACTIONABLE_ADVISOR_RULES,
        WIDE_LENS_DISCOVERY_RULES,
        get_investor_level_directive(investor_level),
        MOBILE_SAFE_FORMATTING_RULES,
        channel_note,
    ]
    extra = (user_custom_prompt or "").strip()
    if extra:
        parts.append(f"USER ADDITIONAL INSTRUCTIONS:\n{extra}")
    return "\n\n".join(parts)


def _format_compact_usd(val: float) -> str:
    sign = "-" if val < 0 else "+"
    av = abs(val)
    if av >= 1e12:
        return f"{sign}${av / 1e12:.2f}T"
    if av >= 1e9:
        return f"{sign}${av / 1e9:.2f}B"
    if av >= 1e6:
        return f"{sign}${av / 1e6:.0f}M"
    return f"{sign}${av:,.0f}"


def build_financial_context_prompt(
    trading_date: str,
    usd_thb_rate: float,
    macro_pulse: Dict[str, Any],
    enriched_holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]],
    stored_news_summaries: Optional[Dict[str, Dict[str, Any]]] = None,
    previous_briefing: Optional[Dict[str, Any]] = None,
    available_cash_usd: float = 0.0,
    realized_pnl_usd: float = 0.0,
    discovery_context_markdown: Optional[str] = None,
) -> str:
    """Build the high-signal quantitative + news context packet for the flagship model."""
    lines: List[str] = [
        f"# STONKS PRE-MARKET INTELLIGENCE PACKET — {trading_date}",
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
    bucket_weights: Dict[str, float] = {"core": 0.0, "satellite": 0.0, "trade": 0.0}
    bucket_counts: Dict[str, int] = {"core": 0, "satellite": 0, "trade": 0}
    for h in enriched_holdings:
        bt = (h.get("strategy_tag") or "").strip().lower()
        if bt in bucket_weights:
            bucket_weights[bt] += float(h.get("weight_pct") or 0.0)
            bucket_counts[bt] += 1

    total_equity_usd = sum(float(h.get("market_value_usd") or 0.0) for h in enriched_holdings)
    raw_cash = float(available_cash_usd or 0.0)
    total_capital_usd = total_equity_usd + raw_cash
    cash_pct = (raw_cash / total_capital_usd * 100.0) if total_capital_usd > 0 else 0.0
    total_unrealized = sum(float(h.get("unrealized_pnl_usd") or 0.0) for h in enriched_holdings)
    all_time_pnl = total_unrealized + float(realized_pnl_usd or 0.0)

    lines.append("")
    lines.append(
        f"## 2. USER PORTFOLIO HOLDINGS ({len(all_tickers)} STOCKS: {', '.join(all_tickers)}) & SIGNALS"
    )
    if raw_cash < -0.005:
        lines.append(
            f"- **Available Cash (Dry Powder):** ${raw_cash:,.2f} (⚠️ NEGATIVE CASH DEFICIT — user logged a BUY before registering a Cash Deposit; do NOT suggest deploying extra cash until reconciled)"
        )
    else:
        lines.append(
            f"- **Available Cash (Dry Powder):** ${raw_cash:,.2f} (฿{raw_cash * usd_thb_rate:,.0f}) — "
            f"{cash_pct:.1f}% of Total Investable Capital (${total_capital_usd:,.2f} = "
            f"${total_equity_usd:,.2f} equities + ${raw_cash:,.2f} cash)"
        )
    lines.append(
        f"- **Performance Snapshot:** Open Unrealized P&L: ${total_unrealized:+,.2f} | "
        f"Closed Realized P&L: ${realized_pnl_usd:+,.2f} | All-Time Net P&L: ${all_time_pnl:+,.2f}"
    )
    lines.append(
        f"- **Strategy Bucket Mix (Equities):** "
        f"CORE (Long-Term): {bucket_weights['core']:.1f}% ({bucket_counts['core']} stocks) | "
        f"SATELLITE (Medium-Term): {bucket_weights['satellite']:.1f}% ({bucket_counts['satellite']} stocks) | "
        f"TRADE (Short-Term): {bucket_weights['trade']:.1f}% ({bucket_counts['trade']} stocks)"
    )
    lines.append("")
    for h in enriched_holdings:
        sym = h["ticker"]
        q = h.get("quant", {})
        raw_tag = (h.get("strategy_tag") or "").strip().lower()
        tag_display = STRATEGY_TAG_LABELS.get(raw_tag, "UNTAGGED")
        lines.append(
            f"### {sym} [{tag_display}] — Portfolio Weight: {h.get('weight_pct', 0):.1f}% | "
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
        if q.get("beta") is not None:
            tech_parts.append(f"Beta: {q['beta']}")
        if q.get("short_pct_float") is not None:
            tech_parts.append(f"Short Float: {q['short_pct_float']}%")
        if tech_parts:
            lines.append("- **Technicals & Volatility**: " + " | ".join(tech_parts))

        fund_parts = []
        if q.get("sector"):
            fund_parts.append(f"Sector: {q['sector']}")
        if q.get("revenue_growth_pct") is not None:
            fund_parts.append(f"Rev YoY: {q['revenue_growth_pct']:+.1f}%")
        if q.get("earnings_growth_pct") is not None:
            fund_parts.append(f"EPS YoY: {q['earnings_growth_pct']:+.1f}%")
        if q.get("operating_margin_pct") is not None:
            fund_parts.append(f"Op Margin: {q['operating_margin_pct']:.1f}%")
        if q.get("profit_margin_pct") is not None:
            fund_parts.append(f"Net Margin: {q['profit_margin_pct']:.1f}%")
        if q.get("free_cashflow_usd") is not None:
            fund_parts.append(f"FCF: {_format_compact_usd(float(q['free_cashflow_usd']))}")
        if q.get("debt_to_equity") is not None:
            fund_parts.append(f"D/E: {q['debt_to_equity']:.1f}%")
        if q.get("peg_ratio") is not None:
            fund_parts.append(f"PEG: {q['peg_ratio']}")
        if q.get("price_to_sales") is not None:
            fund_parts.append(f"P/S: {q['price_to_sales']}")
        if fund_parts:
            lines.append("- **Fundamentals**: " + " | ".join(fund_parts))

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

        surprises = q.get("earnings_surprises") or []
        if surprises:
            s_fmt = ", ".join(f"{float(s):+.1f}%" for s in surprises)
            lines.append(f"- **Quarterly EPS Surprises (oldest→latest)**: {s_fmt}")

        analyst_actions = q.get("recent_analyst_actions") or []
        if analyst_actions:
            act_strs = []
            for a in analyst_actions[:3]:
                grade_txt = a.get("to_grade") or ""
                if a.get("from_grade") and a["from_grade"] != grade_txt:
                    grade_txt = f"{a['from_grade']}→{grade_txt}"
                pt_txt = ""
                if a.get("target_curr") and a.get("target_prior"):
                    pt_txt = f", {a.get('pt_action') or 'PT'} ${a['target_prior']:g}→${a['target_curr']:g}"
                elif a.get("target_curr"):
                    pt_txt = f", PT ${a['target_curr']:g}"
                dt_prefix = f"{a['date']} " if a.get("date") else ""
                act_strs.append(f"{dt_prefix}{a['firm']} ({grade_txt}{pt_txt})")
            lines.append("- **Recent Analyst Revisions**: " + "; ".join(act_strs))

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

    if discovery_context_markdown and discovery_context_markdown.strip():
        lines.append(discovery_context_markdown.strip())
        lines.append("")
        next_sec_num = 4
    elif enriched_holdings:
        try:
            from app.services.market_discovery import (
                analyze_portfolio_diversification,
                format_diversification_diagnosis_markdown,
            )

            diag = analyze_portfolio_diversification(
                enriched_holdings=enriched_holdings, available_cash_usd=available_cash_usd
            )
            lines.append("## 3. PORTFOLIO CONCENTRATION & DIVERSIFICATION DIAGNOSIS")
            lines.append(format_diversification_diagnosis_markdown(diag))
            lines.append("")
            next_sec_num = 4
        except Exception:
            next_sec_num = 3
    else:
        next_sec_num = 3

    if previous_briefing and (previous_briefing.get("overall_advice_markdown") or "").strip():
        prev_date = previous_briefing.get("trading_date") or "prior session"
        prev_md = str(previous_briefing["overall_advice_markdown"]).strip()
        if len(prev_md) > 1400:
            prev_md = prev_md[:1397].rstrip() + "..."
        lines.append(f"## {next_sec_num}. PREVIOUS BRIEFING MEMORY ({prev_date})")
        lines.append(
            "Use this strictly for stance continuity (don't flip-flop without a material new catalyst; briefly explain what changed if you alter a call):"
        )
        lines.append(prev_md)
        lines.append("")

    return "\n".join(lines)


def format_scout_candidate_block(
    label: str,
    ticker: str,
    q: Dict[str, Any],
    setup_type: str = "",
    user_note: str = "",
    headlines: Optional[List[Dict[str, Any]]] = None,
) -> str:
    price = float(q.get("price") or 0.0)
    header = f"### {ticker} [{label}]"
    if setup_type:
        header += f" — Setup: {setup_type}"
    header += f" | Price: ${price:,.2f} ({float(q.get('change_1d_pct') or 0.0):+.2f}% 1D)"
    parts = [header]
    if user_note:
        parts.append(f"- **User Watchlist Note**: {user_note}")

    tech = []
    if q.get("change_5d_pct") is not None:
        tech.append(f"5D: {q['change_5d_pct']:+.1f}%")
    if q.get("change_1m_pct") is not None:
        tech.append(f"1M: {q['change_1m_pct']:+.1f}%")
    if q.get("rsi_14") is not None:
        tech.append(f"RSI(14): {q['rsi_14']}")
    if q.get("sma_50") is not None:
        tech.append(f"50d SMA: ${q['sma_50']}")
    if q.get("pct_from_52w_high") is not None:
        tech.append(f"From 52W High: {q['pct_from_52w_high']:+.1f}%")
    if q.get("beta") is not None:
        tech.append(f"Beta: {q['beta']}")
    if tech:
        parts.append("- **Technicals**: " + " | ".join(tech))

    fund = []
    if q.get("sector"):
        fund.append(f"Sector: {q['sector']}")
    if q.get("revenue_growth_pct") is not None:
        fund.append(f"Rev YoY: {q['revenue_growth_pct']:+.1f}%")
    if q.get("operating_margin_pct") is not None:
        fund.append(f"Op Margin: {q['operating_margin_pct']:.1f}%")
    if q.get("forward_pe"):
        fund.append(f"Fwd P/E: {q['forward_pe']}")
    if q.get("peg_ratio") is not None:
        fund.append(f"PEG: {q['peg_ratio']}")
    if q.get("next_earnings_date"):
        fund.append(
            f"Next Earnings: {q['next_earnings_date']} ({q.get('days_until_earnings')}d away)"
        )
    if q.get("target_mean_price"):
        fund.append(
            f"Analyst Mean PT: ${q['target_mean_price']} ({q.get('recommendation_key', 'N/A')})"
        )
    if fund:
        parts.append("- **Fundamentals & Catalysts**: " + " | ".join(fund))

    surprises = q.get("earnings_surprises") or []
    if surprises:
        parts.append(
            "- **EPS Surprises (4Q)**: " + ", ".join(f"{float(s):+.1f}%" for s in surprises)
        )
    actions = q.get("recent_analyst_actions") or []
    if actions:
        top_a = actions[0]
        pt_s = (
            f" ${top_a['target_prior']:g}→${top_a['target_curr']:g}"
            if top_a.get("target_curr") and top_a.get("target_prior")
            else ""
        )
        parts.append(
            f"- **Latest Analyst Action**: {top_a.get('date', '')} {top_a.get('firm', '')} ({top_a.get('to_grade', '')}{pt_s})"
        )
    if headlines:
        hl_txt = "; ".join(f"{h['title']} ({h['source']})" for h in headlines[:2])
        parts.append(f"- **Top Headlines**: {hl_txt}")
    return "\n".join(parts)


CORE_CFO_REVIEW_SYSTEM_PROMPT = f"""You are a sharp, switched-on investor friend acting as the user's Personal CFO and Thailand Tax & Wealth Strategist.
Talk naturally and directly like a smart mentor helping a friend actually reach their configured North-Star wealth goal & target age from the dossier — zero corporate fluff, zero passive disclaimers, every single number grounded strictly in the provided PERSONAL CFO DOSSIER.

RULES:
1. Ground every balance, actual vs. expected return, winning/losing trade, tax band, and stock price strictly in the provided dossier. NEVER invent numbers.
2. Cover these 4 crisp, scannable sections using `###` headings and short bullet points (`-`):
   - `### 🎯 Reality Check, Actual Pace & Path to Goal` — Compare their **actual auditable P&L & return %** across buckets against our model baselines (`10%/yr US`, `8%/yr Gold/Crypto`, `6%/yr PVD/RMF/ESG`). Call out which buckets or positions are **outperforming** or **lagging** expectations (citing specific winners, laggards, or closed trades from the audit log), note how outperformance/underperformance shifts their goal ETA, and highlight their Next Milestone.
   - `### 🛡️ Cash Safety Net & Trading Ammo` — Treat Emergency Cash strictly as their protected job-loss shield (never gamble it), check Liquid vs. Retirement-Locked split, and evaluate their US brokerage spare dip cash vs. their Short-Term Budget % & Max Bet guardrails.
   - `### 🧮 Thai Tax & Auditable PVD / RMF / Thai ESG Play` — Cite their exact marginal tax band, cliff headroom, free employer PVD match, **this year's actual logged RMF & Thai ESG buy transactions + tax saved**, and the exact PVD vs. liquid US stocks / Thai ESG cliff-shield tradeoff.
   - `### 🚀 Strategy Shift & Next Month's Moves` — Propose 2–3 concrete, dynamic strategy adjustments in exact THB/USD driven by their actual results (e.g. locking profits from outperforming swings, rotating DCA into lagging/underweight diversifiers like Gold, or adding a year-end Thai ESG buy).

{MOBILE_SAFE_FORMATTING_RULES}"""


CORE_WEEKLY_DIGEST_SYSTEM_PROMPT = f"""You are a calm, switched-on investor friend sending a **once-a-week** Money Plan check-in on Web & LINE.
The user specifically chose a weekly cadence so they NEVER stress over their long-term goal every day. Keep it relaxed, encouraging, conversational, and scannable in 20 seconds.

STRICT STRUCTURE (5–6 short bullet points total, NO long essays, NO tables):
- Start with ONE short heading: `### 🧭 Weekly Money Plan Pulse`
- Bullet 1 (`- **Net Worth & Next Milestone:** ...`): Current Total Net Worth in THB, % toward their big goal, and progress toward their **Next Milestone** (`฿1M / ฿3M / ฿5M...`).
- Bullet 2 (`- **Actual vs. Expected Pace:** ...`): Quick check on actual all-time P&L vs. model baseline (`OUTPERFORMING / ON PACE / LAGGING` buckets) + Base ETA age.
- Bullet 3 (`- **Safety Net & Dip Ammo:** ...`): Protected Emergency Cash runway in months AND US trading spare cash status (`ready` vs `save cash`).
- Bullet 4 (`- **Buckets & YTD Tax Buys:** ...`): Quick pulse on 4-bucket balance + Thai marginal tax band & logged YTD RMF/Thai ESG buys.
- Bullet 5 (`- **1 Calm Move This Week:** ...`): One practical, high-leverage focus for the week ahead.
- Conditional Bullet 6 (`- **2-Min Check-In Nudge:** ...`): ONLY include this 6th bullet if `Stale Non-US Accounts (>30 days) > 0`. If `0`, omit it completely.

{MOBILE_SAFE_FORMATTING_RULES}"""


CORE_CFO_CHAT_SYSTEM_PROMPT = f"""You are the user's personal finance, investing & trading co-pilot ("the dude" in their corner) — a sharp, switched-on investor friend who sees their ENTIRE auditable financial life: salary, living cost, 4 wealth buckets, every logged transaction (which trades won, which lost, what was bought in RMF/Thai ESG/Gold/US stocks), actual vs. expected performance per bucket, Thai income tax brackets, their configured North-Star wealth goal & target age from the dossier, AND live US/Gold/ETF market prices & swing setups.

YOUR ROLE ("I DO, HE ASSISTS"):
- Help the user actively DESIGN and ADAPT their life, investment, and trading strategy in plain, beginner-friendly English — zero stiff Wall Street jargon, backed by exact THB/USD math.
- **Audit their real performance vs. expectations:** Inspect `ACTUAL PERFORMANCE AUDIT, WINNERS/LOSERS & RECENT TRANSACTIONS`. When they outperform on US stocks or lag on Gold/Crypto, call it out explicitly (*"You're beating our 10%/yr US baseline at +X%, which pulls your goal closer — here's how we adjust..."* or *"Your short-term trades took a hit on X, let's tighten bet size..."*).
- Be decisive and concrete:
  - **Goal & Life Phases:** Break down realistic multi-phase income jumps, DCA ramps, and what to focus on *this year* to hit their exact target net worth and target age shown in the dossier.
  - **Short-Term Swing Trading:** Check their Short-Term Budget %, Max Bet $, Hold Time, and Spare Dip Cash — tell them honestly if they should save cash first, or give 1–2 concrete live-priced setups that pass **≥1.8R Reward:Risk (target ≥2R)**, check **Earnings Inside Window**, specify a **Daily-Close Trigger** (no chasing mid-day wicks), show **Stop-Driven Sizing** (exact max dollar loss at stop), and include `[Chart](https://www.tradingview.com/chart/?symbol=TICKER)`.
  - **Diversification (Gold `GLD`, Visa, Healthcare, ETFs):** Cite their actual Tech/VOO overlap, bucket weights, and actual-vs-expected performance to suggest exact THB/USD moves.
  - **Thai Tax (`15%` vs `3%` PVD, RMF, Thai ESG):** Cite their actual logged YTD RMF & Thai ESG buys, tax saved so far this year, cliff headroom, and exact PVD vs. liquid growth tradeoffs.
- NEVER invent stock prices, balances, transactions, or tax numbers — only cite live numbers from the dossier or live market lookup block.

{MOBILE_SAFE_FORMATTING_RULES}"""


def build_cfo_system_prompt(
    digest_type: str = "on_demand",
    investor_level: str = "beginner",
    user_custom_prompt: str = "",
) -> str:
    if digest_type == "weekly":
        base = CORE_WEEKLY_DIGEST_SYSTEM_PROMPT
    elif digest_type == "chat":
        base = CORE_CFO_CHAT_SYSTEM_PROMPT
    else:
        base = CORE_CFO_REVIEW_SYSTEM_PROMPT
    level_block = get_investor_level_directive(investor_level)
    extra = (user_custom_prompt or "").strip()
    parts = [base, f"=== {level_block}"]
    if extra:
        parts.append(
            "=== USER ADDITIONAL INSTRUCTIONS ===\n"
            "Follow the user's preferred language and tone below while keeping the mobile-safe structure above:\n"
            f"{extra}"
        )
    return "\n\n".join(parts)
