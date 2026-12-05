"""FastAPI application: JSON API under ``/api`` plus the built React SPA."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from app import __version__
from app.config import get_settings
from app.mcp_server import create_mcp_server
from app.routers import (
    admin_audit,
    admin_usage,
    analysis,
    ask,
    ask_settings,
    ask_ws,
    auth,
    chats,
    clarity,
    connection_access,
    connections,
    dashboards,
    execute,
    glossary,
    history,
    prompts,
    results,
    saved_queries,
    system,
    users,
)
from app.services.scheduler import start_scheduler, stop_scheduler

_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend_dist"


def _build_api_router() -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    api.include_router(auth.router)
    api.include_router(users.router)
    api.include_router(admin_audit.router)
    api.include_router(admin_usage.router)
    api.include_router(connection_access.router)
    api.include_router(connections.router)
    api.include_router(glossary.router)
    api.include_router(ask.router)
    api.include_router(ask_ws.router)
    api.include_router(ask_settings.router)
    api.include_router(chats.router)
    api.include_router(analysis.router)
    api.include_router(execute.router)
    api.include_router(history.router)
    api.include_router(saved_queries.router)
    api.include_router(dashboards.router)
    api.include_router(results.router)
    api.include_router(clarity.router)
    api.include_router(prompts.router)
    api.include_router(system.router)
    return api


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Run the scheduler and optional MCP transport with the app."""
    disabled = bool(os.environ.get("T2D_DISABLE_SCHEDULER"))
    async with AsyncExitStack() as stack:
        if app.state.mcp_server is not None:
            await stack.enter_async_context(app.state.mcp_server.session_manager.run())
        if not disabled:
            await start_scheduler()
            stack.callback(stop_scheduler)
        yield


def _mount_spa(app: FastAPI) -> None:
    """Serve the built SPA, falling back to index.html for client-side routes."""
    if not _FRONTEND_DIR.is_dir():
        return

    assets_dir = _FRONTEND_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    index_file = _FRONTEND_DIR / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str) -> FileResponse:
        if full_path.startswith("api"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = _FRONTEND_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index_file)


def create_app() -> FastAPI:
    settings = get_settings()

    # DEV/DEBUG ONLY: surface the assembled Ask prompt (logged in
    # ``generate_with_verification``). Uvicorn's default logging does not route
    # app-logger INFO to a handler, so raise the level only when the flag is on.
    if settings.ask_log_prompt:
        logging.basicConfig(level=logging.INFO)
        logging.getLogger("app").setLevel(logging.INFO)

    app = FastAPI(
        title="Talk2Database",
        version=__version__,
        description="Ask questions in plain language; get previewable, read-only SQL.",
        lifespan=_lifespan,
    )

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(_build_api_router())
    app.state.mcp_server = None
    if settings.mcp_enabled:
        mcp_server = create_mcp_server(settings)
        mcp_app = mcp_server.streamable_http_app()
        app.state.mcp_server = mcp_server
        # Keep the SDK's auth middleware on both the exact MCP and metadata paths.
        for route in mcp_app.routes:
            if isinstance(route, Route):
                methods = sorted(route.methods) if route.methods is not None else None
                app.router.routes.append(Route(route.path, mcp_app, methods=methods))
    _mount_spa(app)
    return app


app = create_app()
