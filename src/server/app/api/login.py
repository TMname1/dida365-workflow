"""单用户登录：账号密码来自 .env，登录态是 HttpOnly Cookie 里的随机 token。

这三个接口是唯一不需要登录就能访问的 /api 路径（见 main.py 的中间件）：
- POST /api/login  换 cookie
- POST /api/logout 注销
- GET  /api/me     前端启动时问一次"我登录了吗"（返回 200 + authenticated=false，不抛 401）
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Request, Response

from app.config import get_settings
from app.errors import AppError
from app.schemas import LoginIn, MeOut
from app.services import sessions

router = APIRouter(tags=["login"])

COOKIE_NAME = "dida_session"

# 会话本身在内存里，重启就没了；Cookie 给个长有效期，
# 只是为了"关掉浏览器再打开不用重登"，不改变"重启即失效"的语义。
COOKIE_MAX_AGE = 30 * 24 * 3600


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=MeOut)
def login(payload: LoginIn, request: Request, response: Response) -> MeOut:
    settings = get_settings()
    key = _client_key(request)

    if sessions.is_locked(key):
        raise AppError(
            "too_many_attempts",
            f"密码错误次数过多，请 {sessions.LOCKOUT_SECONDS} 秒后再试",
            status_code=429,
        )

    # 配了账号密码才允许登录；没配就全部拒绝（fail closed，而不是默认放行）
    if not settings.auth_configured:
        raise AppError(
            "auth_not_configured",
            "服务端未配置登录凭证，请在 .env 里设置 AUTH_USERNAME 和 AUTH_PASSWORD",
            status_code=503,
        )

    # compare_digest 走常量时间比较，避免用响应时间逐位试探密码；
    # 先 encode 成 bytes，否则含中文的密码会抛 TypeError。
    user_ok = secrets.compare_digest(
        payload.username.strip().encode("utf-8"), settings.auth_username.encode("utf-8")
    )
    pass_ok = secrets.compare_digest(
        payload.password.encode("utf-8"), settings.auth_password.encode("utf-8")
    )
    if not (user_ok and pass_ok):
        sessions.record_failure(key)
        raise AppError("invalid_credentials", "用户名或密码不正确", status_code=401)

    sessions.reset_failures(key)
    token = sessions.create_session()
    # 前后端分离后是跨源调用（CF Pages ↔ Cloudflare Tunnel），跨源请求要带上 Cookie
    # 必须 SameSite=None；而浏览器只接受 "SameSite=None + Secure" 的组合，
    # 所以本地 http 试跑（AUTH_COOKIE_SECURE=0）时降级成 Lax，否则 Cookie 会被直接丢弃。
    secure = settings.auth_cookie_secure
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,  # 前端 JS 读不到，XSS 偷不走
        samesite="none" if secure else "lax",
        secure=secure,
        path="/",
    )
    return MeOut(authenticated=True, username=settings.auth_username)


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    sessions.revoke(request.cookies.get(COOKIE_NAME))
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me", response_model=MeOut)
def me(request: Request) -> MeOut:
    if not sessions.is_valid(request.cookies.get(COOKIE_NAME)):
        return MeOut(authenticated=False, username=None)
    return MeOut(authenticated=True, username=get_settings().auth_username)
