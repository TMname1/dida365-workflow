"""任务查询与估时维护。

剩余工时不在库里写死，而是每次用调度器的 normalize 现算，
保证"页面显示的剩余"和"排期用的剩余"是同一套逻辑。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Task, TimeLog
from app.services import settings_store
from app.services.scheduler.normalize import normalize_task
from app.services.scheduler.types import TaskInput


def to_input(task: Task) -> TaskInput:
    return TaskInput(
        task_id=task.id,
        title=task.title,
        due=task.due_date,
        priority=task.priority,
        estimate_minutes=task.estimate_minutes,
        spent_minutes=task.spent_minutes,
        progress=task.progress,
        status=task.status,
    )


def to_out(task: Task, grid: int = 30) -> dict:
    norm = normalize_task(to_input(task), grid=grid)
    return {
        "id": task.id,
        "title": task.title,
        "project_id": task.project_id,
        "due": task.due_date,
        "priority": task.priority,
        "status": task.status,
        "tags": task.tags or [],
        "estimate_hours": None
        if task.estimate_minutes is None
        else round(task.estimate_minutes / 60, 2),
        "spent_hours": round(norm.spent_minutes / 60, 2),
        "remaining_hours": round(norm.remaining_minutes / 60, 2)
        if task.estimate_minutes is not None
        else None,
        "remaining_source": norm.remaining_source,
        "progress": task.progress,
        "items_total": task.items_total,
        "items_done": task.items_done,
        "in_schedule": task.in_schedule,
        "excluded_reason": task.excluded_reason,
    }


def list_tasks(session: Session, scope: str = "pool") -> list[dict]:
    grid = int(settings_store.get_value(session, "min_slice_minutes"))
    stmt = select(Task).where(Task.deleted_at.is_(None))
    if scope == "unestimated":
        stmt = stmt.where(
            Task.estimate_minutes.is_(None), Task.status == 0, Task.in_schedule.is_(True)
        )
    elif scope == "done":
        stmt = stmt.where(Task.status == 2)
    elif scope == "all":
        pass
    else:  # pool：参与排期且未完成
        stmt = stmt.where(Task.status == 0, Task.in_schedule.is_(True))
    tasks = session.scalars(stmt.order_by(Task.due_date.asc().nulls_last(), Task.id)).all()
    return [to_out(t, grid) for t in tasks]


def set_estimate(session: Session, task_id: str, hours: float) -> dict:
    task = session.get(Task, task_id)
    if task is None:
        raise KeyError(task_id)
    task.estimate_minutes = int(round(hours * 60))
    if task.remaining_minutes is None or task.remaining_minutes == 0:
        task.remaining_minutes = task.estimate_minutes
        task.remaining_source = "estimate"
    session.commit()
    return to_out(task)


def bulk_estimate(session: Session, items: list[dict]) -> int:
    count = 0
    for item in items:
        task_id = item.get("task_id")
        hours = item.get("estimate_hours")
        if not task_id or hours is None:
            continue
        task = session.get(Task, task_id)
        if task is None:
            continue
        task.estimate_minutes = int(round(float(hours) * 60))
        if not task.remaining_minutes:
            task.remaining_minutes = task.estimate_minutes
            task.remaining_source = "estimate"
        count += 1
    session.commit()
    return count


CHECKOFF_SOURCE = "plan_checkoff"


def checkoff_ref(task_id: str, day) -> str:
    """勾选工时的幂等键。

    刻意不用 `plan_item.id`：重排每换一版方案就会生成全新的 plan_item 行，
    拿 id 当键的话，用户在重排之后再"取消完成"就冲正不到原来那笔账，
    工时留在 spent 里，任务剩余被吃掉一块（表现为任务从今天列表里消失／重复出现）。
    (任务, 日期) 在跨版本时是稳定的，同一天同一任务也只会有一项。
    """
    return f"{task_id}:{day.isoformat()}"


def add_time_log(
    session: Session,
    *,
    task_id: str,
    minutes: int,
    source: str,
    external_ref: str,
    occurred_on,
    note: str | None = None,
) -> bool:
    """幂等写工时：同一 (source, external_ref) 只记一次。"""
    exists = session.scalars(
        select(TimeLog).where(TimeLog.source == source, TimeLog.external_ref == external_ref)
    ).first()
    if exists is not None:
        return False
    session.add(
        TimeLog(
            task_id=task_id,
            minutes=minutes,
            source=source,
            external_ref=external_ref,
            occurred_on=occurred_on,
            note=note,
        )
    )
    task = session.get(Task, task_id)
    if task is not None:
        task.spent_minutes = max(0, task.spent_minutes + minutes)
        task.synced_at = datetime.now()
    session.commit()
    return True


def remove_time_log(session: Session, *, source: str, external_ref: str) -> bool:
    """按 (source, external_ref) 精确冲正一笔工时。

    计划项的"取消完成"走 `undo_checkoff`（它按任务+日期找，
    能兼容换过版本的老流水）；这里留给键本来就稳定的场景。
    """
    log = session.scalars(
        select(TimeLog).where(TimeLog.source == source, TimeLog.external_ref == external_ref)
    ).first()
    if log is None:
        return False
    task = session.get(Task, log.task_id)
    if task is not None:
        task.spent_minutes = max(0, task.spent_minutes - log.minutes)
        task.synced_at = datetime.now()
    session.delete(log)
    session.commit()
    return True


def checkoff_item(session: Session, *, item) -> bool:
    """勾选一项计划 = 记一笔工时（幂等键见 `checkoff_ref`）。"""
    return add_time_log(
        session,
        task_id=item.task_id,
        minutes=item.minutes,
        source=CHECKOFF_SOURCE,
        external_ref=checkoff_ref(item.task_id, item.plan_date),
        occurred_on=item.plan_date,
        note="计划项勾选",
    )


def undo_checkoff(session: Session, *, item) -> int:
    """取消完成 = 冲正这一天的勾选工时，返回回扣的分钟数。

    按 (任务, 日期) 找流水，而不是按某一行的 id：重排会换一版 plan_item，
    用户点"取消完成"时手里的 id 已经是新版本的了，按 id 找必然落空，
    工时就会一直挂在 spent 上（旧 bug）。同时兼容早期 `plan_item:<id>` 的记账格式。
    """
    logs = session.scalars(
        select(TimeLog).where(
            TimeLog.source == CHECKOFF_SOURCE,
            TimeLog.task_id == item.task_id,
            TimeLog.occurred_on == item.plan_date,
        )
    ).all()
    if not logs:
        return 0
    total = sum(log.minutes for log in logs)
    task = session.get(Task, item.task_id)
    if task is not None:
        task.spent_minutes = max(0, task.spent_minutes - total)
        task.synced_at = datetime.now()
    for log in logs:
        session.delete(log)
    session.commit()
    return total
