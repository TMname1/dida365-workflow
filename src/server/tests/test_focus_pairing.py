"""配对规则的单测：全是纯函数，不碰网络也不碰数据库。

`fixed_clock` 把"现在"钉在当天 09:00，所以护栏用例一律用 08:00（已过去）和
10:00（未来），不要拿 09:00 当边界 —— 那样 `>` 还是 `>=` 会变得难以判断。
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from app.services.focus import FocusTask, pair_tasks
from app.utils import timeutil


def at(hour: int, minute: int = 0, *, day_offset: int = 0) -> datetime:
    day = timeutil.local_today() + timedelta(days=day_offset)
    return datetime.combine(day, time(hour, minute), tzinfo=timeutil.tz())


def task(title: str, due: datetime | None, *, task_id: str = "t1", all_day: bool = False):
    return FocusTask(
        id=task_id,
        title=title,
        content="",
        due=due,
        is_all_day=all_day,
        project_id="proj",
    )


NOW = at(9, 0)


def test_pairs_sorted_by_due_time() -> None:
    # 故意把晚的那条写在前面：配对必须按时间升序，不能依赖输入顺序
    tasks = [
        task("写周报", at(8, 30), task_id="end"),
        task("写周报", at(8, 0), task_id="start"),
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert len(plan.pairs) == 1
    pair = plan.pairs[0]
    assert pair.start.id == "start"
    assert pair.end.id == "end"
    assert pair.minutes == 30


def test_odd_one_left_unpaired() -> None:
    tasks = [
        task("读书", at(7, 0), task_id="a"),
        task("读书", at(7, 30), task_id="b"),
        task("读书", at(8, 0), task_id="c"),
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert len(plan.pairs) == 1
    assert [t.id for t, reason in plan.skipped if reason == "unpaired"] == ["c"]


def test_four_tasks_make_two_pairs() -> None:
    tasks = [
        task("跑步", at(6, 0), task_id="a"),
        task("跑步", at(6, 30), task_id="b"),
        task("跑步", at(7, 0), task_id="c"),
        task("跑步", at(7, 30), task_id="d"),
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert [(p.start.id, p.end.id) for p in plan.pairs] == [("a", "b"), ("c", "d")]


def test_future_pair_is_skipped() -> None:
    tasks = [
        task("开会", at(10, 0), task_id="a"),
        task("开会", at(11, 0), task_id="b"),
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert plan.pairs == []
    assert {reason for _, reason in plan.skipped} == {"future"}


def test_one_future_end_blocks_whole_pair() -> None:
    tasks = [
        task("开会", at(8, 0), task_id="a"),
        task("开会", at(10, 0), task_id="b"),
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert plan.pairs == []


def test_all_day_pair_is_skipped() -> None:
    tasks = [
        task("备忘", at(0, 0), task_id="a", all_day=True),
        task("备忘", at(0, 0), task_id="b", all_day=True),
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert plan.pairs == []
    assert {reason for _, reason in plan.skipped} == {"all_day"}


def test_zero_duration_is_too_short() -> None:
    tasks = [
        task("重复名", at(8, 0), task_id="a"),
        task("重复名", at(8, 0), task_id="b"),
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert plan.pairs == []
    assert {reason for _, reason in plan.skipped} == {"too_short"}


def test_duration_longer_than_limit_is_skipped() -> None:
    tasks = [
        task("忘了结束", at(20, 0, day_offset=-1), task_id="a"),
        task("忘了结束", at(9, 0), task_id="b"),
    ]
    plan = pair_tasks(tasks, now=NOW, max_minutes=720)

    assert plan.pairs == []
    assert {reason for _, reason in plan.skipped} == {"too_long"}


def test_cross_day_pair_is_valid() -> None:
    tasks = [
        task("熬夜", at(23, 30, day_offset=-1), task_id="a"),
        task("熬夜", at(1, 0), task_id="b"),
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert len(plan.pairs) == 1
    assert plan.pairs[0].minutes == 90


def test_missing_due_date_is_skipped() -> None:
    plan = pair_tasks([task("没有时间", None)], now=NOW)

    assert plan.pairs == []
    assert [reason for _, reason in plan.skipped] == ["no_due_date"]


def test_different_titles_never_pair() -> None:
    tasks = [
        task("写代码", at(8, 0), task_id="a"),
        task("写代码 ", at(8, 30), task_id="b"),  # 尾部多一个空格，算不同标题
    ]
    plan = pair_tasks(tasks, now=NOW)

    assert plan.pairs == []
    assert [t.id for t, reason in plan.skipped] == ["a", "b"]


def test_min_minutes_is_configurable() -> None:
    tasks = [
        task("赶时间", at(8, 0), task_id="a"),
        task("赶时间", at(8, 5), task_id="b"),
    ]
    assert pair_tasks(tasks, now=NOW, min_minutes=1).pairs
    assert pair_tasks(tasks, now=NOW, min_minutes=10).pairs == []
