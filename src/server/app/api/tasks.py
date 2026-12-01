from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession
from app.schemas import TaskOut
from app.services import tasks_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=list[TaskOut])
def list_tasks(db: DbSession) -> list[TaskOut]:
    return [TaskOut(**row) for row in tasks_service.list_todo(db)]
