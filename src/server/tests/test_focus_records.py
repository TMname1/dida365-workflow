"""时间记录接口的用例：全是假客户端，不碰网络。

覆盖四类最容易出错的地方：
1. 「落单」只认 unpaired，成对的/被拦下的都不该出现在列表里；
2. 新建任务的 dueDate 必须是 UTC + `+0000`，且 isAllDay=False；
3. 补配对沿用原任务的标题和描述（迁移备注取「开始」那条的 content）；
4. 滴答把时间存歪了（差 8 小时）必须撤销创建，不能在清单里留错数据。
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest
from app.db import session_scope
from app.dida.dto import parse_dida_datetime
from app.errors import AppError, NotConfigured, NotFound
from app.services import focus_records, settings_store
from app.utils import timeutil

PROJECT = "proj-focus"
PROJECT_NAME = "专注"


def local_at(hour: int, minute: int = 0, *, day_offset: int = 0) -> datetime:
    day = timeutil.local_today() + timedelta(days=day_offset)
    return datetime.combine(day, time(hour, minute), tzinfo=timeutil.tz())


def dida_time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def raw(
    title: str,
    hour: int,
    task_id: str,
    *,
    minute: int = 0,
    day_offset: int = 0,
    content: str = "",
    is_all_day: bool = False,
) -> dict:
    return {
        "id": task_id,
        "projectId": PROJECT,
        "title": title,
        "content": content,
        "dueDate": dida_time(local_at(hour, minute, day_offset=day_offset)),
        "isAllDay": is_all_day,
        "status": 0,
    }


class FakeDida:
    def __init__(
        self,
        raws: list[dict] | None = None,
        *,
        project_exists: bool = True,
        drift_hours: int = 0,
        due_in_create_response: bool = True,
    ) -> None:
        self.raws = list(raws or [])
        self.project_exists = project_exists
        self.drift_hours = drift_hours
        self.due_in_create_response = due_in_create_response
        self.created: list[dict] = []
        self.deleted: list[str] = []
        self.completed: list[str] = []

    def get_project(self, project_id: str) -> dict | None:
        if not self.project_exists:
            return None
        return {"id": project_id, "name": PROJECT_NAME}

    def project_data(self, project_id: str) -> dict:
        return {"tasks": [dict(r) for r in self.raws]}

    def get_task(self, project_id: str, task_id: str) -> dict | None:
        return next((dict(r) for r in self.raws if r["id"] == task_id), None)

    def create_task(self, payload: dict) -> dict:
        self.created.append(payload)
        task_id = f"new{len(self.created)}"
        due = parse_dida_datetime(payload["dueDate"])
        assert due is not None
        due += timedelta(hours=self.drift_hours)
        stored = {
            "id": task_id,
            "projectId": payload["projectId"],
            "title": payload["title"],
            "content": payload.get("content", ""),
            "dueDate": dida_time(due),
            "isAllDay": bool(payload.get("isAllDay", True)),
            "status": 0,
        }
        self.raws.append(stored)
        if not self.due_in_create_response:
            return {"id": task_id}
        return dict(stored)

    def delete_task(self, project_id: str, task_id: str) -> None:
        self.deleted.append(task_id)
        self.raws = [r for r in self.raws if r["id"] != task_id]

    def complete_task(self, project_id: str, task_id: str) -> None:
        self.completed.append(task_id)

    def close(self) -> None:
        pass


@pytest.fixture()
def focus_list(client):
    with session_scope() as session:
        settings_store.update(session, {"focus_list_id": PROJECT})
    return PROJECT


# —— 未配对列表 ——


def test_list_only_returns_unpaired(client, focus_list):
    """3 条同名：前两条成对、第 3 条落单；不同标题的不混进来。"""
    dida = FakeDida(
        [
            raw("写周报", 6, "t1"),
            raw("写周报", 7, "t2"),
            raw("写周报", 8, "t3"),
            raw("看文档", 7, "t4"),
            raw("看文档", 8, "t5"),
        ]
    )

    result = focus_records.list_open_tasks(client=dida)

    assert result["list_id"] == PROJECT
    assert result["list_name"] == PROJECT_NAME
    assert [item["task_id"] for item in result["tasks"]] == ["t3"]
    assert result["min_minutes"] == 1
    assert result["max_minutes"] == 720


def test_list_requires_focus_list(client):
    with pytest.raises(NotConfigured):
        focus_records.list_open_tasks(client=FakeDida([]))


def test_unknown_project_raises_not_found(client, focus_list):
    with pytest.raises(NotFound):
        focus_records.list_open_tasks(client=FakeDida([], project_exists=False))


# —— 新建任务 ——


def test_create_entry_payload(client, focus_list):
    dida = FakeDida()

    created = focus_records.create_entry(
        title="  写方案  ", content=" 第一版 ", due=local_at(10, 0), client=dida
    )

    assert created["task_id"] == "new1"
    payload = dida.created[0]
    assert payload["title"] == "写方案"
    assert payload["content"] == "第一版"
    assert payload["projectId"] == PROJECT
    assert payload["isAllDay"] is False
    assert payload["timeZone"] == "Asia/Shanghai"
    # 本地 10:00 → UTC 02:00，格式与读回来的样本一致
    assert payload["dueDate"] == dida_time(local_at(10, 0))
    assert payload["dueDate"].endswith("+0000")


def test_create_entry_rejects_other_day(client, focus_list):
    dida = FakeDida()
    with pytest.raises(AppError) as exc:
        focus_records.create_entry(title="写方案", due=local_at(9, 0, day_offset=1), client=dida)
    assert exc.value.code == "due_not_today"


def test_create_entry_rejects_blank_title(client, focus_list):
    with pytest.raises(AppError) as exc:
        focus_records.create_entry(title="   ", due=local_at(9, 0), client=FakeDida())
    assert exc.value.code == "empty_title"


def test_create_entry_falls_back_to_get_task(client, focus_list):
    """创建响应里没有 dueDate 时，回读一次仍能确认时间。"""
    dida = FakeDida(due_in_create_response=False)

    focus_records.create_entry(title="写方案", due=local_at(10, 30), client=dida)

    assert dida.created[0]["dueDate"] == dida_time(local_at(10, 30))


def test_create_entry_rolls_back_on_timezone_drift(client, focus_list):
    """滴答把 10:00 存成 18:00（差 8 小时）时：撤销创建并报错。"""
    dida = FakeDida(drift_hours=8)

    with pytest.raises(AppError) as exc:
        focus_records.create_entry(title="写方案", due=local_at(10, 0), client=dida)

    assert exc.value.code == "dida_due_mismatch"
    assert dida.deleted == ["new1"]
    assert dida.raws == []


# —— 补配对 ——


def test_pair_entry_copies_title_and_content(client, focus_list):
    dida = FakeDida([raw("写周报", 8, "t1", content="整理进展")])

    result = focus_records.pair_entry(task_id="t1", due=local_at(8, 45), client=dida)

    assert result["title"] == "写周报"
    assert result["minutes"] == 45
    assert result["start_at"] == local_at(8, 0)
    assert result["end_at"] == local_at(8, 45)
    assert result["will_wait"] is False

    payload = dida.created[0]
    assert payload["title"] == "写周报"
    assert payload["content"] == "整理进展"
    assert payload["dueDate"] == dida_time(local_at(8, 45))


def test_pair_entry_can_add_earlier_task(client, focus_list):
    """组内只有一条时，补一条更早的当作「开始」也允许。"""
    dida = FakeDida([raw("写周报", 8, "t1")])

    result = focus_records.pair_entry(task_id="t1", due=local_at(7, 30), client=dida)

    assert result["start_at"] == local_at(7, 30)
    assert result["end_at"] == local_at(8, 0)
    assert result["minutes"] == 30


def test_pair_entry_rejects_same_time(client, focus_list):
    dida = FakeDida([raw("写周报", 8, "t1")])
    with pytest.raises(AppError) as exc:
        focus_records.pair_entry(task_id="t1", due=local_at(8, 0), client=dida)
    assert exc.value.code == "same_time"


def test_pair_entry_rejects_too_long(client, focus_list):
    dida = FakeDida([raw("写周报", 8, "t1")])
    with pytest.raises(AppError) as exc:
        focus_records.pair_entry(task_id="t1", due=local_at(21, 0), client=dida)
    assert exc.value.code == "too_long"


def test_pair_entry_rejects_would_reorder(client, focus_list):
    """同名已有多条时，补更早的会打乱已有配对。"""
    dida = FakeDida([raw("写周报", 6, "t1"), raw("写周报", 7, "t2"), raw("写周报", 8, "t3")])

    with pytest.raises(AppError) as exc:
        focus_records.pair_entry(task_id="t3", due=local_at(5, 0), client=dida)

    assert exc.value.code == "would_reorder"
    assert dida.created == []


def test_pair_entry_rejects_all_day_task(client, focus_list):
    dida = FakeDida([raw("写周报", 8, "t1", is_all_day=True)])

    with pytest.raises(AppError) as exc:
        focus_records.pair_entry(task_id="t1", due=local_at(9, 0), client=dida)

    assert exc.value.code == "all_day"
    assert dida.created == []


def test_pair_entry_rejects_task_not_lone(client, focus_list):
    """已经成对的任务不在「未配对」列表里，不能对它补配对。"""
    dida = FakeDida([raw("写周报", 6, "t1"), raw("写周报", 7, "t2")])

    with pytest.raises(NotFound):
        focus_records.pair_entry(task_id="t1", due=local_at(8, 0), client=dida)


def test_pair_entry_marks_will_wait_for_future_end(client, focus_list):
    """今天晚些时候才结束：能建，但要等时间过去（下一轮）才会合并。"""
    dida = FakeDida([raw("写周报", 8, "t1")])

    result = focus_records.pair_entry(task_id="t1", due=local_at(9, 30), client=dida)

    assert result["will_wait"] is True
