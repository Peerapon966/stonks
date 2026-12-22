import asyncio, logging, math, re, time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from app.database import get_ledger_performance_stats, list_holdings, list_watchlist
from app.services.ai_prompts import format_scout_candidate_block
from app.services.concurrency import TTLCache
from app.services.market_catalog import (
    BROAD_EQUITY_CATALOG, CASE_SENSITIVE_CATALOG_SYMS, CORE_ETF_CATALOG, DISCOVERY_INTENT_KEYWORDS,
    SCOUT_SCAN_UNIVERSE, SECTOR_BENCHMARK_ETFS, UPPERCASE_ENGLISH_STOPWORDS,
    analyze_portfolio_diversification, format_diversification_diagnosis_markdown, get_ticker_blurb,
)
from app.services.market_data import (
    POPULAR_US_TICKERS, _yahoo_get_json, compute_bar_technicals,
    fetch_news_for_ticker, get_deep_catalysts_for_tickers, get_quotes_for_tickers,
)

logger = logging.getLogger(__name__)
DISCOVERY_CACHE_TTL_SECONDS = 1800
_discovery_cache = TTLCache(DISCOVERY_CACHE_TTL_SECONDS, max_size=2)
_KNOWN_CATALOG_SYMS: frozenset[str] = frozenset(set(CORE_ETF_CATALOG) | set(SECTOR_BENCHMARK_ETFS) | set(BROAD_EQUITY_CATALOG) | {i["symbol"] for i in POPULAR_US_TICKERS})
_DOLLAR_TICKER_RE, _WORD_TICKER_RE, _UPPER_TICKER_RE = re.compile(r"\$([A-Za-z]{1,5}(?:[.\-][A-Za-z])?)\b"), re.compile(r"\b[A-Za-z]{2,5}(?:[.\-][A-Za-z])?\b"), re.compile(r"\b[A-Z]{3,5}(?:[.\-][A-Z])?\b")

_SCOUT_FOCUS_CONFIG: Dict[str, Tuple[str, str, str]] = {
    "all": ("WIDE-LENS MARKET & DIVERSIFICATION SCOUT DOSSIER (NEW LONG-TERM CORE + VOO/ETF ALTERNATIVES + 1–3M SETUPS)", "Recommend a balanced wider-market menu tailored to my cash and concentration gaps: (1) 2–3 unowned Long-Term CORE / VOO-complement ETFs & underrepresented-sector compounders, and (2) 1–2 timely 1–3M Trade/Satellite setups, explaining unfamiliar tickers in plain English.", "Scout wider market (New Long-Term Core, VOO/ETF Diversifiers & 1–3M Setups)"),
    "core": ("LONG-TERM CORE COMPOUNDER & PORTFOLIO DIVERSIFICATION DOSSIER", "Focus on 3–4 durable, unowned Long-Term CORE stocks (plus 1 complementing Core ETF) across missing sectors with plain-English intros, portfolio balance rationale, and buy/DCA zones.", "Scout new Long-Term CORE stocks & portfolio diversifiers"),
    "etf": ("VOO ALTERNATIVES, COMPLEMENTS & CORE ETF DIVERSIFICATION DOSSIER", "Compare my VOO/index & tech exposure against these live Core ETFs (RSP, SCHD, VXUS, VTI, AVUV, VIG, SGOV, GLD) — explain each simply and recommend the top 2–3 ETF building blocks.", "Compare VOO alternatives & diversifying Core ETFs"),
    "trades": ("SECTOR-DIVERSIFIED 1–3 MONTH TACTICAL TRADE & SATELLITE DOSSIER", "Recommend the top 2–3 concrete 1–3M Trade/Satellite setups from my Watchlist and these sector-diversified US scan candidates tailored to my cash and sector balance.", "Scout sector-diversified 1–3 month trade setups"),
}


async def _download_discovery_batch_async(symbols: List[str]) -> Dict[str, Dict[str, Any]]:
    if not symbols: return {}
    out: Dict[str, Dict[str, Any]] = {}
    sem = asyncio.Semaphore(6)
    async def _chunk(chunk: List[str]) -> None:
        async with sem:
            data = await _yahoo_get_json("https://query1.finance.yahoo.com/v8/finance/spark", params={"symbols": ",".join(chunk), "range": "3mo", "interval": "1d"}, timeout=12.0)
            if not data: return
            for sym in chunk:
                if not isinstance(entry := data.get(sym), dict): continue
                closes = [float(x) for x in (entry.get("close") or []) if x is not None and math.isfinite(float(x))]
                if len(closes) < 22 or closes[-1] <= 0: continue
                tech = compute_bar_technicals(closes)
                sma50 = tech.get("sma_50") or round(sum(closes) / len(closes), 2)
                dist50 = tech.get("dist_sma50_pct")
                if dist50 is None and sma50 > 0: dist50 = round(((closes[-1] - sma50) / sma50) * 100.0, 2)
                out[sym] = {
                    "ticker": sym, "price": round(closes[-1], 2), "change_1d_pct": tech.get("change_1d_pct", 0.0),
                    "change_5d_pct": tech.get("change_5d_pct", 0.0), "change_1m_pct": tech.get("change_1m_pct", 0.0),
                    "change_3m_pct": tech.get("change_3m_pct", round(((closes[-1] - closes[0]) / closes[0]) * 100.0, 2) if closes[0] > 0 else 0.0),
                    "sma_50": sma50, "dist_sma50_pct": dist50 or 0.0, "rsi_14": tech.get("rsi_14"), "rel_volume": 1.0,
                }
    await asyncio.gather(*(_chunk(symbols[i:i + 20]) for i in range(0, len(symbols), 20)))
    return out


async def get_cached_discovery_metrics(force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    all_syms = sorted(set(SECTOR_BENCHMARK_ETFS) | set(CORE_ETF_CATALOG) | set(BROAD_EQUITY_CATALOG))
    if fetched := await _discovery_cache.get_or_fetch("batch", lambda: _download_discovery_batch_async(all_syms), force_refresh=force_refresh):
        return fetched
    return _discovery_cache.get("batch", allow_stale=True)[1] or {}


def _classify_swing_setup(m: Dict[str, Any]) -> Tuple[str, float]:
    rsi = m.get("rsi_14")
    if rsi is None or rsi > 74.0: return "", 0.0
    d50, c1m, c3m, rvol = float(m.get("dist_sma50_pct") or 0), float(m.get("change_1m_pct") or 0), float(m.get("change_3m_pct") or 0), float(m.get("rel_volume") or 1.0)
    if d50 < -14.0: return "", 0.0
    if c3m > 2.0 and -7.0 <= d50 <= 3.5 and 30.0 <= rsi <= 52.0: return "PULLBACK TO 50D SMA", round(70.0 + min(c3m, 30.0) * 0.6 + (52.0 - rsi) * 0.8, 1)
    if c1m > 3.0 and 0.5 <= d50 <= 12.0 and 50.0 <= rsi <= 68.0: return "MOMENTUM BREAKOUT", round(65.0 + min(c1m, 25.0) * 0.9 + min(rvol, 2.5) * 6.0, 1)
    if rsi <= 36.0 and d50 >= -12.0: return "OVERSOLD BOUNCE", round(55.0 + (38.0 - rsi) * 1.4, 1)
    return "", 0.0


def _classify_long_hold_entry(m: Dict[str, Any]) -> Tuple[str, float]:
    rsi = m.get("rsi_14")
    if rsi is None or rsi > 73.0: return "", 0.0
    d50, c3m = float(m.get("dist_sma50_pct") or 0), float(m.get("change_3m_pct") or 0)
    if d50 < -18.0: return "", 0.0
    if 28.0 <= rsi <= 46.0 and -12.0 <= d50 <= 2.0: return "QUALITY DIP / ACCUMULATION ZONE", round(78.0 + (48.0 - rsi) * 0.7, 1)
    if 46.0 < rsi <= 60.0 and -4.0 <= d50 <= 6.5: return "STEADY COMPOUNDER NEAR 50D", round(70.0 + min(max(c3m, 0.0), 20.0) * 0.4, 1)
    if 60.0 < rsi <= 70.0 and c3m > 4.0 and d50 <= 10.0: return "HEALTHY UPTREND COMPOUNDER", round(63.0 + min(c3m, 20.0) * 0.3, 1)
    return "FAIR WATCH WINDOW", 56.0


def _pick_sector_diverse_rows(rows: List[Dict[str, Any]], max_picks: int, max_per_pillar: int = 2) -> List[Dict[str, Any]]:
    ordered = sorted(rows, key=lambda x: x["score"], reverse=True)
    picked, syms, pcounts = [], set(), {}
    for cap in ((1, max_per_pillar) if max_per_pillar > 1 else (1,)):
        for r in ordered:
            if len(picked) >= max_picks: return picked
            p = r.get("pillar") or "Other"
            if r["ticker"] not in syms and pcounts.get(p, 0) < cap:
                picked.append(r); syms.add(r["ticker"]); pcounts[p] = pcounts.get(p, 0) + 1
    return picked


async def _scan_catalog_candidates(
    exclude_tickers: List[str], classifier: Callable[[Dict[str, Any]], Tuple[str, float]], max_candidates: int, max_per_pillar: int,
    missing_pillars: Set[str], missing_boost: float, tech_heavy: bool, tech_penalty: float, tech_pillars: Tuple[str, ...],
    required_bucket_fit: Optional[str] = None, force_refresh: bool = False, enrich_deep: bool = True,
) -> List[Dict[str, Any]]:
    excluded = {t.strip().upper() for t in exclude_tickers if t and t.strip()}
    batch = await get_cached_discovery_metrics(force_refresh)
    cands = []
    for sym, meta in BROAD_EQUITY_CATALOG.items():
        if sym in excluded or sym not in batch or (required_bucket_fit and meta.get("bucket_fit") != required_bucket_fit): continue
        stype, score = classifier(batch[sym])
        if not stype: continue
        p = meta["pillar"]
        delta = missing_boost if p in missing_pillars else (-tech_penalty if tech_heavy and p in tech_pillars else 0.0)
        cands.append({**batch[sym], "setup_type": stype, "score": round(score + delta, 1), "pillar": p, "blurb": meta["blurb"], "bucket_fit": required_bucket_fit or meta["bucket_fit"]})
    if not (picked := _pick_sector_diverse_rows(cands, max_candidates, max_per_pillar)): return []
    psyms = [p["ticker"] for p in picked]
    quotes = await get_quotes_for_tickers(psyms, force_refresh=False)
    deep = await get_deep_catalysts_for_tickers(psyms, {s: (quotes.get(s) or {}).get("quote_type") for s in psyms}) if enrich_deep else {}
    return [{**p, "quant": {**(quotes.get(p["ticker"]) or {}), **({"earnings_surprises": (deep.get(p["ticker"]) or {}).get("earnings_surprises") or [], "recent_analyst_actions": (deep.get(p["ticker"]) or {}).get("recent_analyst_actions") or []} if enrich_deep else {})}} for p in picked]


async def scan_trade_opportunities(exclude_tickers: List[str], max_candidates: int = 6, force_refresh: bool = False, missing_pillars: Optional[Set[str]] = None, tech_heavy: bool = False) -> List[Dict[str, Any]]:
    return await _scan_catalog_candidates(exclude_tickers, _classify_swing_setup, max_candidates, 2, missing_pillars or set(), 8.0, tech_heavy, 6.0, ("Technology & Semiconductors",), force_refresh=force_refresh, enrich_deep=True)


async def scan_long_term_core_candidates(exclude_tickers: List[str], diag: Dict[str, Any], max_candidates: int = 5, enrich_deep: bool = False) -> List[Dict[str, Any]]:
    return await _scan_catalog_candidates(exclude_tickers, _classify_long_hold_entry, max_candidates, 1, set(diag.get("missing_pillars") or []), 22.0, float(diag.get("lookthrough_tech_growth_pct") or 0) >= 28.0, 18.0, ("Technology & Semiconductors", "Consumer Cyclical & E-Commerce"), required_bucket_fit="core", enrich_deep=enrich_deep)


def select_core_etf_diversifiers(batch: Dict[str, Dict[str, Any]], held_set: Set[str], diag: Dict[str, Any], max_etfs: int = 6) -> List[Dict[str, Any]]:
    order = ["RSP", "SCHD", "VXUS", "AVUV", "VIG", "VTI", "SGOV", "GLD", "VEA", "VOO", "QQQM"] if (float(diag.get("lookthrough_tech_growth_pct") or 0) >= 28.0 or bool(diag.get("cap_weighted_index_syms"))) else ["VOO", "VTI", "SCHD", "VXUS", "RSP", "AVUV", "QQQM", "SGOV", "GLD"]
    return [{**batch[s], **CORE_ETF_CATALOG[s], "ticker": s} for s in order if s not in held_set and s in CORE_ETF_CATALOG and s in batch][:max_etfs]


def _fmt_etf(r: Dict[str, Any]) -> str:
    rsi = f", RSI {r['rsi_14']}" if r.get("rsi_14") is not None else ""
    return f"- **{r['ticker']}** ({r['role']}) — Price: ${r['price']:,.2f} (1D {r['change_1d_pct']:+.2f}%, 1M {r['change_1m_pct']:+.1f}%, 3M {r['change_3m_pct']:+.1f}%{rsi}): {r['blurb']}"


def _fmt_core(r: Dict[str, Any]) -> str:
    q = r.get("quant") or {}
    ex = [s for s in (f"Fwd P/E {q['forward_pe']}" if q.get("forward_pe") else "", f"Rev YoY {q['revenue_growth_pct']:+.1f}%" if q.get("revenue_growth_pct") is not None else "", f"Op Margin {q['operating_margin_pct']:.1f}%" if q.get("operating_margin_pct") is not None else "") if s]
    rsi = f", RSI {r['rsi_14']}" if r.get("rsi_14") is not None else ""
    return f"- **{r['ticker']}** [{r['pillar']} · {r['setup_type']}] — Price: ${r['price']:,.2f} (1M {r['change_1m_pct']:+.1f}%, 3M {r['change_3m_pct']:+.1f}%{rsi}){' | ' + ' · '.join(ex) if ex else ''} — {r['blurb']}"


async def build_briefing_discovery_context(enriched_holdings: List[Dict[str, Any]], available_cash_usd: float = 0.0, watchlist_tickers: Optional[List[str]] = None) -> str:
    diag = analyze_portfolio_diversification(enriched_holdings, available_cash_usd)
    held_set = {s.upper() for s in diag["held_tickers"]}
    batch = await get_cached_discovery_metrics(False)
    etfs = select_core_etf_diversifiers(batch, held_set, diag, 6)
    cores = await scan_long_term_core_candidates(list(held_set | {t.upper() for t in (watchlist_tickers or []) if t}), diag, 5, False)
    lines = ["## 3. PORTFOLIO DIVERSIFICATION DIAGNOSIS & WIDER MARKET DISCOVERY RADAR", "Use this live radar so you DO NOT tunnel-vision on existing holdings:", "", "### 3A. Concentration, Hidden Overlap & Missing Pillars", format_diversification_diagnosis_markdown(diag)]
    if srows := sorted(((s, SECTOR_BENCHMARK_ETFS[s]["pillar"], batch[s]) for s in SECTOR_BENCHMARK_ETFS if s in batch), key=lambda x: x[2].get("change_1m_pct", 0), reverse=True):
        lines.extend(["", "### 3B. US Sector Rotation Pulse (Ranked by 1M Strength)", "- " + " | ".join(f"`{s}` ({p.split(' ')[0]}): ${m['price']:,.2f} (1D {m['change_1d_pct']:+.2f}%, 1M {m['change_1m_pct']:+.1f}%)" for s, p, m in srows)])
    if etfs: lines.extend(["", "### 3C. Live Core ETFs & `VOO` Alternatives / Diversifiers (Unowned)", *(_fmt_etf(r) for r in etfs)])
    if cores: lines.extend(["", "### 3D. Fresh Non-Overlapping Long-Term `CORE` Compounders Across Missing Sectors", *(_fmt_core(r) for r in cores)])
    lines.append("")
    return "\n".join(lines)


async def build_full_scout_dossier(focus: str = "all", finnhub_key: str = "", port_data: Optional[Dict[str, Any]] = None) -> Tuple[List[str], str, int, int, Dict[str, Any]]:
    t0 = time.monotonic()
    cf = (focus or "all").strip().lower()
    cf = cf if cf in _SCOUT_FOCUS_CONFIG else "all"
    if port_data is None:
        from app.services.pipeline import get_enriched_portfolio
        port_data = await get_enriched_portfolio(False)
    holdings, summary = port_data["holdings"], port_data["summary"]
    cash_usd, cash_pct, tot_eq = float(summary.get("available_cash_usd") or 0), float(summary.get("cash_pct_of_capital") or 0), float(summary.get("total_market_value_usd") or 0)
    diag = analyze_portfolio_diversification(holdings, cash_usd)
    held_syms = diag["held_tickers"]
    held_set = {s.upper() for s in held_syms}
    watchlist = list_watchlist()
    watch_syms, watch_notes = [w["ticker"] for w in watchlist], {w["ticker"].upper(): w.get("notes", "") for w in watchlist}
    inc_w = bool(watch_syms and cf in ("all", "trades", "core"))

    batch = await get_cached_discovery_metrics(False)
    etf_rows = select_core_etf_diversifiers(batch, held_set, diag, 7 if cf == "etf" else 5)
    etf_blocks = [_fmt_etf(r) for r in etf_rows]
    cores = await scan_long_term_core_candidates(held_syms + watch_syms, diag, 6 if cf == "core" else 4, True) if cf in ("all", "core", "etf") else []

    async def _pw():
        if not inc_w: return {}, {}
        wq = await get_quotes_for_tickers(watch_syms, finnhub_key, False)
        return wq, await get_deep_catalysts_for_tickers(watch_syms, {s: (wq.get(s) or {}).get("quote_type") for s in watch_syms})
    async def _pt():
        return await scan_trade_opportunities(held_syms + watch_syms + [c["ticker"] for c in cores], 6 if cf == "trades" else 4, missing_pillars=set(diag.get("missing_pillars") or []), tech_heavy=float(diag.get("lookthrough_tech_growth_pct") or 0) >= 28.0) if cf in ("all", "trades") else []

    (wq, wd), trades = await asyncio.gather(_pw(), _pt())
    nsyms = list(dict.fromkeys([c["ticker"] for c in cores] + (watch_syms if inc_w else []) + [c["ticker"] for c in trades]))
    news_map = dict(zip(nsyms, await asyncio.gather(*(fetch_news_for_ticker(s, finnhub_key, 2) for s in nsyms))))

    _fc = lambda pre, c: format_scout_candidate_block(f"{pre} · {c.get('pillar', 'Market Scan')}", c["ticker"], c.get("quant") or c, c.get("setup_type", ""), f"Business: {c.get('blurb', '')}", news_map.get(c["ticker"], []))  # noqa: E731
    core_blocks, trade_blocks = [_fc("Long-Term CORE", c) for c in cores], [_fc("1–3M Setup", c) for c in trades]
    watch_blocks = [
        format_scout_candidate_block(
            "Watchlist (Already Held)" if s.upper() in held_set else "Watchlist", s,
            {**(wq.get(s) or {}), "earnings_surprises": (wd.get(s) or {}).get("earnings_surprises") or [], "recent_analyst_actions": (wd.get(s) or {}).get("recent_analyst_actions") or []},
            user_note=" | ".join(x for x in (watch_notes.get(s.upper(), ""), f"Business: {get_ticker_blurb(s)}" if get_ticker_blurb(s) else "") if x),
            headlines=news_map.get(s, []),
        ) for s in (watch_syms if inc_w else [])
    ]

    ftitle, freq, dpre = _SCOUT_FOCUS_CONFIG[cf]
    hlines = [f"{h['ticker']} ({(h.get('strategy_tag') or 'core').upper()}, {h['weight_pct']:.1f}%, P&L {h['unrealized_pnl_pct']:+.1f}%)" for h in holdings]
    parts = [f"# {ftitle}", f"- **Available Cash (Dry Powder):** ${cash_usd:,.2f} ({cash_pct:.1f}% of total capital; Equities: ${tot_eq:,.2f})", f"- **Current Holdings:** {', '.join(hlines) or 'None'}", "", "## A. PORTFOLIO CONCENTRATION, VOO OVERLAP & MISSING PILLARS", format_diversification_diagnosis_markdown(diag)]
    for blks, ttl, sep in ((etf_blocks if cf in ("all", "etf", "core") else [], "B. LIVE CORE ETFs & `VOO` ALTERNATIVES / COMPLEMENTS", "\n"), (core_blocks, "C. FRESH LONG-TERM `CORE` COMPOUNDERS IN UNDERREPRESENTED SECTORS", "\n\n"), (watch_blocks, "D. USER WATCHLIST CANDIDATES", "\n\n"), (trade_blocks, "E. SECTOR-DIVERSIFIED 1–3 MONTH TACTICAL SETUPS", "\n\n")):
        if blks: parts.extend(["", f"## {ttl} ({len(blks)})", sep.join(blks)])
    parts.extend(["", freq])

    etf_s, core_s, trade_s = [r["ticker"] for r in etf_rows[:4]], [c["ticker"] for c in cores], [c["ticker"] for c in trades]
    stags = ([f"ETFs: {', '.join(etf_s)}"] if etf_s else []) if cf == "etf" else (([f"Core Fish: {', '.join(core_s)}"] if core_s else []) if cf == "core" else [f"{l}: {', '.join(ss)}" for l, ss in (("ETFs", etf_s[:3]), ("Core", core_s[:3]), ("Watchlist", watch_syms), ("1–3M Setups", trade_s[:3])) if ss])
    all_sc = cores + trades
    meta = {
        "focus": cf, "universe_size": len(SCOUT_SCAN_UNIVERSE) + len(CORE_ETF_CATALOG), "data_prep_ms": int((time.monotonic() - t0) * 1000),
        "available_cash_usd": cash_usd, "cash_pct_of_capital": cash_pct, "watchlist_tickers": watch_syms,
        "etf_candidates": [r["ticker"] for r in etf_rows], "core_candidates": core_s,
        "scanned_candidates": [{k: c.get(k, d) for k, d in (("ticker", ""), ("setup_type", ""), ("pillar", ""), ("bucket_fit", ""), ("price", 0.0), ("rsi_14", None), ("score", None))} for c in all_sc],
    }
    return parts, (f"{dpre} ({' | '.join(stags)})" if stags else dpre), len(watch_blocks), len(all_sc) + len(etf_blocks), meta


def extract_outside_tickers_from_message(user_message: str, held_tickers: Set[str], max_tickers: int = 5) -> List[str]:
    if not (text := (user_message or "").strip()[:4000]): return []
    held_up, found = {t.upper() for t in held_tickers}, []
    def _push(sym: str) -> None:
        s = sym.upper().replace(".", "-")
        if s not in held_up and s not in found and len(found) < max_tickers: found.append(s)
    for m in _DOLLAR_TICKER_RE.finditer(text):
        c = m.group(1).upper().replace(".", "-")
        if c not in UPPERCASE_ENGLISH_STOPWORDS or c in _KNOWN_CATALOG_SYMS: _push(c)
    for tok in _WORD_TICKER_RE.findall(text):
        up = tok.upper().replace(".", "-")
        if up in _KNOWN_CATALOG_SYMS and (up not in CASE_SENSITIVE_CATALOG_SYMS or tok == tok.upper()): _push(up)
    for tok in _UPPER_TICKER_RE.findall(text):
        if (up := tok.replace(".", "-")) not in UPPERCASE_ENGLISH_STOPWORDS: _push(up)
    return found


def has_discovery_intent(user_message: str) -> bool:
    low = (user_message or "").strip().lower()
    return bool(low) and any(kw in low for kw in DISCOVERY_INTENT_KEYWORDS)


def _weigh_holdings(holdings: List[Dict[str, Any]], quotes: Optional[Dict[str, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    items = [{**h, "market_value_usd": float(h["shares"]) * float(((q := (quotes or {}).get(h["ticker"]) or {}).get("price") or h["avg_cost_usd"] or 0.0)), "quant": q} for h in holdings]
    tot = sum(i["market_value_usd"] for i in items)
    for i in items: i["weight_pct"] = round((i["market_value_usd"] / tot) * 100.0, 1) if tot > 0 else 0.0
    return items


async def build_chat_market_enrichment(user_message: str, session_system_prompt: str = "", finnhub_api_key: str = "") -> str:
    holdings, watchlist = list_holdings(), list_watchlist()
    held_set, watch_syms = {str(h["ticker"]).upper() for h in holdings}, [str(w["ticker"]).upper() for w in watchlist]
    outside = extract_outside_tickers_from_message(user_message, held_set, 5)
    parts: List[str] = []
    if outside:
        qs = await get_quotes_for_tickers(outside, finnhub_api_key, False)
        if blks := [format_scout_candidate_block("Live Lookup (Unowned)", s, q, user_note=f"Overview: {b}" if (b := get_ticker_blurb(s)) else "") for s in outside if float((q := qs.get(s) or {}).get("price") or 0) > 0]:
            parts.append("=== LIVE MARKET LOOKUP FOR MENTIONED OUTSIDE TICKERS ===\n" + "\n\n".join(blks))
    if has_discovery_intent(user_message):
        all_h = list(held_set)
        hq = await get_quotes_for_tickers(all_h, finnhub_api_key, False) if all_h else {}
        radar = await build_briefing_discovery_context(_weigh_holdings(holdings, hq), float(get_ledger_performance_stats().get("available_cash_usd") or 0), watch_syms)
        if swings := await scan_trade_opportunities(all_h + watch_syms, 3, tech_heavy=True):
            radar += "\n### 3E. Live Tactical 1–3 Month Setups (Sector-Diversified)\n" + "\n".join(f"- **{s['ticker']}** [{s.get('pillar', 'US Equity')} · {s['setup_type']}] — Price: ${s['price']:,.2f} (1M {s['change_1m_pct']:+.1f}%, RSI {s.get('rsi_14')}) — {s.get('blurb', '')}" for s in swings) + "\n"
        parts.append(f"=== LIVE WIDER MARKET & DIVERSIFICATION CONTEXT ===\n{radar}")
    elif "WIDER MARKET DISCOVERY RADAR" not in (session_system_prompt or "") and holdings:
        parts.append("=== PORTFOLIO DIVERSIFICATION SNAPSHOT ===\n" + format_diversification_diagnosis_markdown(analyze_portfolio_diversification(_weigh_holdings(holdings))))
    return "\n\n".join(parts)
