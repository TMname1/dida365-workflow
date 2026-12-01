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
from app.services.scheduler.normalize import normalize_task
from app.services.scheduler.types import (
    DayCapacity,
    Params,
    PreviousItem,
    ScheduleOutput,
    TaskInput,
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


def _latest_active_plan(session: Session) -> Plan | None:
    """当前生效的方案（每个 plan_date 独立，取最新一天的那版）。"""
    return session.scalars(
        select(Plan).where(Plan.status == "active").order_by(Plan.plan_date.desc())
    ).first()


def _previous_items(session: Session, start: date) -> tuple[PreviousItem, ...]:
    plan = _latest_active_plan(session)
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
            published=bool(row.dida_task_id),
            slice_index=row.slice_index,
            reason=row.reason,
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


def _today_has_frozen_items(session: Session, day: date) -> bool:
    """今天有没有"本轮不能动"的项（已发布/已锁定/已完成/进行中）。

    只用于记录 plan.frozen_at 供追溯；冻结本身已改成逐项判断，
    不再拿这个结果去冻结整天。名字里刻意不出现"已发布"——
    它以前叫 `_published_today`，但判据包含"状态不是 planned"，
    害得勾选一项就把整天锁死。
    """
    plan = _active_plan(session, day)
    if plan is None:
        return False
    # 只看生效中的那版：历史版本的 plan_item 会一直留着，读它们会越积越多。
    rows = session.scalars(
        select(PlanItem).where(PlanItem.plan_id == plan.id, PlanItem.plan_date == day)
    ).all()
    return any(
        row.dida_task_id or row.locked or row.status in ("done", "in_progress") for row in rows
    )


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

    carried: list[dict] = []
    published_ids: dict[str, str] = {}
    if scope == "today":
        prev_today = tuple(p for p in _previous_items(session, today) if p.day == today)
        # 已写回滴答的项：重建时把 dida_task_id 带过来，否则再点"发布"会重复建任务
        published_ids = _published_ids_today(session, today)
        budget = _future_budget(session, today, tasks, prev_today, params.min_slice_minutes)
        out = replan_today(
            tasks,
            today=today,
            capacity_minutes=_today_remaining(session, today),
            params=params,
            future_minutes_by_task=budget,
            previous_today=prev_today,
        )
        # 重排今天只改今天：未来几天的项原样搬进新版本（按预算裁剪掉重复占用的部分）
        carried = _trim_carried(_carried_future_items(session, today), budget)
    else:
        # 冻结粒度是"项"不是"天"：已发布/已锁定/已完成/进行中的项各自冻结，
        # 今天剩下的项照常参与重排（勾一项不再让整天都动不了）。
        freeze: tuple[date, ...] = ()
        if _today_remaining(session, today) <= 0 and _has_items(session, today):
            # 今天已经没时间了，就不要再把今天已排的项挪走：留在原位供勾选/复盘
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
    # 必须在把 existing 标成 superseded 之前算：那之后就查不到 active 计划了
    has_frozen_today = _today_has_frozen_items(session, today)
    # 待落库的行：今天新排的 + 继承的未来项，按 (任务, 日期) 去重
    rows = _collect_rows(out, carried, published_ids)
    # 用"结果是否一致"判断 unchanged，而不是哈希：
    # 上一版计划本身会进入调度输入（稳定性/冻结），哈希必然变化，但结果可能完全相同。
    desired = [(row["task_id"], row["plan_date"], row["minutes"]) for row in rows]
    if existing is not None and not force and _items_equal(session, existing, desired, today):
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
        frozen_at=datetime.now() if scope != "today" and has_frozen_today else None,
    )
    session.add(plan)
    session.flush()

    for index, row in enumerate(rows):
        session.add(PlanItem(plan_id=plan.id, sort_order=index, **row))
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


def _collect_rows(
    out: ScheduleOutput, carried: list[dict], published_ids: dict[str, str]
) -> list[dict]:
    """把"今天新排的"和"继承的未来项"合成一份待落库的行。

    按 (任务, 日期) 去重：调度器本身已保证一个任务一天最多一项，
    这里是落库前的兜底——历史版本里可能已经躺着重项，不挡的话
    列表会一版一版地越滚越多（用户看到的"同一个任务两行"）。
    先出现的优先：冻结项排在 out.items 前面，留着它才有"已完成"这个事实。
    """
    rows: list[dict] = []
    seen: set[tuple[str, date]] = set()
    for item in out.items:
        key = (item.task_id, item.day)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "plan_date": item.day,
                "task_id": item.task_id,
                "slice_index": item.slice_index,
                "minutes": item.minutes,
                "reason": item.reason,
                # 冻结项要带回原状态：一律写成 planned 会让"已完成"在重排后退回未完成
                "status": item.status,
                "locked": item.locked,
                "origin": item.origin,
                "moved_from": item.moved_from,
                "dida_task_id": published_ids.get(item.task_id),
            }
        )
    # 继承的未来项：原样复制（含状态、锁定、已写回的滴答 id），只换 plan_id
    for row in carried:
        key = (row["task_id"], row["plan_date"])
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "plan_date": row["plan_date"],
                "task_id": row["task_id"],
                "slice_index": row["slice_index"],
                "minutes": row["minutes"],
                "reason": row["reason"],
                "status": row["status"],
                "locked": row["locked"],
                "origin": "carried",
                "moved_from": row["moved_from"],
                "dida_task_id": row["dida_task_id"],
            }
        )
    return rows


def _items_equal(
    session: Session, plan: Plan, desired: list[tuple[str, date, int]], today: date
) -> bool:
    """比较"即将落库的项(今天+继承的未来)"与"库里已有的项"是否逐项一致。"""
    rows = session.scalars(
        select(PlanItem).where(
            PlanItem.plan_id == plan.id,
            PlanItem.plan_date >= today,
            PlanItem.status != "cancelled",
        )
    ).all()
    old_map = sorted((r.task_id, r.plan_date, r.minutes) for r in rows)
    return old_map == sorted(desired)


def _today_remaining(session: Session, today: date) -> int:
    minutes, source = capacity.get_minutes(session, today)
    if source == "explicit":
        return minutes
    return remaining_capacity_minutes(minutes, now=timeutil.local_now())


def _future_minutes_by_task(session: Session, today: date) -> dict[str, int]:
    """当前方案里"今天之后"已占位的分钟。

    只统计**生效中**的那版方案：历史版本（superseded）的 plan_item 永远不会删，
    如果把它们的未来项也算进来，每点一次重排就会多扣一遍，
    任务的剩余会被扣到 0 然后从今天的列表里消失。
    """
    plan = _latest_active_plan(session)
    if plan is None:
        return {}
    rows = session.scalars(
        select(PlanItem).where(
            PlanItem.plan_id == plan.id,
            PlanItem.plan_date > today,
            PlanItem.status.in_(("planned", "in_progress")),
        )
    ).all()
    out: dict[str, int] = {}
    for row in rows:
        out[row.task_id] = out.get(row.task_id, 0) + row.minutes
    return out


def _published_ids_today(session: Session, today: date) -> dict[str, str]:
    """当前方案里今天已写回滴答的项（task_id → dida_task_id）。"""
    plan = _latest_active_plan(session)
    if plan is None:
        return {}
    rows = session.scalars(
        select(PlanItem).where(
            PlanItem.plan_id == plan.id,
            PlanItem.plan_date == today,
            PlanItem.dida_task_id.is_not(None),
        )
    ).all()
    return {row.task_id: row.dida_task_id for row in rows if row.dida_task_id}


def _carried_future_items(session: Session, today: date) -> list[dict]:
    """只重排今天时，未来几天的项原样继承（否则"接下来几天"会整片消失）。"""
    plan = _latest_active_plan(session)
    if plan is None:
        return []
    rows = session.scalars(
        select(PlanItem)
        .where(
            PlanItem.plan_id == plan.id,
            PlanItem.plan_date > today,
            PlanItem.status != "cancelled",
        )
        .order_by(PlanItem.plan_date, PlanItem.sort_order)
    ).all()
    return [
        {
            "task_id": r.task_id,
            "plan_date": r.plan_date,
            "minutes": r.minutes,
            "slice_index": r.slice_index,
            "reason": r.reason,
            "status": r.status,
            "locked": r.locked,
            "moved_from": r.moved_from,
            "dida_task_id": r.dida_task_id,
        }
        for r in rows
    ]


def _future_budget(
    session: Session,
    today: date,
    tasks: list[TaskInput],
    prev_today: tuple[PreviousItem, ...],
    grid: int,
) -> dict[str, int]:
    """每个任务"今天之后"最多还能占多少分钟。

    上限 = 剩余 - 今天已排的部分。除了防止重复占用，
    它还负责自愈：历史上因为重复排期，某个任务的未来项加起来可能已经超过剩余，
    这时要把它收窄，否则今天的重排会算出"没有可排的"而清空整天。
    """
    future = _future_minutes_by_task(session, today)
    if not future:
        return {}
    remaining = {t.task_id: normalize_task(t, grid=grid).remaining_minutes for t in tasks}
    today_planned: dict[str, int] = {}
    for prev in prev_today:
        if prev.status in ("planned", "in_progress"):
            today_planned[prev.task_id] = today_planned.get(prev.task_id, 0) + prev.minutes
    return {
        task_id: max(0, min(minutes, remaining.get(task_id, 0) - today_planned.get(task_id, 0)))
        for task_id, minutes in future.items()
    }


def _trim_carried(rows: list[dict], budget: dict[str, int]) -> list[dict]:
    """按预算裁剪继承的未来项：超出部分从最晚的日期往回砍。"""
    if not budget:
        return rows
    used: dict[str, int] = {}
    kept: list[dict] = []
    for row in rows:
        cap = budget.get(row["task_id"])
        if cap is None:  # 不在预算内的任务（没有未来占用）原样保留
            kept.append(row)
            continue
        left = cap - used.get(row["task_id"], 0)
        if left <= 0:
            continue
        keep = min(row["minutes"], left)
        used[row["task_id"]] = used.get(row["task_id"], 0) + keep
        kept.append(row if keep == row["minutes"] else {**row, "minutes": keep})
    return kept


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


def _unconfirmed_rows(session: Session, day: date) -> list[PlanItem]:
    """今天之前没勾选的项（"视为没做，已回池"）。

    每个历史日期只取**最新那一版**方案：旧版本永远留在库里，
    全量扫会把同一项按版本数重复列出（重排几次就显示几遍）。
    """
    latest: dict[date, Plan] = {}
    for plan in session.scalars(
        select(Plan).where(Plan.plan_date < day).order_by(Plan.plan_date, Plan.version)
    ).all():
        latest[plan.plan_date] = plan
    if not latest:
        return []
    return list(
        session.scalars(
            select(PlanItem)
            .where(
                PlanItem.plan_id.in_([p.id for p in latest.values()]),
                PlanItem.status == "planned",
            )
            .order_by(PlanItem.plan_date, PlanItem.sort_order)
        ).all()
    )


def _item_flags(row: PlanItem) -> list[str]:
    """这一项的状态标签，全部来自字段事实，不含任何"推断已发布"的分支。

    前端不该再从 `origin == 'frozen'` 反推原因：origin 记的是"本轮没动"这个结果，
    可能是已发布、已锁定、已完成、进行中，也可能是当天整体冻结。
    """
    flags: list[str] = []
    if row.dida_task_id:
        flags.append("published")
    if row.locked:
        flags.append("locked")
    if row.status == "in_progress":
        flags.append("in_progress")
    elif row.status == "done":
        flags.append("done")
    if not flags and row.origin == "frozen":
        flags.append("frozen")
    return flags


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

    unconfirmed_rows = _unconfirmed_rows(session, day)
    extra_titles = {
        t.id: t.title
        for t in session.scalars(
            select(Task).where(Task.id.in_([r.task_id for r in unconfirmed_rows]))
        ).all()
    }
    titles = {**extra_titles, **titles}

    unconfirmed = [
        {
            "plan_item_id": row.id,
            "task_id": row.task_id,
            "date": row.plan_date,
            "hours": round(row.minutes / 60, 2),
            "title": titles.get(row.task_id, row.task_id),
        }
        for row in unconfirmed_rows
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
                "locked": row.locked,
                "flags": _item_flags(row),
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
