"""任务级显示阈值：设置/清除/校验，以及列表里如实返回。"""

from __future__ import annotations

from datetime import date, timedelta


def _seed_task(task_id: str = "t1", *, due: date | None = None) -> None:
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add(Task(id=task_id, project_id="p1", title="任务", due_date=due, tags=["sched"]))
        session.commit()


def test_reveal_days_set_update_clear(client) -> None:
    _seed_task(due=date.today() + timedelta(days=30))
    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": "sched"})

    resp = client.put("/api/tasks/t1/reveal-days", json={"reveal_days": 7})
    assert resp.status_code == 200
    assert resp.json() == {"task_id": "t1", "reveal_days": 7}
    assert client.get("/api/tasks").json()[0]["reveal_days"] == 7

    # 改一个已有阈值：只更新，不新增行
    resp = client.put("/api/tasks/t1/reveal-days", json={"reveal_days": 0})
    assert resp.json()["reveal_days"] == 0

    # 清除 = 恢复一直显示
    resp = client.put("/api/tasks/t1/reveal-days", json={"reveal_days": None})
    assert resp.json()["reveal_days"] is None
    assert client.get("/api/tasks").json()[0]["reveal_days"] is None


def test_reveal_days_defaults_to_none(client) -> None:
    _seed_task(due=date.today())
    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": "sched"})
    assert client.get("/api/tasks").json()[0]["reveal_days"] is None


def test_reveal_days_rejects_out_of_range(client) -> None:
    _seed_task(due=date.today() + timedelta(days=3))
    resp = client.put("/api/tasks/t1/reveal-days", json={"reveal_days": 366})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_days"

    resp = client.put("/api/tasks/t1/reveal-days", json={"reveal_days": -1})
    assert resp.status_code == 422


def test_reveal_days_rejects_task_without_due(client) -> None:
    _seed_task(due=None)
    resp = client.put("/api/tasks/t1/reveal-days", json={"reveal_days": 5})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "no_due_date"


def test_reveal_days_unknown_task(client) -> None:
    resp = client.put("/api/tasks/nope/reveal-days", json={"reveal_days": 5})
    assert resp.status_code == 404
