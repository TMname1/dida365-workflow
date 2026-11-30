"""对账测试：用假客户端覆盖"完成 / 删除 / 去标签"三类消失。"""

from __future__ import annotations

from app.services import reconcile


class FakeClient:
    def __init__(self, projects, tasks_by_project, single=None):
        self.projects = projects
        self.tasks_by_project = tasks_by_project
        self.single = single or {}
        self.lookups: list[str] = []

    def list_projects(self):
        return self.projects

    def project_data(self, project_id):
        return {"tasks": self.tasks_by_project.get(project_id, [])}

    def get_task(self, project_id, task_id):
        self.lookups.append(task_id)
        return self.single.get(task_id)


PROJECTS = [
    {"id": "p1", "name": "工作", "kind": "TASK"},
    {"id": "pp", "name": "⏱ 今日计划", "kind": "TASK"},
]


def _raw(tid, title="任务", tags=None, status=0):
    return {
        "id": tid,
        "projectId": "p1",
        "title": title,
        "tags": tags if tags is not None else ["sched"],
        "status": status,
        "priority": 3,
        "dueDate": "2026-12-15T00:00:00+0800",
        "isAllDay": True,
    }


def test_first_sync_imports_only_tagged(client) -> None:
    from app.db import session_scope
    from app.models import Task

    fake = FakeClient(PROJECTS, {"p1": [_raw("a"), _raw("b", tags=["other"])]})
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        assert stats["created"] == 1
        assert stats["untagged"] == 1
        assert session.get(Task, "a") is not None
        assert session.get(Task, "b") is None


def test_second_sync_is_idempotent(client) -> None:
    from app.db import session_scope

    fake = FakeClient(PROJECTS, {"p1": [_raw("a")]})
    with session_scope() as session:
        first = reconcile.sync(session, fake)
        second = reconcile.sync(session, fake)
    assert first["created"] == 1
    assert second["created"] == 0
    assert second["updated"] == 1


def test_completed_task_detected_by_single_lookup(client) -> None:
    from app.db import session_scope
    from app.models import Task

    fake = FakeClient(PROJECTS, {"p1": [_raw("a")]})
    with session_scope() as session:
        reconcile.sync(session, fake)

    fake.tasks_by_project = {"p1": []}
    fake.single = {"a": _raw("a", status=2)}
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        task = session.get(Task, "a")
    assert stats["completed"] == 1
    assert task.status == 2
    assert task.progress == 100


def test_deleted_task_marked_deleted(client) -> None:
    from app.db import session_scope
    from app.models import Task

    fake = FakeClient(PROJECTS, {"p1": [_raw("a")]})
    with session_scope() as session:
        reconcile.sync(session, fake)

    fake.tasks_by_project = {"p1": []}
    fake.single = {"a": None}
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        task = session.get(Task, "a")
    assert stats["deleted"] == 1
    assert task.deleted_at is not None


def test_tag_removed_excludes_from_schedule(client) -> None:
    from app.db import session_scope
    from app.models import Task

    fake = FakeClient(PROJECTS, {"p1": [_raw("a")]})
    with session_scope() as session:
        reconcile.sync(session, fake)

    fake.tasks_by_project = {"p1": []}
    fake.single = {"a": _raw("a", tags=[])}
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        task = session.get(Task, "a")
    assert stats["untagged"] >= 1
    assert task.in_schedule is False
    assert task.excluded_reason == "no_tag"


def test_plan_list_project_not_scheduled(client) -> None:
    from app.db import session_scope
    from app.models import DidaProject

    fake = FakeClient(PROJECTS, {"p1": [_raw("a")], "pp": [_raw("plan-item", tags=["sched"])]})
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        plan_project = session.get(DidaProject, "pp")
    assert plan_project.is_plan_list is True
    assert stats["created"] == 1  # 计划清单里的任务不被导入
