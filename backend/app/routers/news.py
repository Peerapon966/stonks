from typing import Any, Dict

from app.database import get_news_snapshots
from app.http import HTTPException, Request, Router
from app.routers.auth import require_auth
from app.services.concurrency import NewsRefreshInProgressError
from app.services.pipeline import run_news_refresh_pipeline

router = Router(prefix="/api/news", auth_dep=require_auth)


@router.get("")
async def get_stored_news_endpoint(_request: Request) -> Dict[str, Any]:
    """Return independently stored per-ticker AI news summaries for current holdings."""
    return get_news_snapshots(include_raw_articles=False)


@router.post("/refresh")
async def refresh_news_endpoint(_request: Request) -> Dict[str, Any]:
    """Independently scrape and AI-summarize news for current holdings without running briefing."""
    try:
        return await run_news_refresh_pipeline()
    except NewsRefreshInProgressError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
