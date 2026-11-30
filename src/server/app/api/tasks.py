from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import DbSession
from app.errors import NotFound
from app.schemas import EstimateBulkIn, EstimateIn, TaskOut
from app.services import tasks_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=list[TaskOut])
def list_tasks(
    db: DbSession,
    scope: str = Query(default="pool", pattern="^(pool|unestimated|all|done)$"),
) -> list[TaskOut]:
    return [TaskOut(**row) for row in tasks_service.list_tasks(db, scope)]


@router.patch("/{task_id}", response_model=TaskOut)
def patch_task(task_id: str, payload: EstimateIn, db: DbSession) -> TaskOut:
    try:
        row = tasks_service.set_estimate(db, task_id, payload.estimate_hours)
    except KeyError as exc:
        raise NotFound(f"任务 {task_id} 不存在") from exc
    return TaskOut(**row)


@router.post("/estimates/bulk")
def bulk_estimates(payload: EstimateBulkIn, db: DbSession) -> dict:
    count = tasks_service.bulk_estimate(db, [item.model_dump() for item in payload.items])
    return {"updated": count}
