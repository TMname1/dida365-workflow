"""时间工具：统一本地日期口径，避免 UTC/本地混乱。"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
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
