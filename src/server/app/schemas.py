"""请求/响应模型。"""

from datetime import date as DateType
from datetime import datetime

from pydantic import BaseModel


class HealthOut(BaseModel):
    status: str
    db: str
    dida_configured: bool
    token_ready: bool
    version: str


class SettingsOut(BaseModel):
    """三项设置：读哪个清单、过滤哪个标签、哪个清单放专注配对任务。"""

    list_id: str
    filter_tag: str
    focus_list_id: str


class SettingsPatch(BaseModel):
    list_id: str | None = None
    filter_tag: str | None = None
    focus_list_id: str | None = None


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


# —— 专注记录迁移 ——


class FocusPairOut(BaseModel):
    """一对可迁移的任务：早的当开始、晚的当结束。"""

    title: str
    start_at: datetime
    end_at: datetime
    minutes: int
    start_task_id: str
    end_task_id: str


class FocusSkipOut(BaseModel):
    """被护栏拦下的任务（原样保留，不动）。"""

    title: str
    task_id: str
    reason: str


class FocusPreviewOut(BaseModel):
    list_id: str
    web_token_ready: bool
    pairs: list[FocusPairOut]
    skipped: list[FocusSkipOut]


class FocusStatsOut(BaseModel):
    pairs: int = 0
    recorded: int = 0
    completed: int = 0
    skipped: int = 0
    failed: int = 0


class FocusRunOut(BaseModel):
    status: str
    message: str | None = None
    stats: FocusStatsOut | None = None


class FocusRowOut(BaseModel):
    title: str
    start_at: datetime
    end_at: datetime
    state: str
    focus_id: str
    last_error: str | None = None


class FocusStatusOut(BaseModel):
    status: str  # never / running / ok / error
    trigger: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    stats: dict | None = None
    error: str | None = None
    web_token_ready: bool = False
    focus_list_id: str = ""
    recent: list[FocusRowOut] = []
