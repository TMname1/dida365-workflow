"""调度时刻计算：纯函数，不启动协程。"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from app.services.scheduler import next_run_at
from app.utils import timeutil


def at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime.combine(
        timeutil.local_today(), time(hour, minute, second), tzinfo=timeutil.tz()
    )


def test_next_run_is_tomorrow_just_after_midnight() -> None:
    target = next_run_at(at(23, 59))
    assert target == at(0, 0, 30) + timedelta(days=1)


def test_next_run_from_midnight_is_same_moment_plus_buffer() -> None:
    # 00:00:00 时，"下一次"仍然是当天 00:00:30 —— 补跑窗口不能被跳过
    target = next_run_at(at(0, 0))
    assert target == at(0, 0, 30)


def test_next_run_is_always_in_the_future() -> None:
    for hour in (0, 6, 12, 23):
        assert next_run_at(at(hour)) > at(hour)
