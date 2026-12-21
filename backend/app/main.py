from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from app.database import get_env_var, init_db
from app.routers import auth, briefing, chat, events, money_plan, news, portfolio, settings
from app.scheduler import start_scheduler, stop_scheduler
from app.services.concurrency import reset_sse_shutdown, signal_sse_shutdown
from app.services.http_client import close_http_client

load_dotenv()


def _build_allowed_origins() -> list[str]:
    origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
    pub_url = get_env_var("STONKS_PUBLIC_APP_URL").rstrip("/")
    if pub_url and pub_url not in origins:
        origins.append(pub_url)
    extra = get_env_var("STONKS_CORS_ORIGINS")
    if extra:
        for item in extra.split(","):
            clean = item.strip().rstrip("/")
            if clean and clean not in origins:
                origins.append(clean)
    return origins


@asynccontextmanager
async def lifespan(app: FastAPI):
    reset_sse_shutdown()
    init_db()
    start_scheduler()
    yield
    signal_sse_shutdown()
    stop_scheduler()
    await close_http_client()


class _SafeGZipMiddleware:
    """Apply GZip compression to HTTP responses while bypassing SSE streams."""

    def __init__(self, app: ASGIApp, minimum_size: int = 500) -> None:
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/events"):
            await self.app(scope, receive, send)
            return
        await self.gzip(scope, receive, send)


class _ImmutableStaticFiles(StaticFiles):
    """Serve Vite content-hashed /assets/* with long-lived immutable browser caching."""

    async def get_response(self, path: str, scope: Scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


app = FastAPI(
    title="Stonks — AI Portfolio & News Advisor",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(_SafeGZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With"],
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
    return {"status": "ok"}


def _resolve_spa_file(dist_root: Path, full_path: str) -> Path | None:
    """Safely resolve a requested SPA path strictly within dist_root (prevents path traversal)."""
    if (
        full_path
        and "\\" not in full_path
        and not full_path.startswith("/")
        and ".." not in full_path.split("/")
    ):
        try:
            candidate = (dist_root / full_path).resolve()
            if candidate.is_relative_to(dist_root) and candidate.is_file():
                return candidate
        except (OSError, ValueError):
            return None
    return None


# Serve built Vite SPA in production if frontend/dist exists
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
    _DIST_ROOT = FRONTEND_DIST.resolve()
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount(
            "/assets",
            _ImmutableStaticFiles(directory=str(assets_dir)),
            name="assets",
        )

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        candidate = _resolve_spa_file(_DIST_ROOT, full_path)
        if candidate is not None:
            return FileResponse(str(candidate))
        return FileResponse(
            str(_DIST_ROOT / "index.html"),
            headers={"Cache-Control": "no-cache"},
        )
