"""每日可用时间。没有显式记录的日子回落到默认值，保证"永不阻塞"。"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DailyCapacity
from app.services import settings_store
from app.utils.timeutil import date_range


def default_minutes(session: Session) -> int:
    return int(float(settings_store.get_value(session, "default_daily_hours")) * 60)


def get_minutes(session: Session, day: date) -> tuple[int, str]:
    row = session.get(DailyCapacity, day)
    if row is None:
        return default_minutes(session), "default"
    return row.minutes, "explicit"


def get_range(session: Session, start: date, end: date) -> list[dict]:
    rows = {
        row.day: row
        for row in session.scalars(
            select(DailyCapacity).where(DailyCapacity.day >= start, DailyCapacity.day <= end)
        ).all()
    }
    fallback = default_minutes(session)
    out = []
    for day in date_range(start, end):
        row = rows.get(day)
        minutes = row.minutes if row else fallback
        out.append(
            {
                "date": day,
                "minutes": minutes,
                "hours": round(minutes / 60, 2),
                "source": "explicit" if row else "default",
            }
        )
    return out


def set_day(session: Session, day: date, minutes: int, note: str | None = None) -> None:
    row = session.get(DailyCapacity, day)
    if row is None:
        session.add(DailyCapacity(day=day, minutes=minutes, note=note))
    else:
        row.minutes = minutes
        if note is not None:
            row.note = note
    session.commit()


def set_bulk(session: Session, items: list[dict]) -> int:
    count = 0
    for item in items:
        day = item.get("date")
        minutes = item.get("minutes")
        if day is None or minutes is None:
            continue
        if isinstance(day, str):
            day = date.fromisoformat(day)
        set_day(session, day, int(minutes))
        count += 1
    return count
