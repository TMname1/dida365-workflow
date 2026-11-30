"""同步与对账：把滴答的未完成任务映射到本地，并处理"完成/删除/去标签"三种消失。

要点：`GET /project/{id}/data` 只返回未完成任务，所以"消失"有三种可能，
必须单查一次才能区分——否则会把"已完成"误判成"已删除"。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dida.dto import map_task, matches_tags
from app.models import DidaProject, SyncLog, Task
from app.services import settings_store

SINGLE_LOOKUP_LIMIT = 50


class DidaLike(Protocol):
    def list_projects(self) -> list[dict]: ...
    def project_data(self, project_id: str) -> dict: ...
    def get_task(self, project_id: str, task_id: str) -> dict | None: ...


def _upsert_project(session: Session, raw: dict, plan_name: str) -> DidaProject:
    project = session.get(DidaProject, raw["id"])
    is_plan = raw.get("name") == plan_name
    if project is None:
        project = DidaProject(
            id=raw["id"],
            name=raw.get("name", ""),
            kind=raw.get("kind"),
            is_plan_list=is_plan,
        )
        session.add(project)
    else:
        project.name = raw.get("name", project.name)
        project.kind = raw.get("kind", project.kind)
        project.is_plan_list = is_plan
    return project


def sync(session: Session, client: DidaLike, *, trigger: str = "manual") -> dict[str, Any]:
    cfg = settings_store.get_all(session)
    wanted_tags = list(cfg["sched_tags"])
    plan_name = str(cfg["plan_project_name"])

    log = SyncLog(trigger=trigger, status="running")
    session.add(log)
    session.commit()

    stats: dict[str, Any] = {
        "projects": 0,
        "fetched": 0,
        "created": 0,
        "updated": 0,
        "completed": 0,
        "deleted": 0,
        "untagged": 0,
        "stale": False,
    }
    try:
        projects = client.list_projects()
        plan_ids: set[str] = set()
        for raw in projects:
            project = _upsert_project(session, raw, plan_name)
            if project.is_plan_list:
                plan_ids.add(project.id)
        stats["projects"] = len(projects)

        seen: set[str] = set()
        now = datetime.now()

        for raw_project in projects:
            if raw_project["id"] in plan_ids:
                continue  # 我们自己的计划清单不参与排期
            data = client.project_data(raw_project["id"])
            for raw_task in data.get("tasks") or []:
                mapped = map_task(raw_task)
                stats["fetched"] += 1
                if not matches_tags(mapped.tags, wanted_tags):
                    stats["untagged"] += 1
                    continue
                seen.add(mapped.id)
                task = session.get(Task, mapped.id)
                if task is None:
                    task = Task(id=mapped.id, project_id=mapped.project_id, title=mapped.title)
                    session.add(task)
                    stats["created"] += 1
                else:
                    stats["updated"] += 1
                task.project_id = mapped.project_id
                task.title = mapped.title
                task.content = mapped.content
                task.priority = mapped.priority
                task.status = mapped.status
                task.due_date = mapped.due_date
                task.is_all_day = mapped.is_all_day
                task.tags = mapped.tags
                task.items_total = mapped.items_total
                task.items_done = mapped.items_done
                task.progress = mapped.progress
                task.in_schedule = True
                task.excluded_reason = "no_estimate" if task.estimate_minutes is None else None
                task.deleted_at = None
                task.synced_at = now
                task.raw = mapped.raw
        session.commit()

        # —— 消失的任务：区分 完成 / 删除 / 去标签 ——
        missing = session.scalars(
            select(Task).where(
                Task.deleted_at.is_(None),
                Task.status != 2,
                Task.id.notin_(seen) if seen else True,  # noqa: SIM108
            )
        ).all()
        lookups = 0
        for task in missing:
            if lookups >= SINGLE_LOOKUP_LIMIT:
                stats["stale"] = True
                break
            lookups += 1
            raw_task = client.get_task(task.project_id, task.id)
            if raw_task is None:
                task.deleted_at = now
                stats["deleted"] += 1
                continue
            mapped = map_task(raw_task)
            if mapped.status == 2:
                task.status = 2
                task.completed_at = mapped.completed_at or now
                task.progress = 100
                stats["completed"] += 1
            elif not matches_tags(mapped.tags, wanted_tags):
                task.in_schedule = False
                task.excluded_reason = "no_tag"
                stats["untagged"] += 1
            task.synced_at = now
            task.raw = mapped.raw
        session.commit()

        log.status = "ok"
        log.stats = stats
        log.finished_at = datetime.now()
        session.commit()
        return stats
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        log.status = "error"
        log.error = str(exc)[:1000]
        log.finished_at = datetime.now()
        session.add(log)
        session.commit()
        raise
