"""示例数据清除：只删 demo-*，不许动真实任务。"""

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


def _task_ids() -> set[str]:
    from app.db import session_scope
    from app.models import Task
    from sqlalchemy import select

    with session_scope() as session:
        return set(session.scalars(select(Task.id)).all())


def test_clear_removes_only_demo_data(client, monkeypatch) -> None:
    _run(monkeypatch, "--reset")

    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add(Task(id="real-task-1", project_id="real-project", title="真实任务"))
        session.commit()

    _run(monkeypatch, "--clear")

    ids = _task_ids()
    assert "real-task-1" in ids, "真实任务被误删了"
    assert "demo-weekly" not in ids, "示例任务没删掉"


def test_reset_seeds_demo_tasks_and_keeps_settings(client, monkeypatch) -> None:
    _run(monkeypatch, "--reset")
    assert "demo-weekly" in _task_ids()

    # 用户已经配好真实清单时，播种不应覆盖它
    client.patch("/api/settings", json={"list_id": "real-list", "filter_tag": "mine"})
    _run(monkeypatch, "--reset")

    assert client.get("/api/settings").json() == {
        "list_id": "real-list",
        "filter_tag": "mine",
        "focus_list_id": "",
    }
