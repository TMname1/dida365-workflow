"""任务列表：把设置范围内的未完成任务按到期时间排好。

范围规则与同步一致（`dto.in_scope`）：只看标签——留空不过滤，填了只留带该标签的。

每个任务可以单独设一个「还剩 N 天起才显示」：`reveal_days`。列表接口如实返回它，
**折叠由前端做**——前端才知道"今天是几号"，后端只存配置，免得跨时区/跨天算错。

任务描述只在聚焦时才按需读取（`get_detail`），列表接口不带正文，免得一次拉全量正文。
"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dida.dto import in_scope
from app.errors import AppError, NotFound
from app.models import Task, TaskPref
from app.services import settings_store

# 阈值上限：一年。再大就没意义了，也顺手挡住手滑输入 999999。
MAX_REVEAL_DAYS = 365


class TaskFetcher(Protocol):
    """只需要单查一个任务的能力，方便测试里替换掉真实的滴答客户端。"""

    def get_task(self, project_id: str, task_id: str) -> dict | None: ...


def to_out(task: Task, reveal_days: int | None = None) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "project_id": task.project_id,
        "due": task.due_date,
        "priority": task.priority,
        "status": task.status,
        "tags": task.tags or [],
        "is_all_day": task.is_all_day,
        "reveal_days": reveal_days,
    }


def _reveal_map(session: Session) -> dict[str, int]:
    """task_id → reveal_days。没设过的任务不在表里。"""
    rows = session.scalars(select(TaskPref)).all()
    return {row.task_id: row.reveal_days for row in rows if row.reveal_days is not None}


def list_todo(session: Session) -> list[dict]:
    """未完成 + 未消失 + 在范围内；到期时间升序，没有到期日的排最后。"""
    list_id = str(settings_store.get_value(session, "list_id") or "").strip()
    tag = str(settings_store.get_value(session, "filter_tag") or "").strip()

    stmt = select(Task).where(Task.deleted_at.is_(None), Task.status == 0)
    if list_id and list_id != settings_store.ALL_LISTS:
        stmt = stmt.where(Task.project_id == list_id)
    stmt = stmt.order_by(
        Task.due_date.asc().nulls_last(),
        Task.priority.desc(),
        Task.title.asc(),
    )
    # 标签存在 JSON 列里，跨库做不了稳定的大小写无关比较，统一在 Python 侧过滤
    tasks = session.scalars(stmt).all()
    reveal = _reveal_map(session)
    return [to_out(t, reveal.get(t.id)) for t in tasks if in_scope(t.tags or [], tag=tag)]


def set_reveal_days(session: Session, task_id: str, days: int | None) -> int | None:
    """设置/清除某个任务的显示阈值。`days=None` 表示清除（永远显示）。

    校验：0 ≤ days ≤ MAX_REVEAL_DAYS；0 表示只在到期当天及逾期时显示。
    """
    if days is not None and not 0 <= days <= MAX_REVEAL_DAYS:
        raise AppError(
            "invalid_days",
            f"天数要在 0 到 {MAX_REVEAL_DAYS} 之间",
            status_code=422,
        )

    task = session.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        raise NotFound("任务不存在（可能已经被删除或完成）")
    if task.due_date is None:
        # 没有到期日就谈不上"还剩几天"，直接拒绝，免得前端展示和实际行为对不上
        raise AppError("no_due_date", "这个任务没有到期日，无法按剩余天数折叠", status_code=409)

    pref = session.get(TaskPref, task_id)
    if days is None:
        if pref is not None:
            session.delete(pref)
    elif pref is None:
        session.add(TaskPref(task_id=task_id, reveal_days=days))
    else:
        pref.reveal_days = days
    session.commit()
    return days


def get_detail(session: Session, task_id: str, client: TaskFetcher | None = None) -> dict:
    """某个任务的详细描述：优先问滴答要最新的，问不到就退回同步镜像。

    聚焦时才调用，所以可以接受一次单查请求；拿不到（没授权、限流、网络不通、
    任务已在滴答里消失）都不算错误，退回镜像里的旧描述即可，别让点一下任务就弹报错。

    返回 `content=None` 表示"确实没有描述"（空串、全空白），前端据此显示「没有描述」。
    """
    task = session.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        raise NotFound("任务不存在（可能已经被删除或完成）")

    content = task.content
    if client is not None:
        try:
            raw = client.get_task(task.project_id, task_id)
        except AppError:
            raw = None
        if raw:
            # 滴答里被清空的描述就是空串，这里如实覆盖，不要沿用旧镜像
            content = raw.get("content")

    text = (content or "").strip()
    return {"id": task.id, "content": text or None}
