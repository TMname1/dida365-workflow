"""接口冒烟：健康检查、设置读写、任务列表与排序。"""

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
    """授权完成后必须回到前端（5173），不能留在后端端口读到过期的 dist/。"""
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://127.0.0.1:5173")

    from app.config import reload_settings

    reload_settings()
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
    assert resp.json() == {"list_id": "", "filter_tag": "", "focus_list_id": ""}

    resp = client.patch("/api/settings", json={"list_id": " 6b0a6b6bf9253c461373d6e9 "})
    assert resp.status_code == 200
    assert resp.json()["list_id"] == "6b0a6b6bf9253c461373d6e9"
    assert resp.json()["filter_tag"] == ""

    resp = client.patch("/api/settings", json={"filter_tag": "sched"})
    assert resp.json() == {
        "list_id": "6b0a6b6bf9253c461373d6e9",
        "filter_tag": "sched",
        "focus_list_id": "",
    }


def test_tasks_empty_initially(client) -> None:
    resp = client.get("/api/tasks")
    assert resp.status_code == 200
    assert resp.json() == []


def test_tasks_sorted_by_due_date_with_nulls_last(client) -> None:
    from app.db import session_scope
    from app.models import Task

    today = date.today()
    with session_scope() as session:
        session.add_all(
            [
                Task(id="no-due", project_id="p1", title="没有到期日", tags=["sched"]),
                Task(
                    id="later",
                    project_id="p1",
                    title="后天",
                    due_date=today + timedelta(days=2),
                    tags=["sched"],
                ),
                Task(id="sooner", project_id="p1", title="今天", due_date=today, tags=["sched"]),
            ]
        )
        session.commit()

    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": "sched"})
    rows = client.get("/api/tasks").json()
    assert [row["id"] for row in rows] == ["sooner", "later", "no-due"]


def test_only_tagged_tasks_kept(client) -> None:
    """只看标签、不看日期：没标签的（哪怕是今天到期）都丢掉。"""
    from app.db import session_scope
    from app.models import Task

    today = date.today()
    with session_scope() as session:
        session.add_all(
            [
                Task(id="today-plain", project_id="p1", title="今天没标签", due_date=today),
                Task(
                    id="overdue-plain",
                    project_id="p1",
                    title="逾期没标签",
                    due_date=today - timedelta(days=3),
                ),
                Task(
                    id="future-plain",
                    project_id="p1",
                    title="未来没标签",
                    due_date=today + timedelta(days=3),
                ),
                Task(
                    id="overdue-tagged",
                    project_id="p1",
                    title="逾期带标签",
                    due_date=today - timedelta(days=1),
                    tags=["sched"],
                ),
                Task(
                    id="future-tagged",
                    project_id="p1",
                    title="未来带标签",
                    due_date=today + timedelta(days=5),
                    tags=["sched"],
                ),
            ]
        )
        session.commit()

    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": "sched"})
    rows = client.get("/api/tasks").json()
    assert [row["id"] for row in rows] == ["overdue-tagged", "future-tagged"]


def test_empty_tag_lists_everything(client) -> None:
    """标签留空 = 不过滤，清单里的未完成任务全列出来。"""
    from app.db import session_scope
    from app.models import Task

    today = date.today()
    with session_scope() as session:
        session.add_all(
            [
                Task(
                    id="overdue",
                    project_id="p1",
                    title="逾期",
                    due_date=today - timedelta(days=2),
                ),
                Task(id="today", project_id="p1", title="今天", due_date=today),
                Task(
                    id="future-plain",
                    project_id="p1",
                    title="未来没标签",
                    due_date=today + timedelta(days=2),
                ),
                Task(id="no-due", project_id="p1", title="没日期", tags=["other"]),
            ]
        )
        session.commit()

    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": ""})
    rows = client.get("/api/tasks").json()
    assert [row["id"] for row in rows] == ["overdue", "today", "future-plain", "no-due"]


def test_tasks_only_from_configured_list(client) -> None:
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add_all(
            [
                Task(id="mine", project_id="wanted", title="本清单任务", tags=["sched"]),
                Task(id="other", project_id="other", title="别的清单任务", tags=["sched"]),
            ]
        )
        session.commit()

    client.patch("/api/settings", json={"list_id": "wanted", "filter_tag": "sched"})
    rows = client.get("/api/tasks").json()
    assert [row["id"] for row in rows] == ["mine"]


def test_tasks_filtered_by_tag(client) -> None:
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add_all(
            [
                Task(id="tagged", project_id="p1", title="带标签", tags=["Sched"]),
                Task(id="plain", project_id="p1", title="不带标签", tags=[]),
                Task(id="other-tag", project_id="p1", title="别的标签", tags=["other"]),
            ]
        )
        session.commit()

    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": "sched"})
    rows = client.get("/api/tasks").json()
    assert [row["id"] for row in rows] == ["tagged"]


def test_tasks_expose_parent_id(client) -> None:
    """parentId 不能被丢掉：前端只靠它建父子层级。

    两个边界要一起守住：滴答对顶级任务可能给缺省、也可能给空串，
    空串必须归一成 None，否则前端会把顶级任务当成子任务缩进。
    """
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add_all(
            [
                Task(id="parent", project_id="p1", title="父任务", tags=["sched"], raw={}),
                Task(
                    id="child",
                    project_id="p1",
                    title="子任务",
                    tags=["sched"],
                    raw={"parentId": "parent"},
                ),
                Task(
                    id="blank",
                    project_id="p1",
                    title="空串父 id",
                    tags=["sched"],
                    raw={"parentId": ""},
                ),
            ]
        )
        session.commit()

    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": "sched"})
    rows = {row["id"]: row for row in client.get("/api/tasks").json()}
    assert rows["child"]["parent_id"] == "parent"
    assert rows["parent"]["parent_id"] is None
    assert rows["blank"]["parent_id"] is None


def test_sync_requires_list_id(client) -> None:
    resp = client.post("/api/sync")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "not_configured"
