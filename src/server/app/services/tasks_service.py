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
