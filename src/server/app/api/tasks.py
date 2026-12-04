from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession
from app.dida.client import DidaClient
from app.schemas import (
    TaskDetailOut,
    TaskOrderIn,
    TaskOrderOut,
    TaskOut,
    TaskRevealIn,
    TaskRevealOut,
)
from app.services import tasks_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=list[TaskOut])
def list_tasks(db: DbSession) -> list[TaskOut]:
    return [TaskOut(**row) for row in tasks_service.list_todo(db)]


@router.get("/{task_id}/detail", response_model=TaskDetailOut)
def get_task_detail(task_id: str, db: DbSession) -> TaskDetailOut:
    """聚焦任务时按需读描述：先问滴答要最新的，问不到就退回本地镜像。"""
    with DidaClient() as client:
        return TaskDetailOut(**tasks_service.get_detail(db, task_id, client))


@router.put("/order", response_model=TaskOrderOut)
def put_order(payload: TaskOrderIn, db: DbSession) -> TaskOrderOut:
    """重排无日期任务：按传上来的 id 次序写 position（只影响没有到期日的任务）。"""
    return TaskOrderOut(ids=tasks_service.set_undated_order(db, payload.ids))


@router.put("/{task_id}/reveal-days", response_model=TaskRevealOut)
def put_reveal_days(task_id: str, payload: TaskRevealIn, db: DbSession) -> TaskRevealOut:
    """设置「还剩几天起才显示」；`reveal_days: null` 表示清除，恢复一直显示。"""
    days = tasks_service.set_reveal_days(db, task_id, payload.reveal_days)
    return TaskRevealOut(task_id=task_id, reveal_days=days)
