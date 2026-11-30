"""调度器输入输出类型。全部 frozen，保证可哈希、可比较、不可变。

本模块（以及整个 scheduler 包）不允许 import httpx / sqlalchemy / fastapi，
也不允许调用 datetime.now()——"当前时间"必须由调用方作为入参传入，
这样同样的输入永远得到同样的输出，可以直接做 golden 测试。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

MINUTES_PER_HOUR = 60

RISK_OK = "ok"
RISK_TIGHT = "tight"
RISK_INFEASIBLE = "infeasible"


@dataclass(frozen=True)
class TaskInput:
    """一个待排任务。remaining_* 由 normalize 计算，这里只放原始事实。"""

    task_id: str
    title: str = ""
    due: date | None = None
    priority: int = 0  # 滴答优先级：0 无 / 1 低 / 3 中 / 5 高
    estimate_minutes: int | None = None
    spent_minutes: int = 0
    progress: int | None = None  # 0-100，None 表示读不到
    status: int = 0  # 0 未完成 / 2 已完成


@dataclass(frozen=True)
class NormalizedTask:
    task_id: str
    title: str
    due: date | None
    priority: int
    remaining_minutes: int
    spent_minutes: int
    remaining_source: str  # progress | checkoff | estimate | done | none


@dataclass(frozen=True)
class DayCapacity:
    day: date
    minutes: int  # 已是"当天剩余可用分钟"，调用方负责折算已过去的时间


@dataclass(frozen=True)
class Params:
    today: date
    buffer_ratio: float = 0.8
    infeasible_ratio: float = 1.0
    min_slice_minutes: int = 30
    max_task_day_minutes: int = 180
    horizon_days: int = 7
    # 上一版计划中，这些状态视为"已完成/进行中"，不能被重排
    protected_statuses: tuple[str, ...] = ("done", "in_progress")


@dataclass(frozen=True)
class PreviousItem:
    """上一版计划中的一项，用于稳定性控制与冻结。"""

    task_id: str
    day: date
    minutes: int
    status: str = "planned"  # planned | in_progress | done | skipped | cancelled
    locked: bool = False


@dataclass(frozen=True)
class PlannedItem:
    task_id: str
    day: date
    minutes: int
    slice_index: int
    reason: str
    origin: str = "auto"  # auto | carried | frozen | manual
    moved_from: date | None = None


@dataclass(frozen=True)
class DayPlan:
    day: date
    capacity_minutes: int
    limit_minutes: int  # 当天允许排到的上限（80% 或 100%）
    planned_minutes: int
    status: str  # ok | idle | full | over


@dataclass(frozen=True)
class UnplannedTask:
    task_id: str
    title: str
    remaining_minutes: int
    reason: str


@dataclass(frozen=True)
class Feasibility:
    ok: bool
    shortfall_minutes: int = 0
    deadline_day: date | None = None
    affected_task_ids: tuple[str, ...] = ()
    advice: str = ""


@dataclass(frozen=True)
class ScheduleOutput:
    items: tuple[PlannedItem, ...]
    days: tuple[DayPlan, ...]
    risk_level: str
    feasibility: Feasibility
    unplanned: tuple[UnplannedTask, ...]
    input_hash: str
    guard_triggered: bool = False
    moves_count: int = 0
    notes: tuple[str, ...] = field(default_factory=tuple)

    def items_for(self, day: date) -> tuple[PlannedItem, ...]:
        return tuple(i for i in self.items if i.day == day)

    def total_minutes(self, day: date) -> int:
        return sum(i.minutes for i in self.items if i.day == day)
