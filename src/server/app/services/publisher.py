"""写回滴答「今日计划」清单。

幂等三件套：
1. plan_item.dida_task_id 一旦写入就不再重复建；
2. content 里带 `ref:<taskId>;day:<date>` 作为人工可读的追溯标记；
3. 已完成（被用户在手机上勾掉）的计划项绝不覆盖、绝不删除。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Plan, PlanItem, Task
from app.services import settings_store
from app.utils.timeutil import local_today, tz


class Writer(Protocol):
    def list_projects(self) -> list[dict]: ...
    def create_project(self, name: str) -> dict: ...
    def create_task(self, payload: dict) -> dict: ...
    def delete_task(self, project_id: str, task_id: str) -> None: ...


def _dida_datetime(day: date) -> str:
    dt = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=tz())
    return dt.strftime("%Y-%m-%dT%H:%M:%S%z")


def ensure_plan_project(session: Session, client: Writer) -> str:
    cfg = settings_store.get_all(session)
    name = str(cfg["plan_project_name"])
    for raw in client.list_projects():
        if raw.get("name") == name:
            return raw["id"]
    created = client.create_project(name)
    return created.get("id", "")


def publish_today(session: Session, client: Writer, *, day: date | None = None) -> dict[str, Any]:

    day = day or local_today()
    plan = session.scalars(
        select(Plan)
        .where(Plan.status == "active")
        .order_by(Plan.plan_date.desc(), Plan.version.desc())
    ).first()
    if plan is None:
        return {"created": 0, "skipped": 0, "project_id": "", "reason": "no_plan"}

    project_id = ensure_plan_project(session, client)
    items = session.scalars(
        select(PlanItem)
        .where(PlanItem.plan_id == plan.id, PlanItem.plan_date == day)
        .order_by(PlanItem.sort_order)
    ).all()
    titles = (
        {
            t.id: t.title
            for t in session.scalars(
                select(Task).where(Task.id.in_([i.task_id for i in items]))
            ).all()
        }
        if items
        else {}
    )

    created = 0
    skipped = 0
    for item in items:
        if item.dida_task_id:
            skipped += 1
            continue
        if item.status != "planned":
            skipped += 1
            continue
        title = titles.get(item.task_id, item.task_id)
        hours = item.minutes / 60
        payload = {
            "projectId": project_id,
            "title": f"[{hours:.1f}h] {title}",
            "content": f"ref:{item.task_id};day:{day.isoformat()}",
            "isAllDay": True,
            "startDate": _dida_datetime(day),
            "dueDate": _dida_datetime(day),
            "timeZone": str(tz()),
            "priority": 0,
        }
        raw = client.create_task(payload)
        item.dida_task_id = raw.get("id")
        created += 1
    session.commit()

    return {
        "created": created,
        "skipped": skipped,
        "project_id": project_id,
        "day": day.isoformat(),
        "cleanup": _cleanup(session, client, project_id),
    }


def _cleanup(session: Session, client: Writer, project_id: str) -> int:
    """清理超过保留期的计划项（只清我们自己建的，且不动已完成的历史）。"""
    cfg = settings_store.get_all(session)
    keep_days = int(cfg["retention_days"])
    cutoff = local_today() - timedelta(days=keep_days)
    rows = session.scalars(
        select(PlanItem).where(
            PlanItem.plan_date < cutoff,
            PlanItem.dida_task_id.is_not(None),
            PlanItem.status.in_(("planned", "skipped")),
        )
    ).all()
    removed = 0
    for row in rows:
        try:
            client.delete_task(project_id, row.dida_task_id)  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001 - 清理失败不影响主流程
            continue
        row.dida_task_id = None
        removed += 1
    session.commit()
    return removed


def parse_ref(content: str | None) -> tuple[str, date] | None:
    """从计划项 content 解析 `ref:<taskId>;day:<date>`。"""
    if not content or not content.startswith("ref:"):
        return None
    try:
        ref, day_part = content.split(";", 1)
        task_id = ref[4:]
        day = date.fromisoformat(day_part.split(":", 1)[1])
        return task_id, day
    except (ValueError, IndexError):
        return None
