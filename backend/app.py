"""FastAPI app: CORS, CSRF origin check, startup and shutdown."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from backend.routes_auth import router as auth_router
from backend.routes_browser import router as browser_router
from backend.routes_chat import router as chat_router
from backend.routes_mcp import router as mcp_router
from backend.runtime import cleanup_orphans, stop_all_sandboxes, watch_sessions
from backend.harness.config import ALLOWED_ORIGINS
from backend.harness import mcp_client, tracing
from backend.harness.db.engine import init_db
from backend.harness.db import repo
from backend.seed import ensure_default_admin


load_dotenv()

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


async def _hourly_cleanup() -> None:
    while True:
        await asyncio.sleep(3600)
        repo.delete_expired_sessions()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    load_dotenv()
    tracing.setup()
    init_db()
    ensure_default_admin()
    repo.delete_expired_sessions()
    cleanup_orphans()
    tasks = [asyncio.create_task(_hourly_cleanup()), asyncio.create_task(watch_sessions())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        stop_all_sandboxes()
        mcp_client.disconnect_all()
        tracing.flush()


app = FastAPI(title="Harness", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(ALLOWED_ORIGINS),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def origin_and_content_type_guard(request: Request, call_next):
    if request.method in MUTATING and request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse({"detail": "Invalid origin"}, status_code=403)
        content_type = request.headers.get("content-type", "")
        if request.method in {"POST", "PUT", "PATCH"} and request.url.path != "/api/auth/logout":
            # Login and JSON APIs must be application/json. Empty-body POSTs
            # such as logout-all / end may omit a body.
            if content_type and not content_type.startswith("application/json"):
                return JSONResponse(
                    {"detail": "Content-Type must be application/json"},
                    status_code=415,
                )
    return await call_next(request)


app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(mcp_router)
app.include_router(browser_router)

_frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=_frontend_dist, html=True), name="frontend")
