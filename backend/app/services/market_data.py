import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import feedparser
import httpx
import yfinance as yf

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 120  # 2 minutes

_fx_cache: Dict[str, Any] = {
    "rate": 34.50,
    "updated_at": None,
    "timestamp": 0.0,
    "source": "default",
}

_quote_cache: Dict[str, Dict[str, Any]] = {}
_quote_cache_ts: float = 0.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def get_usd_thb_rate(force_refresh: bool = False) -> Dict[str, Any]:
    """Return USD/THB rate cached for 2 minutes, with manual force_refresh support."""
    global _fx_cache
    now_ts = time.time()
    if (
        not force_refresh
        and _fx_cache["updated_at"] is not None
        and (now_ts - _fx_cache["timestamp"]) < CACHE_TTL_SECONDS
    ):
        return _fx_cache

    rate: Optional[float] = None
    source = "yfinance"

    # 1. Try Yahoo Finance USDTHB=X
    try:
        t = yf.Ticker("USDTHB=X")
        fi = getattr(t, "fast_info", None)
        last_price = None
        if fi is not None:
            last_price = getattr(fi, "last_price", None) or (
                fi.get("lastPrice") if isinstance(fi, dict) else None
            )
        if not last_price:
            hist = t.history(period="5d")
            if not hist.empty:
                last_price = float(hist["Close"].iloc[-1])
        if last_price and 20.0 < float(last_price) < 60.0:
            rate = round(float(last_price), 4)
    except Exception as exc:
        logger.warning("yfinance USDTHB=X lookup failed: %s", exc)

    # 2. Fallback to open ER API if yfinance failed
    if rate is None:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get("https://open.er-api.com/v6/latest/USD")
                if resp.status_code == 200:
                    data = resp.json()
                    thb = data.get("rates", {}).get("THB")
                    if thb and 20.0 < float(thb) < 60.0:
                        rate = round(float(thb), 4)
                        source = "open.er-api"
        except Exception as exc:
            logger.warning("Fallback FX lookup failed: %s", exc)

    if rate is not None:
        _fx_cache = {
            "rate": rate,
            "updated_at": _now_iso(),
            "timestamp": now_ts,
            "source": source,
            "ttl_seconds": CACHE_TTL_SECONDS,
        }
    elif _fx_cache["updated_at"] is None:
        _fx_cache["updated_at"] = _now_iso()
        _fx_cache["timestamp"] = now_ts

    return _fx_cache


def _compute_rsi(prices: List[float], period: int = 14) -> Optional[float]:
    if len(prices) < period + 1:
        return None
    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [abs(min(d, 0.0)) for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def _fetch_single_ticker_yf_quant(symbol: str) -> Dict[str, Any]:
    """Fetch quote + high-signal technicals & catalysts from yfinance."""
    result: Dict[str, Any] = {
        "ticker": symbol,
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
    }
    try:
        tk = yf.Ticker(symbol)
        hist = tk.history(period="1y", interval="1d", prepost=True)
        if not hist.empty and "Close" in hist:
            closes = [float(x) for x in hist["Close"].dropna().tolist()]
            if closes:
                curr = closes[-1]
                prev = closes[-2] if len(closes) >= 2 else curr
                result["price"] = round(curr, 4)
                result["prev_close"] = round(prev, 4)
                result["change_1d_usd"] = round(curr - prev, 4)
                result["change_1d_pct"] = (
                    round(((curr - prev) / prev) * 100.0, 2) if prev else 0.0
                )
                if len(closes) >= 6:
                    c5 = closes[-6]
                    if c5:
                        result["change_5d_pct"] = round(((curr - c5) / c5) * 100.0, 2)
                if len(closes) >= 22:
                    c1m = closes[-22]
                    if c1m:
                        result["change_1m_pct"] = round(((curr - c1m) / c1m) * 100.0, 2)
                if len(closes) >= 50:
                    result["sma_50"] = round(sum(closes[-50:]) / 50.0, 2)
                if len(closes) >= 200:
                    result["sma_200"] = round(sum(closes[-200:]) / 200.0, 2)

                result["rsi_14"] = _compute_rsi(closes, 14)

                highs = [float(x) for x in hist["High"].dropna().tolist()] if "High" in hist else closes
                lows = [float(x) for x in hist["Low"].dropna().tolist()] if "Low" in hist else closes
                if highs and lows:
                    h52 = max(highs)
                    l52 = min(lows)
                    result["high_52w"] = round(h52, 2)
                    result["low_52w"] = round(l52, 2)
                    if h52 > 0:
                        result["pct_from_52w_high"] = round(((curr - h52) / h52) * 100.0, 2)

            if "Volume" in hist:
                vols = [float(x) for x in hist["Volume"].dropna().tolist() if x > 0]
                if len(vols) >= 20:
                    avg_v20 = sum(vols[-20:]) / 20.0
                    if avg_v20 > 0:
                        result["rel_volume"] = round(vols[-1] / avg_v20, 2)

        # Optional fundamentals & analyst targets from tk.info (best-effort)
        try:
            info = tk.info or {}
            # Check pre-market or regular market price if newer
            pre_price = info.get("preMarketPrice") or info.get("regularMarketPrice") or info.get("currentPrice")
            prev_c = info.get("regularMarketPreviousClose") or info.get("previousClose")
            if pre_price and float(pre_price) > 0:
                p = float(pre_price)
                result["price"] = round(p, 4)
                if prev_c and float(prev_c) > 0:
                    pc = float(prev_c)
                    result["prev_close"] = round(pc, 4)
                    result["change_1d_usd"] = round(p - pc, 4)
                    result["change_1d_pct"] = round(((p - pc) / pc) * 100.0, 2)

            if info.get("forwardPE"):
                result["forward_pe"] = round(float(info["forwardPE"]), 2)
            if info.get("targetMeanPrice"):
                result["target_mean_price"] = round(float(info["targetMeanPrice"]), 2)
            if info.get("targetLowPrice"):
                result["target_low_price"] = round(float(info["targetLowPrice"]), 2)
            if info.get("targetHighPrice"):
                result["target_high_price"] = round(float(info["targetHighPrice"]), 2)
            if info.get("recommendationKey"):
                result["recommendation_key"] = str(info["recommendationKey"]).upper()

            # Earnings date extraction
            cal = getattr(tk, "calendar", None)
            earnings_dt: Optional[datetime] = None
            if isinstance(cal, dict) and "Earnings Date" in cal:
                ed_list = cal["Earnings Date"]
                if ed_list:
                    first_ed = ed_list[0]
                    if hasattr(first_ed, "strftime"):
                        earnings_dt = datetime(
                            first_ed.year, first_ed.month, first_ed.day, tzinfo=timezone.utc
                        )
            if earnings_dt is None and info.get("earningsTimestamp"):
                earnings_dt = datetime.fromtimestamp(
                    int(info["earningsTimestamp"]), tz=timezone.utc
                )
            if earnings_dt:
                now_utc = datetime.now(timezone.utc)
                days_diff = (earnings_dt.date() - now_utc.date()).days
                if -2 <= days_diff <= 120:
                    result["next_earnings_date"] = earnings_dt.strftime("%Y-%m-%d")
                    result["days_until_earnings"] = days_diff
        except Exception as info_exc:
            logger.debug("Optional yfinance info lookup skipped for %s: %s", symbol, info_exc)

    except Exception as exc:
        logger.warning("yfinance quant fetch failed for %s: %s", symbol, exc)

    return result


async def get_quotes_for_tickers(
    tickers: List[str], finnhub_api_key: str = "", force_refresh: bool = False
) -> Dict[str, Dict[str, Any]]:
    """Return quotes for tickers with 2-minute caching."""
    global _quote_cache, _quote_cache_ts
    now_ts = time.time()
    clean_tickers = sorted({t.strip().upper() for t in tickers if t.strip()})
    if not clean_tickers:
        return {}

    if (
        not force_refresh
        and (now_ts - _quote_cache_ts) < CACHE_TTL_SECONDS
        and all(t in _quote_cache for t in clean_tickers)
    ):
        return {t: _quote_cache[t] for t in clean_tickers}

    results: Dict[str, Dict[str, Any]] = {}
    for sym in clean_tickers:
        q = _fetch_single_ticker_yf_quant(sym)
        # If Finnhub key is available and price is still 0, fallback/enrich with Finnhub /quote
        if finnhub_api_key and q["price"] <= 0:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    r = await client.get(
                        "https://finnhub.io/api/v1/quote",
                        params={"symbol": sym, "token": finnhub_api_key},
                    )
                    if r.status_code == 200:
                        d = r.json()
                        if d.get("c") and float(d["c"]) > 0:
                            q["price"] = round(float(d["c"]), 4)
                            q["prev_close"] = round(float(d.get("pc") or d["c"]), 4)
                            q["change_1d_usd"] = round(float(d.get("d") or 0.0), 4)
                            q["change_1d_pct"] = round(float(d.get("dp") or 0.0), 2)
            except Exception as exc:
                logger.warning("Finnhub quote fallback failed for %s: %s", sym, exc)

        results[sym] = q
        _quote_cache[sym] = q

    _quote_cache_ts = now_ts
    return results


async def fetch_macro_pulse() -> Dict[str, Any]:
    """Fetch compact pre-market macro pulse (SPY, QQQ, VIX, 10Y Yield)."""
    macro_symbols = {
        "SPY": "S&P 500 ETF",
        "QQQ": "Nasdaq 100 ETF",
        "^VIX": "CBOE Volatility Index",
        "^TNX": "US 10Y Treasury Yield",
    }
    pulse: Dict[str, Any] = {}
    for sym, label in macro_symbols.items():
        try:
            tk = yf.Ticker(sym)
            hist = tk.history(period="5d", interval="1d", prepost=True)
            if not hist.empty and "Close" in hist:
                closes = [float(x) for x in hist["Close"].dropna().tolist()]
                if closes:
                    curr = closes[-1]
                    prev = closes[-2] if len(closes) >= 2 else curr
                    pct = round(((curr - prev) / prev) * 100.0, 2) if prev else 0.0
                    pulse[sym] = {
                        "label": label,
                        "price": round(curr, 2),
                        "change_1d_pct": pct,
                    }
        except Exception as exc:
            logger.debug("Macro pulse fetch skipped for %s: %s", sym, exc)
    return pulse


def _clean_text(text: str, max_words: int = 140) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", str(text))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    words = cleaned.split(" ")
    if len(words) > max_words:
        return " ".join(words[:max_words]) + "..."
    return cleaned


def _normalize_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())[:55]


async def fetch_news_for_ticker(
    symbol: str, finnhub_api_key: str = "", max_articles: int = 8
) -> List[Dict[str, Any]]:
    """Aggregate & deduplicate recent news for a ticker from Finnhub, Yahoo Finance, and Google News RSS."""
    articles: List[Dict[str, Any]] = []
    seen_keys = set()

    def _add_article(
        title: str,
        url: str,
        source: str,
        published_at: str,
        summary: str = "",
    ):
        if not title or not url:
            return
        tkey = _normalize_title_key(title)
        if not tkey or tkey in seen_keys:
            return
        seen_keys.add(tkey)
        articles.append(
            {
                "title": title.strip(),
                "url": url.strip(),
                "source": (source or "News").strip(),
                "published_at": published_at,
                "summary": _clean_text(summary, max_words=140),
            }
        )

    # 1. Finnhub Company News (last 2 days)
    if finnhub_api_key:
        try:
            now_dt = datetime.now(timezone.utc)
            from_str = (now_dt - timedelta(days=2)).strftime("%Y-%m-%d")
            to_str = now_dt.strftime("%Y-%m-%d")
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    "https://finnhub.io/api/v1/company-news",
                    params={
                        "symbol": symbol,
                        "from": from_str,
                        "to": to_str,
                        "token": finnhub_api_key,
                    },
                )
                if resp.status_code == 200:
                    items = resp.json()
                    if isinstance(items, list):
                        for item in items[:10]:
                            dt_iso = (
                                datetime.fromtimestamp(
                                    int(item["datetime"]), tz=timezone.utc
                                ).isoformat()
                                if item.get("datetime")
                                else _now_iso()
                            )
                            _add_article(
                                title=item.get("headline", ""),
                                url=item.get("url", ""),
                                source=item.get("source", "Finnhub"),
                                published_at=dt_iso,
                                summary=item.get("summary", ""),
                            )
        except Exception as exc:
            logger.warning("Finnhub news fetch failed for %s: %s", symbol, exc)

    # 2. Yahoo Finance Ticker News
    try:
        tk = yf.Ticker(symbol)
        yf_news = getattr(tk, "news", None) or []
        for item in yf_news[:8]:
            # Handle both legacy flat dict and nested content dict in newer yfinance
            content = item.get("content") if isinstance(item, dict) and "content" in item else item
            if not isinstance(content, dict):
                continue
            title = content.get("title") or ""
            url = (
                (content.get("canonicalUrl") or {}).get("url")
                or (content.get("clickThroughUrl") or {}).get("url")
                or content.get("link")
                or ""
            )
            publisher = (
                (content.get("provider") or {}).get("displayName")
                or content.get("publisher")
                or "Yahoo Finance"
            )
            summary = content.get("summary") or content.get("description") or ""
            pub_time = (
                content.get("pubDate")
                or (
                    datetime.fromtimestamp(
                        int(content["providerPublishTime"]), tz=timezone.utc
                    ).isoformat()
                    if content.get("providerPublishTime")
                    else _now_iso()
                )
            )
            _add_article(
                title=title,
                url=url,
                source=publisher,
                published_at=str(pub_time),
                summary=summary,
            )
    except Exception as exc:
        logger.warning("yfinance news fetch failed for %s: %s", symbol, exc)

    # 3. Google News RSS (Breaking 24h-48h headlines)
    try:
        rss_query = quote_plus(f"{symbol} stock when:2d")
        rss_url = f"https://news.google.com/rss/search?q={rss_query}&hl=en-US&gl=US&ceid=US:en"
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            resp = await client.get(rss_url)
            if resp.status_code == 200:
                feed = feedparser.parse(resp.text)
                for entry in (feed.entries or [])[:8]:
                    raw_title = entry.get("title", "")
                    source_name = "Google News"
                    if " - " in raw_title:
                        parts = raw_title.rsplit(" - ", 1)
                        raw_title = parts[0]
                        source_name = parts[1]
                    _add_article(
                        title=raw_title,
                        url=entry.get("link", ""),
                        source=source_name,
                        published_at=entry.get("published", _now_iso()),
                        summary=entry.get("summary", ""),
                    )
    except Exception as exc:
        logger.warning("Google News RSS fetch failed for %s: %s", symbol, exc)

    return articles[:max_articles]


POPULAR_US_TICKERS: List[Dict[str, str]] = [
    {"symbol": "AAPL", "name": "Apple Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "NVDA", "name": "NVIDIA Corporation", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "MSFT", "name": "Microsoft Corporation", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "AMZN", "name": "Amazon.com, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "GOOGL", "name": "Alphabet Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "META", "name": "Meta Platforms, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "TSLA", "name": "Tesla, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "MELI", "name": "MercadoLibre, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "AVGO", "name": "Broadcom Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "TSM", "name": "Taiwan Semiconductor Manufacturing", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "AMD", "name": "Advanced Micro Devices, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "NFLX", "name": "Netflix, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "BRK-B", "name": "Berkshire Hathaway Inc.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "LLY", "name": "Eli Lilly and Company", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "JPM", "name": "JPMorgan Chase & Co.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "V", "name": "Visa Inc.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "MA", "name": "Mastercard Incorporated", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "COST", "name": "Costco Wholesale Corporation", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "PLTR", "name": "Palantir Technologies Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "CRWD", "name": "CrowdStrike Holdings, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "SNOW", "name": "Snowflake Inc.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "NET", "name": "Cloudflare, Inc.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "SE", "name": "Sea Limited", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "UBER", "name": "Uber Technologies, Inc.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "ABNB", "name": "Airbnb, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "COIN", "name": "Coinbase Global, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF Trust", "exchange": "NYSEArca", "type": "ETF"},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust", "exchange": "NASDAQ", "type": "ETF"},
    {"symbol": "VOO", "name": "Vanguard S&P 500 ETF", "exchange": "NYSEArca", "type": "ETF"},
]


async def search_tickers(
    query: str, finnhub_api_key: str = "", limit: int = 12
) -> List[Dict[str, str]]:
    """Search US stock & ETF tickers via Yahoo Finance autocomplete (with Finnhub & curated fallback)."""
    q = (query or "").strip()
    if not q:
        return POPULAR_US_TICKERS[:limit]

    results: List[Dict[str, str]] = []
    seen = set()

    # 1. Yahoo Finance Autocomplete Search
    try:
        url = "https://query2.finance.yahoo.com/v1/finance/search"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        params = {"q": q, "quotesCount": 15, "newsCount": 0}
        async with httpx.AsyncClient(timeout=6.0, headers=headers) as client:
            resp = await client.get(url, params=params)
            if resp.status_code == 200:
                quotes = resp.json().get("quotes") or []
                for item in quotes:
                    sym = (item.get("symbol") or "").strip().upper()
                    qtype = (item.get("quoteType") or "").upper()
                    if not sym or sym in seen or qtype not in ("EQUITY", "ETF"):
                        continue
                    seen.add(sym)
                    name = (
                        item.get("shortname")
                        or item.get("longname")
                        or item.get("name")
                        or sym
                    )
                    exch = item.get("exchDisp") or item.get("exchange") or "US"
                    results.append(
                        {
                            "symbol": sym,
                            "name": str(name),
                            "exchange": str(exch),
                            "type": qtype,
                        }
                    )
                    if len(results) >= limit:
                        return results
    except Exception as exc:
        logger.debug("Yahoo Finance ticker search fallback: %s", exc)

    # 2. Finnhub Symbol Search fallback
    if finnhub_api_key and len(results) < limit:
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                resp = await client.get(
                    "https://finnhub.io/api/v1/search",
                    params={"q": q, "token": finnhub_api_key},
                )
                if resp.status_code == 200:
                    for item in (resp.json().get("result") or [])[:15]:
                        sym = (item.get("symbol") or "").strip().upper()
                        if not sym or "." in sym or sym in seen:
                            continue
                        seen.add(sym)
                        results.append(
                            {
                                "symbol": sym,
                                "name": str(item.get("description") or sym),
                                "exchange": "US",
                                "type": str(item.get("type") or "EQUITY"),
                            }
                        )
                        if len(results) >= limit:
                            return results
        except Exception as exc:
            logger.debug("Finnhub ticker search fallback: %s", exc)

    # 3. Curated popular US tickers match
    q_low = q.lower()
    for item in POPULAR_US_TICKERS:
        if (
            item["symbol"] not in seen
            and (q_low in item["symbol"].lower() or q_low in item["name"].lower())
        ):
            seen.add(item["symbol"])
            results.append(item)
            if len(results) >= limit:
                break

    return results

