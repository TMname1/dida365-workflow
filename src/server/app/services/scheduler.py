"""每天 00:00 的调度：目前只服务一件事 —— 专注记录迁移。

没有引入 APScheduler：需求只有"每天一次"，一个 asyncio 睡眠循环就够，少一个依赖。

注意两点：
1. `focus.run_focus_migration` 是**同步阻塞**的（httpx + SQLAlchemy 同步会话），
   必须丢进 `asyncio.to_thread`，否则会把整个 API 卡住几十秒。
2. uvicorn 只跑单 worker 才安全。多 worker 会各起一个循环 —— 数据库唯一约束能兜住
   重复记账，但会白跑网络请求。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timedelta

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.errors import AppError
from app.models import SyncLog
from app.services import focus
from app.utils import timeutil

log = logging.getLogger(__name__)

# 00:00 准点跑容易撞上时钟抖动 / 休眠唤醒，留 30 秒缓冲
_BUFFER = timedelta(seconds=30)

_task: asyncio.Task | None = None
_stop: asyncio.Event | None = None


def next_run_at(now: datetime) -> datetime:
    """下一个触发时刻：通常是次日 00:00:30。

    但如果现在就还没到今天的 00:00:30（刚好卡在 00:00:00 这一秒），返回今天的，
    否则这一天的窗口会被整段跳过。
    """
    today_run = now.replace(hour=0, minute=0, second=0, microsecond=0) + _BUFFER
    if now < today_run:
        return today_run
    return today_run + timedelta(days=1)


async def scheduler_loop(stop: asyncio.Event) -> None:
    if _should_catch_up():
        # 昨天 00:00 时进程没开着（关机 / 休眠），启动后补一次
        await asyncio.to_thread(_run_safe, "focus-catchup")

    while not stop.is_set():
        now = timeutil.local_now()
        delay = (next_run_at(now) - now).total_seconds()
        try:
            await asyncio.wait_for(stop.wait(), timeout=max(delay, 5))
        except TimeoutError:
            await asyncio.to_thread(_run_safe, "focus-cron")


def _should_catch_up() -> bool:
    """启动时补跑判断：最近一次**成功**的迁移早于今天 00:30，且现在已过 00:30。

    从没跑过（`last is None`）时**不**补跑 —— 首次配置完就自动删任务太惊吓，
    留手动按钮更合适。
    """
    now = timeutil.local_now()
    deadline = now.replace(hour=0, minute=30, second=0, microsecond=0)
    if now < deadline:
        return False
    last = _last_success_at()
    return last is not None and last < deadline.replace(tzinfo=None)


def _last_success_at() -> datetime | None:
    with session_scope() as session:
        row = session.scalars(
            select(SyncLog)
            .where(SyncLog.trigger.like("focus%"), SyncLog.status.in_(("ok", "partial")))
            .order_by(SyncLog.id.desc())
        ).first()
        return row.finished_at if row else None


def _run_safe(trigger: str) -> None:
    """定时任务里绝不能抛异常 —— 一次失败不应该把循环弄死。"""
    try:
        focus.run_focus_migration(trigger=trigger)
    except AppError as exc:
        log.warning("专注记录迁移未执行：%s %s", exc.code, exc.message)
    except Exception:  # noqa: BLE001
        log.exception("专注记录迁移失败")


def start_scheduler() -> None:
    global _task, _stop
    if _task is not None and not _task.done():
        return
    if not get_settings().focus_cron_enabled:
        log.info("专注记录定时迁移已关闭（FOCUS_CRON_ENABLED=0）")
        return
    _stop = asyncio.Event()
    _task = asyncio.create_task(scheduler_loop(_stop))


async def stop_scheduler() -> None:
    global _task, _stop
    if _stop is not None:
        _stop.set()
    if _task is not None:
        with contextlib.suppress(asyncio.CancelledError):
            await _task
    _task = None
    _stop = None
