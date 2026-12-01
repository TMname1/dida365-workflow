"""同步：把设置范围内「今天到期（含逾期）」和「带标签」的未完成任务拉进本地库。

范围有两种：
- 单个清单：`list_id` 是某个清单 ID；
- 全部清单：`list_id` 为 `*`，遍历账号下所有清单再按标签过滤。滴答的「过滤器」
  （地址里 `#f/...`）在 Open API 里没有对应对象，这是效果最接近的替代。

`project_data` 只返回未完成任务，所以本次没返回的旧任务一律视为消失（完成或被删）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dida.dto import in_scope, map_task
from app.errors import NotConfigured, NotFound
from app.models import SyncLog, Task
from app.services import settings_store
from app.utils.timeutil import local_today


class DidaLike(Protocol):
    def list_projects(self) -> list[dict]: ...
    def get_project(self, project_id: str) -> dict | None: ...
    def project_data(self, project_id: str) -> dict: ...


def _resolve_targets(client: DidaLike, list_id: str) -> tuple[list[str], int]:
    """把设置里的范围展开成要遍历的清单 ID 列表。

    选「全部清单」时跳过已归档（`closed`）的清单——归档清单里的任务不应该再出现；
    手动指定单个清单时照旧读取，哪怕它是归档的（用户明确要了）。
    返回 (要遍历的清单, 跳过的归档清单数)。
    """
    if list_id == settings_store.ALL_LISTS:
        projects = client.list_projects()
        ids = [p.get("id") for p in projects if p.get("id") and not p.get("closed")]
        archived = sum(1 for p in projects if p.get("id") and p.get("closed"))
        if not ids:
            raise NotFound("读不到任何未归档的清单，请确认授权是否有效")
        return ids, archived

    # 先确认这个 ID 真的是清单：分组/文件夹/过滤器的 ID 在 /project/{id}/data 上
    # 也只会返回空，不校验的话界面会静默显示"没有待办"，让人以为同步坏了。
    if client.get_project(list_id) is None:
        raise NotFound(
            f"{list_id} 不是清单 ID。滴答网页地址里的 #f/... 是分组或过滤器，"
            "Open API 只能按清单读取；请在设置里从「我的清单」选一个，"
            "或勾选「读取全部清单」后按标签过滤。"
        )
    return [list_id], 0


def sync(session: Session, client: DidaLike, *, trigger: str = "manual") -> dict[str, Any]:
    cfg = settings_store.get_all(session)
    list_id = str(cfg.get("list_id") or "").strip()
    tag = str(cfg.get("filter_tag") or "").strip()
    if not list_id:
        raise NotConfigured("请先在设置里选择要读取的清单")

    log = SyncLog(trigger=trigger, status="running")
    session.add(log)
    session.commit()

    stats: dict[str, Any] = {
        "lists": 0,
        "archived": 0,
        "fetched": 0,
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "removed": 0,
    }
    try:
        targets, archived = _resolve_targets(client, list_id)
        stats["lists"] = len(targets)
        stats["archived"] = archived

        seen: set[str] = set()
        now = datetime.now()
        today = local_today()

        for project_id in targets:
            raw_tasks = (client.project_data(project_id) or {}).get("tasks") or []
            stats["fetched"] += len(raw_tasks)

            for raw in raw_tasks:
                mapped = map_task(raw)
                if not mapped.id:
                    continue
                if not in_scope(mapped.due_date, mapped.tags, today=today, tag=tag):
                    stats["skipped"] += 1
                    continue

                seen.add(mapped.id)
                task = session.get(Task, mapped.id)
                if task is None:
                    task = Task(id=mapped.id, project_id=project_id, title=mapped.title)
                    session.add(task)
                    stats["created"] += 1
                else:
                    stats["updated"] += 1

                # 跨清单时以任务自身的归属为准，避免全部落在同一个 project_id 上
                task.project_id = mapped.project_id or project_id
                task.title = mapped.title
                task.content = mapped.content
                task.priority = mapped.priority
                task.status = mapped.status
                task.due_date = mapped.due_date
                task.is_all_day = mapped.is_all_day
                task.tags = mapped.tags
                task.completed_at = mapped.completed_at
                task.deleted_at = None
                task.synced_at = now
                task.raw = mapped.raw

        session.commit()

        # 本次范围内没返回的旧任务：完成或删除，直接标记为消失。
        # 全清单模式下范围就是"整个本地库"，这样刚归档的清单里的旧任务也会被清掉。
        stmt = select(Task).where(Task.deleted_at.is_(None))
        if list_id != settings_store.ALL_LISTS:
            stmt = stmt.where(Task.project_id.in_(targets))
        if seen:
            stmt = stmt.where(Task.id.notin_(seen))
        for task in session.scalars(stmt).all():
            task.deleted_at = now
            stats["removed"] += 1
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
