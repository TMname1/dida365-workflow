"""迁移流程的编排用例：全是假客户端，不碰网络。

重点覆盖三条最容易出错的地方：
1. 写专注记录成功之后才删任务，任一步失败都不删；
2. 删了一半之后重跑，只补删、不重复写记录；
3. 任务删除接口返回 404 要当成功（本来就没了 = 目标达成）。
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest
from app.db import session_scope
from app.dida.web_client import WebAuthError
from app.errors import DidaError, NotConfigured, NotFound
from app.models import FocusMigration, SyncLog, Task
from app.services import focus, settings_store
from app.utils import timeutil
from sqlalchemy import select

PROJECT = "proj-focus"


# —— 造数据 ——


def local_at(hour: int, minute: int = 0, *, day_offset: int = 0) -> datetime:
    day = timeutil.local_today() + timedelta(days=day_offset)
    return datetime.combine(day, time(hour, minute), tzinfo=timeutil.tz())


def dida_time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def raw(title: str, due: datetime, task_id: str, *, project: str = PROJECT) -> dict:
    return {
        "id": task_id,
        "projectId": project,
        "title": title,
        "dueDate": dida_time(due),
        "isAllDay": False,
        "status": 0,
    }


# —— 假客户端 ——


class FakeDida:
    def __init__(self, raws: list[dict], *, project_exists: bool = True) -> None:
        self.raws = list(raws)
        self.project_exists = project_exists
        self.deleted: list[str] = []
        self.delete_errors: dict[str, object] = {}
        self.data_calls = 0

    def get_project(self, project_id: str) -> dict | None:
        return {"id": project_id} if self.project_exists else None

    def project_data(self, project_id: str) -> dict:
        self.data_calls += 1
        return {"tasks": list(self.raws)}

    def delete_task(self, project_id: str, task_id: str) -> None:
        error = self.delete_errors.get(task_id)
        if isinstance(error, Exception):
            raise error
        if error is not None:  # 字符串 = 用滴答那种错误体模拟
            raise DidaError("删除失败", details={"body": str(error)})
        self.deleted.append(task_id)
        self.raws = [r for r in self.raws if r["id"] != task_id]

    def close(self) -> None:  # 供 _client_scope 在工厂模式下收尾
        pass


class FakeWeb:
    def __init__(
        self,
        *,
        add_error: Exception | None = None,
        id2error: str | None = None,
        existing: tuple[str, ...] = (),
    ) -> None:
        self.adds: list[dict] = []
        self.add_error = add_error
        self.id2error = id2error
        self.existing = set(existing)

    def add_pomodoro(self, record: dict) -> dict:
        if self.add_error is not None:
            raise self.add_error
        self.adds.append(record)
        if self.id2error:
            return {"id2error": {record["id"]: self.id2error}}
        return {"id2etag": {record["id"]: "etag"}}

    def exists(self, focus_id: str, *, max_pages: int = 5) -> bool:
        return focus_id in self.existing

    def close(self) -> None:
        pass


@pytest.fixture()
def focus_list(client):
    """初始化数据库并配好专注清单。"""
    with session_scope() as session:
        settings_store.update(session, {"focus_list_id": PROJECT})
    return PROJECT


def two_tasks() -> list[dict]:
    return [
        raw("写周报", local_at(8, 0), "t1"),
        raw("写周报", local_at(8, 30), "t2"),
    ]


# —— 正常路径 ——


def test_happy_path_writes_record_then_deletes(client, focus_list):
    with session_scope() as session:
        session.add(Task(id="t1", project_id=PROJECT, title="写周报"))
        session.add(Task(id="t2", project_id=PROJECT, title="写周报"))

    dida = FakeDida(two_tasks())
    web = FakeWeb()

    result = focus.run_focus_migration(client=dida, web=web)

    assert result["status"] == "ok"
    assert result["stats"]["recorded"] == 1
    assert result["stats"]["deleted"] == 2
    assert dida.deleted == ["t1", "t2"]

    record = web.adds[0]
    assert record["status"] == 1
    assert record["pauseDuration"] == 0
    assert record["note"] == "写周报"
    assert record["startTime"] == dida_time(local_at(8, 0))
    assert record["endTime"] == dida_time(local_at(8, 30))
    # 任务马上要被删，记录里不能挂 taskId
    assert "taskId" not in record["tasks"][0]

    with session_scope() as session:
        row = session.scalar(select(FocusMigration))
        assert row.state == "done"
        assert row.start_task_id == "t1"
        # 本地镜像同步刷新，否则列表里还会看到已删任务
        assert session.get(Task, "t1").deleted_at is not None
        log = session.scalar(select(SyncLog).where(SyncLog.trigger == "focus-manual"))
        assert log.status == "ok"


def test_unpaired_task_is_kept(client, focus_list):
    dida = FakeDida([raw("只剩一条", local_at(8, 0), "lonely")])
    web = FakeWeb()

    result = focus.run_focus_migration(client=dida, web=web)

    assert web.adds == []
    assert dida.deleted == []
    assert result["stats"]["skipped"] == 1


# —— 写记录失败：绝不删任务 ——


def test_add_error_keeps_tasks(client, focus_list):
    dida = FakeDida(two_tasks())
    web = FakeWeb(add_error=DidaError("网络抖动"))

    result = focus.run_focus_migration(client=dida, web=web)

    assert result["stats"]["failed"] == 1
    assert dida.deleted == []
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)).state == "failed"


def test_id2error_keeps_tasks(client, focus_list):
    dida = FakeDida(two_tasks())
    web = FakeWeb(id2error="duplicate_id")

    result = focus.run_focus_migration(client=dida, web=web)

    assert result["stats"]["failed"] == 1
    assert dida.deleted == []


def test_invalid_cookie_aborts_run(client, focus_list):
    dida = FakeDida(two_tasks())
    web = FakeWeb(add_error=WebAuthError())

    with pytest.raises(WebAuthError):
        focus.run_focus_migration(client=dida, web=web)

    assert dida.deleted == []
    with session_scope() as session:
        log = session.scalar(select(SyncLog).where(SyncLog.trigger == "focus-manual"))
        assert log.status == "error"
        assert "WebAuthError" in log.error


# —— 删了一半：只补删，不重复写 ——


def test_partial_delete_resumes_without_duplicate_record(client, focus_list):
    dida = FakeDida(two_tasks())
    dida.delete_errors = {"t2": "server_error"}
    web = FakeWeb()

    first = focus.run_focus_migration(client=dida, web=web)
    assert first["stats"]["failed"] == 1
    assert len(web.adds) == 1
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)).state == "recorded"

    # 删失败的那条已经让配对凑不齐了，靠 _resume_recorded 收尾
    dida.delete_errors = {}
    second = focus.run_focus_migration(client=dida, web=web)

    assert len(web.adds) == 1  # 没有重复写专注记录
    assert "t2" in dida.deleted
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)).state == "done"
    assert second["status"] == "ok"


def test_delete_404_counts_as_success(client, focus_list):
    dida = FakeDida(two_tasks())
    dida.delete_errors = {"t2": "resource_not_found"}

    result = focus.run_focus_migration(client=dida, web=FakeWeb())

    assert result["stats"]["deleted"] == 1
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)).state == "done"


def test_already_done_pair_is_skipped(client, focus_list):
    dida = FakeDida(two_tasks())
    web = FakeWeb()
    focus.run_focus_migration(client=dida, web=web)

    # 模拟"任务还在清单里但台账已完成"（例如用户在滴答里恢复了任务）
    dida.raws = two_tasks()
    second = focus.run_focus_migration(client=dida, web=web)

    assert len(web.adds) == 1
    assert second["stats"]["recorded"] == 0


# —— 前置校验 ——


def test_missing_focus_list_raises_not_configured(client):
    with pytest.raises(NotConfigured):
        focus.run_focus_migration(client=FakeDida([]), web=FakeWeb())


def test_non_project_id_is_rejected(client, focus_list):
    dida = FakeDida([], project_exists=False)

    with pytest.raises(NotFound):
        focus.run_focus_migration(client=dida, web=FakeWeb())

    assert dida.data_calls == 0


def test_concurrent_run_is_rejected(client, focus_list, monkeypatch):
    assert focus._LOCK.acquire(blocking=False)
    try:
        result = focus.run_focus_migration(client=FakeDida([]), web=FakeWeb())
    finally:
        focus._LOCK.release()

    assert result["status"] == "running"


# —— 预览 ——


def test_preview_writes_nothing(client, focus_list):
    dida = FakeDida(two_tasks())

    preview = focus.preview_focus_migration(client=dida)

    assert len(preview["pairs"]) == 1
    assert preview["pairs"][0]["minutes"] == 30
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)) is None
        assert session.scalar(select(SyncLog)) is None


# —— 接口层 ——


def test_settings_roundtrip_focus_list(client):
    resp = client.patch("/api/settings", json={"focus_list_id": "abc"})
    assert resp.status_code == 200
    assert resp.json()["focus_list_id"] == "abc"
    assert client.get("/api/settings").json()["focus_list_id"] == "abc"


def test_focus_status_never_ran(client):
    body = client.get("/api/focus/status").json()
    assert body["status"] == "never"
    assert body["web_token_ready"] is False


def test_sync_status_ignores_focus_logs(client):
    with session_scope() as session:
        session.add(SyncLog(trigger="manual", status="ok"))
        session.add(SyncLog(trigger="focus-cron", status="error", error="boom"))

    body = client.get("/api/sync/status").json()

    assert body["trigger"] == "manual"


def test_preview_endpoint_uses_dida_client(client, focus_list, monkeypatch):
    monkeypatch.setattr(focus, "DidaClient", lambda: FakeDida(two_tasks()))

    resp = client.post("/api/focus/preview")

    assert resp.status_code == 200
    assert resp.json()["pairs"][0]["title"] == "写周报"


def test_preview_endpoint_requires_list(client):
    resp = client.post("/api/focus/preview")

    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "not_configured"
