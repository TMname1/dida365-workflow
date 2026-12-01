"""调度器基准用例（golden cases）。

断言的是 (task_id, day, minutes) 三元组，而不是模糊的"大概排了"——
调度器是纯函数，行为必须精确可复现。
"""

from __future__ import annotations

import ast
from datetime import date, timedelta
from pathlib import Path

from app.services.scheduler.core import replan_today, schedule
from app.services.scheduler.types import (
    RISK_INFEASIBLE,
    RISK_OK,
    RISK_TIGHT,
    DayCapacity,
    Params,
    PreviousItem,
    TaskInput,
)

TODAY = date(2026, 12, 1)


def d(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def task(
    tid: str,
    *,
    due: int | None = None,
    est: float | None = 1.0,
    spent: float = 0.0,
    progress: int | None = None,
    priority: int = 0,
    status: int = 0,
    title: str = "",
) -> TaskInput:
    return TaskInput(
        task_id=tid,
        title=title or tid,
        due=d(due) if due is not None else None,
        priority=priority,
        estimate_minutes=None if est is None else int(est * 60),
        spent_minutes=int(spent * 60),
        progress=progress,
        status=status,
    )


def days(*specs: tuple[int, float]) -> list[DayCapacity]:
    return [DayCapacity(day=d(o), minutes=int(h * 60)) for o, h in specs]


def params(**kw) -> Params:
    base = {"today": TODAY, "horizon_days": 7, "max_task_day_minutes": 180}
    base.update(kw)
    return Params(**base)


def triples(out) -> list[tuple[str, str, int]]:
    return [(i.task_id, i.day.isoformat(), i.minutes) for i in out.items]


# 1. 空池
def test_empty_pool() -> None:
    out = schedule([], days((0, 3)), params())
    assert out.items == ()
    assert out.risk_level == RISK_OK
    assert out.unplanned == ()


# 2. 今日容量为 0：不排今天，余量进 unplanned
def test_zero_capacity_today() -> None:
    out = schedule([task("a", due=5, est=2)], days((0, 0), (1, 3)), params())
    assert triples(out) == [("a", d(1).isoformat(), 120)]
    assert out.items_for(d(0)) == ()


# 3. 已逾期的任务排在最前，理由要写明逾期
def test_overdue_first() -> None:
    out = schedule(
        [task("late", due=-3, est=1), task("soon", due=1, est=1)],
        days((0, 3)),
        params(),
    )
    assert triples(out)[0][0] == "late"
    assert "逾期" in out.items[0].reason


# 4. 单任务超过视野容量：排满后剩余进 unplanned，风险标 infeasible
def test_task_exceeds_horizon() -> None:
    out = schedule([task("big", due=1, est=10)], days((0, 2), (1, 2)), params())
    assert out.risk_level == RISK_INFEASIBLE
    assert sum(i.minutes for i in out.items) == 240
    assert out.unplanned[0].remaining_minutes == 600 - 240
    assert out.feasibility.shortfall_minutes == 360


# 5. 单任务 7h 被切成三天，且单日不超过 3h
def test_long_task_split_across_days() -> None:
    out = schedule([task("x", due=10, est=7)], days((0, 4), (1, 4), (2, 4)), params())
    assert [i.minutes for i in out.items] == [180, 180, 60]
    assert len({i.day for i in out.items}) == 3


# 6. 同 deadline 同优先级：剩余工时少的先做（快速收口）
def test_same_deadline_shorter_first() -> None:
    out = schedule([task("b", due=3, est=2), task("a", due=3, est=4)], days((0, 6)), params())
    assert [t[0] for t in triples(out)] == ["b", "a"]
    assert triples(out)[0][2] == 120


# 7. 无 deadline 的任务只填剩余容量，且受 80% 上限约束
def test_no_deadline_fills_leftover_only() -> None:
    out = schedule([task("due", due=1, est=3), task("free", est=8)], days((0, 6)), params())
    # 6h 容量的 80% = 4.8h，按 30min 栅格 -> 4.5h（270min）
    assert triples(out)[0] == ("due", d(0).isoformat(), 180)
    assert out.total_minutes(d(0)) == 270
    assert out.items[1].task_id == "free"


# 8. 尾量不足最小切片时，允许作为收尾小片
def test_tail_smaller_than_grid() -> None:
    out = schedule([task("t", due=9, est=200 / 60)], days((0, 4), (1, 4)), params())
    assert [i.minutes for i in out.items] == [180, 20]


# 9. 今天到期且容量恰好相等：必须吃满容量，不能卡在 80%
def test_capacity_exact_fit() -> None:
    out = schedule([task("a", due=0, est=3)], days((0, 3)), params())
    assert triples(out) == [("a", d(0).isoformat(), 180)]
    assert out.days[0].status == "full"


# 10. 已完成项锁定，不被重排
def test_done_item_frozen() -> None:
    out = schedule(
        [task("a", due=3, est=2, spent=1)],
        days((0, 4)),
        params(),
        previous=(PreviousItem("a", d(0), 60, status="done", locked=False),),
    )
    frozen = [i for i in out.items if i.origin == "frozen"]
    assert len(frozen) == 1 and frozen[0].minutes == 60
    # 冻结原因要说实话：这是"已完成"，不是笼统的"已发布/锁定"
    assert frozen[0].flags == ("done",)
    assert frozen[0].reason == "已完成"
    # 原状态必须带回，否则重排一次已完成项就退回 planned
    assert frozen[0].status == "done"


# 11. 进行中的项保留原样，只排剩余部分
def test_in_progress_keeps_and_rest_planned() -> None:
    out = schedule(
        [task("a", due=5, est=2)],
        days((0, 4)),
        params(),
        previous=(PreviousItem("a", d(0), 60, status="in_progress"),),
    )
    assert out.total_minutes(d(0)) == 120  # 冻结 60 + 新增 60
    assert len(out.items) == 2


# 12. 已发布日冻结：新任务只能吃剩余容量
def test_freeze_day_blocks_repack() -> None:
    out = schedule(
        [task("new", due=1, est=2), task("old", due=5, est=2)],
        days((0, 3)),
        params(),
        previous=(PreviousItem("old", d(0), 120, status="planned"),),
        freeze_days=(d(0),),
    )
    # 今天已被 old 占满 120min，new 只能排到明天
    assert out.items_for(d(0))[0].task_id == "old"
    assert all(i.day != d(0) or i.task_id == "old" for i in out.items)


# 13. 稳定性保护：大范围挪动时给出告警
def test_stability_guard_triggers() -> None:
    prev = tuple(PreviousItem(f"t{i}", d(3), 60) for i in range(4))
    tasks = [task(f"t{i}", due=8, est=1) for i in range(4)]
    out = schedule(tasks, days((0, 8)), params(), previous=prev)
    assert out.guard_triggered is True
    assert out.moves_count >= 3


# 14. "今天已过半天"：折算后的容量直接决定可排量
def test_partial_day_capacity() -> None:
    out = schedule([task("a", due=5, est=4)], days((0, 1.5)), params())
    # 1.5h 容量 -> 80% = 72min -> 向下取整到 30min = 60min
    assert out.total_minutes(d(0)) == 60


# 15. progress=50 把剩余砍半
def test_progress_halves_remaining() -> None:
    out = schedule([task("a", due=5, est=4, progress=50)], days((0, 3)), params())
    assert out.total_minutes(d(0)) == 120


# 16. progress 滞后于勾选：取更大者（不相加）
def test_spent_wins_over_lagging_progress() -> None:
    out = schedule([task("a", due=5, est=4, spent=2, progress=25)], days((0, 3)), params())
    # spent=2h 与 progress 1h 取大 -> 剩余 2h
    assert out.total_minutes(d(0)) == 120


# 17. 同输入两次运行必须完全一致
def test_deterministic() -> None:
    tasks = [task("a", due=2, est=3), task("b", due=4, est=2, priority=3)]
    out1 = schedule(tasks, days((0, 3), (1, 3)), params())
    out2 = schedule(tasks, days((0, 3), (1, 3)), params())
    assert out1.input_hash == out2.input_hash
    assert triples(out1) == triples(out2)
    assert [i.reason for i in out1.items] == [i.reason for i in out2.items]


# 18. 简单场景下风险为 ok
def test_risk_ok_when_relaxed() -> None:
    out = schedule([task("a", due=5, est=1)], days((0, 6)), params())
    assert out.risk_level == RISK_OK


# 19. 紧迫任务吃满容量会标 tight
def test_risk_tight_when_urgent() -> None:
    out = schedule([task("a", due=0, est=4)], days((0, 4)), params())
    assert out.risk_level in (RISK_TIGHT, RISK_INFEASIBLE)


# 20. 未估时任务不进排期，但在 notes 里提示
def test_task_without_estimate_excluded() -> None:
    out = schedule([task("x", est=None)], days((0, 3)), params())
    assert out.items == ()
    assert any("未估时" in n for n in out.notes)


# 21. 只重排今天：未来已占位要从剩余里扣掉
def test_replan_today_subtracts_future() -> None:
    out = replan_today(
        [task("a", due=5, est=4)],
        today=TODAY,
        capacity_minutes=240,
        params=params(),
        future_minutes_by_task={"a": 120},
    )
    assert out.total_minutes(TODAY) == 120


# 22. 已占位不能被 spent 截断：剩余 4h、未来已占 2h、已花 0 → 今天还能排 2h
# 回归用例：曾经把"已占位"并进 spent_minutes，被 estimate 截断后剩余变 0，任务凭空消失
def test_replan_today_planned_minutes_not_clamped_by_estimate() -> None:
    out = replan_today(
        [task("a", due=5, est=4, spent=0)],
        today=TODAY,
        capacity_minutes=240,
        params=params(),
        future_minutes_by_task={"a": 120},
    )
    assert out.total_minutes(TODAY) == 120
    assert len(out.items) == 1


# 23. 剩余已被未来占满：今天不排，但不算"排不进去"
def test_replan_today_fully_covered_by_future() -> None:
    out = replan_today(
        [task("a", due=5, est=2)],
        today=TODAY,
        capacity_minutes=240,
        params=params(),
        future_minutes_by_task={"a": 120},
    )
    assert out.items == ()
    assert out.unplanned == ()


# 24. 未来只占了一部分、今天也排不下：缺口要如实进 unplanned（不能静默）
def test_replan_today_partial_future_reports_gap() -> None:
    out = replan_today(
        [task("a", due=5, est=6), task("b", due=9, est=6)],
        today=TODAY,
        capacity_minutes=120,  # 今天只有 2h
        params=params(),
        future_minutes_by_task={"a": 60},  # a 剩 6h，其中 1h 已排在后面
    )
    # 今天 2h 容量、80% 上限 = 96 → 取 30 栅格 90；b 排不下，必须出现在 unplanned
    assert out.total_minutes(TODAY) == 90
    assert any(u.task_id == "b" for u in out.unplanned)


# 25. 冻结但还没完成的项：既占当天容量，也要从剩余里扣（否则同一份工时被排两次）
def test_frozen_planned_item_deducted_from_remaining() -> None:
    out = schedule(
        [task("a", due=5, est=6)],
        days((0, 4), (1, 4), (2, 4)),
        params(),
        previous=(PreviousItem(task_id="a", day=TODAY, minutes=120, status="planned"),),
        freeze_days=(TODAY,),
    )
    # 今天 = 冻结的 120 + 剩余容量补的 60；总量仍是 6h（旧逻辑会排成 9h）
    assert out.total_minutes(TODAY) == 180
    assert sum(i.minutes for i in out.items) == 360


# 26. 勾选一项不该冻结整天：其余项照常重排
def test_done_item_does_not_freeze_whole_day() -> None:
    out = schedule(
        [task("a", due=3, est=2, spent=2), task("b", due=5, est=3)],
        days((0, 4), (1, 4)),
        params(),
        previous=(
            PreviousItem("a", d(0), 60, status="done"),
            PreviousItem("b", d(0), 120, status="planned"),
        ),
    )
    frozen = [i for i in out.items if i.origin == "frozen"]
    assert [i.task_id for i in frozen] == ["a"]
    # b 没有被牵连：仍然按正常逻辑参与今天的排期
    assert any(i.task_id == "b" and i.day == TODAY and i.origin == "auto" for i in out.items)


# 27. 已发布项单独冻结（不靠"今天有没有发布过"推断整天）
def test_published_item_frozen_with_flag() -> None:
    out = schedule(
        [task("a", due=5, est=3)],
        days((0, 4), (1, 4)),
        params(),
        previous=(PreviousItem("a", d(0), 60, status="planned", published=True),),
    )
    frozen = [i for i in out.items if i.origin == "frozen"]
    assert len(frozen) == 1
    assert frozen[0].flags == ("published",)
    assert "已写回滴答" in frozen[0].reason
    # 已发布的 60 分钟要从剩余里扣掉，不能排成 4h
    assert sum(i.minutes for i in out.items) == 180


# 28. 已完成项占住当天：同一任务不在同日追加第二条，剩余排到后面的日子
def test_done_item_blocks_same_day_second_slice() -> None:
    out = schedule(
        [task("a", due=5, est=3, spent=1)],
        days((0, 4), (1, 4)),
        params(),
        previous=(PreviousItem("a", d(0), 60, status="done"),),
    )
    today_items = [i for i in out.items if i.day == TODAY]
    assert len(today_items) == 1
    assert today_items[0].status == "done"
    # 剩下的 2h 顺延到明天，而不是今天再来一行同名任务
    assert out.total_minutes(d(1)) == 120


# 29. 一项可以同时有多个真实原因，标签要并列显示而不是互相掩盖
def test_frozen_item_can_carry_multiple_flags() -> None:
    out = schedule(
        [task("a", due=5, est=3)],
        days((0, 4)),
        params(),
        previous=(PreviousItem("a", d(0), 60, status="in_progress", locked=True, published=True),),
    )
    frozen = [i for i in out.items if i.origin == "frozen"]
    assert len(frozen) == 1
    assert frozen[0].flags == ("published", "locked", "in_progress")
    assert frozen[0].status == "in_progress"


# 29. 架构约束：调度器不得依赖 IO / 框架 / 时钟
def test_scheduler_is_pure() -> None:
    root = Path(__file__).resolve().parents[1] / "app" / "services" / "scheduler"
    banned_modules = {"httpx", "sqlalchemy", "fastapi", "requests"}
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = {a.name.split(".")[0] for a in node.names}
                assert not (names & banned_modules), f"{path.name} 不应 import {names}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in banned_modules, (
                    f"{path.name} 不应 from {node.module} import"
                )
            elif isinstance(node, ast.Attribute) and node.attr in {"now", "today", "utcnow"}:
                base = node.value
                if isinstance(base, ast.Name) and base.id in {"datetime", "date"}:
                    raise AssertionError(f"{path.name} 不应调用 {base.id}.{node.attr}()")
