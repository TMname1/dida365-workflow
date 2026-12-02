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


def build_focus_task(
    *,
    task_id: str,
    title: str,
    project_name: str,
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    """专注记录里「关联任务」的快照。

    字段照 timeline 返回的形态（任务 id 叫 `taskId`，不是 `id`；没有 `tags`）。

    **起止必须等于专注记录本身的起止**，不能填任务自己的到期时刻。理由：详情面板
    里那一行时长是按任务项这一段算的。历史 248 条记录里有 190 条是
    `任务起止 == 记录起止`，零时长的只有我们自己写坏的那一条 —— 而那条在 App 里
    显示成 `0m`（列表和统计仍是 28m，因为它们只看记录自己的起止）。
    """
    return {
        "taskId": task_id,
        "title": title,
        "projectName": project_name,
        "startTime": to_dida_utc(start),
        "endTime": to_dida_utc(end),
    }


def build_focus_record(
    focus_id: str,
    start: datetime,
    end: datetime,
    *,
    note: str = "",
    task: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """拼一条**已完成**的专注记录。

    滴答有两种专注记录，靠 `type` 区分：`0` = 番茄、`1` = 正计时。我们想写正计时，
    所以这里发 `type: 1` —— 但**实测服务端会把它改写成 0**：无论发 1 还是 2、
    `added` 真或假，回读一律是 `type: 0`。也就是说 `/batch/pomodoro` 只能造番茄记录，
    这批记录会进「今日番茄」计数。

    **`status: 1` 是硬性要求**：少了它服务端照样回 `200 + id2etag`，但记录会被当成
    "还在计时"——不进统计（`todayPomoDuration` 不变）、不进 timeline，等于白写。
    这个坑很难从返回体看出来，改这里前先看 `tests/test_focus_migration.py`。

    记录时长 = `startTime` 到 `endTime`；关联任务那一段由 `build_focus_task` 给。
    """
    return {
        "id": focus_id,
        "type": 1,  # 1 = 正计时；0 = 番茄
        "status": 1,  # 1 = 已完成；缺了它记录不生效
        "startTime": to_dida_utc(start),
        "endTime": to_dida_utc(end),
        "pauseDuration": 0,
        "added": True,
        "note": note,
        "tasks": [task] if task else [],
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
        if not resp.content:
            return None  # DELETE 这类成功响应就是空 body
        try:
            return resp.json()
        except ValueError as exc:
            # Cookie 过期时滴答常直接返回登录页 HTML（200），不是 JSON。
            raise WebAuthError("滴答返回的不是 JSON，Cookie 可能已过期") from exc

    # —— 业务 ——
    def add_pomodoro(self, record: dict[str, Any]) -> dict[str, Any]:
        """写一条专注记录。返回体形如 `{"id2etag": {...}, "id2error": {...}}`。

        注意：**返回体不能当作写入成功的证据**。字段缺失（典型就是漏了 `status`）时
        服务端照样回 200 + id2etag，但记录既不进统计也不进 timeline。
        调用方必须用 `exists()` 回读确认。
        """
        data = self._request(
            "POST",
            "/api/v2/batch/pomodoro",
            json={"add": [record], "update": [], "delete": []},
        )
        if not isinstance(data, dict):
            raise DidaError("专注记录接口返回结构异常", details={"body": str(data)[:300]})
        return data

    def delete_pomodoro(self, focus_id: str) -> None:
        """删一条专注记录。

        注意：`POST /api/v2/batch/pomodoro` 里的 `delete` 数组**不生效** ——
        实测传 id、传 {id, etag} 都只回空的 `id2etag/id2error`，记录照样在。
        必须走这个 REST 路由。
        """
        self._request("DELETE", f"/api/v2/pomodoro/{focus_id}")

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
