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
    # 视野内"已经占位"的分钟（只排今天时，未来几天已排的部分不能重复排）。
    # 单独放一个字段，不要并进 spent_minutes：spent 会被 estimate 截断，
    # 而且语义上是"已花工时"，两者混用会把任务剩余直接抹成 0（会凭空消失）。
    planned_minutes: int = 0


@dataclass(frozen=True)
class NormalizedTask:
    task_id: str
    title: str
    due: date | None
    priority: int
    remaining_minutes: int
    spent_minutes: int
    remaining_source: str  # progress | checkoff | estimate | done | none
    planned_minutes: int = 0  # 视野内已占位分钟，见 TaskInput.planned_minutes

    @property
    def effective_remaining(self) -> int:
        """扣掉"视野内已占位"后，真正还需要新排的分钟。"""
        return max(0, self.remaining_minutes - self.planned_minutes)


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
    # 是否已写回滴答。冻结要认这条事实，而不是靠"今天有没有发布过"推断整天。
    published: bool = False
    slice_index: int = 0
    # 上一版这一项的展示原因（如"12/10 截止 · 剩余 4.0h · 松弛 9 天"）。
    # 冻结时保留它，而不是被"已锁定"等标签覆盖，用户才看得到这项为什么排在这。
    reason: str = ""


@dataclass(frozen=True)
class PlannedItem:
    task_id: str
    day: date
    minutes: int
    slice_index: int
    reason: str
    origin: str = "auto"  # auto | carried | frozen | manual
    moved_from: date | None = None
    # 冻结项要原样继承这几项，否则重排一次"已完成"就会退回 planned，勾选状态丢失
    status: str = "planned"
    locked: bool = False
    # 界面徽章的判断依据，由后端算好（前端不要自己从 origin 猜原因）
    flags: tuple[str, ...] = ()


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
