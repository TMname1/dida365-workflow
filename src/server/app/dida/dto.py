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
    items_total: int = 0
    items_done: int = 0
    progress: int | None = None
    completed_at: datetime | None = None
    raw: dict = field(default_factory=dict)


def map_task(raw: dict) -> MappedTask:
    items = raw.get("items") or []
    items_done = sum(1 for item in items if int(item.get("status") or 0) == 1)
    progress = raw.get("progress")
    if progress is not None:
        try:
            progress = int(progress)
        except (TypeError, ValueError):
            progress = None
    if progress is None and items:
        # 官方 API 未列 progress 时，用检查事项比例还原（与客户端显示一致）
        progress = round(items_done / len(items) * 100)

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
        items_total=len(items),
        items_done=items_done,
        progress=progress,
        completed_at=parse_dida_datetime(raw.get("completedTime")),
        raw=raw,
    )


def matches_tags(tags: list[str], wanted: list[str]) -> bool:
    lowered = {t.lower() for t in wanted if t}
    return any(tag.lower() in lowered for tag in tags)


def in_scope(due_date: date | None, tags: list[str], *, today: date, tag: str) -> bool:
    """同步与展示共用的一条规则。

    - 今天到期（含已经逾期的）一律要，不管有没有标签；
    - 其余（未来、或没有到期日）只留带指定标签的。
    """
    if due_date is not None and due_date <= today:
        return True
    return bool(tag) and matches_tags(tags, [tag])
