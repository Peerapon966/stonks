import json
from typing import Any, Dict, List, Optional

from app.db.connection import get_db, now_iso, upsert_row
from app.db.ledger_repo import list_holdings
from app.services.security import is_safe_http_url


def save_news_snapshots(
    summaries: List[Dict[str, Any]],
    raw_articles_by_ticker: Dict[str, List[Dict[str, Any]]],
    model_used: str = "",
    active_tickers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ts = now_iso()
    clean_active = [t.strip().upper() for t in active_tickers if t and t.strip()] if active_tickers is not None else None
    with get_db() as conn:
        if clean_active is not None:
            if not clean_active:
                conn.execute("DELETE FROM ticker_news_snapshots")
            else:
                conn.execute(f"DELETE FROM ticker_news_snapshots WHERE ticker NOT IN ({','.join('?' for _ in clean_active)})", clean_active)
        summary_by_sym = {s: item for item in summaries if (s := str(item.get("ticker") or "").strip().upper())}
        target_syms = list(dict.fromkeys((clean_active or []) + list(summary_by_sym) + [k.strip().upper() for k in raw_articles_by_ticker if k.strip()]))
        for sym in target_syms:
            item = summary_by_sym.get(sym) or {}
            raw_arts = raw_articles_by_ticker.get(sym, [])
            raw_refs = item.get("references") or [{"title": a["title"], "source": a["source"], "url": a["url"]} for a in raw_arts[:6]]
            refs = [r for r in raw_refs if isinstance(r, dict) and is_safe_http_url(r.get("url"))]
            bullets = item.get("summary_bullets") or ([a["title"] for a in raw_arts[:4]] if raw_arts else ["No major headlines found in the past 48 hours."])
            upsert_row(conn, "ticker_news_snapshots", "ticker", {
                "ticker": sym, "sentiment": str(item.get("sentiment") or "NEUTRAL").strip().upper(),
                "summary_bullets_json": json.dumps(bullets), "key_takeaway": str(item.get("key_takeaway") or "").strip(),
                "references_json": json.dumps(refs), "raw_articles_json": json.dumps(raw_arts),
                "model_used": model_used, "updated_at": ts,
            })
    return get_news_snapshots(tickers=clean_active, include_raw_articles=False)


def get_news_snapshots(tickers: Optional[List[str]] = None, include_raw_articles: bool = False) -> Dict[str, Any]:
    if tickers is None:
        tickers = [h["ticker"] for h in list_holdings()]
    clean = [t.strip().upper() for t in tickers if t and t.strip()]
    if not clean:
        return {"updated_at": None, "model_used": "", "items": []}
    cols = "ticker, sentiment, summary_bullets_json, key_takeaway, references_json, model_used, updated_at" + (", raw_articles_json" if include_raw_articles else "")
    with get_db() as conn:
        rows = conn.execute(f"SELECT {cols} FROM ticker_news_snapshots WHERE ticker IN ({','.join('?' for _ in clean)}) ORDER BY ticker ASC", clean).fetchall()
    items, latest_updated, latest_model = [], None, ""
    for r in rows:
        if (ua := r["updated_at"]) and (latest_updated is None or ua > latest_updated):
            latest_updated, latest_model = ua, r["model_used"] or ""
        entry: Dict[str, Any] = {
            "ticker": r["ticker"], "sentiment": r["sentiment"] or "NEUTRAL",
            "summary_bullets": json.loads(r["summary_bullets_json"] or "[]"), "key_takeaway": r["key_takeaway"] or "",
            "references": [ref for ref in json.loads(r["references_json"] or "[]") if isinstance(ref, dict) and is_safe_http_url(ref.get("url"))],
            "updated_at": ua,
        }
        if include_raw_articles:
            entry["raw_articles"] = json.loads(r["raw_articles_json"] or "[]")
        items.append(entry)
    return {"updated_at": latest_updated, "model_used": latest_model, "items": items}
