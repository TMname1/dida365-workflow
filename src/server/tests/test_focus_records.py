"""时间记录接口的用例：全是假客户端，不碰网络。

覆盖五类最容易出错的地方：
1. 「还没配成对」= 本轮拿不到有效配对的任务，昨天/前天遗留的也要出现；
2. 新建任务的 dueDate 必须是 UTC + `+0000`，且 isAllDay=False；日期不限；
3. 补配对沿用原任务的标题和描述（迁移备注取「开始」那条的 content），历史时间也能补；
4. 滴答把时间存歪了（差 8 小时）必须撤销创建，不能在清单里留错数据；
5. 补更早的任务不能打乱组内已有的配对顺序。

时间一律相对「现在」构造：写死"今天 6 点"会让用例在凌晨跑不过。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from app.db import session_scope
from app.dida.dto import parse_dida_datetime
from app.errors import AppError, NotConfigured, NotFound
from app.services import focus_records, settings_store
from app.utils import timeutil

PROJECT = "proj-focus"
PROJECT_NAME = "专注"


def at(minutes: int) -> datetime:
    """相对「现在」偏移若干分钟：负数=过去，正数=未来。

    必须调用时取值：conftest 的 fixed_clock 会在用例里把 local_now 固定到当天
    09:00，模块导入时算好的基准会与它差一整天。
    """
    now = timeutil.local_now().replace(second=0, microsecond=0)
    return now + timedelta(minutes=minutes)


def dida_time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def raw(
    title: str,
    due: datetime,
    task_id: str,
    *,
    content: str = "",
    is_all_day: bool = False,
) -> dict:
    return {
        "id": task_id,
        "projectId": PROJECT,
        "title": title,
        "content": content,
        "dueDate": dida_time(due),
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


# —— 还没配成对的任务 ——


def test_list_only_returns_unpaired(client, focus_list):
    """3 条同名（都在过去）：前两条成对、第 3 条落单；不同标题的不混进来。"""
    dida = FakeDida(
        [
            raw("写周报", at(-180), "t1"),
            raw("写周报", at(-120), "t2"),
            raw("写周报", at(-60), "t3"),
            raw("看文档", at(-90), "t4"),
            raw("看文档", at(-40), "t5"),
        ]
    )

    result = focus_records.list_open_tasks(client=dida)

    assert result["list_id"] == PROJECT
    assert result["list_name"] == PROJECT_NAME
    assert [item["task_id"] for item in result["tasks"]] == ["t3"]
    assert result["tasks"][0]["reason"] == "unpaired"
    # 已配好、只等下一轮合并的两组：不列出来用户就看不到这类任务
    assert [pair["title"] for pair in result["pairs"]] == ["写周报", "看文档"]
    assert result["min_minutes"] == 1
    assert result["max_minutes"] == 720


def test_list_includes_stale_task_blocked_by_future(client, focus_list):
    """昨天的任务和一条未来的同名任务被排成一对：整对因「还没到时间」被拦下。

    旧逻辑只认 unpaired，两条都不会出现在列表里 —— 昨天那条就彻底消失了。
    """
    dida = FakeDida(
        [
            raw("写周报", at(-24 * 60), "old"),
            raw("写周报", at(180), "new"),
        ]
    )

    result = focus_records.list_open_tasks(client=dida)

    assert [item["task_id"] for item in result["tasks"]] == ["old", "new"]
    assert {item["reason"] for item in result["tasks"]} == {"future"}


def test_list_includes_expired_pair_that_is_too_long(client, focus_list):
    """间隔超过上限、没能合并的一对，两条都要能看到，否则只能去滴答里翻。"""
    dida = FakeDida(
        [
            raw("写周报", at(-19 * 60), "t1"),
            raw("写周报", at(-60), "t2"),
        ]
    )

    result = focus_records.list_open_tasks(client=dida)

    assert [item["task_id"] for item in result["tasks"]] == ["t1", "t2"]
    assert {item["reason"] for item in result["tasks"]} == {"too_long"}


def test_list_returns_stale_pair_waiting_for_merge(client, focus_list):
    """昨天成对、但 00:00 那轮还没跑：任务还挂在清单里，必须能在页面上看到。"""
    dida = FakeDida(
        [
            raw("写周报", at(-24 * 60), "t1"),
            raw("写周报", at(-24 * 60 + 60), "t2"),
        ]
    )

    result = focus_records.list_open_tasks(client=dida)

    assert result["tasks"] == []
    assert len(result["pairs"]) == 1
    assert result["pairs"][0]["minutes"] == 60
    assert result["pairs"][0]["start_at"] == at(-24 * 60)


def test_list_skips_task_without_due(client, focus_list):
    """没有到期时间的任务无法定序，也不该出现在可补配对的列表里。"""
    raws = [
        {"id": "t0", "projectId": PROJECT, "title": "没时间", "content": "", "isAllDay": True},
        raw("写周报", at(-60), "t1"),
    ]

    result = focus_records.list_open_tasks(client=FakeDida(raws))

    assert [item["task_id"] for item in result["tasks"]] == ["t1"]


def test_list_requires_focus_list(client):
    with pytest.raises(NotConfigured):
        focus_records.list_open_tasks(client=FakeDida([]))


def test_unknown_project_raises_not_found(client, focus_list):
    with pytest.raises(NotFound):
        focus_records.list_open_tasks(client=FakeDida([], project_exists=False))


# —— 新建任务 ——


def test_create_entry_payload(client, focus_list):
    dida = FakeDida()
    due = at(-10)

    created = focus_records.create_entry(
        title="  写方案  ", content=" 第一版 ", due=due, client=dida
    )

    assert created["task_id"] == "new1"
    payload = dida.created[0]
    assert payload["title"] == "写方案"
    assert payload["content"] == "第一版"
    assert payload["projectId"] == PROJECT
    assert payload["isAllDay"] is False
    assert payload["timeZone"] == "Asia/Shanghai"
    assert payload["dueDate"] == dida_time(due)
    assert payload["dueDate"].endswith("+0000")


def test_create_entry_accepts_other_day(client, focus_list):
    """日期不限：昨天的、前天的都能建，否则跨天遗留的任务没法补救。"""
    dida = FakeDida()

    focus_records.create_entry(title="写方案", due=at(-24 * 60 - 30), client=dida)
    focus_records.create_entry(title="写方案", due=at(24 * 60), client=dida)

    assert len(dida.created) == 2


def test_create_entry_rejects_blank_title(client, focus_list):
    with pytest.raises(AppError) as exc:
        focus_records.create_entry(title="   ", due=at(0), client=FakeDida())
    assert exc.value.code == "empty_title"


def test_create_entry_falls_back_to_get_task(client, focus_list):
    """创建响应里没有 dueDate 时，回读一次仍能确认时间。"""
    dida = FakeDida(due_in_create_response=False)
    due = at(-5)

    focus_records.create_entry(title="写方案", due=due, client=dida)

    assert dida.created[0]["dueDate"] == dida_time(due)


def test_create_entry_rolls_back_on_timezone_drift(client, focus_list):
    """滴答把时间存成晚 8 小时时：撤销创建并报错。"""
    dida = FakeDida(drift_hours=8)

    with pytest.raises(AppError) as exc:
        focus_records.create_entry(title="写方案", due=at(-10), client=dida)

    assert exc.value.code == "dida_due_mismatch"
    assert dida.deleted == ["new1"]
    assert dida.raws == []


# —— 补配对 ——


def test_pair_entry_copies_title_and_content(client, focus_list):
    dida = FakeDida([raw("写周报", at(-60), "t1", content="整理进展")])

    result = focus_records.pair_entry(task_id="t1", due=at(-15), client=dida)

    assert result["title"] == "写周报"
    assert result["minutes"] == 45
    assert result["start_at"] == at(-60)
    assert result["end_at"] == at(-15)
    assert result["will_wait"] is False

    payload = dida.created[0]
    assert payload["title"] == "写周报"
    assert payload["content"] == "整理进展"
    assert payload["dueDate"] == dida_time(at(-15))


def test_pair_entry_accepts_past_day(client, focus_list):
    """昨天的落单任务，可以补一条同样在昨天、更早的任务。"""
    dida = FakeDida([raw("写周报", at(-24 * 60), "t1")])

    result = focus_records.pair_entry(task_id="t1", due=at(-24 * 60 - 60), client=dida)

    assert result["minutes"] == 60
    assert result["start_at"] == at(-24 * 60 - 60)
    assert result["end_at"] == at(-24 * 60)


def test_pair_entry_accepts_task_blocked_by_future(client, focus_list):
    """昨天那条被未来任务「占位」拦下后，仍能给它补昨天的配对。"""
    dida = FakeDida(
        [
            raw("写周报", at(-24 * 60), "old"),
            raw("写周报", at(180), "new"),
        ]
    )

    result = focus_records.pair_entry(task_id="old", due=at(-24 * 60 - 60), client=dida)

    assert result["minutes"] == 60


def test_pair_entry_can_add_earlier_task(client, focus_list):
    """组内只有一条时，补一条更早的当作「开始」也允许。"""
    dida = FakeDida([raw("写周报", at(-30), "t1")])

    result = focus_records.pair_entry(task_id="t1", due=at(-45), client=dida)

    assert result["start_at"] == at(-45)
    assert result["end_at"] == at(-30)
    assert result["minutes"] == 15


def test_pair_entry_rejects_same_time(client, focus_list):
    dida = FakeDida([raw("写周报", at(-30), "t1")])
    with pytest.raises(AppError) as exc:
        focus_records.pair_entry(task_id="t1", due=at(-30), client=dida)
    assert exc.value.code == "same_time"


def test_pair_entry_rejects_too_long(client, focus_list):
    dida = FakeDida([raw("写周报", at(-30), "t1")])
    with pytest.raises(AppError) as exc:
        focus_records.pair_entry(task_id="t1", due=at(700), client=dida)
    assert exc.value.code == "too_long"


def test_pair_entry_rejects_would_reorder(client, focus_list):
    """它前面还有任务时，补更早的会打乱已有配对。"""
    dida = FakeDida(
        [raw("写周报", at(-180), "t1"), raw("写周报", at(-120), "t2"), raw("写周报", at(-60), "t3")]
    )

    with pytest.raises(AppError) as exc:
        focus_records.pair_entry(task_id="t3", due=at(-240), client=dida)

    assert exc.value.code == "would_reorder"
    assert dida.created == []


def test_pair_entry_rejects_all_day_task(client, focus_list):
    dida = FakeDida([raw("写周报", at(-30), "t1", is_all_day=True)])

    with pytest.raises(AppError) as exc:
        focus_records.pair_entry(task_id="t1", due=at(-10), client=dida)

    assert exc.value.code == "all_day"
    assert dida.created == []


def test_pair_entry_rejects_task_not_lone(client, focus_list):
    """已经成对的任务不在列表里，不能对它补配对。"""
    dida = FakeDida([raw("写周报", at(-60), "t1"), raw("写周报", at(-30), "t2")])

    with pytest.raises(NotFound):
        focus_records.pair_entry(task_id="t1", due=at(-90), client=dida)


def test_pair_entry_marks_will_wait_for_future_end(client, focus_list):
    """晚些时候才结束：能建，但要等时间过去（下一轮）才会合并。"""
    dida = FakeDida([raw("写周报", at(-30), "t1")])

    result = focus_records.pair_entry(task_id="t1", due=at(60), client=dida)

    assert result["will_wait"] is True
