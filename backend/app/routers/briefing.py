from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query

from app.database import (
    get_latest_session,
    get_session_by_id,
    list_recent_sessions,
    search_sessions_and_chats,
)
from app.routers.auth import require_auth
from app.scheduler import get_scheduler_status
from app.services.concurrency import BriefingInProgressError
from app.services.pipeline import get_current_us_trading_date, run_daily_briefing_pipeline

router = APIRouter(
    prefix="/api/briefing",
    tags=["briefing"],
    dependencies=[Depends(require_auth)],
)


@router.get("/latest")
async def get_latest_briefing_endpoint() -> Dict[str, Any]:
    latest = get_latest_session(channel="web")
    recent = list_recent_sessions(days=7)
    return {
        "latest_session": latest,
        "recent_sessions": recent,
        "current_trading_date": get_current_us_trading_date(),
        "scheduler": get_scheduler_status(),
    }


@router.get("/sessions")
async def list_sessions_endpoint() -> Dict[str, Any]:
    return {
        "sessions": list_recent_sessions(days=7),
    }


@router.get("/sessions/{session_id}")
async def get_session_endpoint(session_id: int) -> Dict[str, Any]:
    session = get_session_by_id(session_id, channel="web")
    if not session:
        raise HTTPException(
            status_code=404, detail="Session not found or expired (>7 days old)"
        )
    return {"session": session}


@router.get("/search")
async def search_briefing_and_chats_endpoint(
    q: str = Query(..., min_length=1, max_length=200, description="Search query across 7-day advice and Web chat")
) -> Dict[str, Any]:
    return {
        "query": q,
        "results": search_sessions_and_chats(q),
    }


@router.post("/run")
async def run_briefing_now_endpoint(
    send_notification: bool = Query(
        True, description="Also push digest to enabled notification plugins (LINE)"
    ),
    refresh_news: bool = Query(
        False, description="Refresh & AI-summarize news first before generating the briefing"
    ),
) -> Dict[str, Any]:
    try:
        result = await run_daily_briefing_pipeline(
            send_notification=send_notification,
            refresh_news=refresh_news,
            reset_chat=True,
        )
    except BriefingInProgressError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    result["recent_sessions"] = list_recent_sessions(days=7)
    result["scheduler"] = get_scheduler_status()
    return result
