"""任务列表：把设置范围内的未完成任务按到期时间排好。

范围规则与同步一致（`dto.in_scope`）：今天到期（含逾期）的全要，其余只留带标签的。
页面再据此分成「今日」和「非今日」两段。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dida.dto import in_scope
from app.models import Task
from app.services import settings_store
from app.utils.timeutil import local_today


def to_out(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "project_id": task.project_id,
        "due": task.due_date,
        "priority": task.priority,
        "status": task.status,
        "tags": task.tags or [],
        "is_all_day": task.is_all_day,
    }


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
    today = local_today()
    # 标签存在 JSON 列里，跨库做不了稳定的大小写无关比较，统一在 Python 侧过滤
    tasks = session.scalars(stmt).all()
    return [to_out(t) for t in tasks if in_scope(t.due_date, t.tags or [], today=today, tag=tag)]
