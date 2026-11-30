"""示例数据清除：只能删 demo-*，不许动真实任务。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "seed_demo.py"


def _load_seed_module():
    spec = importlib.util.spec_from_file_location("seed_demo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(monkeypatch, *flags: str) -> None:
    module = _load_seed_module()
    monkeypatch.setattr(sys, "argv", ["seed_demo", *flags])
    assert module.main() == 0


def _counts() -> dict[str, int]:
    from app.db import session_scope
    from app.models import DailyCapacity, Plan, PlanItem, Task
    from sqlalchemy import func, select

    with session_scope() as session:
        return {
            "task": session.execute(select(func.count()).select_from(Task)).scalar_one(),
            "plan": session.execute(select(func.count()).select_from(Plan)).scalar_one(),
            "plan_item": session.execute(select(func.count()).select_from(PlanItem)).scalar_one(),
            "capacity": session.execute(
                select(func.count()).select_from(DailyCapacity)
            ).scalar_one(),
        }


def test_clear_removes_only_demo_data(client, monkeypatch) -> None:
    _run(monkeypatch, "--reset")

    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add(
            Task(id="real-task-1", project_id="real-project", title="真实任务", in_schedule=True)
        )
        session.commit()

    _run(monkeypatch, "--clear")

    with session_scope() as session:
        assert session.get(Task, "real-task-1") is not None, "真实任务被误删了"
        assert session.get(Task, "demo-weekly") is None, "示例任务没删掉"

    after = _counts()
    assert after["task"] == 1
    assert after["plan"] == 0
    assert after["plan_item"] == 0
    assert after["capacity"] == 0


def test_reset_keeps_settings(client, monkeypatch) -> None:
    _run(monkeypatch, "--reset")
    before = _counts()
    assert before["task"] == 5

    _run(monkeypatch, "--clear")
    _run(monkeypatch, "--reset")
    after = _counts()
    assert after["task"] == 5, "重新播种应恢复 5 个示例任务"
