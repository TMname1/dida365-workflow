"""FastAPI 应用入口。

开发期：vite 5173 + uvicorn 8000，走 vite proxy；
生产期：FastAPI 直接托管 dist/（单端口）。

所有 /api 接口默认要求登录（见 require_login），只有 login/logout/me 例外。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import auth, focus, health, lists, login, settings, sync, tasks
from app.config import get_settings
from app.db import init_engine, session_scope
from app.errors import AppError, app_error_handler
from app.services import scheduler, sessions, settings_store

# 不需要登录就能访问的路径（带 /api 前缀）。
# 注意 /api/auth/callback 不在里面：授权回跳发生在已登录的浏览器里，Cookie 会带上。
# /api/health 必须公开：容器健康检查（docker healthcheck）和部署后的
# `curl https://<域名>/api/health` 都拿不到 Cookie，被拦成 401 就等于永远不健康。
# 它只返回 ok / db / dida_configured / token_ready / version，不含任何用户数据。
PUBLIC_PATHS = frozenset({"/api/health", "/api/login", "/api/logout", "/api/me"})

# 接口文档也保护起来：它会把所有路由结构列出来，不登录没必要看到。
PROTECTED_EXTRA = frozenset({"/docs", "/redoc", "/openapi.json"})


def _needs_login(path: str) -> bool:
    if path in PUBLIC_PATHS:
        return False
    return path.startswith("/api") or path in PROTECTED_EXTRA


def _cors_allow_origins() -> list[str]:
    """本地开发来源写死，生产来源全走环境变量（仓库公开，代码里不放真实域名）。"""
    extra = [item.strip() for item in get_settings().cors_origins.split(",") if item.strip()]
    return ["http://localhost:5173", "http://127.0.0.1:5173", *extra]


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

    # 顺序有讲究：后注册的中间件包在外层。
    # 先注册登录拦截、再注册 CORS → CORS 在外层，401 响应也带跨域头。
    @app.middleware("http")
    async def require_login(request: Request, call_next):
        # 跨源部署后每个非简单请求前都会有一次预检。CORS 中间件在外层已经处理了，
        # 这里再兜一层：万一预检没被识别（缺 Access-Control-Request-Method），
        # 落到这里会被当成"未登录"拦成 401，浏览器只会报一句语焉不详的 CORS 错误。
        if request.method == "OPTIONS":
            return await call_next(request)
        if _needs_login(request.url.path) and not sessions.is_valid(
            request.cookies.get(login.COOKIE_NAME)
        ):
            return JSONResponse(
                status_code=401,
                content={
                    "error": {"code": "unauthenticated", "message": "请先登录", "details": {}}
                },
            )
        return await call_next(request)

    # 跨源放行清单：本地 vite 写死，生产前端从环境变量来（不在代码里出现真实域名，
    # 本仓库是公开的）。部署后必须配 CORS_ORIGINS，否则浏览器会拦掉所有 /api 请求。
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_allow_origins(),
        # CF Pages 的预览域名每次部署都带随机 hash（<hash>.<项目>.pages.dev），列不全，用正则兜住。
        allow_origin_regex=get_settings().cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    for module in (login, health, settings, tasks, lists, auth, sync, focus):
        app.include_router(module.router, prefix="/api")

    _mount_static(app)
    return app


def _mount_static(app: FastAPI) -> None:
    """静态资源不拦：登录页本身也得能加载出来。数据全靠 /api，拦住 /api 就够了。"""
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
