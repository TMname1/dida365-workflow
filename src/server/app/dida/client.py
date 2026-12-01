"""滴答清单 Open API 客户端。

注意两个易踩的点：
1. 换 token 用 HTTP Basic（client_id:client_secret），不是 body 参数。
2. code 一次性；refresh_token 可能轮换，拿到新的必须落盘。
"""

from __future__ import annotations

import time

import httpx

from app.config import get_settings
from app.dida.token_store import Token, load, save
from app.errors import DidaError, NotConfigured

API_BASE = "https://api.dida365.com"
OAUTH_BASE = "https://dida365.com"


class DidaClient:
    def __init__(self, token: Token | None = None, *, timeout: float = 20.0) -> None:
        self._token = token
        self._http = httpx.Client(timeout=timeout, base_url=API_BASE)
        self.last_rate_limit_hit = False

    # —— 基础设施 ——
    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> DidaClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _current_token(self, *, force_refresh: bool = False) -> Token:
        if self._token is None:
            self._token = load()
        if self._token is None:
            raise NotConfigured()
        if force_refresh or (self._token.expired and self._token.refresh_token):
            from app.dida.oauth import refresh_access_token

            self._token = refresh_access_token(self._token)
            save(self._token)
        if not self._token.access_token:
            raise NotConfigured("access_token 缺失，请重新授权")
        return self._token

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        token = self._current_token()
        headers = {"Authorization": f"Bearer {token.access_token}"}
        resp = self._http.request(method, path, headers=headers, **kwargs)

        if resp.status_code == 401 and token.refresh_token:
            token = self._current_token(force_refresh=True)
            headers = {"Authorization": f"Bearer {token.access_token}"}
            resp = self._http.request(method, path, headers=headers, **kwargs)

        if resp.status_code == 429:
            self.last_rate_limit_hit = True
            raise DidaError("滴答接口限流，请稍后重试", status_code=429)
        if resp.status_code >= 400:
            raise DidaError(
                f"滴答接口返回 {resp.status_code}",
                status_code=502,
                details={"path": path, "body": resp.text[:500]},
            )
        return resp

    def get(self, path: str, params: dict | None = None):
        resp = self._request("GET", path, params=params)
        return resp.json() if resp.content else None

    def post(self, path: str, payload: dict | None = None):
        resp = self._request("POST", path, json=payload)
        return resp.json() if resp.content else None

    def delete(self, path: str) -> None:
        self._request("DELETE", path)

    # —— 业务 ——
    def list_projects(self) -> list[dict]:
        return self.get("/open/v1/project") or []

    def project_data(self, project_id: str) -> dict:
        return self.get(f"/open/v1/project/{project_id}/data") or {}

    def get_task(self, project_id: str, task_id: str) -> dict | None:
        """单查：project/data 只返回未完成任务，用它区分"完成"与"删除"。"""
        try:
            return self.get(f"/open/v1/project/{project_id}/task/{task_id}")
        except DidaError as exc:
            if exc.details.get("body", "").find("404") >= 0 or "404" in exc.message:
                return None
            raise

    def get_project(self, project_id: str) -> dict | None:
        """查单个清单。返回 None 表示这个 ID 不是清单（例如填了分组/文件夹的 ID）。

        注意：`project/{id}/data` 对不存在的 ID 会返回空结果而不是报错，
        所以同步前必须先确认清单本身存在，否则页面会静默显示"没有待办"。
        """
        try:
            return self.get(f"/open/v1/project/{project_id}")
        except DidaError as exc:
            body = str(exc.details.get("body", ""))
            if "resource_not_found" in body or "404" in body or "404" in exc.message:
                return None
            raise

    def create_task(self, payload: dict) -> dict:
        return self.post("/open/v1/task", payload) or {}

    def update_task(self, task_id: str, payload: dict) -> dict:
        body = {"id": task_id, **payload}
        return self.post(f"/open/v1/task/{task_id}", body) or {}

    def complete_task(self, project_id: str, task_id: str) -> None:
        self.post(f"/open/v1/project/{project_id}/task/{task_id}/complete")

    def delete_task(self, project_id: str, task_id: str) -> None:
        self.delete(f"/open/v1/project/{project_id}/task/{task_id}")

    def create_project(self, name: str) -> dict:
        return self.post("/open/v1/project", {"name": name}) or {}


def token_age_seconds(token: Token) -> int:
    return int(time.time() - (token.expires_at - 15532939)) if token.expires_at else -1


def build_authorize_url(state: str = "dida") -> str:
    from urllib.parse import urlencode

    settings = get_settings()
    if not settings.dida_configured:
        raise NotConfigured("请先在 .env 配置 DIDA_CLIENT_ID / DIDA_CLIENT_SECRET")
    query = urlencode(
        {
            "client_id": settings.dida_client_id,
            "scope": "tasks:read tasks:write",
            "state": state,
            "redirect_uri": settings.dida_redirect_uri,
            "response_type": "code",
        }
    )
    return f"{OAUTH_BASE}/oauth/authorize?{query}"
