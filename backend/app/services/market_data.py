"""Async market data service using pooled HTTPX (Yahoo Finance JSON + Finnhub + stdlib XML RSS).

Zero yfinance/pandas/numpy/feedparser dependencies: cuts ~138MB footprint & ~7s import overhead
while parallelizing quotes, macro pulse, catalysts, and news with singleflight coalescing.
"""

import asyncio
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
import html
import logging
import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET

from app.services.http_client import get_http_client
from app.services.security import is_safe_http_url, redact_url_secrets

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 120  # 2 minutes (quotes, FX, macro)
FUNDAMENTAL_TTL_SECONDS = 6 * 3600  # 6 hours (slow fundamentals & catalysts)
DEEP_CATALYST_TTL_SECONDS = 6 * 3600
SEARCH_CACHE_TTL_SECONDS = 300  # 5 minutes
MAX_CACHE_SYMBOLS = 256
MAX_RSS_BYTES = 1_000_000

_YAHOO_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
}
_TICKER_RE = re.compile(r"^\^?[A-Z0-9][A-Z0-9.\-=]{0,14}$")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_fx_cache: Dict[str, Any] = {
    "rate": 34.50,
    "updated_at": None,
    "timestamp": 0.0,
    "source": "default",
}
_macro_cache: Dict[str, Any] = {"ts": 0.0, "data": {}}
_quote_cache: "OrderedDict[str, Tuple[float, Dict[str, Any]]]" = OrderedDict()
_deep_catalyst_cache: "OrderedDict[str, Tuple[float, Dict[str, Any]]]" = OrderedDict()
_search_cache: "OrderedDict[str, Tuple[float, List[Dict[str, Any]]]]" = OrderedDict()

# Singleflight in-flight registries (prevent thundering herd on concurrent cache misses)
_inflight_fx: Optional[asyncio.Task[Dict[str, Any]]] = None
_inflight_quotes: Dict[str, asyncio.Task[Dict[str, Any]]] = {}

_YF_TO_TV_EXCHANGE: Dict[str, str] = {
    "NMS": "NASDAQ",
    "NGM": "NASDAQ",
    "NCM": "NASDAQ",
    "NAS": "NASDAQ",
    "NASDAQ": "NASDAQ",
    "NYQ": "NYSE",
    "NYS": "NYSE",
    "NYSE": "NYSE",
    "PCX": "AMEX",
    "ASE": "AMEX",
    "BTS": "AMEX",
    "ARCX": "AMEX",
    "BATS": "AMEX",
    "AMEX": "AMEX",
    "OQB": "OTC",
    "OQX": "OTC",
    "PNK": "OTC",
    "OTC": "OTC",
}

_POPULAR_US_TUPLES: List[Tuple[str, str, str]] = [
    ("AAPL", "Apple Inc.", "NASDAQ"),
    ("MSFT", "Microsoft Corporation", "NASDAQ"),
    ("NVDA", "NVIDIA Corporation", "NASDAQ"),
    ("GOOGL", "Alphabet Inc. Class A", "NASDAQ"),
    ("GOOG", "Alphabet Inc. Class C", "NASDAQ"),
    ("AMZN", "Amazon.com Inc.", "NASDAQ"),
    ("META", "Meta Platforms Inc.", "NASDAQ"),
    ("TSLA", "Tesla Inc.", "NASDAQ"),
    ("AVGO", "Broadcom Inc.", "NASDAQ"),
    ("TSM", "Taiwan Semiconductor Manufacturing", "NYSE"),
    ("ASML", "ASML Holding N.V.", "NASDAQ"),
    ("AMD", "Advanced Micro Devices Inc.", "NASDAQ"),
    ("NFLX", "Netflix Inc.", "NASDAQ"),
    ("MELI", "MercadoLibre Inc.", "NASDAQ"),
    ("PLTR", "Palantir Technologies Inc.", "NASDAQ"),
    ("CRWD", "CrowdStrike Holdings Inc.", "NASDAQ"),
    ("ORCL", "Oracle Corporation", "NYSE"),
    ("CRM", "Salesforce Inc.", "NYSE"),
    ("NOW", "ServiceNow Inc.", "NYSE"),
    ("COST", "Costco Wholesale Corporation", "NASDAQ"),
    ("WMT", "Walmart Inc.", "NYSE"),
    ("V", "Visa Inc.", "NYSE"),
    ("MA", "Mastercard Incorporated", "NYSE"),
    ("JPM", "JPMorgan Chase & Co.", "NYSE"),
    ("BRK-B", "Berkshire Hathaway Inc. Class B", "NYSE"),
    ("LLY", "Eli Lilly and Company", "NYSE"),
    ("UNH", "UnitedHealth Group Incorporated", "NYSE"),
    ("VOO", "Vanguard S&P 500 ETF", "NYSE ARCA"),
    ("SPY", "SPDR S&P 500 ETF Trust", "NYSE ARCA"),
    ("QQQ", "Invesco QQQ Trust (Nasdaq-100)", "NASDAQ"),
    ("QQQM", "Invesco NASDAQ 100 ETF", "NASDAQ"),
    ("VTI", "Vanguard Total Stock Market ETF", "NYSE ARCA"),
    ("SCHD", "Schwab U.S. Dividend Equity ETF", "NYSE ARCA"),
    ("SMH", "VanEck Semiconductor ETF", "NASDAQ"),
    ("SOXX", "iShares Semiconductor ETF", "NASDAQ"),
    ("VXUS", "Vanguard Total International Stock ETF", "NASDAQ"),
    ("GLD", "SPDR Gold Shares ETF", "NYSE ARCA"),
    ("IBIT", "iShares Bitcoin Trust ETF", "NASDAQ"),
    ("COIN", "Coinbase Global Inc.", "NASDAQ"),
    ("HOOD", "Robinhood Markets Inc.", "NASDAQ"),
    ("UBER", "Uber Technologies Inc.", "NYSE"),
    ("ARM", "Arm Holdings plc", "NASDAQ"),
    ("SPOT", "Spotify Technology S.A.", "NYSE"),
]

POPULAR_US_TICKERS: List[Dict[str, str]] = [
    {"symbol": s, "name": n, "exchange": e, "type": "ETF" if "ETF" in n else "EQUITY"}
    for s, n, e in _POPULAR_US_TUPLES
]


def _lru_set(cache: OrderedDict, key: str, value: Any, max_size: int = MAX_CACHE_SYMBOLS) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > max_size:
        cache.popitem(last=False)


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, dict) and "raw" in val:
        val = val["raw"]
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _valid_symbol(raw: str) -> Optional[str]:
    sym = str(raw or "").strip().upper()
    return sym if sym and _TICKER_RE.match(sym) else None


def _map_yf_exchange_to_tv(raw_exchange: Any) -> Optional[str]:
    if not raw_exchange:
        return None
    return _YF_TO_TV_EXCHANGE.get(str(raw_exchange).strip().upper())


def _compute_rsi(prices: List[float], period: int = 14) -> Optional[float]:
    if len(prices) < period + 1:
        return None
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        d = prices[i] - prices[i - 1]
        if d > 0:
            gains += d
        else:
            losses -= d
    avg_gain = gains / period
    avg_loss = losses / period
    for i in range(period + 1, len(prices)):
        d = prices[i] - prices[i - 1]
        avg_gain = (avg_gain * (period - 1) + (d if d > 0 else 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + (-d if d < 0 else 0.0)) / period
    if avg_loss == 0:
        return 100.0
    return round(100.0 - (100.0 / (1.0 + avg_gain / avg_loss)), 1)


def _empty_quote(symbol: str) -> Dict[str, Any]:
    return {
        "ticker": symbol,
        "tv_exchange": None,
        "price": 0.0,
        "prev_close": 0.0,
        "change_1d_usd": 0.0,
        "change_1d_pct": 0.0,
        "change_5d_pct": None,
        "change_1m_pct": None,
        "high_52w": None,
        "low_52w": None,
        "pct_from_52w_high": None,
        "sma_50": None,
        "sma_200": None,
        "rsi_14": None,
        "rel_volume": None,
        "next_earnings_date": None,
        "days_until_earnings": None,
        "forward_pe": None,
        "target_mean_price": None,
        "target_low_price": None,
        "target_high_price": None,
        "recommendation_key": None,
        "quote_type": None,
        "sector": None,
        "revenue_growth_pct": None,
        "earnings_growth_pct": None,
        "operating_margin_pct": None,
        "profit_margin_pct": None,
        "free_cashflow_usd": None,
        "debt_to_equity": None,
        "peg_ratio": None,
        "price_to_sales": None,
        "beta": None,
        "short_pct_float": None,
    }


async def _yahoo_get_json(url: str, params: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
    client = get_http_client()
    try:
        resp = await client.get(url, params=params, headers=_YAHOO_HEADERS, timeout=timeout)
        if resp.status_code == 200:
            data = resp.json()
            return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.debug("Yahoo JSON request failed (%s): %s", url, redact_url_secrets(exc))
    return None


async def fetch_yahoo_chart(
    symbol: str, range_str: str = "1y", interval: str = "1d", prepost: bool = True
) -> Optional[Tuple[Dict[str, Any], List[float], List[float], List[float], List[float]]]:
    """Fetch Yahoo v8 chart JSON -> (meta, closes, highs, lows, volumes)."""
    sym = _valid_symbol(symbol)
    if not sym:
        return None
    data = await _yahoo_get_json(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{quote_plus(sym)}",
        params={
            "range": range_str,
            "interval": interval,
            "includePrePost": "true" if prepost else "false",
        },
        timeout=10.0,
    )
    if not data:
        return None
    results = (data.get("chart") or {}).get("result") or []
    if not results or not isinstance(results[0], dict):
        return None
    r0 = results[0]
    meta = r0.get("meta") or {}
    quote_list = ((r0.get("indicators") or {}).get("quote") or [{}])
    q0 = quote_list[0] if quote_list and isinstance(quote_list[0], dict) else {}

    raw_closes = q0.get("close") or []
    raw_highs = q0.get("high") or []
    raw_lows = q0.get("low") or []
    raw_vols = q0.get("volume") or []

    closes = [float(x) for x in raw_closes if x is not None and math.isfinite(float(x))]
    highs = [float(x) for x in raw_highs if x is not None and math.isfinite(float(x))]
    lows = [float(x) for x in raw_lows if x is not None and math.isfinite(float(x))]
    vols = [float(x) for x in raw_vols if x is not None and math.isfinite(float(x))]
    return meta, closes, highs, lows, vols


def compute_bar_technicals(
    closes: List[float],
    highs: Optional[List[float]] = None,
    lows: Optional[List[float]] = None,
    vols: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Shared technicals calculator (used by both market_data and market_discovery)."""
    out: Dict[str, Any] = {}
    if not closes:
        return out
    curr = closes[-1]
    prev = closes[-2] if len(closes) >= 2 else curr
    out["price"] = round(curr, 4)
    out["prev_close"] = round(prev, 4)
    out["change_1d_usd"] = round(curr - prev, 4)
    out["change_1d_pct"] = round(((curr - prev) / prev) * 100.0, 2) if prev > 0 else 0.0
    if len(closes) >= 6 and closes[-6] > 0:
        out["change_5d_pct"] = round(((curr - closes[-6]) / closes[-6]) * 100.0, 2)
    if len(closes) >= 22 and closes[-22] > 0:
        out["change_1m_pct"] = round(((curr - closes[-22]) / closes[-22]) * 100.0, 2)
    if len(closes) >= 60 and closes[-60] > 0:
        out["change_3m_pct"] = round(((curr - closes[-60]) / closes[-60]) * 100.0, 2)
    if len(closes) >= 50:
        sma50 = sum(closes[-50:]) / 50.0
        out["sma_50"] = round(sma50, 2)
        if sma50 > 0:
            out["dist_sma50_pct"] = round(((curr - sma50) / sma50) * 100.0, 2)
    if len(closes) >= 200:
        out["sma_200"] = round(sum(closes[-200:]) / 200.0, 2)
    out["rsi_14"] = _compute_rsi(closes, 14)

    if highs:
        h52 = max(highs)
        out["high_52w"] = round(h52, 2)
        if h52 > 0:
            out["pct_from_52w_high"] = round(((curr - h52) / h52) * 100.0, 2)
    if lows:
        out["low_52w"] = round(min(lows), 2)
    if vols and len(vols) >= 21:
        avg20 = sum(vols[-21:-1]) / 20.0
        if avg20 > 0:
            out["rel_volume"] = round(vols[-1] / avg20, 2)
    return out


async def _fetch_fx_live() -> Dict[str, Any]:
    global _fx_cache
    now_ts = time.time()
    rate: Optional[float] = None
    source = "yahoo"

    chart = await fetch_yahoo_chart("USDTHB=X", range_str="5d", interval="1d", prepost=False)
    if chart:
        meta, closes, _, _, _ = chart
        cand = _safe_float(meta.get("regularMarketPrice")) or (closes[-1] if closes else None)
        if cand and 20.0 < cand < 60.0:
            rate = round(cand, 4)

    if rate is None:
        client = get_http_client()
        try:
            resp = await client.get("https://open.er-api.com/v6/latest/USD", timeout=8.0)
            if resp.status_code == 200:
                thb = _safe_float((resp.json().get("rates") or {}).get("THB"))
                if thb and 20.0 < thb < 60.0:
                    rate = round(thb, 4)
                    source = "open.er-api"
        except Exception as exc:
            logger.warning("Fallback FX lookup failed: %s", redact_url_secrets(exc))

    if rate is not None:
        _fx_cache = {
            "rate": rate,
            "updated_at": _now_iso(),
            "timestamp": now_ts,
            "source": source,
            "ttl_seconds": CACHE_TTL_SECONDS,
        }
    elif _fx_cache["updated_at"] is None:
        # Do NOT stamp fresh timestamp on failure so next request retries promptly
        _fx_cache["updated_at"] = _now_iso()
    return _fx_cache


async def get_usd_thb_rate(force_refresh: bool = False) -> Dict[str, Any]:
    """Return USD/THB rate cached for 2 minutes with singleflight coalescing."""
    global _inflight_fx
    now_ts = time.time()
    if (
        not force_refresh
        and _fx_cache["timestamp"] > 0
        and (now_ts - _fx_cache["timestamp"]) < CACHE_TTL_SECONDS
    ):
        return _fx_cache

    if _inflight_fx is not None and not _inflight_fx.done():
        return await _inflight_fx

    task = asyncio.create_task(_fetch_fx_live())
    _inflight_fx = task
    try:
        return await task
    finally:
        if _inflight_fx is task:
            _inflight_fx = None


async def _fetch_single_ticker_quote(
    symbol: str, finnhub_api_key: str = ""
) -> Dict[str, Any]:
    result = _empty_quote(symbol)
    chart = await fetch_yahoo_chart(symbol, range_str="1y", interval="1d", prepost=True)
    if chart:
        meta, closes, highs, lows, vols = chart
        tech = compute_bar_technicals(closes, highs, lows, vols)
        result.update(tech)
        # Prefer live regularMarketPrice / chartPreviousClose from meta when present
        reg_px = _safe_float(meta.get("regularMarketPrice"))
        if reg_px and reg_px > 0:
            result["price"] = round(reg_px, 4)
            prev = result["prev_close"] or _safe_float(meta.get("chartPreviousClose")) or reg_px
            if prev > 0:
                result["prev_close"] = round(prev, 4)
                result["change_1d_usd"] = round(reg_px - prev, 4)
                result["change_1d_pct"] = round(((reg_px - prev) / prev) * 100.0, 2)
        exch = _map_yf_exchange_to_tv(meta.get("exchangeName") or meta.get("fullExchangeName"))
        if exch:
            result["tv_exchange"] = exch
        qtype = meta.get("instrumentType")
        if qtype:
            result["quote_type"] = str(qtype).upper()
        h52 = _safe_float(meta.get("fiftyTwoWeekHigh"))
        l52 = _safe_float(meta.get("fiftyTwoWeekLow"))
        if h52 and h52 > 0:
            result["high_52w"] = round(h52, 2)
            if result["price"] > 0:
                result["pct_from_52w_high"] = round(((result["price"] - h52) / h52) * 100.0, 2)
        if l52 and l52 > 0:
            result["low_52w"] = round(l52, 2)

    if result["price"] == 0.0 and finnhub_api_key:
        client = get_http_client()
        try:
            resp = await client.get(
                "https://finnhub.io/api/v1/quote",
                params={"symbol": symbol},
                headers={"X-Finnhub-Token": finnhub_api_key},
                timeout=8.0,
            )
            if resp.status_code == 200:
                d = resp.json()
                c = float(d.get("c") or 0.0)
                pc = float(d.get("pc") or 0.0)
                if c > 0:
                    result["price"] = round(c, 4)
                    result["prev_close"] = round(pc, 4)
                    result["change_1d_usd"] = round(c - pc, 4)
                    result["change_1d_pct"] = round(((c - pc) / pc) * 100.0, 2) if pc > 0 else 0.0
        except Exception as exc:
            logger.warning("Finnhub quote fallback failed for %s: %s", symbol, redact_url_secrets(exc))

    return result


async def get_quotes_for_tickers(
    tickers: List[str],
    finnhub_api_key: str = "",
    force_refresh: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Fetch quotes + technicals concurrently with 2-min per-symbol LRU cache & singleflight coalescing."""
    clean_tickers = list(dict.fromkeys(s for t in tickers if (s := _valid_symbol(t))))
    if not clean_tickers:
        return {}

    now_ts = time.time()
    output: Dict[str, Dict[str, Any]] = {}
    to_fetch: List[str] = []

    for sym in clean_tickers:
        entry = _quote_cache.get(sym)
        if not force_refresh and entry is not None and (now_ts - entry[0]) < CACHE_TTL_SECONDS:
            _quote_cache.move_to_end(sym)
            output[sym] = entry[1]
        else:
            to_fetch.append(sym)

    if not to_fetch:
        return output

    sem = asyncio.Semaphore(12)

    async def _fetch_coalesced(sym: str) -> Tuple[str, Dict[str, Any]]:
        if not force_refresh:
            existing_task = _inflight_quotes.get(sym)
            if existing_task is not None and not existing_task.done():
                return sym, await existing_task

        async def _worker() -> Dict[str, Any]:
            async with sem:
                return await _fetch_single_ticker_quote(sym, finnhub_api_key)

        task = asyncio.create_task(_worker())
        _inflight_quotes[sym] = task
        try:
            q = await task
            # Only cache valid non-zero quotes (never negative-cache failed lookups for 120s)
            if q.get("price", 0.0) > 0:
                _lru_set(_quote_cache, sym, (time.time(), q))
            return sym, q
        finally:
            if _inflight_quotes.get(sym) is task:
                _inflight_quotes.pop(sym, None)

    fetched = await asyncio.gather(*(_fetch_coalesced(sym) for sym in to_fetch))
    for sym, q in fetched:
        output[sym] = q
    return output


async def get_deep_catalysts_for_tickers(
    tickers: List[str],
    quote_types: Optional[Dict[str, Optional[str]]] = None,
    quotes_map: Optional[Dict[str, Dict[str, Any]]] = None,
    force_refresh: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Return 6-hour cached earnings/analyst catalysts (concurrent, no negative-caching of errors)."""
    clean_syms = list(dict.fromkeys(s for t in tickers if (s := _valid_symbol(t))))
    if not clean_syms:
        return {}

    now_ts = time.time()
    out: Dict[str, Dict[str, Any]] = {}
    to_fetch: List[str] = []

    for sym in clean_syms:
        qt_raw = (quote_types or {}).get(sym) or ((quotes_map or {}).get(sym) or {}).get("quote_type")
        if str(qt_raw or "").upper() in ("ETF", "INDEX", "MUTUALFUND"):
            continue
        cached = _deep_catalyst_cache.get(sym)
        if not force_refresh and cached is not None and (now_ts - cached[0]) < DEEP_CATALYST_TTL_SECONDS:
            _deep_catalyst_cache.move_to_end(sym)
            out[sym] = cached[1]
        else:
            to_fetch.append(sym)

    if not to_fetch:
        return out

    sem = asyncio.Semaphore(8)

    async def _fetch_cat(sym: str) -> Tuple[str, Optional[Dict[str, Any]]]:
        async with sem:
            data = await _yahoo_get_json(
                f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{quote_plus(sym)}",
                params={"modules": "earningsHistory,upgradeDowngradeHistory"},
                timeout=8.0,
            )
            if not data:
                return sym, None
            results = (data.get("quoteSummary") or {}).get("result") or []
            if not results or not isinstance(results[0], dict):
                return sym, None
            r0 = results[0]
            earnings_beats: List[Dict[str, Any]] = []
            for item in ((r0.get("earningsHistory") or {}).get("history") or [])[-4:]:
                if not isinstance(item, dict):
                    continue
                surp = _safe_float(item.get("surprisePercent"))
                eps_a = _safe_float(item.get("epsActual"))
                eps_e = _safe_float(item.get("epsEstimate"))
                q_dt = (item.get("quarter") or {}).get("fmt") if isinstance(item.get("quarter"), dict) else None
                if surp is not None or eps_a is not None:
                    earnings_beats.append(
                        {
                            "quarter": str(q_dt or "")[:10],
                            "eps_actual": round(eps_a, 2) if eps_a is not None else None,
                            "eps_est": round(eps_e, 2) if eps_e is not None else None,
                            "surprise_pct": round(surp * 100.0, 1) if surp is not None else None,
                        }
                    )

            cutoff_ts = (datetime.now(timezone.utc) - timedelta(days=30)).timestamp()
            revisions: List[Dict[str, Any]] = []
            for item in ((r0.get("upgradeDowngradeHistory") or {}).get("history") or [])[:15]:
                if not isinstance(item, dict):
                    continue
                epoch = _safe_float(item.get("epochGradeDate"))
                if epoch is None or epoch < cutoff_ts:
                    continue
                revisions.append(
                    {
                        "date": datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d"),
                        "firm": str(item.get("firm") or "").strip(),
                        "action": str(item.get("action") or "").strip().lower(),
                        "to_grade": str(item.get("toGrade") or "").strip(),
                        "from_grade": str(item.get("fromGrade") or "").strip(),
                    }
                )
                if len(revisions) >= 5:
                    break

            return sym, {
                "earnings_surprises": earnings_beats,
                "recent_analyst_actions": revisions,
                "earnings_history": earnings_beats,
                "recent_revisions": revisions,
            }

    fetched = await asyncio.gather(*(_fetch_cat(s) for s in to_fetch))
    for sym, payload in fetched:
        if payload is not None:
            _lru_set(_deep_catalyst_cache, sym, (time.time(), payload))
            out[sym] = payload
    return out


async def fetch_macro_pulse(force_refresh: bool = False) -> Dict[str, Any]:
    """Fetch SPY, QQQ, ^VIX, and ^TNX concurrently with 2-min caching."""
    now_ts = time.time()
    if not force_refresh and _macro_cache["data"] and (now_ts - _macro_cache["ts"]) < CACHE_TTL_SECONDS:
        return _macro_cache["data"]

    symbols = {"SPY": "S&P 500 (SPY)", "QQQ": "Nasdaq 100 (QQQ)", "^VIX": "Volatility (VIX)", "^TNX": "10Y Treasury Yield"}

    async def _one(sym: str, label: str) -> Tuple[str, Optional[Dict[str, Any]]]:
        chart = await fetch_yahoo_chart(sym, range_str="5d", interval="1d", prepost=True)
        if not chart or not chart[1]:
            return sym, None
        closes = chart[1]
        curr = closes[-1]
        prev = closes[-2] if len(closes) >= 2 else curr
        chg_pct = ((curr - prev) / prev * 100.0) if prev > 0 else 0.0
        return sym, {"label": label, "price": round(curr, 2), "change_1d_pct": round(chg_pct, 2)}

    pairs = await asyncio.gather(*(_one(s, lbl) for s, lbl in symbols.items()))
    macro = {sym: data for sym, data in pairs if data is not None}
    if macro:
        _macro_cache["ts"] = time.time()
        _macro_cache["data"] = macro
    return macro


def _clean_text(raw: str, max_len: int = 240) -> str:
    txt = html.unescape(str(raw or ""))
    txt = _HTML_TAG_RE.sub(" ", txt)
    txt = _WHITESPACE_RE.sub(" ", txt).strip()
    return txt[:max_len]


def _normalize_title_key(title: str) -> str:
    return _NON_ALNUM_RE.sub("", title.lower())[:60]


def _parse_google_rss_xml(xml_bytes: bytes, max_items: int = 8) -> List[Dict[str, str]]:
    """Safe stdlib RSS parser (replaces feedparser, rejects DTD/entity expansion)."""
    if not xml_bytes or len(xml_bytes) > MAX_RSS_BYTES:
        return []
    head = xml_bytes[:512].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []
    items: List[Dict[str, str]] = []
    for node in root.findall(".//item")[:max_items]:
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        pub = (node.findtext("pubDate") or "").strip()
        desc = (node.findtext("description") or "").strip()
        src_el = node.find("source")
        src = (src_el.text or "").strip() if src_el is not None and src_el.text else "Google News"
        if title and is_safe_http_url(link):
            items.append(
                {"title": title, "url": link, "published_at": pub, "summary": desc, "source": src}
            )
    return items


async def fetch_news_for_ticker(
    symbol: str, finnhub_api_key: str = "", max_articles: int = 8
) -> List[Dict[str, Any]]:
    """Fetch recent news concurrently from Finnhub, Yahoo Search JSON, and Google News RSS."""
    symbol = _valid_symbol(symbol) or ""
    if not symbol:
        return []

    client = get_http_client()
    today = datetime.now(timezone.utc).date()
    from_date = (today - timedelta(days=3)).isoformat()
    to_date = today.isoformat()

    async def _fetch_finnhub() -> List[Dict[str, str]]:
        if not finnhub_api_key:
            return []
        try:
            resp = await client.get(
                "https://finnhub.io/api/v1/company-news",
                params={"symbol": symbol, "from": from_date, "to": to_date},
                headers={"X-Finnhub-Token": finnhub_api_key},
                timeout=8.0,
            )
            if resp.status_code != 200:
                return []
            out = []
            for item in (resp.json() or [])[:12]:
                ts = item.get("datetime")
                pub = (
                    datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
                    if isinstance(ts, (int, float))
                    else ""
                )
                out.append(
                    {
                        "title": item.get("headline", ""),
                        "url": item.get("url", ""),
                        "source": item.get("source", "Finnhub"),
                        "published_at": pub,
                        "summary": item.get("summary", ""),
                    }
                )
            return out
        except Exception as exc:
            logger.warning("Finnhub news error for %s: %s", symbol, redact_url_secrets(exc))
            return []

    async def _fetch_yahoo_news() -> List[Dict[str, str]]:
        data = await _yahoo_get_json(
            "https://query2.finance.yahoo.com/v1/finance/search",
            params={"q": symbol, "quotesCount": 0, "newsCount": 8},
            timeout=8.0,
        )
        if not data:
            return []
        out = []
        for item in (data.get("news") or [])[:8]:
            if not isinstance(item, dict):
                continue
            ts = item.get("providerPublishTime")
            pub = (
                datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
                if isinstance(ts, (int, float))
                else ""
            )
            out.append(
                {
                    "title": item.get("title") or "",
                    "url": item.get("link") or "",
                    "source": item.get("publisher") or "Yahoo Finance",
                    "published_at": pub,
                    "summary": "",
                }
            )
        return out

    async def _fetch_google_rss() -> List[Dict[str, str]]:
        rss_url = (
            f"https://news.google.com/rss/search?"
            f"q={quote_plus(symbol + ' stock when:3d')}&hl=en-US&gl=US&ceid=US:en"
        )
        try:
            resp = await client.get(
                rss_url,
                headers={"User-Agent": _YAHOO_HEADERS["User-Agent"]},
                timeout=8.0,
                follow_redirects=False,
            )
            if resp.status_code == 200 and len(resp.content) <= MAX_RSS_BYTES:
                return _parse_google_rss_xml(resp.content, max_items=8)
        except Exception as exc:
            logger.warning("Google News RSS error for %s: %s", symbol, redact_url_secrets(exc))
        return []

    fh_items, yf_items, rss_items = await asyncio.gather(
        _fetch_finnhub(), _fetch_yahoo_news(), _fetch_google_rss()
    )

    articles: List[Dict[str, Any]] = []
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()

    for raw in (*fh_items, *yf_items, *rss_items):
        clean_title = _clean_text(raw.get("title", ""), max_len=180)
        url = str(raw.get("url") or "").strip()
        if not clean_title or not is_safe_http_url(url):
            continue
        tkey = _normalize_title_key(clean_title)
        if tkey in seen_titles or url in seen_urls:
            continue
        seen_titles.add(tkey)
        seen_urls.add(url)
        articles.append(
            {
                "title": clean_title,
                "url": url,
                "source": _clean_text(raw.get("source") or "Market News", max_len=60),
                "published_at": str(raw.get("published_at") or "").strip(),
                "summary": _clean_text(raw.get("summary", ""), max_len=240),
            }
        )
        if len(articles) >= max_articles:
            break

    return articles


async def search_tickers(
    query: str, finnhub_api_key: str = "", limit: int = 12
) -> List[Dict[str, Any]]:
    """Search US equities & ETFs via Yahoo Search + Finnhub + local catalog (5-min LRU cached)."""
    q = (query or "").strip()
    if not q:
        return [dict(item) for item in POPULAR_US_TICKERS[:limit]]

    cache_key = f"{q.upper()}:{limit}"
    cached = _search_cache.get(cache_key)
    if cached is not None and (time.time() - cached[0]) < SEARCH_CACHE_TTL_SECONDS:
        _search_cache.move_to_end(cache_key)
        return cached[1]

    q_upper = q.upper()
    q_lower = q.lower()
    results: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def _add(sym: str, name: str, exch: str = "", qtype: str = "EQUITY") -> None:
        s = (sym or "").strip().upper()
        if not s or s in seen or len(s) > 12 or ":" in s:
            return
        seen.add(s)
        results.append(
            {"symbol": s, "name": (name or s).strip(), "exchange": (exch or "").strip(), "type": (qtype or "EQUITY").upper()}
        )

    for item in POPULAR_US_TICKERS:
        sym, name, exch = item["symbol"], item["name"], item["exchange"]
        if sym.startswith(q_upper) or q_lower in name.lower():
            _add(sym, name, exch, item["type"])

    yahoo_data = await _yahoo_get_json(
        "https://query2.finance.yahoo.com/v1/finance/search",
        params={"q": q, "quotesCount": max(limit, 12), "newsCount": 0, "enableFuzzyQuery": "true"},
        timeout=5.0,
    )
    if yahoo_data:
        for item in yahoo_data.get("quotes", []):
            qtype = (item.get("quoteType") or "").upper()
            if qtype not in ("EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY", ""):
                continue
            sym = (item.get("symbol") or "").strip().upper()
            if "." in sym and not sym.endswith((".A", ".B")):
                continue
            _add(
                sym,
                item.get("shortname") or item.get("longname") or sym,
                item.get("exchDisp") or item.get("exchange") or "",
                qtype or "EQUITY",
            )

    if len(results) < 5 and finnhub_api_key:
        client = get_http_client()
        try:
            resp = await client.get(
                "https://finnhub.io/api/v1/search",
                params={"q": q},
                headers={"X-Finnhub-Token": finnhub_api_key},
                timeout=5.0,
            )
            if resp.status_code == 200:
                for item in resp.json().get("result", [])[:15]:
                    sym = (item.get("symbol") or "").strip().upper()
                    if "." in sym and not sym.endswith((".A", ".B")):
                        continue
                    _add(sym, item.get("description") or sym, "US", item.get("type") or "EQUITY")
        except Exception as exc:
            logger.debug("Finnhub ticker search failed: %s", redact_url_secrets(exc))

    results.sort(
        key=lambda r: (
            0 if r["symbol"] == q_upper else (1 if r["symbol"].startswith(q_upper) else 2),
            len(r["symbol"]),
            r["symbol"],
        )
    )
    final = results[:limit]
    _lru_set(_search_cache, cache_key, (time.time(), final), max_size=128)
    return final
