from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import DbSession
from app.dida.client import DidaClient
from app.models import SyncLog
from app.schemas import SyncStatsOut
from app.services import reconcile

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post("", response_model=SyncStatsOut)
def run_sync(db: DbSession, trigger: str = "manual") -> SyncStatsOut:
    with DidaClient() as client:
        stats = reconcile.sync(db, client, trigger=trigger)
    return SyncStatsOut(**stats)


@router.get("/status")
def sync_status(db: DbSession) -> dict:
    # 专注记录迁移也写 sync_log（trigger 以 focus 开头），不能让它挤掉"上次同步"
    row = db.scalars(
        select(SyncLog).where(SyncLog.trigger.not_like("focus%")).order_by(SyncLog.id.desc())
    ).first()
    if row is None:
        return {"status": "never"}
    return {
        "status": row.status,
        "trigger": row.trigger,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "stats": row.stats,
        "error": row.error,
    }
