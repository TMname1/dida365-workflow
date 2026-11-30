from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession
from app.schemas import SettingsOut, SettingsPatch
from app.services import settings_store

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def read_settings(db: DbSession) -> SettingsOut:
    return SettingsOut(**settings_store.get_all(db))


@router.patch("", response_model=SettingsOut)
def patch_settings(payload: SettingsPatch, db: DbSession) -> SettingsOut:
    data = payload.model_dump(exclude_none=True)
    return SettingsOut(**settings_store.update(db, data))
