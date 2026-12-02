"""迁移流程的编排用例：全是假客户端，不碰网络。

重点覆盖四条最容易出错的地方：
1. 写专注记录成功之后才完成任务，任一步失败都不动任务；
2. 只完成了一半之后重跑，只补标记完成、不重复写记录；
3. 完成任务接口返回 404 要当成功（本来就不在了 = 目标达成）；
4. 专注记录关联「开始」那条任务，备注取它的描述。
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
PROJECT_NAME = "专注"


# —— 造数据 ——


def local_at(hour: int, minute: int = 0, *, day_offset: int = 0) -> datetime:
    day = timeutil.local_today() + timedelta(days=day_offset)
    return datetime.combine(day, time(hour, minute), tzinfo=timeutil.tz())


def dida_time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def raw(
    title: str,
    due: datetime,
    task_id: str,
    *,
    project: str = PROJECT,
    content: str = "",
) -> dict:
    return {
        "id": task_id,
        "projectId": project,
        "title": title,
        "content": content,
        "dueDate": dida_time(due),
        "isAllDay": False,
        "status": 0,
    }


# —— 假客户端 ——


class FakeDida:
    def __init__(self, raws: list[dict], *, project_exists: bool = True) -> None:
        self.raws = list(raws)
        self.project_exists = project_exists
        self.completed: list[str] = []
        self.complete_errors: dict[str, object] = {}
        self.data_calls = 0

    def get_project(self, project_id: str) -> dict | None:
        if not self.project_exists:
            return None
        return {"id": project_id, "name": PROJECT_NAME}

    def project_data(self, project_id: str) -> dict:
        self.data_calls += 1
        return {"tasks": list(self.raws)}

    def complete_task(self, project_id: str, task_id: str) -> None:
        error = self.complete_errors.get(task_id)
        if isinstance(error, Exception):
            raise error
        if error is not None:  # 字符串 = 用滴答那种错误体模拟
            raise DidaError("完成任务失败", details={"body": str(error)})
        self.completed.append(task_id)
        # 完成的任务不会再出现在 project_data 里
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
        silent_drop: bool = False,
    ) -> None:
        self.adds: list[dict] = []
        self.add_error = add_error
        self.id2error = id2error
        self.existing = set(existing)
        # 模拟"服务端 200 + id2etag，但记录根本没生效"
        self.silent_drop = silent_drop

    def add_pomodoro(self, record: dict) -> dict:
        if self.add_error is not None:
            raise self.add_error
        self.adds.append(record)
        if self.id2error:
            return {"id2error": {record["id"]: self.id2error}}
        if not self.silent_drop:
            self.existing.add(record["id"])
        return {"id2etag": {record["id"]: "etag"}}

    def exists(self, focus_id: str, *, max_pages: int = 5) -> bool:
        return focus_id in self.existing

    def delete_pomodoro(self, focus_id: str) -> None:
        self.existing.discard(focus_id)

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
        raw("写周报", local_at(8, 0), "t1", content="整理本周进展"),
        raw("写周报", local_at(8, 30), "t2"),
    ]


# —— 正常路径 ——


def test_happy_path_writes_record_then_completes(client, focus_list):
    with session_scope() as session:
        session.add(Task(id="t1", project_id=PROJECT, title="写周报"))
        session.add(Task(id="t2", project_id=PROJECT, title="写周报"))

    dida = FakeDida(two_tasks())
    web = FakeWeb()

    result = focus.run_focus_migration(client=dida, web=web)

    assert result["status"] == "ok"
    assert result["stats"]["recorded"] == 1
    assert result["stats"]["completed"] == 2
    assert dida.completed == ["t1", "t2"]

    record = web.adds[0]
    # 发出去的是 type=1（正计时）；服务端会改写成 0，这里只断言"我们请求了什么"
    assert record["type"] == 1
    assert record["status"] == 1
    assert record["pauseDuration"] == 0
    # 备注 = 「开始」那条任务的描述，不是标题
    assert record["note"] == "整理本周进展"
    assert record["startTime"] == dida_time(local_at(8, 0))
    assert record["endTime"] == dida_time(local_at(8, 30))

    # 关联「开始」那条任务；**任务项起止必须等于记录起止**，
    # 否则 App 详情面板按任务那一段算时长，会显示 0m（列表和统计仍是 30m）
    linked = record["tasks"][0]
    assert linked["taskId"] == "t1"
    assert linked["title"] == "写周报"
    assert linked["projectName"] == PROJECT_NAME
    assert linked["startTime"] == record["startTime"]
    assert linked["endTime"] == record["endTime"]

    with session_scope() as session:
        row = session.scalar(select(FocusMigration))
        assert row.state == "done"
        assert row.start_task_id == "t1"
        # 本地镜像跟着标完成：读侧按 status==0 过滤，列表里不会再出现
        for task_id in ("t1", "t2"):
            task = session.get(Task, task_id)
            assert task.status == 2
            assert task.completed_at is not None
            assert task.deleted_at is None
        log = session.scalar(select(SyncLog).where(SyncLog.trigger == "focus-manual"))
        assert log.status == "ok"


def test_note_falls_back_to_empty_when_no_content(client, focus_list):
    """任务没有描述时 note 留空 —— 不拿标题顶替，标题已经在关联任务里了。"""
    dida = FakeDida(
        [
            raw("无描述", local_at(8, 0), "t1"),
            raw("无描述", local_at(8, 30), "t2"),
        ]
    )
    web = FakeWeb()

    focus.run_focus_migration(client=dida, web=web)

    assert web.adds[0]["note"] == ""


def test_unpaired_task_is_kept(client, focus_list):
    dida = FakeDida([raw("只剩一条", local_at(8, 0), "lonely")])
    web = FakeWeb()

    result = focus.run_focus_migration(client=dida, web=web)

    assert web.adds == []
    assert dida.completed == []
    assert result["stats"]["skipped"] == 1


# —— 写记录失败：绝不动任务 ——


def test_add_error_keeps_tasks(client, focus_list):
    dida = FakeDida(two_tasks())
    web = FakeWeb(add_error=DidaError("网络抖动"))

    result = focus.run_focus_migration(client=dida, web=web)

    assert result["stats"]["failed"] == 1
    assert dida.completed == []
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)).state == "failed"


def test_id2error_keeps_tasks(client, focus_list):
    dida = FakeDida(two_tasks())
    web = FakeWeb(id2error="duplicate_id")

    result = focus.run_focus_migration(client=dida, web=web)

    assert result["stats"]["failed"] == 1
    assert dida.completed == []


def test_invalid_cookie_aborts_run(client, focus_list):
    dida = FakeDida(two_tasks())
    web = FakeWeb(add_error=WebAuthError())

    with pytest.raises(WebAuthError):
        focus.run_focus_migration(client=dida, web=web)

    assert dida.completed == []
    with session_scope() as session:
        log = session.scalar(select(SyncLog).where(SyncLog.trigger == "focus-manual"))
        assert log.status == "error"
        assert "WebAuthError" in log.error


def test_silently_dropped_record_keeps_tasks(client, focus_list):
    """服务端 200 + etag 但记录没生效（真实踩过的坑）：回读确认失败就不许完成任务。"""
    dida = FakeDida(two_tasks())
    web = FakeWeb(silent_drop=True)

    result = focus.run_focus_migration(client=dida, web=web)

    assert result["stats"]["failed"] == 1
    assert result["stats"]["completed"] == 0
    assert dida.completed == []
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)).state == "failed"


# —— 只完成一半：只补标记，不重复写 ——


def test_partial_complete_resumes_without_duplicate_record(client, focus_list):
    dida = FakeDida(two_tasks())
    dida.complete_errors = {"t2": "server_error"}
    web = FakeWeb()

    first = focus.run_focus_migration(client=dida, web=web)
    assert first["stats"]["failed"] == 1
    assert len(web.adds) == 1
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)).state == "recorded"

    # 剩下那条已经让配对凑不齐了，靠 _resume_recorded 收尾
    dida.complete_errors = {}
    second = focus.run_focus_migration(client=dida, web=web)

    assert len(web.adds) == 1  # 没有重复写专注记录
    assert "t2" in dida.completed
    with session_scope() as session:
        assert session.scalar(select(FocusMigration)).state == "done"
    assert second["status"] == "ok"


def test_complete_404_counts_as_success(client, focus_list):
    """任务已经在滴答里被手动完成了：再标一次失败，但目标已达成，按成功算。"""
    dida = FakeDida(two_tasks())
    dida.complete_errors = {"t2": "resource_not_found"}

    result = focus.run_focus_migration(client=dida, web=FakeWeb())

    assert result["stats"]["completed"] == 1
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
