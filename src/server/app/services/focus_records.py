"""时间记录：在专注清单里手动建任务、给「落单」任务补一条配对任务。

配对与迁移仍归 `focus.py`（每天 00:00 自动跑一次，设置页也能手动触发）。
这里只负责喂数据：

- 新建一条任务：时间只能是**今天**（现在或自定义时刻，精确到分钟）；
- 给落单任务补一条同名任务，凑成一对。

为什么不在这里直接写专注记录：写记录要网页版 Cookie，而且必须"记录写成功才完成
任务"。那条链路在 `focus.py` 里已经是完整状态机（pending → recorded → done），
再实现一遍只会得到两套互相打架的真相。这里建的两条任务，下一轮迁移自然会被
配对消费掉。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from app.config import get_settings
from app.db import session_scope
from app.dida.client import DidaClient
from app.dida.dto import parse_dida_datetime
from app.errors import AppError, NotConfigured, NotFound
from app.services import focus, settings_store
from app.utils import timeutil

MAX_TITLE = 200
MAX_CONTENT = 3000

# 滴答写任务时 dueDate 的格式：UTC + 毫秒 + 四位数偏移，与读回来的样本一致
_DUE_FMT = "%Y-%m-%dT%H:%M:%S.000+0000"

# 回读校验的容差：只差几秒算正常，差出小时就是时区格式被理解错了
_VERIFY_TOLERANCE_SECONDS = 60


class _TaskClient(Protocol):
    def get_project(self, project_id: str) -> dict | None: ...
    def project_data(self, project_id: str) -> dict: ...
    def get_task(self, project_id: str, task_id: str) -> dict | None: ...
    def create_task(self, payload: dict) -> dict: ...
    def delete_task(self, project_id: str, task_id: str) -> None: ...


@dataclass(frozen=True)
class _Snapshot:
    list_id: str
    project_name: str
    plan: focus.Plan
    # 同一标题下「有到期时间」的任务条数。用来判断落单的是不是这一组里最后一条，
    # 从而决定补的新任务能不能比它更早（见 pair_entry）。
    counts: dict[str, int]


@contextmanager
def _scope(client: _TaskClient | None) -> Iterator[_TaskClient]:
    """没传 client 就自己开一个（生产路径），传了就借用（测试路径）。"""
    if client is not None:
        yield client
        return
    owned = DidaClient()
    try:
        yield owned
    finally:
        owned.close()


# —— 小工具 ——


def _list_id() -> str:
    with session_scope() as session:
        return str(settings_store.get_all(session).get("focus_list_id") or "").strip()


def _now_local() -> datetime:
    return timeutil.local_now()


def _as_local(value: datetime) -> datetime:
    return value.astimezone(timeutil.tz()) if value.tzinfo else value.replace(tzinfo=timeutil.tz())


def _check_today(due: datetime) -> datetime:
    local = _as_local(due)
    if local.date() != timeutil.local_today():
        raise AppError("due_not_today", "时间只能选今天：跨天的时间请直接在滴答里改")
    return local


def _check_title(title: str) -> str:
    text = (title or "").strip()
    if not text:
        raise AppError("empty_title", "任务名称不能为空")
    if len(text) > MAX_TITLE:
        raise AppError("title_too_long", f"任务名称最多 {MAX_TITLE} 个字符")
    return text


def _dida_due(due: datetime) -> str:
    return due.astimezone(UTC).strftime(_DUE_FMT)


def _local_dt(value: Any) -> datetime | None:
    parsed = parse_dida_datetime(value if isinstance(value, str) else None)
    return parsed.astimezone(timeutil.tz()) if parsed else None


def _load(dida: _TaskClient) -> _Snapshot:
    list_id = _list_id()
    if not list_id:
        raise NotConfigured("请先在设置里选择「专注清单」")
    project = dida.get_project(list_id)
    if project is None:
        raise NotFound(f"{list_id} 不是清单 ID，请在设置里从「我的清单」重新选一个")

    raws = dida.project_data(list_id).get("tasks") or []
    tasks = focus.tasks_from_raw(raws, project_id=list_id)
    cfg = get_settings()
    plan = focus.pair_tasks(
        tasks,
        now=_now_local(),
        min_minutes=cfg.focus_min_minutes,
        max_minutes=cfg.focus_max_minutes,
    )

    counts: dict[str, int] = {}
    for task in tasks:
        if task.due is not None:
            counts[task.title] = counts.get(task.title, 0) + 1

    return _Snapshot(
        list_id=list_id,
        project_name=str(project.get("name") or ""),
        plan=plan,
        counts=counts,
    )


def _create_verified(
    dida: _TaskClient,
    *,
    list_id: str,
    title: str,
    content: str,
    due: datetime,
) -> dict:
    """在滴答里建一条任务，并回读确认时间没被时区解释歪掉。

    官方 Open API 的 `dueDate` 语义在不同版本之间有过分歧（UTC 时刻 vs 字面本地
    时间）。一旦理解错，任务会差 8 小时，而且会被 00:00 的迁移写进一条错误的
    专注记录 —— 所以宁可当场撤销，也不把错数据留在清单里。
    """
    payload: dict[str, Any] = {
        "title": title,
        "projectId": list_id,
        "dueDate": _dida_due(due),
        "isAllDay": False,
        "timeZone": get_settings().app_tz,
    }
    if content:
        payload["content"] = content[:MAX_CONTENT]

    created = dida.create_task(payload) or {}
    task_id = str(created.get("id") or "")
    if not task_id:
        raise AppError("dida_create_failed", "滴答没有返回新任务的 id，创建可能没成功")

    actual = _local_dt(created.get("dueDate"))
    if actual is None:
        raw = dida.get_task(list_id, task_id) or {}
        actual = _local_dt(raw.get("dueDate"))
    if actual is not None and abs((actual - due).total_seconds()) > _VERIFY_TOLERANCE_SECONDS:
        with suppress(AppError):
            dida.delete_task(list_id, task_id)
        raise AppError(
            "dida_due_mismatch",
            f"滴答把时间存成了 {actual:%m-%d %H:%M}（请求的是 {due:%H:%M}），"
            "时区格式不一致，已撤销这次创建",
        )

    return {"task_id": task_id, "title": title, "due": actual or due}


# —— 对外 ——


def list_open_tasks(*, client: _TaskClient | None = None) -> dict[str, Any]:
    """专注清单里「落单」的任务：同名任务两两配对之后剩下的那一条。

    只返回 `unpaired`。因全天/时长越界/时间未到被拦下的任务不在这里 —— 它们要么
    已经成对（等时间过去就会迁移），要么补一条新任务也配不上。
    """
    with _scope(client) as dida:
        snap = _load(dida)
        cfg = get_settings()
        lone = [
            {
                "task_id": task.id,
                "title": task.title,
                "due": task.due,
                "content": task.content,
                "is_all_day": task.is_all_day,
            }
            for task, reason in snap.plan.skipped
            if reason == "unpaired"
        ]
        lone.sort(key=lambda item: (item["due"], item["task_id"]))

    return {
        "list_id": snap.list_id,
        "list_name": snap.project_name,
        "min_minutes": cfg.focus_min_minutes,
        "max_minutes": cfg.focus_max_minutes,
        "now": _now_local(),
        "tasks": lone,
    }


def create_entry(
    *,
    title: str,
    content: str = "",
    due: datetime,
    client: _TaskClient | None = None,
) -> dict[str, Any]:
    """在专注清单里建一条任务（时间限今天）。"""
    clean_title = _check_title(title)
    local_due = _check_today(due)

    with _scope(client) as dida:
        snap = _load(dida)
        return _create_verified(
            dida,
            list_id=snap.list_id,
            title=clean_title,
            content=(content or "").strip(),
            due=local_due,
        )


def pair_entry(
    *,
    task_id: str,
    due: datetime,
    client: _TaskClient | None = None,
) -> dict[str, Any]:
    """给一条落单任务补一条同名任务，凑成一对。

    新任务沿用原任务的标题和描述：迁移时备注取「开始」那条的 content，两边一致
    才不会出现"补的那条是开始、备注却是空的"。
    """
    local_due = _check_today(due)

    with _scope(client) as dida:
        snap = _load(dida)
        target = next(
            (
                task
                for task, reason in snap.plan.skipped
                if reason == "unpaired" and task.id == task_id
            ),
            None,
        )
        if target is None:
            raise NotFound(
                "这条任务已经不在「未配对」列表里（可能刚被迁移、改名或删除），刷新后重试"
            )
        assert target.due is not None

        if target.is_all_day:
            raise AppError("all_day", "这是全天任务：时刻恒为 00:00，配对出来的时长没有意义")
        if local_due == target.due:
            raise AppError("same_time", "新任务的时间与原任务相同，配对时长会是 0，请换一个时间")

        # 同一组已有 2 条以上同名任务时，补一条更早的会把它插到前面、打乱配对顺序
        if snap.counts.get(target.title, 0) > 1 and local_due < target.due:
            raise AppError(
                "would_reorder",
                "这组同名任务已经不止一条，新任务必须晚于它；要补更早的开始，"
                "请先在滴答里删掉多余的同名任务",
            )

        start, end = sorted((target.due, local_due))
        minutes = int((end - start).total_seconds() // 60)
        cfg = get_settings()
        if minutes < cfg.focus_min_minutes:
            raise AppError(
                "too_short",
                f"配对时长只有 {minutes} 分钟，至少需要 {cfg.focus_min_minutes} 分钟",
            )
        if minutes > cfg.focus_max_minutes:
            raise AppError(
                "too_long",
                f"配对时长 {minutes} 分钟，超过上限 {cfg.focus_max_minutes} 分钟，请换一个时间",
            )

        created = _create_verified(
            dida,
            list_id=snap.list_id,
            title=target.title,
            content=target.content,
            due=local_due,
        )

    return {
        "created": created,
        "title": target.title,
        "start_at": start,
        "end_at": end,
        "minutes": minutes,
        "will_wait": end > _now_local(),
    }
