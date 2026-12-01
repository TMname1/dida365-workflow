"""FastAPI 应用入口。

开发期：vite 5173 + uvicorn 8000，走 vite proxy；
生产期：FastAPI 直接托管 dist/（单端口）。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import auth, focus, health, lists, settings, sync, tasks
from app.config import get_settings
from app.db import init_engine, session_scope
from app.errors import AppError, app_error_handler
from app.services import scheduler, settings_store


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_engine()
    with session_scope() as session:
        settings_store.seed(session)
    scheduler.start_scheduler()
    try:
        yield
    finally:
        await scheduler.stop_scheduler()


def create_app() -> FastAPI:
    app = FastAPI(title="Daily Task Scheduler", version=health.VERSION, lifespan=lifespan)
    app.add_exception_handler(AppError, app_error_handler)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    for module in (health, settings, tasks, lists, auth, sync, focus):
        app.include_router(module.router, prefix="/api")

    _mount_static(app)
    return app


def _mount_static(app: FastAPI) -> None:
    dist = get_settings().static_path
    if not dist.exists():
        return
    assets = dist / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False, response_model=None)
    def spa_fallback(full_path: str) -> Response:
        candidate = dist / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        index = dist / "index.html"
        if index.exists():
            return FileResponse(index)
        return JSONResponse({"error": {"code": "not_found", "message": "前端未构建"}}, 404)


app = create_app()
