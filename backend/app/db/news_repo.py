import json
from typing import Any, Dict, List, Optional

from app.db.connection import get_db, now_iso
from app.db.ledger_repo import list_holdings
from app.services.security import is_safe_http_url


def save_news_snapshots(
    summaries: List[Dict[str, Any]],
    raw_articles_by_ticker: Dict[str, List[Dict[str, Any]]],
    model_used: str = "",
    active_tickers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Persist per-ticker AI news summaries + raw articles independently of daily_sessions."""
    ts = now_iso()
    clean_active = (
        [t.strip().upper() for t in active_tickers if t and t.strip()]
        if active_tickers is not None
        else None
    )

    with get_db() as conn:
        if clean_active is not None:
            if not clean_active:
                conn.execute("DELETE FROM ticker_news_snapshots")
            else:
                placeholders = ",".join("?" for _ in clean_active)
                conn.execute(
                    f"DELETE FROM ticker_news_snapshots WHERE ticker NOT IN ({placeholders})",
                    clean_active,
                )

        summary_by_sym: Dict[str, Dict[str, Any]] = {}
        for item in summaries:
            sym = str(item.get("ticker") or "").strip().upper()
            if sym:
                summary_by_sym[sym] = item

        target_syms = list(
            dict.fromkeys(
                (clean_active or [])
                + list(summary_by_sym.keys())
                + [k.strip().upper() for k in raw_articles_by_ticker.keys() if k.strip()]
            )
        )

        for sym in target_syms:
            item = summary_by_sym.get(sym) or {}
            raw_arts = raw_articles_by_ticker.get(sym, [])
            refs = [
                r
                for r in (
                    item.get("references")
                    or [
                        {"title": a["title"], "source": a["source"], "url": a["url"]}
                        for a in raw_arts[:6]
                    ]
                )
                if isinstance(r, dict) and is_safe_http_url(r.get("url"))
            ]
            bullets = item.get("summary_bullets") or (
                [a["title"] for a in raw_arts[:4]]
                if raw_arts
                else ["No major headlines found in the past 48 hours."]
            )
            sentiment = str(item.get("sentiment") or "NEUTRAL").strip().upper()
            takeaway = str(item.get("key_takeaway") or "").strip()

            conn.execute(
                """
                INSERT INTO ticker_news_snapshots (
                    ticker, sentiment, summary_bullets_json, key_takeaway,
                    references_json, raw_articles_json, model_used, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    sentiment = excluded.sentiment,
                    summary_bullets_json = excluded.summary_bullets_json,
                    key_takeaway = excluded.key_takeaway,
                    references_json = excluded.references_json,
                    raw_articles_json = excluded.raw_articles_json,
                    model_used = excluded.model_used,
                    updated_at = excluded.updated_at
                """,
                (
                    sym,
                    sentiment,
                    json.dumps(bullets),
                    takeaway,
                    json.dumps(refs),
                    json.dumps(raw_arts),
                    model_used,
                    ts,
                ),
            )

    return get_news_snapshots(tickers=clean_active, include_raw_articles=False)


def get_news_snapshots(
    tickers: Optional[List[str]] = None, include_raw_articles: bool = False
) -> Dict[str, Any]:
    """Read stored per-ticker news summaries (defaulting to current portfolio holdings)."""
    if tickers is None:
        tickers = [h["ticker"] for h in list_holdings()]
    clean_tickers = [t.strip().upper() for t in tickers if t and t.strip()]

    if not clean_tickers:
        return {"updated_at": None, "model_used": "", "items": []}

    placeholders = ",".join("?" for _ in clean_tickers)
    cols = (
        "ticker, sentiment, summary_bullets_json, key_takeaway, references_json, raw_articles_json, model_used, updated_at"
        if include_raw_articles
        else "ticker, sentiment, summary_bullets_json, key_takeaway, references_json, model_used, updated_at"
    )
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT {cols}
            FROM ticker_news_snapshots
            WHERE ticker IN ({placeholders})
            ORDER BY ticker ASC
            """,
            clean_tickers,
        ).fetchall()

    items: List[Dict[str, Any]] = []
    latest_updated: Optional[str] = None
    latest_model: str = ""
    for r in rows:
        updated_at = r["updated_at"]
        if updated_at and (latest_updated is None or updated_at > latest_updated):
            latest_updated = updated_at
            latest_model = r["model_used"] or ""

        raw_refs = json.loads(r["references_json"] or "[]")
        safe_refs = [
            ref for ref in raw_refs
            if isinstance(ref, dict) and is_safe_http_url(ref.get("url"))
        ]
        entry: Dict[str, Any] = {
            "ticker": r["ticker"],
            "sentiment": r["sentiment"] or "NEUTRAL",
            "summary_bullets": json.loads(r["summary_bullets_json"] or "[]"),
            "key_takeaway": r["key_takeaway"] or "",
            "references": safe_refs,
            "updated_at": updated_at,
        }
        if include_raw_articles:
            entry["raw_articles"] = json.loads(r["raw_articles_json"] or "[]")
        items.append(entry)

    return {
        "updated_at": latest_updated,
        "model_used": latest_model,
        "items": items,
    }
