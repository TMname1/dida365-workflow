"""计划生成与写回闭环（不依赖网络）。"""

from __future__ import annotations

from datetime import date

from app.services import publisher


class FakeWriter:
    def __init__(self):
        self.tasks: list[dict] = []
        self.deleted: list[str] = []
        self.projects = [{"id": "pp", "name": "⏱ 今日计划"}]

    def list_projects(self):
        return self.projects

    def create_project(self, name):
        return {"id": "new-plan"}

    def create_task(self, payload):
        self.tasks.append(payload)
        return {"id": f"dida-{len(self.tasks)}"}

    def delete_task(self, project_id, task_id):
        self.deleted.append(task_id)


def _seed(client, *, estimate_hours=(), count=0):
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        for index in range(count):
            session.add(
                Task(
                    id=f"t{index}",
                    project_id="p1",
                    title=f"任务{index}",
                    priority=3,
                    status=0,
                    tags=["sched"],
                    estimate_minutes=int(estimate_hours[index] * 60)
                    if index < len(estimate_hours)
                    else None,
                    in_schedule=True,
                )
            )


def test_generate_creates_plan(client) -> None:
    _seed(client, count=2, estimate_hours=(2, 4))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    resp = client.post("/api/plan/regenerate", json={"scope": "all"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["version"] == 1
    assert len(body["items"]) >= 1
    assert body["planned_hours"] <= 4.0


def test_second_regenerate_is_unchanged(client) -> None:
    _seed(client, count=1, estimate_hours=(2,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    first = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    second = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    assert first["version"] == 1
    assert second["version"] == 1
    assert second["unchanged"] is True


def test_estimate_change_bumps_version(client) -> None:
    _seed(client, count=1, estimate_hours=(1,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    client.post("/api/plan/regenerate", json={"scope": "all"})
    client.post(
        "/api/tasks/estimates/bulk", json={"items": [{"task_id": "t0", "estimate_hours": 6}]}
    )
    body = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    assert body["version"] == 2


def test_unestimated_task_goes_to_pool(client) -> None:
    _seed(client, count=1, estimate_hours=())
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    body = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    assert body["items"] == []
    pool = client.get("/api/tasks?scope=unestimated").json()
    assert len(pool) == 1


def test_publish_writes_items_once(client) -> None:
    _seed(client, count=2, estimate_hours=(1, 2))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    client.post("/api/plan/regenerate", json={"scope": "all"})

    from app.db import session_scope

    writer = FakeWriter()
    with session_scope() as session:
        first = publisher.publish_today(session, writer, day=today)
        second = publisher.publish_today(session, writer, day=today)

    assert first["created"] == 2
    assert second["created"] == 0
    assert len(writer.tasks) == 2
    payload = writer.tasks[0]
    assert payload["title"].startswith("[1.0h] ")
    assert payload["content"].startswith("ref:")
    assert ";day:" in payload["content"]
    assert payload["isAllDay"] is True


def test_publish_skips_when_no_plan(client) -> None:
    from app.db import session_scope

    writer = FakeWriter()
    with session_scope() as session:
        result = publisher.publish_today(session, writer)
    assert result["reason"] == "no_plan"


def test_parse_ref_roundtrip() -> None:
    parsed = publisher.parse_ref("ref:abc123;day:2026-12-05")
    assert parsed is not None
    assert parsed[0] == "abc123"
    assert parsed[1] == date(2026, 12, 5)


def test_get_plan_rebuilds_days_after_reload(client) -> None:
    """刷新页面走 GET，没有调度器输出，也必须能重建每日汇总。"""
    _seed(client, count=2, estimate_hours=(6, 4))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    client.post("/api/plan/regenerate", json={"scope": "all"})

    body = client.get("/api/plan/today").json()
    assert body["version"] == 1
    assert len(body["days"]) >= 2
    assert body["days"][0]["date"] == today.isoformat()
    assert body["planned_hours"] > 0
