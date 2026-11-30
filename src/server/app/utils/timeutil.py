"""时间工具：统一本地日期口径，避免 UTC/本地混乱。"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import get_settings

# 无 tzdata 时的兜底（Windows 默认没有）。中国无夏令时，固定 +08:00 与 Asia/Shanghai 等价。
_FALLBACK = {
    "Asia/Shanghai": timezone(timedelta(hours=8), name="Asia/Shanghai"),
    "Asia/Chongqing": timezone(timedelta(hours=8), name="Asia/Shanghai"),
    "UTC": UTC,
}


def tz() -> ZoneInfo | timezone:
    key = get_settings().app_tz
    try:
        return ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError):
        return _FALLBACK.get(key, UTC)


def local_now() -> datetime:
    return datetime.now(tz())


def local_today() -> date:
    return local_now().date()


def to_local_date(value: datetime | None) -> date | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.date()
    return value.astimezone(tz()).date()


def remaining_capacity_minutes(
    capacity_minutes: int,
    *,
    now: datetime | None = None,
    work_start: time | None = None,
    work_end: time | None = None,
) -> int:
    """把"今天共可用 N 分钟"折算成"现在还剩下多少可用分钟"。

    工作窗口之外（早于开始）按全额算，晚于结束按 0 算。
    """
    if capacity_minutes <= 0:
        return 0
    settings = get_settings()
    start = work_start or settings.work_start
    end = work_end or settings.work_end
    current = (now or local_now()).time()

    if current <= start:
        return capacity_minutes
    if current >= end:
        return 0

    total = end.hour * 60 + end.minute - (start.hour * 60 + start.minute)
    left = end.hour * 60 + end.minute - (current.hour * 60 + current.minute)
    if total <= 0:
        return capacity_minutes
    ratio = max(0.0, min(1.0, left / total))
    return int(capacity_minutes * ratio)


def date_range(start: date, end: date) -> list[date]:
    days = []
    cursor = start
    while cursor <= end:
        days.append(cursor)
        cursor = cursor.fromordinal(cursor.toordinal() + 1)
    return days
