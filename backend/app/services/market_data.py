import asyncio
import logging
import math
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
DEEP_CATALYST_TTL_SECONDS = 6 * 3600  # 6 hours (earnings history & analyst revisions)

_fx_cache: Dict[str, Any] = {
    "rate": 34.50,
    "updated_at": None,
    "timestamp": 0.0,
    "source": "default",
}

_quote_cache: Dict[str, Dict[str, Any]] = {}
_quote_cache_ts: float = 0.0
_quote_cache_ts_by_sym: Dict[str, float] = {}
_deep_catalyst_cache: Dict[str, Dict[str, Any]] = {}


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except Exception:
        return None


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


def _map_yf_exchange_to_tv(raw_exchange: Any) -> Optional[str]:
    if not raw_exchange:
        return None
    return _YF_TO_TV_EXCHANGE.get(str(raw_exchange).strip().upper())


def _fetch_single_ticker_yf_quant(symbol: str) -> Dict[str, Any]:
    """Fetch quote + high-signal technicals & catalysts from yfinance."""
    result: Dict[str, Any] = {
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
            if info.get("quoteType"):
                result["quote_type"] = str(info["quoteType"]).upper()
            if info.get("sector"):
                result["sector"] = str(info["sector"]).strip()
            raw_exch = info.get("exchange")
            if not raw_exch:
                fi = getattr(tk, "fast_info", None)
                raw_exch = getattr(fi, "exchange", None) if fi is not None else None
            tv_exch = _map_yf_exchange_to_tv(raw_exch)
            if tv_exch:
                result["tv_exchange"] = tv_exch

            rev_g = _safe_float(info.get("revenueGrowth"))
            if rev_g is not None:
                result["revenue_growth_pct"] = round(rev_g * 100.0, 1)
            eps_g = _safe_float(info.get("earningsGrowth"))
            if eps_g is not None:
                result["earnings_growth_pct"] = round(eps_g * 100.0, 1)
            op_m = _safe_float(info.get("operatingMargins"))
            if op_m is not None:
                result["operating_margin_pct"] = round(op_m * 100.0, 1)
            prof_m = _safe_float(info.get("profitMargins"))
            if prof_m is not None:
                result["profit_margin_pct"] = round(prof_m * 100.0, 1)
            fcf = _safe_float(info.get("freeCashflow"))
            if fcf is not None:
                result["free_cashflow_usd"] = round(fcf, 2)
            dte = _safe_float(info.get("debtToEquity"))
            if dte is not None:
                result["debt_to_equity"] = round(dte, 1)
            peg = _safe_float(info.get("pegRatio"))
            if peg is None:
                peg = _safe_float(info.get("trailingPegRatio"))
            if peg is not None:
                result["peg_ratio"] = round(peg, 2)
            ps = _safe_float(info.get("priceToSalesTrailing12Months"))
            if ps is not None:
                result["price_to_sales"] = round(ps, 2)
            beta_val = _safe_float(info.get("beta"))
            if beta_val is not None:
                result["beta"] = round(beta_val, 2)
            short_f = _safe_float(info.get("shortPercentOfFloat"))
            if short_f is not None:
                result["short_pct_float"] = round(short_f * 100.0, 2)

            # Earnings date extraction (skip ETFs/Funds to avoid unnecessary 404 lookups)
            cal = (
                getattr(tk, "calendar", None)
                if result.get("quote_type") in (None, "EQUITY")
                else None
            )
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
    """Return quotes for tickers with per-ticker 2-minute caching and non-blocking parallel fetches."""
    global _quote_cache, _quote_cache_ts, _quote_cache_ts_by_sym
    now_ts = time.time()
    clean_tickers = sorted({t.strip().upper() for t in tickers if t and t.strip()})
    if not clean_tickers:
        return {}

    results: Dict[str, Dict[str, Any]] = {}
    missing_tickers: List[str] = []
    for sym in clean_tickers:
        sym_ts = _quote_cache_ts_by_sym.get(sym, _quote_cache_ts)
        if not force_refresh and sym in _quote_cache and (now_ts - sym_ts) < CACHE_TTL_SECONDS:
            results[sym] = _quote_cache[sym]
        else:
            missing_tickers.append(sym)

    if not missing_tickers:
        return results

    sem = asyncio.Semaphore(6)

    async def _fetch_one(sym: str) -> None:
        async with sem:
            q = await asyncio.to_thread(_fetch_single_ticker_yf_quant, sym)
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
            ts_done = time.time()
            results[sym] = q
            _quote_cache[sym] = q
            _quote_cache_ts_by_sym[sym] = ts_done

    await asyncio.gather(*(_fetch_one(s) for s in missing_tickers))
    _quote_cache_ts = time.time()
    return {t: results[t] for t in clean_tickers if t in results}


def _fetch_single_ticker_deep_catalysts(symbol: str) -> Dict[str, Any]:
    """
    Fetch deeper equity catalyst history (last 4 quarterly EPS surprises + recent analyst
    upgrades/downgrades & price target revisions). Only called for EQUITY tickers during
    daily briefings and cached for 6 hours so live quote polls remain fast.
    """
    out: Dict[str, Any] = {
        "earnings_surprises": [],
        "recent_analyst_actions": [],
    }
    try:
        tk = yf.Ticker(symbol)

        # 1. Quarterly EPS surprise history (last 4 quarters, oldest -> latest)
        try:
            eh = tk.earnings_history
            if eh is not None and not eh.empty and "surprisePercent" in eh.columns:
                surprises: List[float] = []
                for val in eh["surprisePercent"].dropna().tail(4).tolist():
                    f = _safe_float(val)
                    if f is not None:
                        surprises.append(round(f * 100.0, 1))
                out["earnings_surprises"] = surprises
        except Exception as eh_exc:
            logger.debug("earnings_history unavailable for %s: %s", symbol, eh_exc)

        # 2. Recent analyst rating / price target revisions (up to 3 within 120 days)
        try:
            ud = tk.upgrades_downgrades
            if ud is not None and not ud.empty:
                try:
                    ud = ud.sort_index(ascending=False)
                except Exception:
                    pass
                cutoff_dt = datetime.now(timezone.utc) - timedelta(days=120)
                actions: List[Dict[str, Any]] = []
                for idx_dt, row in ud.head(10).iterrows():
                    date_str = ""
                    try:
                        if hasattr(idx_dt, "to_pydatetime"):
                            dt_obj = idx_dt.to_pydatetime()
                        elif isinstance(idx_dt, datetime):
                            dt_obj = idx_dt
                        else:
                            dt_obj = None
                        if dt_obj is not None:
                            if dt_obj.tzinfo is None:
                                dt_obj = dt_obj.replace(tzinfo=timezone.utc)
                            if dt_obj < cutoff_dt:
                                continue
                            date_str = dt_obj.strftime("%Y-%m-%d")
                    except Exception:
                        pass

                    firm = str(row.get("Firm") or "").strip()
                    to_grade = str(row.get("ToGrade") or "").strip()
                    from_grade = str(row.get("FromGrade") or "").strip()
                    pt_action = str(row.get("priceTargetAction") or "").strip()
                    curr_pt = _safe_float(row.get("currentPriceTarget"))
                    prior_pt = _safe_float(row.get("priorPriceTarget"))
                    if not firm:
                        continue
                    actions.append(
                        {
                            "date": date_str,
                            "firm": firm,
                            "to_grade": to_grade,
                            "from_grade": from_grade,
                            "pt_action": pt_action,
                            "target_curr": round(curr_pt, 2) if curr_pt and curr_pt > 0 else None,
                            "target_prior": round(prior_pt, 2) if prior_pt and prior_pt > 0 else None,
                        }
                    )
                    if len(actions) >= 3:
                        break
                out["recent_analyst_actions"] = actions
        except Exception as ud_exc:
            logger.debug("upgrades_downgrades unavailable for %s: %s", symbol, ud_exc)
    except Exception as exc:
        logger.debug("Deep catalyst fetch failed for %s: %s", symbol, exc)
    return out


async def get_deep_catalysts_for_tickers(
    tickers: List[str],
    quote_types: Optional[Dict[str, Optional[str]]] = None,
    force_refresh: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Return 6-hour cached earnings surprises & analyst revisions for EQUITY tickers."""
    now_ts = time.time()
    results: Dict[str, Dict[str, Any]] = {}
    qtypes = {k.upper(): (v or "").upper() for k, v in (quote_types or {}).items()}

    for raw_sym in tickers:
        sym = raw_sym.strip().upper()
        if not sym:
            continue
        # Skip ETFs / Funds / Indexes (avoids unnecessary 404 lookups like VOO)
        qt = qtypes.get(sym, "")
        if qt and qt != "EQUITY":
            results[sym] = {"earnings_surprises": [], "recent_analyst_actions": []}
            continue

        cached = _deep_catalyst_cache.get(sym)
        if (
            not force_refresh
            and cached
            and (now_ts - float(cached.get("_ts", 0.0))) < DEEP_CATALYST_TTL_SECONDS
        ):
            results[sym] = {
                "earnings_surprises": cached["earnings_surprises"],
                "recent_analyst_actions": cached["recent_analyst_actions"],
            }
            continue

        fetched = await asyncio.to_thread(_fetch_single_ticker_deep_catalysts, sym)
        _deep_catalyst_cache[sym] = {**fetched, "_ts": now_ts}
        results[sym] = fetched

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
    {"symbol": "VTI", "name": "Vanguard Total Stock Market ETF", "exchange": "NYSEArca", "type": "ETF"},
    {"symbol": "RSP", "name": "Invesco S&P 500 Equal Weight ETF", "exchange": "NYSEArca", "type": "ETF"},
    {"symbol": "SCHD", "name": "Schwab US Dividend Equity ETF", "exchange": "NYSEArca", "type": "ETF"},
    {"symbol": "VXUS", "name": "Vanguard Total International Stock ETF", "exchange": "NASDAQ", "type": "ETF"},
    {"symbol": "AVUV", "name": "Avantis US Small Cap Value ETF", "exchange": "NYSEArca", "type": "ETF"},
    {"symbol": "VIG", "name": "Vanguard Dividend Appreciation ETF", "exchange": "NYSEArca", "type": "ETF"},
    {"symbol": "QQQM", "name": "Invesco NASDAQ 100 ETF", "exchange": "NASDAQ", "type": "ETF"},
    {"symbol": "SGOV", "name": "iShares 0-3 Month Treasury Bond ETF", "exchange": "NYSEArca", "type": "ETF"},
    {"symbol": "GLD", "name": "SPDR Gold Shares", "exchange": "NYSEArca", "type": "ETF"},
    {"symbol": "WM", "name": "Waste Management, Inc.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "SPGI", "name": "S&P Global Inc.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "ISRG", "name": "Intuitive Surgical, Inc.", "exchange": "NASDAQ", "type": "EQUITY"},
    {"symbol": "WMT", "name": "Walmart Inc.", "exchange": "NYSE", "type": "EQUITY"},
    {"symbol": "XOM", "name": "Exxon Mobil Corporation", "exchange": "NYSE", "type": "EQUITY"},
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


# ---------------------------------------------------------------------------
# Backward-Compatible Opportunity Scanner Facade (Implemented in market_discovery.py)
# ---------------------------------------------------------------------------
async def scan_trade_opportunities(
    exclude_tickers: List[str],
    max_candidates: int = 6,
    force_refresh: bool = False,
) -> List[Dict[str, Any]]:
    from app.services.market_discovery import scan_trade_opportunities as _scan_impl

    return await _scan_impl(
        exclude_tickers=exclude_tickers,
        max_candidates=max_candidates,
        force_refresh=force_refresh,
    )


def __getattr__(name: str) -> Any:
    if name == "SCOUT_SCAN_UNIVERSE":
        from app.services.market_discovery import SCOUT_SCAN_UNIVERSE

        return SCOUT_SCAN_UNIVERSE
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


