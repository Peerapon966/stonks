from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.database import init_db
from app.routers import auth, briefing, chat, events, money_plan, news, portfolio, settings
from app.scheduler import get_scheduler_status, start_scheduler, stop_scheduler
from app.services.concurrency import reset_sse_shutdown, signal_sse_shutdown

load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    reset_sse_shutdown()
    init_db()
    start_scheduler()
    yield
    signal_sse_shutdown()
    stop_scheduler()


app = FastAPI(
    title="Stonks — AI Portfolio & News Advisor",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(events.router)
app.include_router(money_plan.router)
app.include_router(portfolio.router)
app.include_router(news.router)
app.include_router(briefing.router)
app.include_router(chat.router)
app.include_router(settings.router)


@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "scheduler": get_scheduler_status(),
    }


# Serve built Vite SPA in production if frontend/dist exists
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
