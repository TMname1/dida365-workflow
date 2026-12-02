"""聚焦时读取任务描述：优先问滴答要最新的，问不到退回同步镜像。"""

from __future__ import annotations

from datetime import datetime


def _seed(task_id: str = "t1", content: str | None = None) -> None:
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add(Task(id=task_id, project_id="p1", title="任务", content=content))
        session.commit()


def test_detail_falls_back_to_mirror_without_auth(client) -> None:
    """没授权时（测试环境没有 token）不能报错，退回镜像里的描述。"""
    _seed(content="镜像里的描述")

    resp = client.get("/api/tasks/t1/detail")
    assert resp.status_code == 200
    assert resp.json() == {"id": "t1", "content": "镜像里的描述"}


def test_detail_prefers_latest_from_dida(client, monkeypatch) -> None:
    _seed(content="上次同步的旧描述")

    from app.dida.client import DidaClient

    monkeypatch.setattr(
        DidaClient,
        "get_task",
        lambda self, project_id, task_id: {"id": task_id, "content": "滴答里最新的描述"},
    )

    resp = client.get("/api/tasks/t1/detail")
    assert resp.json()["content"] == "滴答里最新的描述"


def test_detail_returns_none_when_dida_content_cleared(client, monkeypatch) -> None:
    """滴答里把描述清空了，就是"没有描述"，不能把旧镜像再吐出来。"""
    _seed(content="旧描述")

    from app.dida.client import DidaClient

    monkeypatch.setattr(
        DidaClient,
        "get_task",
        lambda self, project_id, task_id: {"id": task_id, "content": ""},
    )

    resp = client.get("/api/tasks/t1/detail")
    assert resp.json()["content"] is None


def test_detail_returns_none_without_content(client) -> None:
    _seed("no-content", content=None)
    assert client.get("/api/tasks/no-content/detail").json() == {
        "id": "no-content",
        "content": None,
    }

    # 只有空白字符也算没写描述
    _seed("blank", content="   \n\t ")
    assert client.get("/api/tasks/blank/detail").json()["content"] is None


def test_detail_unknown_or_deleted_task(client) -> None:
    assert client.get("/api/tasks/nope/detail").status_code == 404

    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        session.add(
            Task(
                id="gone",
                project_id="p1",
                title="已消失",
                content="描述",
                deleted_at=datetime.now(),
            )
        )
        session.commit()

    assert client.get("/api/tasks/gone/detail").status_code == 404
