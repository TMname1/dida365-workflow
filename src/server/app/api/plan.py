from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DbSession
from app.dida.client import DidaClient
from app.errors import NotFound
from app.models import PlanItem
from app.schemas import PlanOut, RegenerateIn
from app.services import plan_service, publisher, tasks_service

router = APIRouter(prefix="/plan", tags=["plan"])


@router.get("/today", response_model=PlanOut)
def today(db: DbSession, day: date | None = Query(default=None)) -> PlanOut:
    return PlanOut(**plan_service.get_day(db, day))


@router.post("/regenerate", response_model=PlanOut)
def regenerate(payload: RegenerateIn, db: DbSession) -> PlanOut:
    result = plan_service.generate(
        db,
        generation_date=payload.date,
        scope=payload.scope,
        force=payload.force,
    )
    return PlanOut(**result)


@router.post("/publish")
def publish(db: DbSession) -> dict:
    with DidaClient() as client:
        return publisher.publish_today(db, client)


@router.post("/items/{item_id}/lock")
def lock_item(item_id: int, db: DbSession) -> dict:
    item = db.get(PlanItem, item_id)
    if item is None:
        raise NotFound("计划项不存在")
    item.locked = not item.locked
    db.commit()
    return {"id": item.id, "locked": item.locked}


@router.post("/items/{item_id}/status")
def set_item_status(item_id: int, status: str, db: DbSession) -> dict:
    item = db.get(PlanItem, item_id)
    if item is None:
        raise NotFound("计划项不存在")
    if status not in {"planned", "in_progress", "done", "skipped", "cancelled"}:
        raise NotFound("非法状态")
    previous = item.status
    item.status = status
    db.commit()

    # 勾选完成 = 记一笔工时（幂等：同一计划项只记一次）
    if status == "done" and previous != "done":
        tasks_service.add_time_log(
            db,
            task_id=item.task_id,
            minutes=item.minutes,
            source="plan_checkoff",
            external_ref=f"plan_item:{item.id}",
            occurred_on=item.plan_date,
            note="计划项勾选",
        )
    return {"id": item.id, "status": item.status}


@router.patch("/items/{item_id}")
def patch_item(item_id: int, minutes: int, db: DbSession) -> dict:
    item = db.get(PlanItem, item_id)
    if item is None:
        raise NotFound("计划项不存在")
    item.minutes = max(5, minutes)
    db.commit()
    return {"id": item.id, "minutes": item.minutes}


@router.get("/future")
def future(db: DbSession) -> list[dict]:
    """未来几天的分配概览，用于"这周到底排了什么"的视图。"""
    rows = db.scalars(
        select(PlanItem)
        .where(PlanItem.status.in_(("planned", "in_progress")))
        .order_by(PlanItem.plan_date, PlanItem.sort_order)
    ).all()
    return [
        {
            "date": row.plan_date,
            "task_id": row.task_id,
            "hours": round(row.minutes / 60, 2),
            "reason": row.reason,
        }
        for row in rows
    ]
