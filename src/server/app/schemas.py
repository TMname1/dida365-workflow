"""请求/响应模型。"""

from datetime import date as DateType

from pydantic import BaseModel


class HealthOut(BaseModel):
    status: str
    db: str
    dida_configured: bool
    token_ready: bool
    version: str


class SettingsOut(BaseModel):
    """设置只有两项：要读哪个清单、要过滤哪个标签。"""

    list_id: str
    filter_tag: str


class SettingsPatch(BaseModel):
    list_id: str | None = None
    filter_tag: str | None = None


class TaskOut(BaseModel):
    id: str
    title: str
    project_id: str
    due: DateType | None
    priority: int
    status: int
    tags: list[str]
    is_all_day: bool


class SyncStatsOut(BaseModel):
    lists: int = 1
    archived: int = 0
    fetched: int
    created: int
    updated: int
    skipped: int
    removed: int
