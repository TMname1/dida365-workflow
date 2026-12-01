"""可行性检测：在排期之前先回答"到底来不来得及"。

做法：按 deadline 分组，逐组比较「截至该日的累计可用容量」与「截至该日的累计剩余工时」。
第一次出现缺口的 deadline 就是最需要处理的瓶颈。
"""

from __future__ import annotations

import math
from datetime import date

from app.services.scheduler.types import (
    DayCapacity,
    Feasibility,
    NormalizedTask,
    Params,
)


def _fmt_hours(minutes: int) -> str:
    return f"{minutes / 60:.1f}h"


def check_feasibility(
    tasks: list[NormalizedTask],
    days: list[DayCapacity],
    params: Params,
) -> Feasibility:
    # 用 effective_remaining：已排在视野之外（只排今天时的未来几天）的分钟不算缺口
    active = [t for t in tasks if t.effective_remaining > 0]
    if not active:
        return Feasibility(ok=True, advice="")

    if not days:
        return Feasibility(
            ok=False,
            shortfall_minutes=sum(t.effective_remaining for t in active),
            advice="视野内没有任何可用时间，所有任务都无法排入",
        )

    horizon_end = days[-1].day
    total_capacity = sum(d.minutes for d in days)

    # deadline 归一：已逾期的算作"今天到期"
    buckets: dict[date, list[NormalizedTask]] = {}
    beyond: list[NormalizedTask] = []
    for task in active:
        due = task.due
        if due is None:
            beyond.append(task)
            continue
        bucket = max(due, params.today)
        buckets.setdefault(bucket, []).append(task)

    cumulative_remaining = 0
    for bucket_day in sorted(buckets):
        group = sorted(buckets[bucket_day], key=lambda t: (t.due or date.max, t.task_id))
        cumulative_remaining += sum(t.effective_remaining for t in group)

        if bucket_day > horizon_end:
            # 超出排期视野，无法判断，按可排处理
            continue

        cap = sum(d.minutes for d in days if d.day <= bucket_day)
        if cumulative_remaining <= cap:
            continue

        shortfall = cumulative_remaining - cap
        need_per_day = math.ceil(shortfall / _working_days(days, bucket_day))
        affected = _pick_affected(sorted(buckets), bucket_day, tasks)
        return Feasibility(
            ok=False,
            shortfall_minutes=shortfall,
            deadline_day=bucket_day,
            affected_task_ids=affected,
            advice=(
                f"{bucket_day:%m/%d} 前需 {_fmt_hours(cumulative_remaining)}，"
                f"可用 {_fmt_hours(cap)}，缺口 {_fmt_hours(shortfall)}："
                f"建议每天加 {_fmt_hours(need_per_day)}，或顺延 {len(affected)} 个任务"
            ),
        )

    return Feasibility(
        ok=True, advice=f"视野内总量可满足（剩余 {_fmt_hours(total_capacity)} 可用）"
    )


def _working_days(days: list[DayCapacity], until: date) -> int:
    return max(1, sum(1 for d in days if d.day <= until and d.minutes > 0))


def _pick_affected(
    ordered_tasks: list[NormalizedTask], by_day: date, all_tasks: list[NormalizedTask]
) -> tuple[str, ...]:
    """挑出"顺延代价最小"的任务：deadline 最晚、剩余工时最小的几个。"""
    candidates = [
        t for t in all_tasks if t.effective_remaining > 0 and (t.due or date.max) <= by_day
    ]
    if not candidates:
        candidates = [t for t in all_tasks if t.effective_remaining > 0]
    candidates.sort(key=lambda t: (t.due or date.max, t.effective_remaining))
    return (
        tuple(t.task_id for t in candidates[-2:])
        if len(candidates) > 1
        else tuple(t.task_id for t in candidates)
    )
