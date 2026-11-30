from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import DbSession
from app.config import get_settings
from app.dida.token_store import is_ready
from app.schemas import HealthOut

router = APIRouter(tags=["health"])

VERSION = "0.1.0"


@router.get("/health", response_model=HealthOut)
def health(db: DbSession) -> HealthOut:
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_status = "error"
    settings = get_settings()
    return HealthOut(
        status="ok" if db_status == "ok" else "degraded",
        db=db_status,
        dida_configured=settings.dida_configured,
        token_ready=is_ready(),
        version=VERSION,
    )
