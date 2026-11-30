"""OAuth2 授权码流程。

端点约定（官方）：
- 授权页 POST/GET https://dida365.com/oauth/authorize
- 换 token POST https://dida365.com/oauth/token （Basic auth + x-www-form-urlencoded）
"""

from __future__ import annotations

import time

import httpx

from app.config import get_settings
from app.dida.token_store import Token
from app.errors import DidaError, NotConfigured

TOKEN_URL = "https://dida365.com/oauth/token"


def _basic_auth() -> tuple[str, str]:
    settings = get_settings()
    if not settings.dida_configured:
        raise NotConfigured("请先在 .env 配置 DIDA_CLIENT_ID / DIDA_CLIENT_SECRET")
    return settings.dida_client_id, settings.dida_client_secret


def _post_token(data: dict) -> Token:
    auth = _basic_auth()
    with httpx.Client(timeout=20.0) as http:
        resp = http.post(TOKEN_URL, data=data, auth=auth)
    if resp.status_code >= 400:
        raise DidaError(
            "换取 token 失败",
            status_code=502,
            details={"status": resp.status_code, "body": resp.text[:500]},
        )
    payload = resp.json()
    expires_in = int(payload.get("expires_in") or 0)
    return Token(
        access_token=payload.get("access_token", ""),
        refresh_token=payload.get("refresh_token", ""),
        expires_at=time.time() + expires_in if expires_in else 0.0,
        scope=payload.get("scope", "tasks:read tasks:write"),
    )


def exchange_code(code: str, redirect_uri: str | None = None) -> Token:
    settings = get_settings()
    return _post_token(
        {
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri or settings.dida_redirect_uri,
            # 注意：部分账号带了 scope 会报 invalid_grant，这里按官方文档不带
        }
    )


def refresh_access_token(token: Token) -> Token:
    if not token.refresh_token:
        raise NotConfigured("refresh_token 缺失，请重新授权")
    fresh = _post_token({"grant_type": "refresh_token", "refresh_token": token.refresh_token})
    # 服务端可能不返回新的 refresh_token，保留旧的
    if not fresh.refresh_token:
        fresh.refresh_token = token.refresh_token
    return fresh
