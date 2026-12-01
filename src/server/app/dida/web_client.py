"""滴答网页版私有 API 客户端（Cookie 鉴权）。

官方 Open API（`/open/v1`，见 `client.py`）**没有专注记录接口**，只能走网页版的
`/api/v2` —— 非官方、随时可能变。

两套凭据刻意分成两个类：一个 OAuth Bearer、一个 Cookie。混在一起时，
"为什么 401" 会变成一场猜谜。

凭据来源：浏览器登录滴答后，开发者工具 Application → Cookies 里那个 `t` 的值，
填进 `.env` 的 `DIDA_WEB_TOKEN`。
"""

from __future__ import annotations

import secrets
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.config import get_settings
from app.errors import AppError, DidaError, NotConfigured

API_BASE = "https://api.dida365.com"

# 固定不变：滴答把 x-device 当成"这是哪台设备"，换了可能被当成新会话。
_DEVICE = (
    '{"platform":"web","os":"macOS 10.15.7","device":"Chrome 120.0.0.0",'
    '"name":"dida365-workflow","version":8031,"channel":"website","campaign":""}'
)

# 专注记录的时间格式固定为 UTC + 毫秒 + 四位数时区偏移
_DIDA_TIME_FMT = "%Y-%m-%dT%H:%M:%S.000+0000"


class WebAuthError(AppError):
    """Cookie 失效 / 被当成未登录。前端应提示用户重新贴 `t` 值。"""

    def __init__(self, message: str = "滴答网页版 Cookie 已失效") -> None:
        super().__init__("dida_web_auth", message, status_code=409)


def new_object_id() -> str:
    """生成 24 位 hex 的专注记录 id：8 位时间戳 + 16 位随机，与网页版一致。

    关键：id 由**我们**生成并先落库，重试时复用同一个 id —— 这样"上次写完但没落库"
    可以被 `exists()` 认出来，不会写重复记录。
    """
    return f"{int(time.time()):08x}{secrets.token_hex(8)}"


def to_dida_utc(value: datetime) -> str:
    """本地时间 → 滴答要求的 UTC 字符串。"""
    if value.tzinfo is None:
        raise ValueError("专注记录的时间必须带时区")
    return value.astimezone(UTC).strftime(_DIDA_TIME_FMT)


def build_pomodoro(focus_id: str, start: datetime, end: datetime, note: str = "") -> dict[str, Any]:
    """拼一条「已完成」专注记录。

    `tasks` 里刻意不带 `taskId`：对应的任务马上要被删掉，挂上去只会变成悬空引用。
    """
    start_text = to_dida_utc(start)
    end_text = to_dida_utc(end)
    return {
        "id": focus_id,
        "startTime": start_text,
        "endTime": end_text,
        "pauseDuration": 0,
        "status": 1,
        "added": True,
        "note": note,
        "tasks": [
            {
                "tags": [],
                "projectName": "",
                "startTime": start_text,
                "endTime": end_text,
            }
        ],
    }


class WebDidaClient:
    def __init__(self, token: str | None = None, *, timeout: float = 20.0) -> None:
        if token is None:
            token = get_settings().dida_web_token
        token = (token or "").strip()
        if not token:
            raise NotConfigured(
                "未配置 DIDA_WEB_TOKEN：请从浏览器复制滴答 Cookie 的 t= 值填进 .env"
            )
        self._token = token
        self._http = httpx.Client(timeout=timeout, base_url=API_BASE)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> WebDidaClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # —— 基础设施 ——
    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Cookie": f"t={self._token}",
            "X-Device": _DEVICE,
            "x-tz": get_settings().app_tz,
            "hl": "zh_CN",
            "Origin": "https://dida365.com",
            "Referer": "https://dida365.com/webapp",
        }

    def _request(self, method: str, path: str, **kwargs) -> Any:
        resp = self._http.request(method, path, headers=self._headers(), **kwargs)

        if resp.status_code in (401, 403):
            raise WebAuthError()
        if resp.status_code >= 400:
            raise DidaError(
                f"滴答网页版接口返回 {resp.status_code}",
                details={"path": path, "body": resp.text[:500]},
            )
        try:
            return resp.json()
        except ValueError as exc:
            # Cookie 过期时滴答常直接返回登录页 HTML（200），不是 JSON。
            raise WebAuthError("滴答返回的不是 JSON，Cookie 可能已过期") from exc

    # —— 业务 ——
    def add_pomodoro(self, record: dict[str, Any]) -> dict[str, Any]:
        """写一条专注记录。返回体形如 `{"id2etag": {...}, "id2error": {...}}`。"""
        data = self._request(
            "POST",
            "/api/v2/batch/pomodoro",
            json={"add": [record], "update": [], "delete": []},
        )
        if not isinstance(data, dict):
            raise DidaError("专注记录接口返回结构异常", details={"body": str(data)[:300]})
        return data

    def timeline(self, to_ms: int | None = None) -> list[dict[str, Any]]:
        """专注记录时间线，新的在前，一页约 31 条。"""
        params = {"to": str(to_ms)} if to_ms is not None else None
        data = self._request("GET", "/api/v2/pomodoros/timeline", params=params)
        return data if isinstance(data, list) else []

    def exists(self, focus_id: str, *, max_pages: int = 5) -> bool:
        """翻最近几页时间线确认某条记录是否已写入。

        用于"上次 add 请求发出去了但没落库"的重试场景 —— 光靠 id 去重不可靠，
        服务端是否拒绝重复 id 没有保证。
        """
        cursor: int | None = None
        for _ in range(max_pages):
            page = self.timeline(cursor)
            if not page:
                return False
            if any(item.get("id") == focus_id for item in page):
                return True
            oldest = min(
                (item.get("startTime") or "" for item in page),
                default="",
            )
            if not oldest:
                return False
            cursor = _to_ms(oldest)
            if cursor is None:
                return False
        return False


def _to_ms(value: str) -> int | None:
    from app.dida.dto import parse_dida_datetime

    dt = parse_dida_datetime(value)
    return int(dt.timestamp() * 1000) if dt else None
