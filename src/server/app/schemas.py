"""请求/响应模型。对外一律用 hours（小时），内部用 minutes。

注意：本文件不能启用 `from __future__ import annotations`——
CapacityOut 的字段名与类型名同为 date，延迟求值会把注解解析成 None。
"""

from datetime import date as DateType

from pydantic import BaseModel, Field


class HealthOut(BaseModel):
    status: str
    db: str
    dida_configured: bool
    token_ready: bool
    version: str


class SettingsOut(BaseModel):
    sched_tags: list[str]
    plan_project_name: str
    default_daily_hours: float
    buffer_ratio: float
    infeasible_ratio: float
    max_task_day_hours: float
    min_slice_minutes: int
    horizon_days: int
    retention_days: int
    workday: list[str]
    progress_mode: str


class SettingsPatch(BaseModel):
    sched_tags: list[str] | None = None
    plan_project_name: str | None = None
    default_daily_hours: float | None = Field(default=None, ge=0, le=24)
    buffer_ratio: float | None = Field(default=None, gt=0, le=1)
    infeasible_ratio: float | None = Field(default=None, gt=0, le=1)
    max_task_day_hours: float | None = Field(default=None, gt=0, le=24)
    min_slice_minutes: int | None = Field(default=None, ge=5, le=120)
    horizon_days: int | None = Field(default=None, ge=1, le=30)
    retention_days: int | None = Field(default=None, ge=1, le=90)
    workday: list[str] | None = None
    progress_mode: str | None = None


class CapacityIn(BaseModel):
    minutes: int = Field(ge=0, le=24 * 60)
    note: str | None = None


class CapacityBulkIn(BaseModel):
    items: list[dict]


class CapacityOut(BaseModel):
    date: DateType
    minutes: int
    hours: float
    source: str  # explicit | default


class TaskOut(BaseModel):
    id: str
    title: str
    project_id: str
    due: DateType | None
    priority: int
    status: int
    tags: list[str]
    estimate_hours: float | None
    spent_hours: float
    remaining_hours: float | None
    remaining_source: str
    progress: int | None
    items_total: int
    items_done: int
    in_schedule: bool
    excluded_reason: str | None


class EstimateIn(BaseModel):
    estimate_hours: float = Field(gt=0, le=200)


class EstimateBulkItem(BaseModel):
    task_id: str
    estimate_hours: float = Field(gt=0, le=200)


class EstimateBulkIn(BaseModel):
    items: list[EstimateBulkItem]


class PlanItemOut(BaseModel):
    id: int | None = None
    task_id: str
    title: str
    date: DateType
    hours: float
    reason: str
    status: str
    locked: bool = False
    # 状态标签（published / locked / in_progress / done / frozen），由后端按字段事实给出
    flags: list[str] = []
    origin: str
    dida_task_id: str | None = None


class DayOut(BaseModel):
    date: DateType
    capacity_hours: float
    limit_hours: float
    planned_hours: float
    status: str


class PlanOut(BaseModel):
    date: DateType
    version: int
    risk_level: str
    advice: str
    items: list[PlanItemOut]
    days: list[DayOut]
    unplanned: list[dict]
    unconfirmed: list[dict]
    planned_hours: float
    capacity_hours: float
    unchanged: bool = False
    guard_triggered: bool = False


class RegenerateIn(BaseModel):
    scope: str = "all"  # all | today
    force: bool = False
    date: DateType | None = None
