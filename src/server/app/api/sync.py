from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession
from app.dida.client import DidaClient
from app.services import reconcile

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post("")
def run_sync(db: DbSession, trigger: str = "manual") -> dict:
    with DidaClient() as client:
        stats = reconcile.sync(db, client, trigger=trigger)
    return stats


@router.get("/status")
def sync_status(db: DbSession) -> dict:
    from sqlalchemy import select

    from app.models import SyncLog

    row = db.scalars(select(SyncLog).order_by(SyncLog.id.desc())).first()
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
