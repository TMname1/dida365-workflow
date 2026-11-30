from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Query

from app.api.deps import DbSession
from app.schemas import CapacityBulkIn, CapacityIn, CapacityOut
from app.services import capacity
from app.utils.timeutil import local_today

router = APIRouter(prefix="/capacity", tags=["capacity"])


@router.get("", response_model=list[CapacityOut])
def list_capacity(
    db: DbSession,
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
) -> list[CapacityOut]:
    today = local_today()
    start = start or today
    end = end or today + timedelta(days=6)
    if end < start:
        start, end = end, start
    return [CapacityOut(**row) for row in capacity.get_range(db, start, end)]


@router.put("/{day}", response_model=CapacityOut)
def put_capacity(day: date, payload: CapacityIn, db: DbSession) -> CapacityOut:
    capacity.set_day(db, day, payload.minutes, payload.note)
    minutes, source = capacity.get_minutes(db, day)
    return CapacityOut(date=day, minutes=minutes, hours=round(minutes / 60, 2), source=source)


@router.post("/bulk")
def bulk_capacity(payload: CapacityBulkIn, db: DbSession) -> dict:
    count = capacity.set_bulk(db, payload.items)
    return {"updated": count}
