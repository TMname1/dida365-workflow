"""同步测试：单清单 / 全部清单、范围内保留、消失的任务标记为删除。"""

from __future__ import annotations

from datetime import date, timedelta

from app.services import reconcile
from app.services.settings_store import ALL_LISTS


class FakeClient:
    def __init__(self, tasks_by_project, missing=(), closed=()):
        self.tasks_by_project = tasks_by_project
        self.missing = set(missing)
        self.closed = set(closed)
        self.calls: list[str] = []

    def list_projects(self):
        return [
            {"id": pid, "name": pid, "closed": pid in self.closed}
            for pid in self.tasks_by_project
            if pid not in self.missing
        ]

    def get_project(self, project_id):
        return None if project_id in self.missing else {"id": project_id}

    def project_data(self, project_id):
        self.calls.append(project_id)
        return {"tasks": self.tasks_by_project.get(project_id, [])}


LIST_ID = "6b0a6b6bf9253c461373d6e9"


def _later(days: int = 9) -> str:
    return f"{date.today() + timedelta(days=days)}T00:00:00+0800"


def _raw(tid, title="任务", tags=None, due=None, project_id=LIST_ID):
    return {
        "id": tid,
        "projectId": project_id,
        "title": title,
        "tags": tags if tags is not None else ["sched"],
        "status": 0,
        "priority": 3,
        "dueDate": due or _later(),
        "isAllDay": True,
    }


def _configure(client, list_id=LIST_ID, tag="sched") -> None:
    client.patch("/api/settings", json={"list_id": list_id, "filter_tag": tag})


def test_first_sync_imports_only_matching_tag(client) -> None:
    from app.db import session_scope
    from app.models import Task

    _configure(client)
    fake = FakeClient({LIST_ID: [_raw("a"), _raw("b", tags=["other"]), _raw("c", tags=[])]})
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        assert stats["created"] == 1
        assert stats["skipped"] == 2
        assert session.get(Task, "a") is not None
        assert session.get(Task, "b") is None


def test_only_configured_list_is_fetched(client) -> None:
    from app.db import session_scope

    _configure(client)
    fake = FakeClient({LIST_ID: [_raw("a")], "another": [_raw("x")]})
    with session_scope() as session:
        reconcile.sync(session, fake)
    assert fake.calls == [LIST_ID]


def test_empty_tag_reads_everything(client) -> None:
    """标签留空 = 不过滤：不管到期日是什么，清单里的未完成任务全收。"""
    from app.db import session_scope
    from app.models import Task

    _configure(client, tag="")
    fake = FakeClient(
        {
            LIST_ID: [
                _raw("today", due=_later(0)),
                _raw("future", tags=[], due=_later(10)),
                _raw("overdue", due=_later(-2)),
            ]
        }
    )
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        assert stats["created"] == 3
        assert stats["skipped"] == 0
        assert session.get(Task, "future") is not None


def test_tag_filter_ignores_due_date(client) -> None:
    """只看标签、不看日期：今天到期但没标签的也丢掉，未来带标签的照样留下。"""
    from app.db import session_scope
    from app.models import Task

    _configure(client, tag="sched")
    fake = FakeClient(
        {
            LIST_ID: [
                _raw("today-plain", tags=[], due=_later(0)),
                _raw("overdue-tagged", due=_later(-3)),
                _raw("future-plain", tags=[]),
                _raw("future-tagged"),
            ]
        }
    )
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        assert stats["created"] == 2
        assert session.get(Task, "today-plain") is None
        assert session.get(Task, "overdue-tagged") is not None
        assert session.get(Task, "future-plain") is None
        assert session.get(Task, "future-tagged") is not None


def test_second_sync_is_idempotent(client) -> None:
    from app.db import session_scope

    _configure(client)
    fake = FakeClient({LIST_ID: [_raw("a")]})
    with session_scope() as session:
        first = reconcile.sync(session, fake)
        second = reconcile.sync(session, fake)
    assert first["created"] == 1
    assert second["created"] == 0
    assert second["updated"] == 1
    assert second["removed"] == 0


def test_missing_task_marked_gone(client) -> None:
    """project_data 只返回未完成任务，所以"消失"就是没了，直接标记。"""
    from app.db import session_scope
    from app.models import Task

    _configure(client)
    fake = FakeClient({LIST_ID: [_raw("a")]})
    with session_scope() as session:
        reconcile.sync(session, fake)

    fake.tasks_by_project = {LIST_ID: []}
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        task = session.get(Task, "a")
    assert stats["removed"] == 1
    assert task.deleted_at is not None


def test_tag_removed_task_marked_gone(client) -> None:
    from app.db import session_scope
    from app.models import Task

    _configure(client)
    fake = FakeClient({LIST_ID: [_raw("a")]})
    with session_scope() as session:
        reconcile.sync(session, fake)

    fake.tasks_by_project = {LIST_ID: [_raw("a", tags=[])]}
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        task = session.get(Task, "a")
    assert stats["skipped"] == 1
    assert task.deleted_at is not None


def test_sync_requires_list_id(client) -> None:
    import pytest
    from app.db import session_scope
    from app.errors import NotConfigured

    fake = FakeClient({})
    with session_scope() as session, pytest.raises(NotConfigured):
        reconcile.sync(session, fake)


def test_unknown_list_id_raises_not_found(client) -> None:
    """分组/过滤器 ID 不是清单：必须明确报错，不能静默显示"没有待办"。"""
    import pytest
    from app.db import session_scope
    from app.errors import NotFound
    from app.models import Task

    folder_id = "6b0a6b6bf9253c461373d6e9"
    _configure(client, list_id=folder_id)
    fake = FakeClient({}, missing={folder_id})
    with session_scope() as session, pytest.raises(NotFound) as err:
        reconcile.sync(session, fake)
    assert "不是清单 ID" in str(err.value)

    with session_scope() as session:
        assert session.get(Task, "a") is None
    assert fake.calls == []


def test_all_lists_scans_every_project(client) -> None:
    """list_id 为 * 时遍历全部清单，任务各归各自的清单。"""
    from app.db import session_scope
    from app.models import Task

    _configure(client, list_id=ALL_LISTS, tag="sched")
    fake = FakeClient(
        {
            LIST_ID: [_raw("a")],
            "other": [_raw("b", project_id="other")],
        }
    )
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        task_b = session.get(Task, "b")
        assert stats["lists"] == 2
        assert stats["created"] == 2
        assert task_b is not None
        assert task_b.project_id == "other"
    assert sorted(fake.calls) == sorted([LIST_ID, "other"])


def test_all_lists_with_tag_keeps_only_matching(client) -> None:
    """跨清单按标签过滤，正是滴答「过滤器」最接近的替代。"""
    from app.db import session_scope
    from app.models import Task

    _configure(client, list_id=ALL_LISTS, tag="sched")
    fake = FakeClient(
        {
            LIST_ID: [_raw("a"), _raw("no-tag", tags=[])],
            "other": [_raw("c", project_id="other"), _raw("d", tags=["other"])],
        }
    )
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        assert stats["created"] == 2
        assert session.get(Task, "no-tag") is None
        assert session.get(Task, "d") is None


def test_all_lists_skips_archived_projects(client) -> None:
    """已归档（closed）的清单不扫，哪怕里面有今天到期的任务。"""
    from app.db import session_scope
    from app.models import Task

    _configure(client, list_id=ALL_LISTS, tag="sched")
    fake = FakeClient(
        {
            LIST_ID: [_raw("a")],
            "archived": [_raw("stale", project_id="archived", due=_later(0))],
        },
        closed={"archived"},
    )
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        assert stats["lists"] == 1
        assert stats["archived"] == 1
        assert stats["created"] == 1
        assert session.get(Task, "stale") is None
    assert fake.calls == [LIST_ID]


def test_archiving_a_list_removes_its_old_tasks(client) -> None:
    """清单事后被归档：下一次同步要把它的旧任务清掉，而不是留在页面上。"""
    from app.db import session_scope
    from app.models import Task

    _configure(client, list_id=ALL_LISTS, tag="sched")
    fake = FakeClient({LIST_ID: [_raw("a")], "archived": [_raw("stale", project_id="archived")]})
    with session_scope() as session:
        reconcile.sync(session, fake)

    fake.closed = {"archived"}
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        stale = session.get(Task, "stale")
    assert stats["removed"] >= 1
    assert stale.deleted_at is not None


def test_explicit_archived_list_still_reads(client) -> None:
    """手动指定单个清单时，即使它已归档也照读（用户明确要了）。"""
    from app.db import session_scope
    from app.models import Task

    _configure(client, list_id="archived", tag="sched")
    fake = FakeClient({"archived": [_raw("a", project_id="archived")]}, closed={"archived"})
    with session_scope() as session:
        stats = reconcile.sync(session, fake)
        assert stats["created"] == 1
        assert session.get(Task, "a") is not None
