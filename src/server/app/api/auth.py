from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse

from app.config import get_settings
from app.dida import token_store
from app.dida.client import build_authorize_url
from app.dida.oauth import exchange_code, refresh_access_token
from app.errors import AppError, DidaError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/status")
def status() -> dict:
    token = token_store.load()
    settings = get_settings()
    return {
        "configured": settings.dida_configured,
        "token_ready": token_store.is_ready(),
        "expired": bool(token and token.expired),
        "redirect_uri": settings.dida_redirect_uri,
    }


@router.get("/authorize-url")
def authorize_url(state: str = Query(default="dida")) -> dict:
    return {"url": build_authorize_url(state)}


@router.get("/callback")
def callback(code: str, state: str = "dida") -> RedirectResponse:
    target = _frontend_url("auth=ok")
    try:
        token = exchange_code(code)
        token_store.save(token)
    except AppError as exc:
        return RedirectResponse(url=_frontend_url(f"auth=error&code={exc.code}"), status_code=302)
    return RedirectResponse(url=target, status_code=302)


def _frontend_url(query: str) -> str:
    """授权完成后回跳前端。

    不能直接用相对路径 "/"：浏览器会留在后端端口（8000），
    而后端托管的是 dist/，开发期那份往往过期，看起来就像"刚改的 UI 又回退了"。
    开发期显式跳到 vite（5173）；单端口模式把 FRONTEND_ORIGIN 留空即可回到自身。
    """
    origin = get_settings().frontend_origin.strip().rstrip("/")
    return f"{origin}/?{query}" if origin else f"/?{query}"


@router.post("/refresh")
def refresh() -> dict:
    token = token_store.load()
    if token is None or not token.refresh_token:
        raise DidaError("没有可用的 refresh_token，请重新授权", status_code=409)
    fresh = refresh_access_token(token)
    token_store.save(fresh)
    return {"ok": True, "expires_in": int(fresh.expires_at)}
