from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DbSession
from app.dida.client import DidaClient
from app.errors import NotFound
from app.models import Plan, PlanItem, Task
from app.schemas import PlanOut, RegenerateIn
from app.services import plan_service, publisher, tasks_service
from app.utils import timeutil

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

    # 勾选完成 = 记一笔工时（幂等键是"任务+日期"，跨重排稳定）
    if status == "done" and previous != "done":
        tasks_service.checkoff_item(db, item=item)
    # 取消完成 = 冲正这一天的勾选工时（撤销勾选，避免重复计费）
    elif previous == "done" and status != "done":
        tasks_service.undo_checkoff(db, item=item)
        # 这一行已经不再是"冻结的已完成项"了，别再带着"今日不重排"的徽章
        if item.origin == "frozen":
            item.origin = "auto"
            db.commit()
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
    """未来 7 天的每日任务安排（不含今天，今天单独展示），用于"接下来 7 天"视图。

    必须只读**生效中**的方案：每次重排都会新存一版 plan，旧版本的 plan_item
    永远不会删，不过滤的话同一条未来项会随重排次数一遍遍重复出现。
    """
    today = timeutil.local_today()
    rows = db.scalars(
        select(PlanItem)
        .join(Plan, Plan.id == PlanItem.plan_id)
        .where(
            Plan.status == "active",
            PlanItem.status.in_(("planned", "in_progress")),
            PlanItem.plan_date > today,
        )
        .order_by(PlanItem.plan_date, PlanItem.sort_order)
    ).all()
    titles = {
        t.id: t.title
        for t in db.scalars(select(Task).where(Task.id.in_([r.task_id for r in rows]))).all()
    }
    by_day: dict[date, list[dict]] = {}
    for row in rows:
        by_day.setdefault(row.plan_date, []).append(
            {
                "task_id": row.task_id,
                "title": titles.get(row.task_id, row.task_id),
                "hours": round(row.minutes / 60, 2),
                "reason": row.reason,
            }
        )
    return [{"date": day, "items": items} for day, items in sorted(by_day.items())[:7]]
