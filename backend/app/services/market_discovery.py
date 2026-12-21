import asyncio
import logging
import math
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from app.database import (
    get_ledger_performance_stats,
    list_holdings,
    list_watchlist,
)
from app.services.ai_prompts import format_scout_candidate_block
from app.services.market_catalog import (
    BROAD_EQUITY_CATALOG,
    CASE_SENSITIVE_CATALOG_SYMS,
    CORE_ETF_CATALOG,
    DISCOVERY_INTENT_KEYWORDS,
    SCOUT_SCAN_UNIVERSE,
    SECTOR_BENCHMARK_ETFS,
    UPPERCASE_ENGLISH_STOPWORDS,
    analyze_portfolio_diversification,
    format_diversification_diagnosis_markdown,
    get_ticker_blurb,
)
from app.services.market_data import (
    POPULAR_US_TICKERS,
    _compute_rsi,
    _safe_float,
    _yahoo_get_json,
    compute_bar_technicals,
    fetch_news_for_ticker,
    fetch_yahoo_chart,
    get_deep_catalysts_for_tickers,
    get_quotes_for_tickers,
)

logger = logging.getLogger(__name__)

DISCOVERY_CACHE_TTL_SECONDS = 1800  # 30 minutes
_discovery_batch_cache: Dict[str, Any] = {"ts": 0.0, "metrics": {}}
_inflight_discovery: Optional[asyncio.Task[Dict[str, Dict[str, Any]]]] = None

# Pre-compiled module-level regexes & catalog symbol set (avoids rebuilding per chat turn)
_KNOWN_CATALOG_SYMS: frozenset[str] = frozenset(
    set(CORE_ETF_CATALOG.keys())
    | set(SECTOR_BENCHMARK_ETFS.keys())
    | set(BROAD_EQUITY_CATALOG.keys())
    | {item["symbol"] for item in POPULAR_US_TICKERS}
)
_DOLLAR_TICKER_RE = re.compile(r"\$([A-Za-z]{1,5}(?:[.\-][A-Za-z])?)\b")
_WORD_TICKER_RE = re.compile(r"\b[A-Za-z]{2,5}(?:[.\-][A-Za-z])?\b")
_UPPER_TICKER_RE = re.compile(r"\b[A-Z]{3,5}(?:[.\-][A-Z])?\b")


# ---------------------------------------------------------------------------
# 2. Fast Cached Async Batched Market & Discovery Scanner (Zero yfinance)
# ---------------------------------------------------------------------------

async def _download_discovery_batch_async(symbols: List[str]) -> Dict[str, Dict[str, Any]]:
    """Concurrent batched 3-month daily fetch via Yahoo /v8/finance/spark (20 symbols/req)."""
    if not symbols:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    chunks = [symbols[i : i + 20] for i in range(0, len(symbols), 20)]
    sem = asyncio.Semaphore(6)

    async def _fetch_chunk(chunk: List[str]) -> None:
        async with sem:
            data = await _yahoo_get_json(
                "https://query1.finance.yahoo.com/v8/finance/spark",
                params={"symbols": ",".join(chunk), "range": "3mo", "interval": "1d"},
                timeout=12.0,
            )
            if not data:
                return
            for sym in chunk:
                entry = data.get(sym)
                if not isinstance(entry, dict):
                    continue
                raw_closes = entry.get("close") or []
                closes = [float(x) for x in raw_closes if x is not None and math.isfinite(float(x))]
                if len(closes) < 22 or closes[-1] <= 0:
                    continue
                tech = compute_bar_technicals(closes)
                sma_50 = tech.get("sma_50")
                if sma_50 is None:
                    sma_50 = round(sum(closes) / len(closes), 2)
                dist_sma50 = tech.get("dist_sma50_pct")
                if dist_sma50 is None and sma_50 > 0:
                    dist_sma50 = round(((closes[-1] - sma_50) / sma_50) * 100.0, 2)
                out[sym] = {
                    "ticker": sym,
                    "price": round(closes[-1], 2),
                    "change_1d_pct": tech.get("change_1d_pct", 0.0),
                    "change_5d_pct": tech.get("change_5d_pct", 0.0),
                    "change_1m_pct": tech.get("change_1m_pct", 0.0),
                    "change_3m_pct": tech.get(
                        "change_3m_pct",
                        round(((closes[-1] - closes[0]) / closes[0]) * 100.0, 2) if closes[0] > 0 else 0.0,
                    ),
                    "sma_50": sma_50,
                    "dist_sma50_pct": dist_sma50 or 0.0,
                    "rsi_14": tech.get("rsi_14"),
                    "rel_volume": 1.0,
                }

    await asyncio.gather(*(_fetch_chunk(c) for c in chunks))
    return out


async def get_cached_discovery_metrics(force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    global _inflight_discovery
    now_ts = time.time()
    if (
        not force_refresh
        and _discovery_batch_cache["metrics"]
        and (now_ts - float(_discovery_batch_cache["ts"])) < DISCOVERY_CACHE_TTL_SECONDS
    ):
        return _discovery_batch_cache["metrics"]

    if not force_refresh and _inflight_discovery is not None and not _inflight_discovery.done():
        return await _inflight_discovery

    all_syms = sorted(
        set(SECTOR_BENCHMARK_ETFS.keys())
        | set(CORE_ETF_CATALOG.keys())
        | set(BROAD_EQUITY_CATALOG.keys())
    )
    task = asyncio.create_task(_download_discovery_batch_async(all_syms))
    _inflight_discovery = task
    try:
        fetched = await task
        if fetched:
            _discovery_batch_cache["metrics"] = fetched
            _discovery_batch_cache["ts"] = time.time()
            return fetched
        return _discovery_batch_cache.get("metrics") or {}
    finally:
        if _inflight_discovery is task:
            _inflight_discovery = None


def _classify_swing_setup(m: Dict[str, Any]) -> Tuple[str, float]:
    rsi = m.get("rsi_14")
    if rsi is None:
        return "", 0.0
    dist_sma50 = float(m.get("dist_sma50_pct") or 0.0)
    chg_1m = float(m.get("change_1m_pct") or 0.0)
    chg_3m = float(m.get("change_3m_pct") or 0.0)
    rel_vol = float(m.get("rel_volume") or 1.0)

    if rsi > 74.0 or dist_sma50 < -14.0:
        return "", 0.0
    if chg_3m > 2.0 and -7.0 <= dist_sma50 <= 3.5 and 30.0 <= rsi <= 52.0:
        return "PULLBACK TO 50D SMA", round(70.0 + min(chg_3m, 30.0) * 0.6 + (52.0 - rsi) * 0.8, 1)
    if chg_1m > 3.0 and 0.5 <= dist_sma50 <= 12.0 and 50.0 <= rsi <= 68.0:
        return "MOMENTUM BREAKOUT", round(65.0 + min(chg_1m, 25.0) * 0.9 + min(rel_vol, 2.5) * 6.0, 1)
    if rsi <= 36.0 and dist_sma50 >= -12.0:
        return "OVERSOLD BOUNCE", round(55.0 + (38.0 - rsi) * 1.4, 1)
    return "", 0.0


def _classify_long_hold_entry(m: Dict[str, Any]) -> Tuple[str, float]:
    """Score long-term CORE compounder accumulation attractiveness (prefers dips/reasonable RSI over chasing)."""
    rsi = m.get("rsi_14")
    if rsi is None or rsi > 73.0:
        return "", 0.0
    dist_sma50 = float(m.get("dist_sma50_pct") or 0.0)
    chg_3m = float(m.get("change_3m_pct") or 0.0)
    if dist_sma50 < -18.0:
        return "", 0.0
    if 28.0 <= rsi <= 46.0 and -12.0 <= dist_sma50 <= 2.0:
        return "QUALITY DIP / ACCUMULATION ZONE", round(78.0 + (48.0 - rsi) * 0.7, 1)
    if 46.0 < rsi <= 60.0 and -4.0 <= dist_sma50 <= 6.5:
        return "STEADY COMPOUNDER NEAR 50D", round(70.0 + min(max(chg_3m, 0.0), 20.0) * 0.4, 1)
    if 60.0 < rsi <= 70.0 and chg_3m > 4.0 and dist_sma50 <= 10.0:
        return "HEALTHY UPTREND COMPOUNDER", round(63.0 + min(chg_3m, 20.0) * 0.3, 1)
    return "FAIR WATCH WINDOW", 56.0


def _pick_sector_diverse_rows(
    rows: List[Dict[str, Any]],
    max_picks: int,
    max_per_pillar: int = 2,
) -> List[Dict[str, Any]]:
    """Select top scored rows while guaranteeing multi-sector diversity."""
    rows_sorted = sorted(rows, key=lambda x: x["score"], reverse=True)
    picked: List[Dict[str, Any]] = []
    pillar_counts: Dict[str, int] = {}

    for r in rows_sorted:
        if len(picked) >= max_picks:
            break
        p = r.get("pillar") or "Other"
        if pillar_counts.get(p, 0) == 0:
            picked.append(r)
            pillar_counts[p] = 1

    if len(picked) < max_picks and max_per_pillar > 1:
        picked_syms = {x["ticker"] for x in picked}
        for r in rows_sorted:
            if len(picked) >= max_picks:
                break
            if r["ticker"] in picked_syms:
                continue
            p = r.get("pillar") or "Other"
            if pillar_counts.get(p, 0) < max_per_pillar:
                picked.append(r)
                pillar_counts[p] = pillar_counts.get(p, 0) + 1

    return picked


async def scan_trade_opportunities(
    exclude_tickers: List[str],
    max_candidates: int = 6,
    force_refresh: bool = False,
    missing_pillars: Optional[Set[str]] = None,
    tech_heavy: bool = False,
) -> List[Dict[str, Any]]:
    """Return sector-diversified 1–3 month US trade/satellite setups outside `exclude_tickers`."""
    excluded = {t.strip().upper() for t in exclude_tickers if t and t.strip()}
    batch = await get_cached_discovery_metrics(force_refresh=force_refresh)
    missing = missing_pillars or set()

    candidates: List[Dict[str, Any]] = []
    for sym, meta in BROAD_EQUITY_CATALOG.items():
        if sym in excluded or sym not in batch:
            continue
        m = batch[sym]
        setup_type, base_score = _classify_swing_setup(m)
        if not setup_type:
            continue
        pillar = meta["pillar"]
        adj_score = base_score
        if pillar in missing:
            adj_score += 8.0
        elif tech_heavy and pillar == "Technology & Semiconductors":
            adj_score -= 6.0
        candidates.append(
            {
                **m,
                "setup_type": setup_type,
                "score": round(adj_score, 1),
                "pillar": pillar,
                "blurb": meta["blurb"],
                "bucket_fit": meta["bucket_fit"],
            }
        )

    picked = _pick_sector_diverse_rows(candidates, max_picks=max_candidates, max_per_pillar=2)
    if not picked:
        return []

    pick_syms = [p["ticker"] for p in picked]
    quotes = await get_quotes_for_tickers(tickers=pick_syms, force_refresh=False)
    qtypes = {s: (quotes.get(s) or {}).get("quote_type") for s in pick_syms}
    deep = await get_deep_catalysts_for_tickers(tickers=pick_syms, quote_types=qtypes)

    enriched: List[Dict[str, Any]] = []
    for p in picked:
        sym = p["ticker"]
        q = dict(quotes.get(sym) or {})
        dc = deep.get(sym) or {}
        q["earnings_surprises"] = dc.get("earnings_surprises") or []
        q["recent_analyst_actions"] = dc.get("recent_analyst_actions") or []
        enriched.append({**p, "quant": q})
    return enriched


async def scan_long_term_core_candidates(
    exclude_tickers: List[str],
    diag: Dict[str, Any],
    max_candidates: int = 5,
    enrich_deep: bool = False,
) -> List[Dict[str, Any]]:
    """Select durable CORE long-hold compounders prioritized from underrepresented sectors."""
    excluded = {t.strip().upper() for t in exclude_tickers if t and t.strip()}
    batch = await get_cached_discovery_metrics(force_refresh=False)
    missing = set(diag.get("missing_pillars") or [])
    tech_heavy = float(diag.get("lookthrough_tech_growth_pct") or 0.0) >= 28.0

    candidates: List[Dict[str, Any]] = []
    for sym, meta in BROAD_EQUITY_CATALOG.items():
        if sym in excluded or meta.get("bucket_fit") != "core" or sym not in batch:
            continue
        m = batch[sym]
        setup_type, base_score = _classify_long_hold_entry(m)
        if not setup_type:
            continue
        pillar = meta["pillar"]
        adj_score = base_score
        if pillar in missing:
            adj_score += 22.0
        elif tech_heavy and pillar in ("Technology & Semiconductors", "Consumer Cyclical & E-Commerce"):
            adj_score -= 18.0
        candidates.append(
            {
                **m,
                "setup_type": setup_type,
                "score": round(adj_score, 1),
                "pillar": pillar,
                "blurb": meta["blurb"],
                "bucket_fit": "core",
            }
        )

    picked = _pick_sector_diverse_rows(candidates, max_picks=max_candidates, max_per_pillar=1)
    if not picked:
        return []

    pick_syms = [p["ticker"] for p in picked]
    quotes = await get_quotes_for_tickers(tickers=pick_syms, force_refresh=False)
    deep: Dict[str, Dict[str, Any]] = {}
    if enrich_deep:
        qtypes = {s: (quotes.get(s) or {}).get("quote_type") for s in pick_syms}
        deep = await get_deep_catalysts_for_tickers(tickers=pick_syms, quote_types=qtypes)

    enriched: List[Dict[str, Any]] = []
    for p in picked:
        sym = p["ticker"]
        q = dict(quotes.get(sym) or {})
        if enrich_deep and sym in deep:
            q["earnings_surprises"] = deep[sym].get("earnings_surprises") or []
            q["recent_analyst_actions"] = deep[sym].get("recent_analyst_actions") or []
        enriched.append({**p, "quant": q})
    return enriched


def select_core_etf_diversifiers(
    batch: Dict[str, Dict[str, Any]],
    held_set: Set[str],
    diag: Dict[str, Any],
    max_etfs: int = 6,
) -> List[Dict[str, Any]]:
    """Select the most relevant unowned VOO alternatives & diversifying Core ETFs with live prices."""
    tech_heavy = float(diag.get("lookthrough_tech_growth_pct") or 0.0) >= 28.0
    holds_voo_style = bool(diag.get("cap_weighted_index_syms"))

    priority_order = (
        ["RSP", "SCHD", "VXUS", "AVUV", "VIG", "VTI", "SGOV", "GLD", "VEA", "VOO", "QQQM"]
        if (tech_heavy or holds_voo_style)
        else ["VOO", "VTI", "SCHD", "VXUS", "RSP", "AVUV", "QQQM", "SGOV", "GLD"]
    )
    rows: List[Dict[str, Any]] = []
    for sym in priority_order:
        if sym in held_set:
            continue
        meta = CORE_ETF_CATALOG.get(sym)
        m = batch.get(sym)
        if not meta or not m:
            continue
        rows.append({**m, **meta, "ticker": sym})
        if len(rows) >= max_etfs:
            break
    return rows


# ---------------------------------------------------------------------------
# 3. Context Builders for Daily Briefing, Scout Dossier & Live Chat Turns
# ---------------------------------------------------------------------------

def _format_etf_radar_line(row: Dict[str, Any]) -> str:
    rsi_txt = f", RSI {row['rsi_14']}" if row.get("rsi_14") is not None else ""
    return (
        f"- **{row['ticker']}** ({row['role']}) — Price: ${row['price']:,.2f} "
        f"(1D {row['change_1d_pct']:+.2f}%, 1M {row['change_1m_pct']:+.1f}%, 3M {row['change_3m_pct']:+.1f}%{rsi_txt}): "
        f"{row['blurb']}"
    )


def _format_compact_core_candidate_line(row: Dict[str, Any]) -> str:
    q = row.get("quant") or {}
    extras = []
    if q.get("forward_pe"):
        extras.append(f"Fwd P/E {q['forward_pe']}")
    if q.get("revenue_growth_pct") is not None:
        extras.append(f"Rev YoY {q['revenue_growth_pct']:+.1f}%")
    if q.get("operating_margin_pct") is not None:
        extras.append(f"Op Margin {q['operating_margin_pct']:.1f}%")
    extra_str = f" | {' · '.join(extras)}" if extras else ""
    rsi_str = f", RSI {row['rsi_14']}" if row.get("rsi_14") is not None else ""
    return (
        f"- **{row['ticker']}** [{row['pillar']} · {row['setup_type']}] — "
        f"Price: ${row['price']:,.2f} (1M {row['change_1m_pct']:+.1f}%, 3M {row['change_3m_pct']:+.1f}%{rsi_str}){extra_str} — "
        f"{row['blurb']}"
    )


async def build_briefing_discovery_context(
    enriched_holdings: List[Dict[str, Any]],
    available_cash_usd: float = 0.0,
    watchlist_tickers: Optional[List[str]] = None,
) -> str:
    """Build the live Sector Pulse, ETF/VOO Alternatives & Non-Overlapping Core Compounder section for Daily Briefings."""
    diag = analyze_portfolio_diversification(enriched_holdings, available_cash_usd=available_cash_usd)
    held_set = {s.upper() for s in diag["held_tickers"]}
    exclude_list = list(held_set | {t.upper() for t in (watchlist_tickers or []) if t})

    batch = await get_cached_discovery_metrics(force_refresh=False)
    etf_picks = select_core_etf_diversifiers(batch, held_set=held_set, diag=diag, max_etfs=6)
    core_picks = await scan_long_term_core_candidates(
        exclude_tickers=exclude_list, diag=diag, max_candidates=5, enrich_deep=False
    )

    lines: List[str] = [
        "## 3. PORTFOLIO DIVERSIFICATION DIAGNOSIS & WIDER MARKET DISCOVERY RADAR",
        "Use this live market radar so you DO NOT tunnel-vision solely on existing holdings — introduce concrete outside ETFs / VOO complements and underrepresented-sector CORE compounders:",
        "",
        "### 3A. Concentration, Hidden Overlap & Missing Pillars",
        format_diversification_diagnosis_markdown(diag),
    ]

    sector_rows = [
        (sym, SECTOR_BENCHMARK_ETFS[sym]["pillar"], batch[sym])
        for sym in SECTOR_BENCHMARK_ETFS
        if sym in batch
    ]
    if sector_rows:
        sector_rows.sort(key=lambda x: x[2].get("change_1m_pct", 0.0), reverse=True)
        sec_bullets = [
            f"`{sym}` ({pillar.split(' ')[0]}): ${m['price']:,.2f} (1D {m['change_1d_pct']:+.2f}%, 1M {m['change_1m_pct']:+.1f}%)"
            for sym, pillar, m in sector_rows
        ]
        lines.append("")
        lines.append("### 3B. US Sector Rotation Pulse (Ranked by 1M Strength)")
        lines.append("- " + " | ".join(sec_bullets))

    if etf_picks:
        lines.append("")
        lines.append("### 3C. Live Core ETFs & `VOO` Alternatives / Diversifiers (Unowned)")
        lines.extend(_format_etf_radar_line(r) for r in etf_picks)

    if core_picks:
        lines.append("")
        lines.append("### 3D. Fresh Non-Overlapping Long-Term `CORE` Compounders Across Missing Sectors")
        lines.extend(_format_compact_core_candidate_line(r) for r in core_picks)

    lines.append("")
    return "\n".join(lines)


async def build_full_scout_dossier(
    focus: str = "all",
    finnhub_key: str = "",
    port_data: Optional[Dict[str, Any]] = None,
) -> Tuple[List[str], str, int, int, Dict[str, Any]]:
    """Build the grounded multi-horizon Scout Dossier (VOO/Core ETFs + Long-Term CORE + Watchlist + 1-3M Setups)."""
    t_start = time.monotonic()
    clean_focus = (focus or "all").strip().lower()
    if clean_focus not in ("all", "core", "etf", "trades"):
        clean_focus = "all"

    if port_data is None:
        from app.services.pipeline import get_enriched_portfolio

        port_data = await get_enriched_portfolio(force_refresh=False)

    holdings = port_data["holdings"]
    summary = port_data["summary"]
    cash_usd = float(summary.get("available_cash_usd") or 0.0)
    cash_pct = float(summary.get("cash_pct_of_capital") or 0.0)
    total_eq = float(summary.get("total_market_value_usd") or 0.0)

    diag = analyze_portfolio_diversification(holdings, available_cash_usd=cash_usd)
    held_syms = diag["held_tickers"]
    held_set = {s.upper() for s in held_syms}

    watchlist = list_watchlist()
    watch_syms = [w["ticker"] for w in watchlist]
    watch_notes = {w["ticker"].upper(): w.get("notes", "") for w in watchlist}

    batch = await get_cached_discovery_metrics(force_refresh=False)

    etf_rows = select_core_etf_diversifiers(
        batch, held_set=held_set, diag=diag, max_etfs=7 if clean_focus == "etf" else 5
    )
    etf_blocks = [_format_etf_radar_line(r) for r in etf_rows]

    # Parallelize core candidates, watchlist quotes/catalysts, and trade scans + all news fetches
    core_candidates: List[Dict[str, Any]] = []
    if clean_focus in ("all", "core", "etf"):
        core_candidates = await scan_long_term_core_candidates(
            exclude_tickers=held_syms + watch_syms,
            diag=diag,
            max_candidates=6 if clean_focus == "core" else 4,
            enrich_deep=True,
        )

    scanned_trades: List[Dict[str, Any]] = []
    w_quotes: Dict[str, Dict[str, Any]] = {}
    w_deep: Dict[str, Dict[str, Any]] = {}

    async def _prep_watch() -> None:
        nonlocal w_quotes, w_deep
        if watch_syms and clean_focus in ("all", "trades", "core"):
            w_quotes = await get_quotes_for_tickers(
                tickers=watch_syms, finnhub_api_key=finnhub_key, force_refresh=False
            )
            w_qtypes = {s: (w_quotes.get(s) or {}).get("quote_type") for s in watch_syms}
            w_deep = await get_deep_catalysts_for_tickers(tickers=watch_syms, quote_types=w_qtypes)

    async def _prep_trades() -> None:
        nonlocal scanned_trades
        if clean_focus in ("all", "trades"):
            core_syms = [c["ticker"] for c in core_candidates]
            scanned_trades = await scan_trade_opportunities(
                exclude_tickers=held_syms + watch_syms + core_syms,
                max_candidates=6 if clean_focus == "trades" else 4,
                missing_pillars=set(diag.get("missing_pillars") or []),
                tech_heavy=float(diag.get("lookthrough_tech_growth_pct") or 0.0) >= 28.0,
            )

    await asyncio.gather(_prep_watch(), _prep_trades())

    # Fetch news for ALL scout tickers concurrently in one parallel wave
    news_syms = list(
        dict.fromkeys(
            [c["ticker"] for c in core_candidates]
            + (watch_syms if (watch_syms and clean_focus in ("all", "trades", "core")) else [])
            + [c["ticker"] for c in scanned_trades]
        )
    )
    news_results = await asyncio.gather(
        *(fetch_news_for_ticker(symbol=s, finnhub_api_key=finnhub_key, max_articles=2) for s in news_syms)
    )
    news_by_sym = dict(zip(news_syms, news_results))

    core_blocks = [
        format_scout_candidate_block(
            label=f"Long-Term CORE · {cand['pillar']}",
            ticker=cand["ticker"],
            q=cand.get("quant") or cand,
            setup_type=cand.get("setup_type", ""),
            user_note=f"Business: {cand['blurb']}",
            headlines=news_by_sym.get(cand["ticker"], []),
        )
        for cand in core_candidates
    ]

    watch_blocks: List[str] = []
    if watch_syms and clean_focus in ("all", "trades", "core"):
        for sym in watch_syms:
            q = dict(w_quotes.get(sym) or {})
            dc = w_deep.get(sym) or {}
            q["earnings_surprises"] = dc.get("earnings_surprises") or []
            q["recent_analyst_actions"] = dc.get("recent_analyst_actions") or []
            tag_lbl = "Watchlist (Already Held)" if sym.upper() in held_set else "Watchlist"
            blurb = get_ticker_blurb(sym)
            note_combined = " | ".join(
                x for x in [watch_notes.get(sym.upper(), ""), f"Business: {blurb}" if blurb else ""] if x
            )
            watch_blocks.append(
                format_scout_candidate_block(
                    label=tag_lbl,
                    ticker=sym,
                    q=q,
                    user_note=note_combined,
                    headlines=news_by_sym.get(sym, []),
                )
            )

    trade_blocks = [
        format_scout_candidate_block(
            label=f"1–3M Setup · {cand.get('pillar', 'Market Scan')}",
            ticker=cand["ticker"],
            q=cand.get("quant") or cand,
            setup_type=cand.get("setup_type", ""),
            user_note=f"Business: {cand.get('blurb', '')}",
            headlines=news_by_sym.get(cand["ticker"], []),
        )
        for cand in scanned_trades
    ]

    holding_lines = [
        f"{h['ticker']} ({(h.get('strategy_tag') or 'core').upper()}, {h['weight_pct']:.1f}%, P&L {h['unrealized_pnl_pct']:+.1f}%)"
        for h in holdings
    ]

    focus_titles = {
        "all": "WIDE-LENS MARKET & DIVERSIFICATION SCOUT DOSSIER (NEW LONG-TERM CORE + VOO/ETF ALTERNATIVES + 1–3M SETUPS)",
        "core": "LONG-TERM CORE COMPOUNDER & PORTFOLIO DIVERSIFICATION DOSSIER",
        "etf": "VOO ALTERNATIVES, COMPLEMENTS & CORE ETF DIVERSIFICATION DOSSIER",
        "trades": "SECTOR-DIVERSIFIED 1–3 MONTH TACTICAL TRADE & SATELLITE DOSSIER",
    }
    focus_requests = {
        "all": "Recommend a balanced wider-market discovery menu tailored to my cash and concentration gaps: (1) 2–3 unowned Long-Term CORE / VOO-complement ETFs & underrepresented-sector compounders, and (2) 1–2 timely 1–3 month Trade/Satellite setups, explaining in plain English what every unfamiliar company/ETF does.",
        "core": "Focus deeply on introducing 3–4 durable, unowned Long-Term CORE stocks (plus 1 complementing Core ETF if helpful) across sectors I am missing, explaining what each business actually does in plain English, why it balances my current holdings, and ideal buy/DCA zones.",
        "etf": "Focus deeply on comparing my current VOO / index & tech exposure against these live Core ETFs & VOO complements/alternatives (like RSP, SCHD, VXUS, VTI, AVUV, VIG, SGOV, GLD) — explain each ETF simply and recommend the top 2–3 ETF building blocks for my portfolio.",
        "trades": "Recommend the top 2–3 concrete 1–3 month Trade/Satellite setups from my Watchlist and these sector-diversified US market scan candidates, tailored to my cash and sector balance.",
    }

    dossier_parts: List[str] = [
        f"# {focus_titles[clean_focus]}",
        f"- **Available Cash (Dry Powder):** ${cash_usd:,.2f} ({cash_pct:.1f}% of total capital; Equities: ${total_eq:,.2f})",
        f"- **Current Holdings:** {', '.join(holding_lines) if holding_lines else 'None'}",
        "",
        "## A. PORTFOLIO CONCENTRATION, VOO OVERLAP & MISSING PILLARS",
        format_diversification_diagnosis_markdown(diag),
    ]

    if etf_blocks and clean_focus in ("all", "etf", "core"):
        dossier_parts.extend(["", f"## B. LIVE CORE ETFs & `VOO` ALTERNATIVES / COMPLEMENTS ({len(etf_blocks)})", "\n".join(etf_blocks)])
    if core_blocks:
        dossier_parts.extend(["", f"## C. FRESH LONG-TERM `CORE` COMPOUNDERS IN UNDERREPRESENTED SECTORS ({len(core_blocks)})", "\n\n".join(core_blocks)])
    if watch_blocks:
        dossier_parts.extend(["", f"## D. USER WATCHLIST CANDIDATES ({len(watch_blocks)})", "\n\n".join(watch_blocks)])
    if trade_blocks:
        dossier_parts.extend(["", f"## E. SECTOR-DIVERSIFIED 1–3 MONTH TACTICAL SETUPS ({len(trade_blocks)})", "\n\n".join(trade_blocks)])

    dossier_parts.extend(["", focus_requests[clean_focus]])

    scan_duration_ms = int((time.monotonic() - t_start) * 1000)
    etf_syms = [r["ticker"] for r in etf_rows[:4]]
    core_syms_out = [c["ticker"] for c in core_candidates]
    trade_syms_out = [c["ticker"] for c in scanned_trades]

    summary_tags: List[str] = []
    if clean_focus == "etf" and etf_syms:
        summary_tags.append(f"ETFs: {', '.join(etf_syms)}")
    elif clean_focus == "core" and core_syms_out:
        summary_tags.append(f"Core Fish: {', '.join(core_syms_out)}")
    else:
        if etf_syms:
            summary_tags.append(f"ETFs: {', '.join(etf_syms[:3])}")
        if core_syms_out:
            summary_tags.append(f"Core: {', '.join(core_syms_out[:3])}")
        if watch_syms:
            summary_tags.append(f"Watchlist: {', '.join(watch_syms)}")
        if trade_syms_out:
            summary_tags.append(f"1–3M Setups: {', '.join(trade_syms_out[:3])}")

    display_prefixes = {
        "all": "Scout wider market (New Long-Term Core, VOO/ETF Diversifiers & 1–3M Setups)",
        "core": "Scout new Long-Term CORE stocks & portfolio diversifiers",
        "etf": "Compare VOO alternatives & diversifying Core ETFs",
        "trades": "Scout sector-diversified 1–3 month trade setups",
    }
    display_prompt = (
        f"{display_prefixes[clean_focus]} ({' | '.join(summary_tags)})"
        if summary_tags
        else display_prefixes[clean_focus]
    )

    all_scanned = core_candidates + scanned_trades
    scout_meta = {
        "focus": clean_focus,
        "universe_size": len(SCOUT_SCAN_UNIVERSE) + len(CORE_ETF_CATALOG),
        "data_prep_ms": scan_duration_ms,
        "available_cash_usd": cash_usd,
        "cash_pct_of_capital": cash_pct,
        "watchlist_tickers": watch_syms,
        "etf_candidates": [r["ticker"] for r in etf_rows],
        "core_candidates": core_syms_out,
        "scanned_candidates": [
            {
                "ticker": c["ticker"],
                "setup_type": c.get("setup_type", ""),
                "pillar": c.get("pillar", ""),
                "bucket_fit": c.get("bucket_fit", ""),
                "price": c.get("price", 0.0),
                "rsi_14": c.get("rsi_14"),
                "score": c.get("score"),
            }
            for c in all_scanned
        ],
    }
    return dossier_parts, display_prompt, len(watch_blocks), len(all_scanned) + len(etf_blocks), scout_meta


# ---------------------------------------------------------------------------
# 4. Live Conversational Chat Market Enrichment (Outside Tickers + Wide Radar)
# ---------------------------------------------------------------------------

def extract_outside_tickers_from_message(
    user_message: str,
    held_tickers: Set[str],
    max_tickers: int = 5,
) -> List[str]:
    """Extract outside US stock/ETF tickers referenced in a chat message without English false positives."""
    text = (user_message or "").strip()[:4000]
    if not text:
        return []

    held_up = {t.upper() for t in held_tickers}
    found: List[str] = []

    def _push(sym: str) -> None:
        s = sym.upper().replace(".", "-")
        if s not in held_up and s not in found and len(found) < max_tickers:
            found.append(s)

    for m in _DOLLAR_TICKER_RE.finditer(text):
        cand = m.group(1).upper().replace(".", "-")
        if cand not in UPPERCASE_ENGLISH_STOPWORDS or cand in _KNOWN_CATALOG_SYMS:
            _push(cand)

    for tok in _WORD_TICKER_RE.findall(text):
        up = tok.upper().replace(".", "-")
        if up in _KNOWN_CATALOG_SYMS:
            if up in CASE_SENSITIVE_CATALOG_SYMS:
                if tok == tok.upper():
                    _push(up)
            else:
                _push(up)

    for tok in _UPPER_TICKER_RE.findall(text):
        up = tok.replace(".", "-")
        if up not in UPPERCASE_ENGLISH_STOPWORDS:
            _push(up)

    return found


def has_discovery_intent(user_message: str) -> bool:
    low = (user_message or "").strip().lower()
    return bool(low) and any(kw in low for kw in DISCOVERY_INTENT_KEYWORDS)


async def build_chat_market_enrichment(
    user_message: str,
    session_system_prompt: str = "",
    finnhub_api_key: str = "",
) -> str:
    """Enrich conversational chat (Web & LINE) with live outside ticker quotes and wider market discovery radar."""
    holdings = list_holdings()
    watchlist = list_watchlist()
    held_set = {str(h["ticker"]).upper() for h in holdings}
    watch_syms = [str(w["ticker"]).upper() for w in watchlist]

    mentioned_outside = extract_outside_tickers_from_message(
        user_message=user_message, held_tickers=held_set, max_tickers=5
    )
    session_lacks_radar = "WIDER MARKET DISCOVERY RADAR" not in (session_system_prompt or "")
    explicit_discovery = has_discovery_intent(user_message)

    parts: List[str] = []

    if mentioned_outside:
        quotes = await get_quotes_for_tickers(
            tickers=mentioned_outside, finnhub_api_key=finnhub_api_key, force_refresh=False
        )
        lookup_blocks: List[str] = []
        for sym in mentioned_outside:
            q = quotes.get(sym) or {}
            if float(q.get("price") or 0.0) <= 0:
                continue
            blurb = get_ticker_blurb(sym)
            lookup_blocks.append(
                format_scout_candidate_block(
                    label="Live Lookup (Unowned)",
                    ticker=sym,
                    q=q,
                    user_note=f"Overview: {blurb}" if blurb else "",
                )
            )
        if lookup_blocks:
            parts.append(
                "=== LIVE MARKET LOOKUP FOR MENTIONED OUTSIDE TICKERS ===\n"
                + "\n\n".join(lookup_blocks)
            )

    if explicit_discovery:
        all_held = list(held_set)
        h_quotes = (
            await get_quotes_for_tickers(
                tickers=all_held, finnhub_api_key=finnhub_api_key, force_refresh=False
            )
            if all_held
            else {}
        )
        total_mv = 0.0
        temp_enriched: List[Dict[str, Any]] = []
        for h in holdings:
            sym = h["ticker"]
            q = h_quotes.get(sym) or {}
            px = float(q.get("price") or h["avg_cost_usd"] or 0.0)
            mv = float(h["shares"]) * px
            total_mv += mv
            temp_enriched.append({**h, "market_value_usd": mv, "quant": q})
        for item in temp_enriched:
            item["weight_pct"] = round((item["market_value_usd"] / total_mv * 100.0), 1) if total_mv > 0 else 0.0

        ledger_stats = get_ledger_performance_stats()
        cash_usd = float(ledger_stats.get("available_cash_usd") or 0.0)
        radar_md = await build_briefing_discovery_context(
            enriched_holdings=temp_enriched,
            available_cash_usd=cash_usd,
            watchlist_tickers=watch_syms,
        )
        swings = await scan_trade_opportunities(
            exclude_tickers=all_held + watch_syms,
            max_candidates=3,
            tech_heavy=True,
        )
        if swings:
            swing_lines = [
                f"- **{s['ticker']}** [{s.get('pillar', 'US Equity')} · {s['setup_type']}] — "
                f"Price: ${s['price']:,.2f} (1M {s['change_1m_pct']:+.1f}%, RSI {s.get('rsi_14')}) — {s.get('blurb', '')}"
                for s in swings
            ]
            radar_md += "\n### 3E. Live Tactical 1–3 Month Setups (Sector-Diversified)\n" + "\n".join(swing_lines) + "\n"

        parts.append(f"=== LIVE WIDER MARKET & DIVERSIFICATION CONTEXT ===\n{radar_md}")
    elif session_lacks_radar and holdings:
        total_cost = sum(float(h["shares"]) * float(h["avg_cost_usd"]) for h in holdings) or 1.0
        fast_holdings = [
            {
                **h,
                "market_value_usd": float(h["shares"]) * float(h["avg_cost_usd"]),
                "weight_pct": round((float(h["shares"]) * float(h["avg_cost_usd"]) / total_cost) * 100.0, 1),
                "quant": {},
            }
            for h in holdings
        ]
        diag = analyze_portfolio_diversification(fast_holdings)
        parts.append(
            "=== PORTFOLIO DIVERSIFICATION SNAPSHOT ===\n"
            + format_diversification_diagnosis_markdown(diag)
        )

    return "\n\n".join(parts)
