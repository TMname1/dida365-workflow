"""接口冒烟：健康检查、容量读写、设置读写、任务列表。"""

from __future__ import annotations

from datetime import date, timedelta


def test_health(client) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["token_ready"] is False


def test_auth_callback_redirects_to_frontend_origin(client, monkeypatch) -> None:
    """授权完成后必须回到前端（5173），不能留在后端端口读到过期的 dist/。

    回归：曾经用相对路径 "/" 重定向，浏览器停在 8000，
    后端托管的是打包产物，用户看到的就是"刚改的界面又回退了"。
    """
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://127.0.0.1:5173")

    from app.config import reload_settings

    reload_settings()
    # 不带真实授权码：exchange 会失败并走 error 分支，但重定向目标仍应是前端
    resp = client.get("/api/auth/callback", params={"code": "bad"}, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("http://127.0.0.1:5173/?auth=")


def test_auth_callback_falls_back_to_self_when_origin_empty(client, monkeypatch) -> None:
    """单端口生产模式：FRONTEND_ORIGIN 留空就回跳自身。"""
    monkeypatch.setenv("FRONTEND_ORIGIN", "")

    from app.config import reload_settings

    reload_settings()
    resp = client.get("/api/auth/callback", params={"code": "bad"}, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/?auth=")


def test_settings_defaults_and_patch(client) -> None:
    resp = client.get("/api/settings")
    assert resp.status_code == 200
    assert resp.json()["min_slice_minutes"] == 30
    assert resp.json()["sched_tags"] == ["sched"]

    resp = client.patch("/api/settings", json={"buffer_ratio": 0.7, "sched_tags": ["plan"]})
    assert resp.status_code == 200
    assert resp.json()["buffer_ratio"] == 0.7
    assert resp.json()["sched_tags"] == ["plan"]


def test_capacity_falls_back_to_default(client) -> None:
    today = date.today()
    resp = client.get(f"/api/capacity?from={today}&to={today + timedelta(days=2)}")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 3
    assert all(r["source"] == "default" for r in rows)
    assert rows[0]["minutes"] == 240  # 默认 4h


def test_capacity_set_and_readback(client) -> None:
    day = date.today()
    resp = client.put(f"/api/capacity/{day}", json={"minutes": 180})
    assert resp.status_code == 200
    assert resp.json()["minutes"] == 180
    assert resp.json()["source"] == "explicit"

    resp = client.get(f"/api/capacity?from={day}&to={day}")
    assert resp.json()[0]["minutes"] == 180


def test_tasks_empty_initially(client) -> None:
    resp = client.get("/api/tasks?scope=pool")
    assert resp.status_code == 200
    assert resp.json() == []


def test_task_estimate_flow(client) -> None:
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add(
            Task(
                id="t1",
                project_id="p1",
                title="完成研究报告",
                priority=3,
                tags=["sched"],
                estimate_minutes=None,
            )
        )

    resp = client.get("/api/tasks?scope=unestimated")
    assert len(resp.json()) == 1
    assert resp.json()[0]["remaining_hours"] is None

    resp = client.post(
        "/api/tasks/estimates/bulk",
        json={"items": [{"task_id": "t1", "estimate_hours": 10}]},
    )
    assert resp.json()["updated"] == 1

    row = client.get("/api/tasks?scope=pool").json()[0]
    assert row["estimate_hours"] == 10.0
    assert row["remaining_hours"] == 10.0
