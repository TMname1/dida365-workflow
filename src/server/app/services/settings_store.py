"""设置读写：SQLite KV + JSON，带默认值与白名单校验。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Setting

DEFAULTS: dict[str, Any] = {
    "sched_tags": ["sched"],
    "plan_project_name": "⏱ 今日计划",
    "default_daily_hours": 4.0,
    "buffer_ratio": 0.8,
    "infeasible_ratio": 1.0,
    "max_task_day_hours": 3.0,
    "min_slice_minutes": 30,
    "horizon_days": 7,
    "retention_days": 7,
    "workday": ["09:00", "21:00"],
    # unknown | progress_rw | progress_ro | no_progress（由探针脚本写入）
    "progress_mode": "unknown",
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
        row = session.get(Setting, key)
        encoded = json.dumps(value, ensure_ascii=False)
        if row is None:
            session.add(Setting(key=key, value=encoded))
        else:
            row.value = encoded
    session.commit()
    return get_all(session)


def scheduler_params(session: Session) -> dict[str, Any]:
    """把设置翻译成调度器参数（分钟制）。"""
    cfg = get_all(session)
    return {
        "buffer_ratio": float(cfg["buffer_ratio"]),
        "infeasible_ratio": float(cfg["infeasible_ratio"]),
        "min_slice_minutes": int(cfg["min_slice_minutes"]),
        "max_task_day_minutes": int(float(cfg["max_task_day_hours"]) * 60),
        "horizon_days": int(cfg["horizon_days"]),
    }
