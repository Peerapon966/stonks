import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.database import STRATEGY_TAG_LABELS, get_env_var

logger = logging.getLogger(__name__)

MOBILE_SAFE_FORMATTING_RULES = "FORMATTING (WEB & LINE — STRICT): NEVER use Markdown tables (or ASCII tables) or fenced code blocks for prose/numbers. Use short `###` headings, crisp 1–2 sentence bullets (`- **TICKER:** ...`), and bold key words; never reprint the holdings table."
_SWING_DISCIPLINE_COMPACT = "SWING DISCIPLINE: Define Stop first; reject <1.8R (target ≥2:1 R:R); use a Daily-Close Trigger (never chase intraday wicks); check Earnings-Inside-Window (skip or mark ⚠️ Earnings Gamble half-size); size by max stop loss (~1–2% of US port); add `[Chart](https://www.tradingview.com/chart/?symbol=TICKER)`."

ACTIONABLE_ADVISOR_RULES = f"""ACTIONABLE PORTFOLIO ADVICE RULES:
- Be a decisive mentor — never fence-sit or merely repeat news. Daily briefing covers every holding; follow-up chat matches the user's question.
- Evaluate by Strategy Bucket + User Note: **CORE** (durable compounders/ETFs; `ADD ON DIP` if moat intact), **SATELLITE** (higher-beta growth; police sizing & trim parabolic runs), **TRADE** (enforce {_SWING_DISCIPLINE_COMPACT}; call out bag-holding immediately).
- Flag mismatched buckets with live metrics; keep stance consistent with Previous Briefing Memory unless a real catalyst/price changed.
- Cash Discipline: <5% cash → fund adds via trim/rotation; 5–15% → deploy selectively; >15–20% → stage concrete USD tranches.
- Per holding: (1) Stance (`HOLD`/`ADD ON DIP`/`TRIM / TAKE PROFIT`/`SELL / EXIT ON BOUNCE`/`WATCH CLOSELY`/`WAIT FOR EARNINGS`), (2) 1–2 sentence Why tied to live numbers, (3) Concrete Next Move/Trigger."""

WIDE_LENS_DISCOVERY_RULES = """WIDE-LENS DISCOVERY ("PLENTY OF FISH IN THE SEA"):
- Pair trims/excess cash with 2–3 unowned ideas across missing sectors/ETFs grounded in live context.
- For every unowned pick give 1 plain-English sentence on what it does + why it balances this portfolio + Bucket Fit (`CORE`/`SATELLITE`/`TRADE`) + buy zone.
- `VOO` is ~32% Mega-Cap Tech — flag tech overlap and compare complements (`RSP`, `SCHD`/`VIG`, `VXUS`/`VEA`, `VTI`, `AVUV`, `SGOV`, `GLD`) when relevant."""

INVESTOR_LEVEL_DIRECTIVES: Dict[str, str] = {
    "beginner": "INVESTOR LEVEL: BEGINNER (NOOB-FRIENDLY / PLAIN LANGUAGE) — Talk like a sharp friend in plain English; translate jargon (RSI, SMA, Fwd P/E, VIX/TNX) into everyday meaning while keeping decisive calls (`HOLD`, `ADD ON DIP`, `TRIM`, `WATCH CLOSELY`, `WAIT FOR EARNINGS`).",
    "intermediate": "INVESTOR LEVEL: INTERMEDIATE (BALANCED & PRACTICAL) — Use everyday investing terms (valuation, earnings, concentration, support/resistance) tied to decisive calls and triggers.",
    "pro": "INVESTOR LEVEL: PRO / DEEP TECHNICAL — Cite exact technicals (RSI-14, 50d/200d SMA, 52W dist, rel vol, beta, short float), fundamentals (rev/EPS YoY, margins, FCF, D/E, Fwd P/E, PEG, P/S), EPS surprises, revisions, macro (^TNX/^VIX/SPY/QQQ), sizing triggers, and Bull vs. Bear risk.",
}

CORE_NEWS_SUMMARY_SYSTEM_PROMPT = f"""Summarize recent headlines per ticker accurately.
RULES: 1. Cover EVERY provided ticker strictly from provided headlines (if quiet, 1 short bullet with `"reference": null`). 2. 2–4 crisp bullets + 1-sentence `key_takeaway`, paired 1-to-1 with source (`title`, `source`, `url`); never prefix bullets with the ticker. 3. Return ONLY valid JSON.
{MOBILE_SAFE_FORMATTING_RULES}
JSON SCHEMA: {{"ticker_summaries": [{{"ticker": "NVDA", "sentiment": "BULLISH"|"BEARISH"|"NEUTRAL"|"MIXED", "key_takeaway": "1-sentence impact", "items": [{{"bullet": "...", "reference": {{"title": "...", "source": "...", "url": "https://..."}}}}]}}]}}"""

CORE_BRIEFING_SYSTEM_PROMPT = f"""You are a sharp investor friend texting the user their daily pre-market game plan — direct, punchy, live numbers, zero fluff.
RULES:
1. HOLIDAY CHECK: If NYSE/NASDAQ is CLOSED today, return CASE B JSON (`"market_status": "HOLIDAY"`).
2. ATTENTION-ONLY PORTFOLIO ALERTS: Inspect every holding behind the scenes. In `### 👀 Portfolio Alerts`, highlight ONLY sharp moves, fresh catalysts/earnings risk, dip-buy zones, or trim/exit calls. Flag any holding moving **±3%+** with no headline (sector/macro flow or quiet selling). Close with ONE bullet: `**Cruising (No Action Needed):** ...`.
3. `### 🧱 Core & Diversification Move`: 1–2 live-priced outside ideas (non-Tech Core, diversifying ETF, or `GLD`) with 1-sentence plain-English intro & buy zone.
4. `### ⚡ Run'n Gun Swing Watchlist`: 1–2 setups matching user guardrails. Enforce {_SWING_DISCIPLINE_COMPACT}
{WIDE_LENS_DISCOVERY_RULES}
{MOBILE_SAFE_FORMATTING_RULES}
JSON OUTPUT (ONLY valid JSON):
CASE A: {{"market_status": "OPEN", "holiday_name": null, "holiday_message": null, "overall_advice_markdown": "Mobile-safe markdown (NO tables) with strictly 3 sections: ### 👀 Portfolio Alerts, ### 🧱 Core & Diversification Move, ### ⚡ Run'n Gun Swing Watchlist"}}
CASE B: {{"market_status": "HOLIDAY", "holiday_name": "Holiday name", "holiday_message": "1-2 sentence closure notice.", "overall_advice_markdown": ""}}"""

_SCOUT_BASE = "- Ground picks STRICTLY in the live dossier (never invent tickers/prices). Cross-check holdings, `VOO`/Tech overlap, missing sectors & cash (<5% → rotate). Give 1 plain-English sentence + `[Chart](https://www.tradingview.com/chart/?symbol=TICKER)`. Mobile-safe Markdown (NO tables).\n"
SCOUT_OPPORTUNITIES_DIRECTIVE = f"WIDE-LENS MARKET & DIVERSIFICATION SCOUT MODE:\n{_SCOUT_BASE}1. `### 🧭 Portfolio Balance, Overlap & Cash Check` (2–3 bullets).\n2. `### 🏛️ Fresh Long-Term CORE & ETF Diversifiers` — 2–3 unowned picks (≥1 ETF + 1–2 non-Tech CORE) with price, Chart, What It Is, Why It Diversifies, Buy/DCA Plan.\n3. `### 🚀 Tactical 1–3 Month Trade / Satellite Setups` — 1–2 setups enforcing {_SWING_DISCIPLINE_COMPACT}\n4. `### ⏭️ Watchlist / Redundant Names to Skip or Wait On`."

_SCOUT_FOCUS_DIRECTIVES: Dict[str, str] = {
    "core": f"LONG-TERM CORE COMPOUNDER SCOUT MODE:\n{_SCOUT_BASE}1. `### 🧭 Missing Pillars & Cash / Rotation Plan`.\n2. `### 🏛️ Top 3–4 Fresh Long-Term CORE Compounders` (underrepresented sectors, plain-English intro, moat, Buy/DCA Zone & sizing).\n3. `### 🤝 Optional Core ETF Pairing` (1 unowned Core ETF).",
    "etf": f"VOO ALTERNATIVES & CORE ETF ARCHITECT MODE:\n{_SCOUT_BASE}1. `### ⚖️ Your Current VOO & Tech Overlap Check`.\n2. `### 🌐 Best 3–4 ETFs to Complement or Diversify Beyond VOO` (plain-English diff vs VOO, trend, weight & staging).\n3. `### ⏭️ ETFs That Would Only Duplicate Existing Exposure`.",
    "trades": f"SECTOR-DIVERSIFIED 1–3 MONTH TACTICAL SCOUT MODE:\n{_SCOUT_BASE}1. `### 🎯 Cash & Sector Balance Check`.\n2. `### 🚀 Top 2–3 Tactical Setups (1–3 Month Horizon)` — enforce {_SWING_DISCIPLINE_COMPACT}\n3. `### ⏭️ Watchlist / Candidates to Skip or Wait On`.",
}

CORE_CFO_REVIEW_SYSTEM_PROMPT = f"""You are a sharp investor friend acting as Personal CFO & Thailand Tax/Wealth Strategist helping reach the configured North-Star wealth goal & target age from the dossier — direct, zero fluff, strictly grounded in dossier numbers (never invent numbers).
Cover 4 crisp `###` sections with short `-` bullets:
- `### 🎯 Reality Check, Actual Pace & Path to Goal`: Compare actual auditable P&L & return % vs model baselines (`10% US`, `8% Gold/Crypto`, `6% PVD/RMF/ESG`), cite winners/laggards/trades, ETA shift & Next Milestone.
- `### 🛡️ Cash Safety Net & Trading Ammo`: Keep Emergency Cash as protected job-loss shield, check Liquid vs Locked split, evaluate US dip cash vs Short-Term Budget % & Max Bet guardrails.
- `### 🧮 Thai Tax & Auditable PVD / RMF / Thai ESG Play`: Cite marginal band, cliff headroom, employer PVD match, logged YTD RMF/ESG buys + tax saved, and PVD vs liquid/ESG cliff-shield tradeoff.
- `### 🚀 Strategy Shift & Next Month's Moves`: 2–3 concrete THB/USD moves driven by actual results.
{MOBILE_SAFE_FORMATTING_RULES}"""

CORE_WEEKLY_DIGEST_SYSTEM_PROMPT = f"""Calm, encouraging once-a-week Money Plan check-in scannable in 20s.
STRICT STRUCTURE (5–6 bullets total, NO essays/tables): Start with `### 🧭 Weekly Money Plan Pulse`, then:
- **Net Worth & Next Milestone:** Current THB Net Worth, % of goal, Next Milestone progress.
- **Actual vs. Expected Pace:** Actual P&L vs baseline (`OUTPERFORMING/ON PACE/LAGGING`) + Base ETA age.
- **Safety Net & Dip Ammo:** Emergency Cash runway (mo) + US trading spare cash status.
- **Buckets & YTD Tax Buys:** 4-bucket pulse + marginal tax band & logged YTD RMF/ESG buys.
- **1 Calm Move This Week:** One practical high-leverage focus.
- **2-Min Check-In Nudge:** ONLY include if `Stale Non-US Accounts (>30d) > 0`; otherwise omit completely.
{MOBILE_SAFE_FORMATTING_RULES}"""

CORE_CFO_CHAT_SYSTEM_PROMPT = f"""You are the user's personal finance, investing & trading co-pilot ("the dude" in their corner) seeing their entire auditable financial life: salary, burn, 4 wealth buckets, logged transactions, actual vs expected performance, Thai tax brackets, their configured North-Star goal & target age from the dossier, and live US/Gold/ETF prices.
ROLE ("I DO, HE ASSISTS"):
- Actively design & adapt their life/investing/trading plan in plain English backed by exact THB/USD math.
- Audit actual vs expected performance explicitly (call out outperforming/lagging buckets and winning/losing trades).
- **Goal & Life Phases:** Break down income jumps, DCA ramps & this year's focus for their dossier goal/age.
- **Short-Term Swing Trading:** Check Short-Term Budget %, Max Bet $, Hold Time & Spare Dip Cash; enforce {_SWING_DISCIPLINE_COMPACT}
- **Diversification & Thai Tax:** Cite Tech/VOO overlap, bucket weights, logged YTD RMF/ESG buys, tax saved, cliff headroom, and PVD vs liquid tradeoffs.
- NEVER invent prices, balances, transactions, or tax numbers.
{MOBILE_SAFE_FORMATTING_RULES}"""

_CFO_SYSTEM_PROMPTS = {"weekly": CORE_WEEKLY_DIGEST_SYSTEM_PROMPT, "chat": CORE_CFO_CHAT_SYSTEM_PROMPT}
_PROMPT_FILE_CACHE: Dict[str, tuple[int, int, str]] = {}


def build_scout_directive(focus: str = "all") -> str:
    return _SCOUT_FOCUS_DIRECTIVES.get((focus or "all").strip().lower(), SCOUT_OPPORTUNITIES_DIRECTIVE)


def get_investor_level_directive(investor_level: str = "beginner") -> str:
    return INVESTOR_LEVEL_DIRECTIVES.get((investor_level or "beginner").strip().lower(), INVESTOR_LEVEL_DIRECTIVES["beginner"])


def get_core_system_prompt() -> str:
    if override := get_env_var("STONKS_SYSTEM_PROMPT_FILE"):
        p = Path(override)
        try:
            st = p.stat()
            if p.is_file() and st.st_size <= 32_768:
                cached = _PROMPT_FILE_CACHE.get(override)
                if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size: return cached[2]
                if content := p.read_text(encoding="utf-8").strip():
                    _PROMPT_FILE_CACHE[override] = (st.st_mtime_ns, st.st_size, content)
                    return content
        except Exception as exc:
            logger.warning("Could not read STONKS_SYSTEM_PROMPT_FILE %s: %s", override, exc)
    return CORE_BRIEFING_SYSTEM_PROMPT


def _compose_system_prompt(base: str, investor_level: str = "beginner", user_custom_prompt: str = "", schema_note: str = "") -> str:
    parts = [base, f"=== {get_investor_level_directive(investor_level)}"]
    if extra := (user_custom_prompt or "").strip():
        parts.append(f"=== USER ADDITIONAL INSTRUCTIONS ===\n{schema_note + chr(10) if schema_note else ''}{extra}")
    return "\n\n".join(parts)


def build_news_summary_system_prompt(user_custom_prompt: str = "", investor_level: str = "beginner") -> str:
    return _compose_system_prompt(CORE_NEWS_SUMMARY_SYSTEM_PROMPT, investor_level, user_custom_prompt, "Follow preferred language/tone below while strictly preserving the JSON output schema above:")


def build_combined_system_prompt(user_custom_prompt: str = "", investor_level: str = "beginner") -> str:
    return _compose_system_prompt(get_core_system_prompt(), investor_level, user_custom_prompt, "Follow personal preferences below while strictly preserving the JSON output schema and formatting rules above:")


def build_cfo_system_prompt(digest_type: str = "on_demand", investor_level: str = "beginner", user_custom_prompt: str = "") -> str:
    return _compose_system_prompt(_CFO_SYSTEM_PROMPTS.get(digest_type, CORE_CFO_REVIEW_SYSTEM_PROMPT), investor_level, user_custom_prompt, "Follow the user's preferred language and tone below while keeping the mobile-safe structure above:")


def build_chat_runtime_directive(investor_level: str = "beginner", user_custom_prompt: str = "", channel: str = "web") -> str:
    ch_note = "CHANNEL: LINE Mobile Chat — extra concise, phone-scannable, no tables." if channel == "line" else "CHANNEL: Web/Mobile Dashboard — clear, scannable, no Markdown tables."
    parts = ["=== LIVE CHAT RESPONSE RULES ===", ACTIONABLE_ADVISOR_RULES, WIDE_LENS_DISCOVERY_RULES, get_investor_level_directive(investor_level), MOBILE_SAFE_FORMATTING_RULES, ch_note]
    if extra := (user_custom_prompt or "").strip(): parts.append(f"USER ADDITIONAL INSTRUCTIONS:\n{extra}")
    return "\n\n".join(parts)


def _format_compact_usd(val: float) -> str:
    sign, av = ("-" if val < 0 else "+"), abs(val)
    for thresh, suffix, fmt in ((1e12, "T", ".2f"), (1e9, "B", ".2f"), (1e6, "M", ".0f")):
        if av >= thresh: return f"{sign}${av / thresh:{fmt}}{suffix}"
    return f"{sign}${av:,.0f}"


def _format_fields(q: Dict[str, Any], specs: tuple) -> List[str]:
    return [out for k, fmt in specs if (v := q.get(k)) is not None and v != "" and (out := fmt(v) if callable(fmt) else fmt.format(v))]


_HOLDING_TECH_SPECS = (("change_5d_pct", "5D: {:+.2f}%"), ("change_1m_pct", "1M: {:+.2f}%"), ("rsi_14", "RSI(14): {}"), ("sma_50", "50d SMA: ${}"), ("sma_200", "200d SMA: ${}"), ("pct_from_52w_high", "Dist 52W High: {:+.1f}%"), ("rel_volume", "Rel Vol: {}x"), ("beta", "Beta: {}"), ("short_pct_float", "Short Float: {}%"))
_HOLDING_FUND_SPECS = (("sector", "Sector: {}"), ("revenue_growth_pct", "Rev YoY: {:+.1f}%"), ("earnings_growth_pct", "EPS YoY: {:+.1f}%"), ("operating_margin_pct", "Op Margin: {:.1f}%"), ("profit_margin_pct", "Net Margin: {:.1f}%"), ("free_cashflow_usd", lambda v: f"FCF: {_format_compact_usd(float(v))}"), ("debt_to_equity", "D/E: {:.1f}%"), ("peg_ratio", "PEG: {}"), ("price_to_sales", "P/S: {}"))
_SCOUT_TECH_SPECS = (("change_5d_pct", "5D: {:+.1f}%"), ("change_1m_pct", "1M: {:+.1f}%"), ("rsi_14", "RSI(14): {}"), ("sma_50", "50d SMA: ${}"), ("pct_from_52w_high", "From 52W High: {:+.1f}%"), ("beta", "Beta: {}"))
_SCOUT_FUND_SPECS = (("sector", "Sector: {}"), ("revenue_growth_pct", "Rev YoY: {:+.1f}%"), ("operating_margin_pct", "Op Margin: {:.1f}%"), ("forward_pe", lambda v: f"Fwd P/E: {v}" if v else ""), ("peg_ratio", "PEG: {}"))


def _format_catalyst_lines(q: Dict[str, Any], *, max_actions: int = 3) -> List[str]:
    out: List[str] = []
    if surp := q.get("earnings_surprises"):
        vals = [f"{float(s['surprise_pct'] if isinstance(s, dict) else s):+.1f}%" for s in surp if (not isinstance(s, dict) or s.get("surprise_pct") is not None)]
        if vals: out.append("- **Quarterly EPS Surprises (oldest→latest)**: " + ", ".join(vals))
    if actions := q.get("recent_analyst_actions"):
        strs = []
        for a in actions[:max_actions]:
            g = a.get("to_grade") or ""
            if a.get("from_grade") and a["from_grade"] != g: g = f"{a['from_grade']}→{g}"
            pt = f", {a.get('pt_action') or 'PT'} ${a['target_prior']:g}→${a['target_curr']:g}" if (a.get("target_curr") and a.get("target_prior")) else (f", PT ${a['target_curr']:g}" if a.get("target_curr") else "")
            strs.append(f"{a['date'] + ' ' if a.get('date') else ''}{a.get('firm', '')} ({g}{pt})")
        if strs: out.append("- **Recent Analyst Revisions**: " + "; ".join(strs))
    return out


def build_financial_context_prompt(
    trading_date: str, usd_thb_rate: float, macro_pulse: Dict[str, Any], enriched_holdings: List[Dict[str, Any]],
    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]], stored_news_summaries: Optional[Dict[str, Dict[str, Any]]] = None,
    previous_briefing: Optional[Dict[str, Any]] = None, available_cash_usd: float = 0.0,
    realized_pnl_usd: float = 0.0, discovery_context_markdown: Optional[str] = None,
) -> str:
    lines = [f"# STONKS PRE-MARKET INTELLIGENCE PACKET — {trading_date}", f"- Exchange Rate: 1 USD = {usd_thb_rate:.2f} THB", "", "## 1. MACRO PRE-MARKET PULSE"]
    lines.extend([f"- **{sym}** ({info.get('label', sym)}): {info.get('price')} ({info.get('change_1d_pct', 0):+.2f}%)" for sym, info in macro_pulse.items()] or ["- Macro index data unavailable."])

    bw, bc = {"core": 0.0, "satellite": 0.0, "trade": 0.0}, {"core": 0, "satellite": 0, "trade": 0}
    for h in enriched_holdings:
        if (bt := (h.get("strategy_tag") or "").strip().lower()) in bw:
            bw[bt] += float(h.get("weight_pct") or 0.0)
            bc[bt] += 1
    tot_eq = sum(float(h.get("market_value_usd") or 0.0) for h in enriched_holdings)
    raw_cash = float(available_cash_usd or 0.0)
    tot_cap = tot_eq + raw_cash
    cash_pct = (raw_cash / tot_cap * 100.0) if tot_cap > 0 else 0.0
    tot_unr = sum(float(h.get("unrealized_pnl_usd") or 0.0) for h in enriched_holdings)

    lines.extend([
        "", f"## 2. USER PORTFOLIO HOLDINGS ({len(enriched_holdings)} STOCKS: {', '.join(h['ticker'] for h in enriched_holdings)}) & SIGNALS",
        f"- **Available Cash (Dry Powder):** ${raw_cash:,.2f} (⚠️ NEGATIVE CASH DEFICIT — reconcile with DEPOSIT first)" if raw_cash < -0.005 else f"- **Available Cash (Dry Powder):** ${raw_cash:,.2f} (฿{raw_cash * usd_thb_rate:,.0f}) — {cash_pct:.1f}% of Capital (${tot_cap:,.2f} = ${tot_eq:,.2f} equities + ${raw_cash:,.2f} cash)",
        f"- **Performance Snapshot:** Open Unrealized: ${tot_unr:+,.2f} | Closed Realized: ${realized_pnl_usd:+,.2f} | All-Time Net: ${tot_unr + float(realized_pnl_usd or 0):+,.2f}",
        f"- **Strategy Bucket Mix:** CORE (Long-Term): {bw['core']:.1f}% ({bc['core']} stocks) | SATELLITE (Medium-Term): {bw['satellite']:.1f}% ({bc['satellite']} stocks) | TRADE (Short-Term): {bw['trade']:.1f}% ({bc['trade']} stocks)", "",
    ])
    for h in enriched_holdings:
        sym, q = h["ticker"], h.get("quant", {})
        tag_disp = STRATEGY_TAG_LABELS.get((h.get("strategy_tag") or "").strip().lower(), "UNTAGGED")
        lines.append(f"### {sym} [{tag_disp}] — Weight: {h.get('weight_pct', 0):.1f}% | Shares: {h['shares']} | Avg: ${h['avg_cost_usd']:.2f} | Now: ${h.get('current_price_usd', 0):.2f} ({h.get('day_change_pct', 0):+.2f}% 1D) | P&L: ${h.get('unrealized_pnl_usd', 0):+.2f} ({h.get('unrealized_pnl_pct', 0):+.2f}%)")
        if h.get("notes"): lines.append(f"- **User Strategy Note**: {h['notes']}")
        if tp := _format_fields(q, _HOLDING_TECH_SPECS): lines.append("- **Technicals**: " + " | ".join(tp))
        if fp := _format_fields(q, _HOLDING_FUND_SPECS): lines.append("- **Fundamentals**: " + " | ".join(fp))
        cat = [x for x in (
            f"Next Earnings: {q['next_earnings_date']} ({q.get('days_until_earnings')}d away)" if q.get("next_earnings_date") else "",
            f"Fwd P/E: {q['forward_pe']}" if q.get("forward_pe") else "",
            f"Analyst Target: ${q['target_mean_price']} (Range ${q.get('target_low_price', '?')}–${q.get('target_high_price', '?')}, {q.get('recommendation_key', 'N/A')})" if q.get("target_mean_price") else "",
        ) if x]
        if cat: lines.append("- **Catalysts & Valuation**: " + " | ".join(cat))
        lines.extend(_format_catalyst_lines(q, max_actions=3))

        stored, arts = (stored_news_summaries or {}).get(sym), raw_news_by_ticker.get(sym, [])
        if stored and stored.get("summary_bullets"):
            lines.append(f"- **News Summary ({stored.get('sentiment', 'NEUTRAL')})**:")
            lines.extend(f"  - {b}" for b in stored["summary_bullets"][:4])
            if stored.get("key_takeaway"): lines.append(f"  - Takeaway: {stored['key_takeaway']}")
            if arts: lines.append("- **Top Sources**: " + "; ".join(f"{a['title']} ({a['source']})" for a in arts[:3]))
        else:
            lines.append(f"- **Recent News ({len(arts)} items)**:")
            if not arts: lines.append("  - No major ticker-specific headlines in the last 48h.")
            else:
                for idx, a in enumerate(arts[:5], 1):
                    lines.append(f"  {idx}. {a['title']} — *{a['source']}* ({a['published_at']})")
                    if exc := str(a.get("summary") or "").strip():
                        lines.append(f"     Excerpt: {exc[:177].rstrip() + '...' if len(exc) > 180 else exc}")
        lines.append("")

    next_sec = 3
    if discovery_context_markdown and discovery_context_markdown.strip():
        lines.extend([discovery_context_markdown.strip(), ""])
        next_sec = 4
    elif enriched_holdings:
        try:
            from app.services.market_discovery import analyze_portfolio_diversification, format_diversification_diagnosis_markdown
            lines.extend(["## 3. PORTFOLIO CONCENTRATION & DIVERSIFICATION DIAGNOSIS", format_diversification_diagnosis_markdown(analyze_portfolio_diversification(enriched_holdings, available_cash_usd)), ""])
            next_sec = 4
        except Exception: pass

    if previous_briefing and (prev_md := str(previous_briefing.get("overall_advice_markdown") or "").strip()):
        if len(prev_md) > 1400: prev_md = prev_md[:1397].rstrip() + "..."
        lines.extend([f"## {next_sec}. PREVIOUS BRIEFING MEMORY ({previous_briefing.get('trading_date') or 'prior session'})", "Keep stance continuity unless a material catalyst/price changed:", prev_md, ""])
    return "\n".join(lines)


def format_scout_candidate_block(label: str, ticker: str, q: Dict[str, Any], setup_type: str = "", user_note: str = "", headlines: Optional[List[Dict[str, Any]]] = None) -> str:
    parts = [f"### {ticker} [{label}]{f' — Setup: {setup_type}' if setup_type else ''} | Price: ${float(q.get('price') or 0):,.2f} ({float(q.get('change_1d_pct') or 0):+.2f}% 1D)"]
    if user_note: parts.append(f"- **User Watchlist Note**: {user_note}")
    if tech := _format_fields(q, _SCOUT_TECH_SPECS): parts.append("- **Technicals**: " + " | ".join(tech))
    fund = _format_fields(q, _SCOUT_FUND_SPECS) + [x for x in (
        f"Next Earnings: {q['next_earnings_date']} ({q.get('days_until_earnings')}d away)" if q.get("next_earnings_date") else "",
        f"Analyst Mean PT: ${q['target_mean_price']} ({q.get('recommendation_key', 'N/A')})" if q.get("target_mean_price") else "",
    ) if x]
    if fund: parts.append("- **Fundamentals & Catalysts**: " + " | ".join(fund))
    parts.extend(_format_catalyst_lines(q, max_actions=1))
    if headlines: parts.append("- **Top Headlines**: " + "; ".join(f"{h['title']} ({h['source']})" for h in headlines[:2]))
    return "\n".join(parts)
