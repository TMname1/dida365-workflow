"""无日期任务的拖动排序：task_order 表 + PUT /tasks/order。"""

from __future__ import annotations

from datetime import date, timedelta


def seed(*tasks) -> None:  # noqa: ANN002 - 测试辅助，参数就是 Task 对象
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add_all([Task(project_id="p1", **task) for task in tasks])
        session.commit()


def ids_of(client) -> list[str]:
    return [row["id"] for row in client.get("/api/tasks").json()]


def test_undated_keeps_default_order_before_any_drag(client) -> None:
    """没拖过 = 没有 position，仍按优先级降序、标题升序排。"""
    seed(
        {"id": "b", "title": "Beta", "priority": 0},
        {"id": "a", "title": "Alpha", "priority": 0},
        {"id": "high", "title": "Zulu", "priority": 5},
    )
    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": ""})

    assert ids_of(client) == ["high", "a", "b"]
    assert [row["sort_order"] for row in client.get("/api/tasks").json()] == [None, None, None]


def test_order_is_saved_and_returned(client) -> None:
    seed(
        {"id": "a", "title": "A"},
        {"id": "b", "title": "B"},
        {"id": "c", "title": "C"},
    )
    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": ""})

    resp = client.put("/api/tasks/order", json={"ids": ["c", "a", "b"]})
    assert resp.status_code == 200
    assert resp.json() == {"ids": ["c", "a", "b"]}

    rows = client.get("/api/tasks").json()
    assert [row["id"] for row in rows] == ["c", "a", "b"]
    assert [row["sort_order"] for row in rows] == [0, 1, 2]

    # 再拖一次，覆盖旧值而不是追加
    resp = client.put("/api/tasks/order", json={"ids": ["b", "c", "a"]})
    assert resp.status_code == 200
    assert ids_of(client) == ["b", "c", "a"]


def test_new_task_shows_up_on_top_of_the_dragged_block(client) -> None:
    """拖过的按 position 排；新同步进来（没有 position）的占最前。"""
    seed({"id": "a", "title": "A"}, {"id": "b", "title": "B"})
    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": ""})
    client.put("/api/tasks/order", json={"ids": ["b", "a"]})

    seed({"id": "fresh", "title": "Zzz 新任务"})
    assert ids_of(client) == ["fresh", "b", "a"]


def test_dated_tasks_ignore_order(client) -> None:
    """有到期日的照旧按到期时间排，无日期的排在最后并按手动顺序。"""
    today = date.today()
    seed(
        {"id": "later", "title": "后天", "due_date": today + timedelta(days=2)},
        {"id": "today", "title": "今天", "due_date": today},
        {"id": "x", "title": "X"},
        {"id": "y", "title": "Y"},
    )
    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": ""})

    client.put("/api/tasks/order", json={"ids": ["y", "x"]})
    assert ids_of(client) == ["today", "later", "y", "x"]


def test_dated_task_rejected(client) -> None:
    today = date.today()
    seed({"id": "no-due", "title": "无日期"}, {"id": "dated", "title": "有日期", "due_date": today})
    client.patch("/api/settings", json={"list_id": "p1", "filter_tag": ""})

    resp = client.put("/api/tasks/order", json={"ids": ["no-due", "dated"]})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "not_undated"
    # 整批不落地，避免出现"一半新顺序一半旧顺序"
    assert ids_of(client) == ["dated", "no-due"]


def test_unknown_task_rejected(client) -> None:
    resp = client.put("/api/tasks/order", json={"ids": ["ghost"]})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


def test_empty_ids_is_noop(client) -> None:
    seed({"id": "a", "title": "A"})
    resp = client.put("/api/tasks/order", json={"ids": []})
    assert resp.status_code == 200
    assert resp.json() == {"ids": []}
    assert ids_of(client) == ["a"]
