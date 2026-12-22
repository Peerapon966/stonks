from contextlib import asynccontextmanager
from pathlib import Path
from typing import List

from starlette.applications import Starlette
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from app.database import get_env_var, init_db, load_env_file
from app.http import http_exception_handler
from app.routers import auth, briefing, chat, events, money_plan, news, portfolio, settings
from app.scheduler import start_scheduler, stop_scheduler
from app.services.concurrency import reset_sse_shutdown, signal_sse_shutdown
from app.services.http_client import close_http_client

load_env_file()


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
async def lifespan(_app: Starlette):
    reset_sse_shutdown()
    init_db()
    start_scheduler()
    yield
    signal_sse_shutdown()
    stop_scheduler()
    await close_http_client()


class _ImmutableStaticFiles(StaticFiles):
    """Serve Vite content-hashed /assets/* with long-lived immutable browser caching."""

    async def get_response(self, path: str, scope: Scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


async def health_check(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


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


routes: List[BaseRoute] = [
    *auth.router.routes,
    *events.router.routes,
    *money_plan.router.routes,
    *portfolio.router.routes,
    *news.router.routes,
    *briefing.router.routes,
    *chat.router.routes,
    *settings.router.routes,
    Route("/api/health", health_check, methods=["GET"]),
]

# Serve built Vite SPA in production if frontend/dist exists
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
    _DIST_ROOT = FRONTEND_DIST.resolve()
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        routes.append(
            Mount(
                "/assets",
                app=_ImmutableStaticFiles(directory=str(assets_dir)),
                name="assets",
            )
        )

    async def serve_spa(request: Request) -> FileResponse:
        full_path = request.path_params.get("full_path", "")
        candidate = _resolve_spa_file(_DIST_ROOT, full_path)
        if candidate is not None:
            return FileResponse(str(candidate))
        return FileResponse(
            str(_DIST_ROOT / "index.html"),
            headers={"Cache-Control": "no-cache"},
        )

    routes.append(Route("/{full_path:path}", serve_spa, methods=["GET"]))

app = Starlette(
    routes=routes,
    lifespan=lifespan,
    middleware=[
        Middleware(
            CORSMiddleware,
            allow_origins=_build_allowed_origins(),
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Requested-With"],
        ),
        Middleware(GZipMiddleware, minimum_size=500),
    ],
    exception_handlers={StarletteHTTPException: http_exception_handler},
)
