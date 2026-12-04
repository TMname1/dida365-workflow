"""滴答原始 JSON → 我们的字段。

只做映射，不做决策；所有"要不要排期"的判断放到 reconcile。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from app.utils.timeutil import tz


def parse_dida_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+0000"
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=tz())
        except ValueError:
            continue
    return None


def to_local_date(value: str | None) -> date | None:
    dt = parse_dida_datetime(value)
    if dt is None:
        return None
    return dt.astimezone(tz()).date()


@dataclass
class MappedTask:
    id: str
    project_id: str
    title: str
    content: str | None = None
    priority: int = 0
    status: int = 0
    due_date: date | None = None
    is_all_day: bool = True
    tags: list[str] = field(default_factory=list)
    completed_at: datetime | None = None
    raw: dict = field(default_factory=dict)


def map_task(raw: dict) -> MappedTask:
    return MappedTask(
        id=raw.get("id", ""),
        project_id=raw.get("projectId", ""),
        title=raw.get("title", ""),
        content=raw.get("content"),
        priority=int(raw.get("priority") or 0),
        status=int(raw.get("status") or 0),
        due_date=to_local_date(raw.get("dueDate")),
        is_all_day=bool(raw.get("isAllDay", True)),
        tags=list(raw.get("tags") or []),
        completed_at=parse_dida_datetime(raw.get("completedTime")),
        raw=raw,
    )


def matches_tags(tags: list[str], wanted: list[str]) -> bool:
    lowered = {t.lower() for t in wanted if t}
    return any(tag.lower() in lowered for tag in tags)


def in_scope(tags: list[str], *, tag: str) -> bool:
    """同步与展示共用的一条规则：只看标签，不看日期。

    - 标签留空：不过滤，范围内的任务全要；
    - 标签非空：只留带这个标签的（到期日过去、未来、没有都一样对待）。
    """
    return not tag or matches_tags(tags, [tag])
