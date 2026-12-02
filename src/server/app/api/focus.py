"""专注记录迁移接口。

`preview` 只读、不需要 Cookie，用来在真正动手前核对配对结果 —— 因为一旦跑起来
就会写专注记录、把任务标记完成，没有预览等于闭着眼改数据。
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import DbSession
from app.config import get_settings
from app.models import FocusMigration, SyncLog
from app.schemas import (
    FocusPreviewOut,
    FocusRowOut,
    FocusRunOut,
    FocusStatusOut,
)
from app.services import focus, settings_store

router = APIRouter(prefix="/focus", tags=["focus"])


@router.post("/preview", response_model=FocusPreviewOut)
def preview_focus() -> FocusPreviewOut:
    return FocusPreviewOut(**focus.preview_focus_migration())


@router.post("/migrate", response_model=FocusRunOut)
def migrate_focus() -> FocusRunOut:
    return FocusRunOut(**focus.run_focus_migration(trigger="focus-manual"))


@router.get("/status", response_model=FocusStatusOut)
def focus_status(db: DbSession) -> FocusStatusOut:
    settings = get_settings()
    cfg = settings_store.get_all(db)
    log = db.scalars(
        select(SyncLog).where(SyncLog.trigger.like("focus%")).order_by(SyncLog.id.desc())
    ).first()
    recent = db.scalars(select(FocusMigration).order_by(FocusMigration.id.desc()).limit(10)).all()

    return FocusStatusOut(
        status=log.status if log else "never",
        trigger=log.trigger if log else None,
        started_at=log.started_at if log else None,
        finished_at=log.finished_at if log else None,
        stats=log.stats if log else None,
        error=log.error if log else None,
        web_token_ready=settings.dida_web_configured,
        focus_list_id=str(cfg.get("focus_list_id") or ""),
        recent=[
            FocusRowOut(
                title=row.title,
                start_at=row.start_at,
                end_at=row.end_at,
                state=row.state,
                focus_id=row.focus_id,
                last_error=row.last_error,
            )
            for row in recent
        ],
    )
