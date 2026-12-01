"""剩余工时归一化。

核心规则（防重复计费）：spent = max(勾选累计, 进度推算)，**不相加**。
- 勾选累计：用户勾掉计划项累计的工时（time_log 汇总）
- 进度推算：estimate × progress%
两者取大，谁更保守用谁；随后 remaining = max(0, estimate - spent)。
"""

from __future__ import annotations

from app.services.scheduler.types import NormalizedTask, TaskInput


def _round_to_grid(minutes: float, grid: int) -> int:
    """四舍五入到栅格，避免 0.33h 这类脏数字。"""
    if grid <= 0:
        return int(round(minutes))
    return int(round(minutes / grid)) * grid


def normalize_task(task: TaskInput, *, grid: int = 30) -> NormalizedTask:
    if task.status == 2:
        return NormalizedTask(
            task_id=task.task_id,
            title=task.title,
            due=task.due,
            priority=task.priority,
            remaining_minutes=0,
            spent_minutes=task.estimate_minutes or task.spent_minutes,
            remaining_source="done",
            planned_minutes=task.planned_minutes,
        )

    if task.estimate_minutes is None:
        return NormalizedTask(
            task_id=task.task_id,
            title=task.title,
            due=task.due,
            priority=task.priority,
            remaining_minutes=0,
            spent_minutes=task.spent_minutes,
            remaining_source="none",
            planned_minutes=task.planned_minutes,
        )

    estimate = task.estimate_minutes
    from_progress = 0
    if task.progress is not None:
        from_progress = _round_to_grid(estimate * task.progress / 100.0, grid)

    spent = max(task.spent_minutes, from_progress, 0)
    spent = min(spent, estimate)
    remaining = max(0, estimate - spent)

    if remaining == 0:
        source = "progress" if from_progress >= spent else "checkoff"
    elif from_progress > task.spent_minutes:
        source = "progress"
    elif task.spent_minutes > 0:
        source = "checkoff"
    else:
        source = "estimate"

    return NormalizedTask(
        task_id=task.task_id,
        title=task.title,
        due=task.due,
        priority=task.priority,
        remaining_minutes=remaining,
        spent_minutes=spent,
        remaining_source=source,
        planned_minutes=task.planned_minutes,
    )


def normalize_all(tasks: list[TaskInput], *, grid: int = 30) -> list[NormalizedTask]:
    return [normalize_task(t, grid=grid) for t in tasks]
