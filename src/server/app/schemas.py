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


class LoginIn(BaseModel):
    """单用户登录：账号密码来自 .env，不在数据库里。"""

    username: str
    password: str


class MeOut(BaseModel):
    """当前登录态。未登录时 authenticated=False，前端据此跳登录页。"""

    authenticated: bool
    username: str | None = None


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
    # 父任务 id；None = 顶级任务。前端靠它建层级，后端不做层级判断
    parent_id: str | None = None
    # 「还剩 N 天起才显示」；None = 不折叠，一直显示
    reveal_days: int | None = None
    # 无日期任务的手动顺序（越小越靠前）；None = 还没拖过
    sort_order: int | None = None


class TaskOrderIn(BaseModel):
    """按从前往后的顺序给出无日期任务的 id（通常是当前视图里的整段）。"""

    ids: list[str]


class TaskOrderOut(BaseModel):
    """落库后的顺序，前端可用它校正本地列表。"""

    ids: list[str]


class TaskDetailOut(BaseModel):
    """聚焦某个任务时返回的详细描述；`content=None` = 滴答里没写描述。"""

    id: str
    content: str | None = None


class TaskRevealIn(BaseModel):
    """PUT 的请求体：必须显式给出字段（null 表示清除阈值）。"""

    reveal_days: int | None


class TaskRevealOut(BaseModel):
    task_id: str
    reveal_days: int | None = None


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


# —— 时间记录：手动建任务 / 补配对 ——


class FocusOpenTaskOut(BaseModel):
    """专注清单里还没配成对的一条任务。"""

    task_id: str
    title: str
    due: datetime
    content: str = ""
    is_all_day: bool = False
    # 为什么它还没被合并：unpaired / future / too_short / too_long / all_day
    reason: str = ""


class FocusOpenPairOut(BaseModel):
    """已配好、还没被合并成记录的一对（只读展示）。"""

    title: str
    start_at: datetime
    end_at: datetime
    minutes: int


class FocusOpenTasksOut(BaseModel):
    list_id: str
    list_name: str
    min_minutes: int
    max_minutes: int
    now: datetime
    tasks: list[FocusOpenTaskOut]
    pairs: list[FocusOpenPairOut] = []


class FocusEntryIn(BaseModel):
    """新建任务：`due` 日期不限（带不带时区都行，不带按本地时区解释）。"""

    title: str
    content: str = ""
    due: datetime


class FocusEntryOut(BaseModel):
    task_id: str
    title: str
    due: datetime


class FocusPairIn(BaseModel):
    due: datetime


class FocusPairCreatedOut(BaseModel):
    """补完配对后的结果：新任务 + 这一对最终会写成的专注记录。"""

    created: FocusEntryOut
    title: str
    start_at: datetime
    end_at: datetime
    minutes: int
    # True = 结束时间还没到，要等下一轮（明天 00:00）才会合并成专注记录
    will_wait: bool = False
