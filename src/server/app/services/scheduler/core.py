"""排期核心：确定性的贪心分配。

设计取舍（都不是"最优"，但都要能解释）：
1. 先判可行性，再排；排的时候"已来不及"的任务允许吃满 100% 容量。
2. 80% 是**上限**而不是配额：活少就排少，剩下的就是缓冲。
3. 切片受三参数约束：最小切片、单任务单日上限、尽量连续天（从今天往后顺序填充）。
4. 已发布/已完成/锁定的项冻结不动，新任务只能填剩余容量；
   且冻结项所在的那一天不再给同一任务追加切片——一个任务一天最多一项。
5. 每项都生成人类可读的 reason——可解释性比算法精度更重要。
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date

from app.services.scheduler.feasibility import check_feasibility
from app.services.scheduler.normalize import normalize_all
from app.services.scheduler.types import (
    RISK_INFEASIBLE,
    RISK_OK,
    RISK_TIGHT,
    DayCapacity,
    DayPlan,
    NormalizedTask,
    Params,
    PlannedItem,
    PreviousItem,
    ScheduleOutput,
    TaskInput,
    UnplannedTask,
)


def _floor_grid(minutes: int, grid: int) -> int:
    if grid <= 0:
        return max(0, minutes)
    return max(0, (minutes // grid) * grid)


def _fmt(m: int) -> str:
    return f"{m / 60:.1f}h"


def _slack_days(task: NormalizedTask, params: Params, avg_daily: float) -> int:
    if task.due is None:
        return 10**6
    deadline_days = max(1, (task.due - params.today).days + 1)
    need_days = math.ceil(task.effective_remaining / avg_daily) if avg_daily > 0 else 999
    return deadline_days - need_days


def _order(
    tasks: list[NormalizedTask], params: Params, days: list[DayCapacity]
) -> list[NormalizedTask]:
    total = sum(d.minutes for d in days)
    avg_daily = (total / len(days)) if days else 0.0
    return sorted(
        tasks,
        key=lambda t: (
            t.due or date.max,  # 1. deadline 近的先
            _slack_days(t, params, avg_daily),  # 2. 更紧张的先
            -t.priority,  # 3. 优先级高的先
            t.effective_remaining,  # 4. 快的先收口
            t.task_id,  # 5. 兜底，保证全序
        ),
    )


def _day_limit(day: DayCapacity, params: Params, urgent: bool) -> int:
    cap = day.minutes
    if cap < params.min_slice_minutes:
        return cap
    ratio = params.infeasible_ratio if urgent else params.buffer_ratio
    limit = _floor_grid(int(cap * ratio), params.min_slice_minutes)
    return max(params.min_slice_minutes, min(limit, cap))


def _reason(
    task: NormalizedTask,
    *,
    params: Params,
    urgent: bool,
    late: bool,
    slack: int,
    impossible: bool = False,
) -> str:
    # 展示"还要新排多少"，而不是"总共还剩多少"：只重排今天时两者可能差一截
    rem = _fmt(task.effective_remaining)
    if task.due is None:
        return f"无截止 · 剩余 {rem} · 填充剩余容量"
    overdue = (params.today - task.due).days > 0
    if overdue:
        return f"已逾期 {overdue} 天 · 剩余 {rem} · 优先消化"
    if late:
        return f"{task.due:%m/%d} 截止 · 剩余 {rem} · 截止前容量不足，已排至截止后"
    if impossible:
        return f"{task.due:%m/%d} 截止 · 剩余 {rem} · 已来不及，按满容量推进"
    if urgent:
        return f"{task.due:%m/%d} 截止 · 剩余 {rem} · 时间刚好，今日必须收口"
    return f"{task.due:%m/%d} 截止 · 剩余 {rem} · 松弛 {slack} 天，按 80% 容量推进"


def _freeze_flags(prev: PreviousItem, freeze_days: tuple[date, ...]) -> tuple[str, ...]:
    """这一项为什么不动。界面徽章直接用这份事实，不要在前端从 origin 反推原因。"""
    flags: list[str] = []
    if prev.published:
        flags.append("published")
    if prev.locked:
        flags.append("locked")
    if prev.status == "in_progress":
        flags.append("in_progress")
    elif prev.status == "done":
        flags.append("done")
    if not flags and prev.day in freeze_days:
        flags.append("frozen")
    return tuple(flags)


_FREEZE_TEXT = {
    "published": "已写回滴答",
    "locked": "已锁定",
    "in_progress": "进行中，保留原有时长",
    "done": "已完成",
    "frozen": "今日不重排",
}


def _freeze_reason(flags: tuple[str, ...], prev_reason: str = "") -> str:
    """冻结项的原因文本。

    已发布/已完成/进行中这几类，本质是"状态变了"，标签本身就够说明；
    但"仅锁定"这类没有独立状态的事，应保留它上一版原有的调度原因
    （截止/剩余/松弛），否则锁定再重排，用户就看不到这项为什么排在这里了。
    """
    # 若上一版有实质的调度原因，优先保留；"已锁定"只作为徽章展示，不覆盖原因。
    if prev_reason:
        return prev_reason
    if not flags:
        return "本轮不动"
    return " · ".join(_FREEZE_TEXT.get(f, f) for f in flags)


def _hash(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def schedule(
    tasks: list[TaskInput],
    days: list[DayCapacity],
    params: Params,
    *,
    previous: tuple[PreviousItem, ...] = (),
    freeze_days: tuple[date, ...] = (),
    force: bool = False,
) -> ScheduleOutput:
    grid = params.min_slice_minutes
    days = sorted([d for d in days if d.day >= params.today], key=lambda d: d.day)
    normalized = normalize_all(tasks, grid=grid)
    feasibility = check_feasibility(normalized, days, params)

    used: dict[date, int] = {d.day: 0 for d in days}
    items: list[PlannedItem] = []
    seq_of: dict[int, int] = {}  # id(item) -> 插入序号，保证同日内按任务优先级展示
    seq = 0

    # —— 第一步：冻结上一版中不可动的项 ——
    protected_remaining: dict[str, int] = {}
    # 已完成项占住的 (任务, 日期) 格子：同一天不再给这个任务派第二条。
    # 已完成代表"这段活今天收口了"，剩下的排到后面的日子；
    # 否则列表里会并列出现"已完成 1h"和"待做 2h"两行同样的标题（用户眼里的重复）。
    # planned/in_progress 的冻结项不在此列：那是同一段活的续排，本来就该补。
    taken: set[tuple[str, date]] = set()
    for prev in previous:
        # 冻结按"项"判断，不按"天"：勾选一项不该让今天所有项都锁死。
        frozen = (
            prev.locked
            or prev.published
            or prev.status in params.protected_statuses
            or prev.day in freeze_days
        )
        if not frozen or prev.day < params.today or prev.day not in used:
            continue
        flags = _freeze_flags(prev, freeze_days)
        item = PlannedItem(
            task_id=prev.task_id,
            day=prev.day,
            minutes=prev.minutes,
            slice_index=prev.slice_index,
            reason=_freeze_reason(flags, prev.reason),
            origin="frozen",
            status=prev.status,
            locked=prev.locked,
            flags=flags,
        )
        items.append(item)
        seq_of[id(item)] = seq
        seq += 1
        used[prev.day] += prev.minutes
        if prev.status == "done":
            taken.add((prev.task_id, prev.day))
        # 冻结项占用的分钟必须从剩余里扣掉，否则同一份工时会被再排一次。
        # 已完成的不扣（spent 里已经有这笔账）；planned/in_progress 都还没记账。
        if prev.status in ("planned", "in_progress"):
            protected_remaining[prev.task_id] = (
                protected_remaining.get(prev.task_id, 0) + prev.minutes
            )

    # —— 第二步：按序分配 ——
    active = [t for t in normalized if t.remaining_minutes > 0]
    ordered = _order(active, params, days)
    total_cap = sum(d.minutes for d in days)
    avg_daily = (total_cap / len(days)) if days else 0.0
    urgent_ids = set(feasibility.affected_task_ids)

    placed_by_day: dict[tuple[str, date], int] = {}
    unplanned: list[UnplannedTask] = []

    for task in ordered:
        remaining = task.remaining_minutes - protected_remaining.get(task.task_id, 0)
        if task.planned_minutes > 0:
            # 只重排今天时，未来几天已占的分钟要扣掉，否则会重复安排
            remaining -= task.planned_minutes
        if remaining <= 0:
            # 剩余已经被"今天之后"排满了：这是正常状态，不是失败。
            # 不要塞进 unplanned（那块叫"排不进去的"），任务在后续日子的计划里看得见。
            continue
        slack = _slack_days(task, params, avg_daily)
        # 关键判定：如果"截止前所有可用容量"都不比剩余工时多，
        # 就说明今天不排满就会迟到，此时必须允许吃掉缓冲（填到 100%）。
        cap_until_due = None
        if task.due is not None and days and task.due <= days[-1].day:
            cap_until_due = sum(d.minutes for d in days if d.day <= task.due)
        urgent = (
            task.task_id in urgent_ids
            or slack <= 0
            or (cap_until_due is not None and remaining >= cap_until_due)
        )
        # "真排不下"要在分配前判定，分配过程中的 remaining 会被消耗
        impossible = cap_until_due is not None and remaining > cap_until_due
        placed = 0
        slice_idx = 0

        for phase in (0, 1):
            if remaining <= 0:
                break
            for day in days:
                if remaining <= 0:
                    break
                if phase == 0:
                    if task.due is None or day.day > task.due:
                        continue
                elif task.due is not None and day.day <= task.due:
                    continue  # 第二阶段只处理"截止之后"的兜底
                if (task.task_id, day.day) in taken:
                    continue  # 这一天已经有一项被冻结住了，不再追加第二条
                limit = _day_limit(day, params, urgent)
                free = limit - used[day.day]
                if free <= 0:
                    continue
                cap_task = params.max_task_day_minutes - placed_by_day.get(
                    (task.task_id, day.day), 0
                )
                # 截止日当天不做单日上限约束：否则"今天到期 + 4h"必然排成 3h 然后迟到
                if task.due is not None and day.day >= task.due:
                    cap_task = max(cap_task, free)
                room = min(remaining, free, cap_task)
                chunk = _floor_grid(room, grid) if room >= grid else room
                if chunk <= 0 or chunk < min(params.min_slice_minutes, remaining):
                    continue

                late = task.due is not None and day.day > task.due
                item = PlannedItem(
                    task_id=task.task_id,
                    day=day.day,
                    minutes=chunk,
                    slice_index=slice_idx,
                    reason=_reason(
                        task,
                        params=params,
                        urgent=urgent,
                        late=late,
                        slack=slack,
                        impossible=impossible,
                    ),
                    origin="auto",
                    moved_from=_prev_day(previous, task.task_id, day.day),
                )
                items.append(item)
                seq_of[id(item)] = seq
                seq += 1
                used[day.day] += chunk
                placed_by_day[(task.task_id, day.day)] = (
                    placed_by_day.get((task.task_id, day.day), 0) + chunk
                )
                remaining -= chunk
                placed += chunk
                slice_idx += 1

        if remaining > 0:
            unplanned.append(
                UnplannedTask(
                    task_id=task.task_id,
                    title=task.title,
                    remaining_minutes=remaining,
                    reason=f"容量不足，{_fmt(remaining)} 未排入",
                )
            )

    # —— 第三步：汇总每日状态 ——
    day_plans: list[DayPlan] = []
    for day in days:
        planned = used[day.day]
        urgent_any = any(i.day == day.day and i.task_id in urgent_ids for i in items)
        limit = _day_limit(day, params, urgent_any)
        if planned == 0:
            status = "idle"
        elif planned >= day.minutes:
            status = "full"
        else:
            status = "ok"
        day_plans.append(
            DayPlan(
                day=day.day,
                capacity_minutes=day.minutes,
                limit_minutes=limit,
                planned_minutes=planned,
                status=status,
            )
        )

    # —— 第四步：稳定性评估 ——
    moves = _count_moves(previous, items)
    guard = bool(previous) and not force and len(previous) >= 3 and moves > len(previous) * 0.5

    # —— 第五步：风险分级 ——
    if not feasibility.ok:
        risk = RISK_INFEASIBLE
    elif any(d.status == "full" for d in day_plans) or urgent_ids:
        risk = RISK_TIGHT
    else:
        risk = RISK_OK

    notes: list[str] = []
    if guard:
        notes.append(f"重排会移动 {moves}/{len(previous)} 项，已触发稳定性保护")
    if any(t.remaining_source == "none" for t in normalized):
        notes.append("存在未估时任务，未纳入排期")

    items_sorted = sorted(items, key=lambda i: (i.day, seq_of.get(id(i), 0)))

    payload = {
        "tasks": [t.__dict__ for t in tasks],
        "days": [(d.day, d.minutes) for d in days],
        "params": params.__dict__,
        "previous": [(p.task_id, p.day, p.minutes, p.status, p.locked) for p in previous],
        "freeze": [str(d) for d in freeze_days],
    }

    return ScheduleOutput(
        items=tuple(items_sorted),
        days=tuple(day_plans),
        risk_level=risk,
        feasibility=feasibility,
        unplanned=tuple(unplanned),
        input_hash=_hash(payload),
        guard_triggered=guard,
        moves_count=moves,
        notes=tuple(notes),
    )


def _prev_day(previous: tuple[PreviousItem, ...], task_id: str, new_day: date) -> date | None:
    days = [p.day for p in previous if p.task_id == task_id]
    if len(days) == 1 and days[0] != new_day:
        return days[0]
    return None


def _count_moves(previous: tuple[PreviousItem, ...], items: list[PlannedItem]) -> int:
    if not previous:
        return 0
    prev_map: dict[str, set[date]] = {}
    for p in previous:
        prev_map.setdefault(p.task_id, set()).add(p.day)
    new_map: dict[str, set[date]] = {}
    for i in items:
        new_map.setdefault(i.task_id, set()).add(i.day)
    moves = 0
    for task_id, prev_days in prev_map.items():
        if task_id not in new_map or new_map[task_id] != prev_days:
            moves += 1
    return moves


def replan_today(
    tasks: list[TaskInput],
    *,
    today: date,
    capacity_minutes: int,
    params: Params,
    future_minutes_by_task: dict[str, int] | None = None,
    previous_today: tuple[PreviousItem, ...] = (),
) -> ScheduleOutput:
    """只重排今天：未来已排的分钟数从剩余里扣掉，避免重复安排。

    注意"已占位"必须走 `planned_minutes`，不能并进 `spent_minutes`：
    spent 会在 normalize 里被 estimate 截断，混用等于把剩余抹成 0，
    任务就会从今天的列表里凭空消失（历史 bug）。
    """
    future = future_minutes_by_task or {}
    adjusted = [
        TaskInput(
            task_id=t.task_id,
            title=t.title,
            due=t.due,
            priority=t.priority,
            estimate_minutes=t.estimate_minutes,
            spent_minutes=t.spent_minutes,
            progress=t.progress,
            status=t.status,
            planned_minutes=future.get(t.task_id, 0),
        )
        for t in tasks
    ]
    today_params = Params(
        today=today,
        buffer_ratio=params.buffer_ratio,
        infeasible_ratio=params.infeasible_ratio,
        min_slice_minutes=params.min_slice_minutes,
        max_task_day_minutes=params.max_task_day_minutes,
        horizon_days=1,
    )
    out = schedule(
        adjusted,
        [DayCapacity(day=today, minutes=capacity_minutes)],
        today_params,
        previous=previous_today,
        force=True,
    )
    return out
