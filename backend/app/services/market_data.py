"""Async market data service using pooled HTTPX (Yahoo Finance JSON + Finnhub + stdlib XML RSS)."""

import asyncio
from datetime import datetime, timedelta, timezone
import html
import logging
import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET

from app.database import now_iso
from app.services.concurrency import TTLCache
from app.services.http_client import get_http_client
from app.services.security import is_safe_http_url, redact_url_secrets

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 120
DEEP_CATALYST_TTL_SECONDS = 6 * 3600
SEARCH_CACHE_TTL_SECONDS = 300
MAX_CACHE_SYMBOLS = 256
MAX_RSS_BYTES = 1_000_000

_YAHOO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
}
_TICKER_RE = re.compile(r"^\^?[A-Z0-9][A-Z0-9.\-=]{0,14}$")
_HTML_TAG_RE, _WHITESPACE_RE, _NON_ALNUM_RE = re.compile(r"<[^>]+>"), re.compile(r"\s+"), re.compile(r"[^a-z0-9]+")

_fx_cache: Dict[str, Any] = {"rate": 34.50, "updated_at": None, "timestamp": 0.0, "source": "default"}
_fx_ttl = TTLCache(CACHE_TTL_SECONDS, max_size=2)
_macro_cache = TTLCache(CACHE_TTL_SECONDS, max_size=2)
_quote_cache = TTLCache(CACHE_TTL_SECONDS, max_size=MAX_CACHE_SYMBOLS)
_deep_catalyst_cache = TTLCache(DEEP_CATALYST_TTL_SECONDS, max_size=MAX_CACHE_SYMBOLS)
_search_cache = TTLCache(SEARCH_CACHE_TTL_SECONDS, max_size=128)

_YF_TO_TV_EXCHANGE: Dict[str, str] = {
    c: tv for tv, codes in (
        ("NASDAQ", ("NMS", "NGM", "NCM", "NAS", "NASDAQ")),
        ("NYSE", ("NYQ", "NYS", "NYSE")),
        ("AMEX", ("PCX", "ASE", "BTS", "ARCX", "BATS", "AMEX")),
        ("OTC", ("OQB", "OQX", "PNK", "OTC")),
    ) for c in codes
}

_POPULAR_US_TUPLES: List[Tuple[str, str, str]] = [
    ("AAPL", "Apple Inc.", "NASDAQ"), ("MSFT", "Microsoft Corporation", "NASDAQ"),
    ("NVDA", "NVIDIA Corporation", "NASDAQ"), ("GOOGL", "Alphabet Inc. Class A", "NASDAQ"),
    ("GOOG", "Alphabet Inc. Class C", "NASDAQ"), ("AMZN", "Amazon.com Inc.", "NASDAQ"),
    ("META", "Meta Platforms Inc.", "NASDAQ"), ("TSLA", "Tesla Inc.", "NASDAQ"),
    ("AVGO", "Broadcom Inc.", "NASDAQ"), ("TSM", "Taiwan Semiconductor Manufacturing", "NYSE"),
    ("ASML", "ASML Holding N.V.", "NASDAQ"), ("AMD", "Advanced Micro Devices Inc.", "NASDAQ"),
    ("NFLX", "Netflix Inc.", "NASDAQ"), ("MELI", "MercadoLibre Inc.", "NASDAQ"),
    ("PLTR", "Palantir Technologies Inc.", "NASDAQ"), ("CRWD", "CrowdStrike Holdings Inc.", "NASDAQ"),
    ("ORCL", "Oracle Corporation", "NYSE"), ("CRM", "Salesforce Inc.", "NYSE"),
    ("NOW", "ServiceNow Inc.", "NYSE"), ("COST", "Costco Wholesale Corporation", "NASDAQ"),
    ("WMT", "Walmart Inc.", "NYSE"), ("V", "Visa Inc.", "NYSE"), ("MA", "Mastercard Incorporated", "NYSE"),
    ("JPM", "JPMorgan Chase & Co.", "NYSE"), ("BRK-B", "Berkshire Hathaway Inc. Class B", "NYSE"),
    ("LLY", "Eli Lilly and Company", "NYSE"), ("UNH", "UnitedHealth Group Incorporated", "NYSE"),
    ("VOO", "Vanguard S&P 500 ETF", "NYSE ARCA"), ("SPY", "SPDR S&P 500 ETF Trust", "NYSE ARCA"),
    ("QQQ", "Invesco QQQ Trust (Nasdaq-100)", "NASDAQ"), ("QQQM", "Invesco NASDAQ 100 ETF", "NASDAQ"),
    ("VTI", "Vanguard Total Stock Market ETF", "NYSE ARCA"), ("SCHD", "Schwab U.S. Dividend Equity ETF", "NYSE ARCA"),
    ("SMH", "VanEck Semiconductor ETF", "NASDAQ"), ("SOXX", "iShares Semiconductor ETF", "NASDAQ"),
    ("VXUS", "Vanguard Total International Stock ETF", "NASDAQ"), ("GLD", "SPDR Gold Shares ETF", "NYSE ARCA"),
    ("IBIT", "iShares Bitcoin Trust ETF", "NASDAQ"), ("COIN", "Coinbase Global Inc.", "NASDAQ"),
    ("HOOD", "Robinhood Markets Inc.", "NASDAQ"), ("UBER", "Uber Technologies Inc.", "NYSE"),
    ("ARM", "Arm Holdings plc", "NASDAQ"), ("SPOT", "Spotify Technology S.A.", "NYSE"),
]
POPULAR_US_TICKERS: List[Dict[str, str]] = [{"symbol": s, "name": n, "exchange": e, "type": "ETF" if "ETF" in n else "EQUITY"} for s, n, e in _POPULAR_US_TUPLES]

_EMPTY_QUOTE_NULL_KEYS = (
    "tv_exchange", "change_5d_pct", "change_1m_pct", "high_52w", "low_52w",
    "pct_from_52w_high", "sma_50", "sma_200", "rsi_14", "rel_volume",
    "next_earnings_date", "days_until_earnings", "forward_pe", "target_mean_price",
    "target_low_price", "target_high_price", "recommendation_key", "quote_type",
    "sector", "revenue_growth_pct", "earnings_growth_pct", "operating_margin_pct",
    "profit_margin_pct", "free_cashflow_usd", "debt_to_equity", "peg_ratio",
    "price_to_sales", "beta", "short_pct_float",
)


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool): return None
    if isinstance(val, dict) and "raw" in val: val = val["raw"]
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _valid_symbol(raw: str) -> Optional[str]:
    sym = str(raw or "").strip().upper()
    return sym if sym and _TICKER_RE.match(sym) else None


def _map_yf_exchange_to_tv(raw: Any) -> Optional[str]:
    return _YF_TO_TV_EXCHANGE.get(str(raw).strip().upper()) if raw else None


def _compute_rsi(prices: List[float], period: int = 14) -> Optional[float]:
    if len(prices) < period + 1: return None
    diffs = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    avg_g = sum(d for d in diffs[:period] if d > 0) / period
    avg_l = sum(-d for d in diffs[:period] if d < 0) / period
    for d in diffs[period:]:
        avg_g = (avg_g * (period - 1) + max(d, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0.0)) / period
    return 100.0 if avg_l == 0 else round(100.0 - 100.0 / (1.0 + avg_g / avg_l), 1)


def _empty_quote(symbol: str) -> Dict[str, Any]:
    return {"ticker": symbol, "price": 0.0, "prev_close": 0.0, "change_1d_usd": 0.0, "change_1d_pct": 0.0, **dict.fromkeys(_EMPTY_QUOTE_NULL_KEYS)}


async def _yahoo_get_json(url: str, params: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
    try:
        resp = await get_http_client().get(url, params=params, headers=_YAHOO_HEADERS, timeout=timeout)
        if resp.status_code == 200 and isinstance(d := resp.json(), dict): return d
    except Exception as exc:
        logger.debug("Yahoo JSON request failed (%s): %s", url, redact_url_secrets(exc))
    return None


async def fetch_yahoo_chart(symbol: str, range_str: str = "1y", interval: str = "1d", prepost: bool = True) -> Optional[Tuple[Dict[str, Any], List[float], List[float], List[float], List[float]]]:
    sym = _valid_symbol(symbol)
    if not sym: return None
    data = await _yahoo_get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote_plus(sym)}", params={"range": range_str, "interval": interval, "includePrePost": "true" if prepost else "false"})
    results = ((data or {}).get("chart") or {}).get("result") or []
    if not results or not isinstance(results[0], dict): return None
    r0 = results[0]
    ql = (r0.get("indicators") or {}).get("quote") or [{}]
    q0 = ql[0] if ql and isinstance(ql[0], dict) else {}
    _fl = lambda k: [float(x) for x in (q0.get(k) or []) if x is not None and math.isfinite(float(x))]  # noqa: E731
    return (r0.get("meta") or {}), _fl("close"), _fl("high"), _fl("low"), _fl("volume")


def compute_bar_technicals(closes: List[float], highs: Optional[List[float]] = None, lows: Optional[List[float]] = None, vols: Optional[List[float]] = None) -> Dict[str, Any]:
    if not closes: return {}
    curr, prev = closes[-1], (closes[-2] if len(closes) >= 2 else closes[-1])
    out: Dict[str, Any] = {
        "price": round(curr, 4), "prev_close": round(prev, 4), "change_1d_usd": round(curr - prev, 4),
        "change_1d_pct": round(((curr - prev) / prev) * 100.0, 2) if prev > 0 else 0.0,
        "rsi_14": _compute_rsi(closes, 14),
    }
    for k, n in (("change_5d_pct", 6), ("change_1m_pct", 22), ("change_3m_pct", 60)):
        if len(closes) >= n and closes[-n] > 0: out[k] = round(((curr - closes[-n]) / closes[-n]) * 100.0, 2)
    if len(closes) >= 50:
        sma50 = sum(closes[-50:]) / 50.0
        out["sma_50"] = round(sma50, 2)
        if sma50 > 0: out["dist_sma50_pct"] = round(((curr - sma50) / sma50) * 100.0, 2)
    if len(closes) >= 200: out["sma_200"] = round(sum(closes[-200:]) / 200.0, 2)
    if highs:
        h52 = max(highs)
        out["high_52w"] = round(h52, 2)
        if h52 > 0: out["pct_from_52w_high"] = round(((curr - h52) / h52) * 100.0, 2)
    if lows: out["low_52w"] = round(min(lows), 2)
    if vols and len(vols) >= 21 and (avg20 := sum(vols[-21:-1]) / 20.0) > 0:
        out["rel_volume"] = round(vols[-1] / avg20, 2)
    return out


async def _fetch_fx_live() -> Dict[str, Any]:
    global _fx_cache
    now_ts, rate, source = time.time(), None, "yahoo"
    if chart := await fetch_yahoo_chart("USDTHB=X", range_str="5d", interval="1d", prepost=False):
        cand = _safe_float(chart[0].get("regularMarketPrice")) or (chart[1][-1] if chart[1] else None)
        if cand and 20.0 < cand < 60.0: rate = round(cand, 4)
    if rate is None:
        try:
            resp = await get_http_client().get("https://open.er-api.com/v6/latest/USD", timeout=8.0)
            if resp.status_code == 200 and (thb := _safe_float((resp.json().get("rates") or {}).get("THB"))) and 20.0 < thb < 60.0:
                rate, source = round(thb, 4), "open.er-api"
        except Exception as exc:
            logger.warning("Fallback FX lookup failed: %s", redact_url_secrets(exc))
    if rate is not None:
        _fx_cache = {"rate": rate, "updated_at": now_iso(), "timestamp": now_ts, "source": source, "ttl_seconds": CACHE_TTL_SECONDS}
    elif _fx_cache["updated_at"] is None:
        _fx_cache["updated_at"] = now_iso()
    return _fx_cache


async def get_usd_thb_rate(force_refresh: bool = False) -> Dict[str, Any]:
    return await _fx_ttl.get_or_fetch("fx", _fetch_fx_live, force_refresh=force_refresh, should_cache=lambda r: r.get("timestamp", 0) > 0)


async def _fetch_single_ticker_quote(symbol: str, finnhub_api_key: str = "") -> Dict[str, Any]:
    res = _empty_quote(symbol)
    if chart := await fetch_yahoo_chart(symbol, range_str="1y", interval="1d", prepost=True):
        meta, closes, highs, lows, vols = chart
        res.update(compute_bar_technicals(closes, highs, lows, vols))
        if (reg := _safe_float(meta.get("regularMarketPrice"))) and reg > 0:
            res["price"] = round(reg, 4)
            prev = res["prev_close"] or _safe_float(meta.get("chartPreviousClose")) or reg
            if prev > 0:
                res.update({"prev_close": round(prev, 4), "change_1d_usd": round(reg - prev, 4), "change_1d_pct": round(((reg - prev) / prev) * 100.0, 2)})
        if exch := _map_yf_exchange_to_tv(meta.get("exchangeName") or meta.get("fullExchangeName")): res["tv_exchange"] = exch
        if qtype := meta.get("instrumentType"): res["quote_type"] = str(qtype).upper()
        if (h52 := _safe_float(meta.get("fiftyTwoWeekHigh"))) and h52 > 0:
            res["high_52w"] = round(h52, 2)
            if res["price"] > 0: res["pct_from_52w_high"] = round(((res["price"] - h52) / h52) * 100.0, 2)
        if (l52 := _safe_float(meta.get("fiftyTwoWeekLow"))) and l52 > 0: res["low_52w"] = round(l52, 2)

    if res["price"] == 0.0 and finnhub_api_key:
        try:
            resp = await get_http_client().get("https://finnhub.io/api/v1/quote", params={"symbol": symbol}, headers={"X-Finnhub-Token": finnhub_api_key}, timeout=8.0)
            if resp.status_code == 200:
                d = resp.json()
                c, pc = float(d.get("c") or 0.0), float(d.get("pc") or 0.0)
                if c > 0:
                    res.update({"price": round(c, 4), "prev_close": round(pc, 4), "change_1d_usd": round(c - pc, 4), "change_1d_pct": round(((c - pc) / pc) * 100.0, 2) if pc > 0 else 0.0})
        except Exception as exc:
            logger.warning("Finnhub quote fallback failed for %s: %s", symbol, redact_url_secrets(exc))
    return res


async def get_quotes_for_tickers(tickers: List[str], finnhub_api_key: str = "", force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    clean = list(dict.fromkeys(s for t in tickers if (s := _valid_symbol(t))))
    if not clean: return {}
    out, to_fetch = _quote_cache.split(clean, force_refresh)
    if not to_fetch: return out
    sem = asyncio.Semaphore(12)

    async def _one(sym: str) -> Tuple[str, Dict[str, Any]]:
        async def _w() -> Dict[str, Any]:
            async with sem: return await _fetch_single_ticker_quote(sym, finnhub_api_key)
        return sym, await _quote_cache.get_or_fetch(sym, _w, force_refresh=force_refresh, should_cache=lambda r: r.get("price", 0.0) > 0)

    out.update(await asyncio.gather(*(_one(s) for s in to_fetch)))
    return out


async def get_deep_catalysts_for_tickers(tickers: List[str], quote_types: Optional[Dict[str, Optional[str]]] = None, quotes_map: Optional[Dict[str, Dict[str, Any]]] = None, force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    clean = list(dict.fromkeys(s for t in tickers if (s := _valid_symbol(t))))
    eligible = [s for s in clean if str((quote_types or {}).get(s) or ((quotes_map or {}).get(s) or {}).get("quote_type") or "").upper() not in ("ETF", "INDEX", "MUTUALFUND")]
    out, to_fetch = _deep_catalyst_cache.split(eligible, force_refresh)
    if not to_fetch: return out
    sem = asyncio.Semaphore(8)

    async def _cat(sym: str) -> Tuple[str, Optional[Dict[str, Any]]]:
        async with sem:
            data = await _yahoo_get_json(f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{quote_plus(sym)}", params={"modules": "earningsHistory,upgradeDowngradeHistory"}, timeout=8.0)
            results = ((data or {}).get("quoteSummary") or {}).get("result") or []
            if not results or not isinstance(results[0], dict): return sym, None
            r0, cutoff = results[0], (datetime.now(timezone.utc) - timedelta(days=30)).timestamp()
            beats = [
                {"quarter": str((it.get("quarter") or {}).get("fmt") if isinstance(it.get("quarter"), dict) else "")[:10],
                 "eps_actual": round(eps_a, 2) if eps_a is not None else None,
                 "eps_est": round(eps_e, 2) if (eps_e := _safe_float(it.get("epsEstimate"))) is not None else None,
                 "surprise_pct": round(surp * 100.0, 1) if surp is not None else None}
                for it in ((r0.get("earningsHistory") or {}).get("history") or [])[-4:]
                if isinstance(it, dict) and ((surp := _safe_float(it.get("surprisePercent"))) is not None or (eps_a := _safe_float(it.get("epsActual"))) is not None)
            ]
            revs = [
                {"date": datetime.fromtimestamp(ep, tz=timezone.utc).strftime("%Y-%m-%d"),
                 "firm": str(it.get("firm") or "").strip(), "action": str(it.get("action") or "").strip().lower(),
                 "to_grade": str(it.get("toGrade") or "").strip(), "from_grade": str(it.get("fromGrade") or "").strip()}
                for it in ((r0.get("upgradeDowngradeHistory") or {}).get("history") or [])[:15]
                if isinstance(it, dict) and (ep := _safe_float(it.get("epochGradeDate"))) is not None and ep >= cutoff
            ][:5]
            return sym, {"earnings_surprises": beats, "recent_analyst_actions": revs}

    for sym, payload in await asyncio.gather(*(_cat(s) for s in to_fetch)):
        if payload is not None:
            _deep_catalyst_cache.set(sym, payload)
            out[sym] = payload
    return out


async def fetch_macro_pulse(force_refresh: bool = False) -> Dict[str, Any]:
    symbols = {"SPY": "S&P 500 (SPY)", "QQQ": "Nasdaq 100 (QQQ)", "^VIX": "Volatility (VIX)", "^TNX": "10Y Treasury Yield"}

    async def _fetch() -> Dict[str, Any]:
        async def _one(sym: str, label: str) -> Tuple[str, Optional[Dict[str, Any]]]:
            chart = await fetch_yahoo_chart(sym, range_str="5d", interval="1d", prepost=True)
            if not chart or not chart[1]: return sym, None
            c, p = chart[1][-1], chart[1][-2] if len(chart[1]) >= 2 else chart[1][-1]
            return sym, {"label": label, "price": round(c, 2), "change_1d_pct": round(((c - p) / p * 100.0) if p > 0 else 0.0, 2)}
        return {s: d for s, d in await asyncio.gather(*(_one(s, l) for s, l in symbols.items())) if d is not None}

    return await _macro_cache.get_or_fetch("macro", _fetch, force_refresh=force_refresh)


def _clean_text(raw: str, max_len: int = 240) -> str:
    return _WHITESPACE_RE.sub(" ", _HTML_TAG_RE.sub(" ", html.unescape(str(raw or "")))).strip()[:max_len]


def _normalize_title_key(title: str) -> str:
    return _NON_ALNUM_RE.sub("", title.lower())[:60]


def _parse_google_rss_xml(xml_bytes: bytes, max_items: int = 8) -> List[Dict[str, str]]:
    if not xml_bytes or len(xml_bytes) > MAX_RSS_BYTES or b"<!DOCTYPE" in xml_bytes[:512].upper() or b"<!ENTITY" in xml_bytes[:512].upper():
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []
    out: List[Dict[str, str]] = []
    for n in root.findall(".//item")[:max_items]:
        title, link = (n.findtext("title") or "").strip(), (n.findtext("link") or "").strip()
        src_el = n.find("source")
        if title and is_safe_http_url(link):
            out.append({"title": title, "url": link, "published_at": (n.findtext("pubDate") or "").strip(), "summary": (n.findtext("description") or "").strip(), "source": (src_el.text or "").strip() if src_el is not None and src_el.text else "Google News"})
    return out


def _epoch_to_iso(ts: Any) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat() if isinstance(ts, (int, float)) else ""


async def fetch_news_for_ticker(symbol: str, finnhub_api_key: str = "", max_articles: int = 8) -> List[Dict[str, Any]]:
    symbol = _valid_symbol(symbol) or ""
    if not symbol: return []
    client, today = get_http_client(), datetime.now(timezone.utc).date()

    async def _finnhub() -> List[Dict[str, str]]:
        if not finnhub_api_key: return []
        try:
            r = await client.get("https://finnhub.io/api/v1/company-news", params={"symbol": symbol, "from": (today - timedelta(days=3)).isoformat(), "to": today.isoformat()}, headers={"X-Finnhub-Token": finnhub_api_key}, timeout=8.0)
            if r.status_code != 200: return []
            return [{"title": it.get("headline", ""), "url": it.get("url", ""), "source": it.get("source", "Finnhub"), "published_at": _epoch_to_iso(it.get("datetime")), "summary": it.get("summary", "")} for it in (r.json() or [])[:12]]
        except Exception as exc:
            logger.warning("Finnhub news error for %s: %s", symbol, redact_url_secrets(exc))
            return []

    async def _yahoo() -> List[Dict[str, str]]:
        d = await _yahoo_get_json("https://query2.finance.yahoo.com/v1/finance/search", params={"q": symbol, "quotesCount": 0, "newsCount": 8}, timeout=8.0)
        return [{"title": it.get("title") or "", "url": it.get("link") or "", "source": it.get("publisher") or "Yahoo Finance", "published_at": _epoch_to_iso(it.get("providerPublishTime")), "summary": ""} for it in ((d or {}).get("news") or [])[:8] if isinstance(it, dict)]

    async def _rss() -> List[Dict[str, str]]:
        try:
            r = await client.get(f"https://news.google.com/rss/search?q={quote_plus(symbol + ' stock when:3d')}&hl=en-US&gl=US&ceid=US:en", headers={"User-Agent": _YAHOO_HEADERS["User-Agent"]}, timeout=8.0, follow_redirects=False)
            if r.status_code == 200 and len(r.content) <= MAX_RSS_BYTES: return _parse_google_rss_xml(r.content, max_items=8)
        except Exception as exc:
            logger.warning("Google News RSS error for %s: %s", symbol, redact_url_secrets(exc))
        return []

    fh, yf, rss = await asyncio.gather(_finnhub(), _yahoo(), _rss())
    articles, seen_t, seen_u = [], set(), set()
    for raw in (*fh, *yf, *rss):
        title, url = _clean_text(raw.get("title", ""), 180), str(raw.get("url") or "").strip()
        if not title or not is_safe_http_url(url): continue
        tk = _normalize_title_key(title)
        if tk in seen_t or url in seen_u: continue
        seen_t.add(tk); seen_u.add(url)
        articles.append({"title": title, "url": url, "source": _clean_text(raw.get("source") or "Market News", 60), "published_at": str(raw.get("published_at") or "").strip(), "summary": _clean_text(raw.get("summary", ""), 240)})
        if len(articles) >= max_articles: break
    return articles


async def search_tickers(query: str, finnhub_api_key: str = "", limit: int = 12) -> List[Dict[str, Any]]:
    q = (query or "").strip()
    if not q: return [dict(it) for it in POPULAR_US_TICKERS[:limit]]
    key = f"{q.upper()}:{limit}"
    hit, cached = _search_cache.get(key)
    if hit: return cached
    qu, ql, results, seen = q.upper(), q.lower(), [], set()

    def _add(sym: str, name: str, exch: str = "", qtype: str = "EQUITY") -> None:
        s = (sym or "").strip().upper()
        if s and s not in seen and len(s) <= 12 and ":" not in s:
            seen.add(s)
            results.append({"symbol": s, "name": (name or s).strip(), "exchange": (exch or "").strip(), "type": (qtype or "EQUITY").upper()})

    for it in POPULAR_US_TICKERS:
        if it["symbol"].startswith(qu) or ql in it["name"].lower(): _add(it["symbol"], it["name"], it["exchange"], it["type"])

    if yd := await _yahoo_get_json("https://query2.finance.yahoo.com/v1/finance/search", params={"q": q, "quotesCount": max(limit, 12), "newsCount": 0, "enableFuzzyQuery": "true"}, timeout=5.0):
        for it in yd.get("quotes", []):
            qt, sym = (it.get("quoteType") or "").upper(), (it.get("symbol") or "").strip().upper()
            if qt in ("EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY", "") and ("." not in sym or sym.endswith((".A", ".B"))):
                _add(sym, it.get("shortname") or it.get("longname") or sym, it.get("exchDisp") or it.get("exchange") or "", qt or "EQUITY")

    if len(results) < 5 and finnhub_api_key:
        try:
            r = await get_http_client().get("https://finnhub.io/api/v1/search", params={"q": q}, headers={"X-Finnhub-Token": finnhub_api_key}, timeout=5.0)
            if r.status_code == 200:
                for it in r.json().get("result", [])[:15]:
                    sym = (it.get("symbol") or "").strip().upper()
                    if "." not in sym or sym.endswith((".A", ".B")): _add(sym, it.get("description") or sym, "US", it.get("type") or "EQUITY")
        except Exception as exc:
            logger.debug("Finnhub ticker search failed: %s", redact_url_secrets(exc))

    results.sort(key=lambda r: (0 if r["symbol"] == qu else (1 if r["symbol"].startswith(qu) else 2), len(r["symbol"]), r["symbol"]))
    final = results[:limit]
    _search_cache.set(key, final)
    return final
