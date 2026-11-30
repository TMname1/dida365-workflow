"""每日方案：组装输入 → 调用纯函数调度器 → 落库/复用。

这一层是唯一把「数据库事实」翻译成「调度器输入」的地方，
调度器本身不认识 SQLAlchemy。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Plan, PlanItem, Task
from app.services import capacity, settings_store, tasks_service
from app.services.scheduler.core import replan_today, schedule
from app.services.scheduler.types import (
    DayCapacity,
    Params,
    PreviousItem,
    ScheduleOutput,
)
from app.utils import timeutil
from app.utils.timeutil import remaining_capacity_minutes


def _params(session: Session, today: date) -> Params:
    cfg = settings_store.scheduler_params(session)
    return Params(today=today, **cfg)


def _build_days(
    session: Session, start: date, count: int, *, factor_today: bool = True
) -> list[DayCapacity]:
    """今天的时间要折算成"还剩多少"。

    但只折算**默认值**：用户显式设置过今天可用时长，就以他说的为准——
    晚上十点他说"我今天还有 2 小时"，系统不该擅自改成 0。
    """
    out: list[DayCapacity] = []
    now = timeutil.local_now()
    for offset in range(count):
        day = start + timedelta(days=offset)
        minutes, source = capacity.get_minutes(session, day)
        if factor_today and day == start == timeutil.local_today() and source == "default":
            minutes = remaining_capacity_minutes(minutes, now=now)
        out.append(DayCapacity(day=day, minutes=minutes))
    return out


def _active_plan(session: Session, generation_date: date) -> Plan | None:
    return session.scalars(
        select(Plan)
        .where(Plan.plan_date == generation_date, Plan.status == "active")
        .order_by(Plan.version.desc())
    ).first()


def _previous_items(session: Session, start: date) -> tuple[PreviousItem, ...]:
    plan = session.scalars(
        select(Plan).where(Plan.status == "active").order_by(Plan.plan_date.desc())
    ).first()
    if plan is None:
        return ()
    rows = session.scalars(
        select(PlanItem).where(
            PlanItem.plan_id == plan.id,
            PlanItem.plan_date >= start,
            PlanItem.status != "cancelled",
        )
    ).all()
    return tuple(
        PreviousItem(
            task_id=row.task_id,
            day=row.plan_date,
            minutes=row.minutes,
            status=row.status,
            locked=row.locked,
        )
        for row in rows
    )


def _has_items(session: Session, day: date) -> bool:
    plan = _active_plan(session, day)
    if plan is None:
        return False
    return (
        session.scalars(
            select(PlanItem).where(PlanItem.plan_id == plan.id, PlanItem.plan_date == day)
        ).first()
        is not None
    )


def _published_today(session: Session, day: date) -> bool:
    plan = _active_plan(session, day)
    if plan is None:
        return False
    rows = session.scalars(select(PlanItem).where(PlanItem.plan_date == day)).all()
    return any(row.dida_task_id or row.status != "planned" for row in rows)


def generate(
    session: Session,
    *,
    generation_date: date | None = None,
    scope: str = "all",
    force: bool = False,
) -> dict:
    today = timeutil.local_today()
    generation_date = generation_date or today
    params = _params(session, today)

    tasks = [
        tasks_service.to_input(t)
        for t in session.scalars(
            select(Task).where(
                Task.deleted_at.is_(None),
                Task.status == 0,
                Task.in_schedule.is_(True),
            )
        ).all()
    ]

    if scope == "today":
        future = _future_minutes_by_task(session, today)
        out = replan_today(
            tasks,
            today=today,
            capacity_minutes=_today_remaining(session, today),
            params=params,
            future_minutes_by_task=future,
            previous_today=tuple(p for p in _previous_items(session, today) if p.day == today),
        )
    else:
        freeze: tuple[date, ...] = ()
        if _published_today(session, today):
            freeze = (today,)
        elif _today_remaining(session, today) <= 0 and _has_items(session, today):
            # 今天已经没时间了，就不要再把今天已排的项挪走：留着让用户勾选/复盘
            freeze = (today,)
        out = schedule(
            tasks,
            _build_days(session, today, params.horizon_days),
            params,
            previous=_previous_items(session, today),
            freeze_days=freeze,
            force=force,
        )

    existing = _active_plan(session, generation_date)
    # 用"结果是否一致"判断 unchanged，而不是哈希：
    # 上一版计划本身会进入调度输入（稳定性/冻结），哈希必然变化，但结果可能完全相同。
    if existing is not None and not force and _items_equal(session, existing, out, today):
        return _to_dict(session, existing, unchanged=True, out=out)

    version = 1 if existing is None else existing.version + 1
    if existing is not None:
        existing.status = "superseded"

    plan = Plan(
        plan_date=generation_date,
        version=version,
        status="active",
        input_hash=out.input_hash,
        risk_level=out.risk_level,
        risk_json={
            "advice": out.feasibility.advice,
            "shortfall_minutes": out.feasibility.shortfall_minutes,
        },
        moves_count=out.moves_count,
        target_minutes=sum(d.limit_minutes for d in out.days),
        capacity_minutes=sum(d.capacity_minutes for d in out.days),
        frozen_at=datetime.now() if scope != "today" and _published_today(session, today) else None,
    )
    session.add(plan)
    session.flush()

    for index, item in enumerate(out.items):
        session.add(
            PlanItem(
                plan_id=plan.id,
                plan_date=item.day,
                task_id=item.task_id,
                slice_index=item.slice_index,
                sort_order=index,
                minutes=item.minutes,
                reason=item.reason,
                status="planned",
                locked=False,
                origin=item.origin,
                moved_from=item.moved_from,
            )
        )
    session.commit()

    # 回填未估时标记，便于前端"待估时"池
    for task in session.scalars(
        select(Task).where(Task.deleted_at.is_(None), Task.status == 0, Task.in_schedule.is_(True))
    ).all():
        if task.estimate_minutes is None:
            task.excluded_reason = "no_estimate"
        elif task.excluded_reason == "no_estimate":
            task.excluded_reason = None
    session.commit()

    return _to_dict(session, plan, unchanged=False, out=out)


def _items_equal(session: Session, plan: Plan, out: ScheduleOutput, today: date) -> bool:
    """比较"新算出的方案"与"库里已有的方案"是否逐项一致。"""
    new_map = sorted((i.task_id, i.day, i.minutes) for i in out.items)
    days = {i.day for i in out.items}
    existing_days = {
        row.plan_date
        for row in session.scalars(
            select(PlanItem).where(PlanItem.plan_id == plan.id, PlanItem.plan_date >= today)
        ).all()
    }
    days |= existing_days
    if not days:
        return True
    rows = session.scalars(
        select(PlanItem).where(PlanItem.plan_id == plan.id, PlanItem.plan_date.in_(days))
    ).all()
    old_map = sorted((r.task_id, r.plan_date, r.minutes) for r in rows)
    return old_map == new_map


def _today_remaining(session: Session, today: date) -> int:
    minutes, source = capacity.get_minutes(session, today)
    if source == "explicit":
        return minutes
    return remaining_capacity_minutes(minutes, now=timeutil.local_now())


def _future_minutes_by_task(session: Session, today: date) -> dict[str, int]:
    rows = session.scalars(
        select(PlanItem).where(
            PlanItem.plan_date > today,
            PlanItem.status.in_(("planned", "in_progress")),
        )
    ).all()
    out: dict[str, int] = {}
    for row in rows:
        out[row.task_id] = out.get(row.task_id, 0) + row.minutes
    return out


def get_day(session: Session, day: date | None = None) -> dict:
    day = day or timeutil.local_today()
    plan = _active_plan(session, day)
    if plan is None:
        plan = session.scalars(
            select(Plan).where(Plan.status == "active").order_by(Plan.plan_date.desc())
        ).first()
    if plan is None:
        return {
            "date": day,
            "version": 0,
            "risk_level": "ok",
            "advice": "",
            "items": [],
            "days": [],
            "unplanned": [],
            "unconfirmed": [],
            "planned_hours": 0.0,
            "capacity_hours": 0.0,
            "unchanged": False,
            "guard_triggered": False,
        }
    return _to_dict(session, plan, unchanged=True, out=None, day=day)


def _days_summary(session: Session, plan: Plan, day: date) -> list[dict]:
    """从库里的计划项重建每日汇总。

    刷新页面走的是 GET，没有调度器的返回值可用，必须能自己算出来，
    否则"接下来几天"和每日状态会在刷新后凭空消失。
    """
    cfg = settings_store.scheduler_params(session)
    grid = max(1, int(cfg["min_slice_minutes"]))
    buffer_ratio = float(cfg["buffer_ratio"])

    grouped: dict[date, int] = {}
    for row in session.scalars(
        select(PlanItem).where(
            PlanItem.plan_id == plan.id,
            PlanItem.status != "cancelled",
        )
    ).all():
        grouped[row.plan_date] = grouped.get(row.plan_date, 0) + row.minutes

    days: list[dict] = []
    for plan_date in sorted(d for d in grouped if d >= day)[:7]:
        capacity_minutes, _ = capacity.get_minutes(session, plan_date)
        limit = int(capacity_minutes * buffer_ratio)
        limit = max(grid, (limit // grid) * grid) if capacity_minutes >= grid else capacity_minutes
        planned = grouped[plan_date]
        if planned == 0:
            status = "idle"
        elif planned >= capacity_minutes:
            status = "full"
        else:
            status = "ok"
        days.append(
            {
                "date": plan_date,
                "capacity_hours": round(capacity_minutes / 60, 2),
                "limit_hours": round(limit / 60, 2),
                "planned_hours": round(planned / 60, 2),
                "status": status,
            }
        )
    return days


def _to_dict(
    session: Session,
    plan: Plan,
    *,
    unchanged: bool,
    out: ScheduleOutput | None,
    day: date | None = None,
) -> dict:
    day = day or timeutil.local_today()
    items = session.scalars(
        select(PlanItem)
        .where(PlanItem.plan_id == plan.id, PlanItem.plan_date == day)
        .order_by(PlanItem.sort_order)
    ).all()
    titles = (
        {
            t.id: t.title
            for t in session.scalars(
                select(Task).where(Task.id.in_([i.task_id for i in items]))
            ).all()
        }
        if items
        else {}
    )

    planned = sum(i.minutes for i in items)
    cap_minutes, _ = capacity.get_minutes(session, day)

    unconfirmed = [
        {
            "plan_item_id": row.id,
            "task_id": row.task_id,
            "date": row.plan_date,
            "hours": round(row.minutes / 60, 2),
            "title": titles.get(row.task_id, row.task_id),
        }
        for row in session.scalars(
            select(PlanItem).where(PlanItem.plan_date < day, PlanItem.status == "planned")
        ).all()
    ]

    days = _days_summary(session, plan, day)

    return {
        "date": day,
        "version": plan.version,
        "risk_level": plan.risk_level,
        "advice": (plan.risk_json or {}).get("advice", ""),
        "items": [
            {
                "id": row.id,
                "task_id": row.task_id,
                "title": titles.get(row.task_id, row.task_id),
                "date": row.plan_date,
                "hours": round(row.minutes / 60, 2),
                "reason": row.reason,
                "status": row.status,
                "origin": row.origin,
                "dida_task_id": row.dida_task_id,
            }
            for row in items
        ],
        "days": days,
        "unplanned": [
            {
                "task_id": u.task_id,
                "title": u.title,
                "remaining_hours": round(u.remaining_minutes / 60, 2),
                "reason": u.reason,
            }
            for u in (out.unplanned if out else ())
        ],
        "unconfirmed": unconfirmed,
        "planned_hours": round(planned / 60, 2),
        "capacity_hours": round(cap_minutes / 60, 2),
        "unchanged": unchanged,
        "guard_triggered": bool(out.guard_triggered) if out else False,
    }
