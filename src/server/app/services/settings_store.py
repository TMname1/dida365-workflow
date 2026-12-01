"""设置读写：SQLite KV + JSON，带默认值与白名单校验。

应用一共三项设置：
- `list_id`：要读取的滴答清单 ID；填 `*` 表示遍历全部清单
- `filter_tag`：只保留带这个标签的任务（空字符串表示不过滤）
- `focus_list_id`：放「开始/结束」成对任务的清单，00:00 自动转成专注记录
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Setting

# list_id 的哨兵值：遍历账号下所有清单（滴答的「过滤器」在 Open API 里没有对应对象，
# 跨清单 + 标签过滤是最接近的替代）
ALL_LISTS = "*"

DEFAULTS: dict[str, Any] = {
    "list_id": "",
    "filter_tag": "",
    "focus_list_id": "",
}


def seed(session: Session) -> None:
    existing = {row.key for row in session.scalars(select(Setting)).all()}
    for key, value in DEFAULTS.items():
        if key not in existing:
            session.add(Setting(key=key, value=json.dumps(value, ensure_ascii=False)))
    session.commit()


def get_all(session: Session) -> dict[str, Any]:
    data = dict(DEFAULTS)
    for row in session.scalars(select(Setting)).all():
        if row.key not in DEFAULTS:
            continue
        try:
            data[row.key] = json.loads(row.value)
        except json.JSONDecodeError:
            data[row.key] = row.value
    return data


def get_value(session: Session, key: str) -> Any:
    row = session.get(Setting, key)
    if row is None:
        return DEFAULTS.get(key)
    try:
        return json.loads(row.value)
    except json.JSONDecodeError:
        return row.value


def update(session: Session, patch: dict[str, Any]) -> dict[str, Any]:
    for key, value in patch.items():
        if value is None or key not in DEFAULTS:
            continue
        if isinstance(value, str):
            value = value.strip()
        row = session.get(Setting, key)
        encoded = json.dumps(value, ensure_ascii=False)
        if row is None:
            session.add(Setting(key=key, value=encoded))
        else:
            row.value = encoded
    session.commit()
    return get_all(session)
