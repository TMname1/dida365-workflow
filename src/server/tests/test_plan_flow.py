"""计划生成与写回闭环（不依赖网络）。"""

from __future__ import annotations

from datetime import date

from app.services import publisher


class FakeWriter:
    def __init__(self):
        self.tasks: list[dict] = []
        self.deleted: list[str] = []
        self.projects = [{"id": "pp", "name": "⏱ 今日计划"}]

    def list_projects(self):
        return self.projects

    def create_project(self, name):
        return {"id": "new-plan"}

    def create_task(self, payload):
        self.tasks.append(payload)
        return {"id": f"dida-{len(self.tasks)}"}

    def delete_task(self, project_id, task_id):
        self.deleted.append(task_id)


def _seed(client, *, estimate_hours=(), count=0):
    from app.db import session_scope
    from app.models import Task

    with session_scope() as session:
        for index in range(count):
            session.add(
                Task(
                    id=f"t{index}",
                    project_id="p1",
                    title=f"任务{index}",
                    priority=3,
                    status=0,
                    tags=["sched"],
                    estimate_minutes=int(estimate_hours[index] * 60)
                    if index < len(estimate_hours)
                    else None,
                    in_schedule=True,
                )
            )


def test_generate_creates_plan(client) -> None:
    _seed(client, count=2, estimate_hours=(2, 4))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    resp = client.post("/api/plan/regenerate", json={"scope": "all"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["version"] == 1
    assert len(body["items"]) >= 1
    assert body["planned_hours"] <= 4.0


def test_second_regenerate_is_unchanged(client) -> None:
    _seed(client, count=1, estimate_hours=(2,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    first = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    second = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    assert first["version"] == 1
    assert second["version"] == 1
    assert second["unchanged"] is True


def test_estimate_change_bumps_version(client) -> None:
    _seed(client, count=1, estimate_hours=(1,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    client.post("/api/plan/regenerate", json={"scope": "all"})
    client.post(
        "/api/tasks/estimates/bulk", json={"items": [{"task_id": "t0", "estimate_hours": 6}]}
    )
    body = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    assert body["version"] == 2


def test_unestimated_task_goes_to_pool(client) -> None:
    _seed(client, count=1, estimate_hours=())
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    body = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    assert body["items"] == []
    pool = client.get("/api/tasks?scope=unestimated").json()
    assert len(pool) == 1


def test_publish_writes_items_once(client) -> None:
    _seed(client, count=2, estimate_hours=(1, 2))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    client.post("/api/plan/regenerate", json={"scope": "all"})

    from app.db import session_scope

    writer = FakeWriter()
    with session_scope() as session:
        first = publisher.publish_today(session, writer, day=today)
        second = publisher.publish_today(session, writer, day=today)

    assert first["created"] == 2
    assert second["created"] == 0
    assert len(writer.tasks) == 2
    payload = writer.tasks[0]
    assert payload["title"].startswith("[1.0h] ")
    assert payload["content"].startswith("ref:")
    assert ";day:" in payload["content"]
    assert payload["isAllDay"] is True


def test_publish_skips_when_no_plan(client) -> None:
    from app.db import session_scope

    writer = FakeWriter()
    with session_scope() as session:
        result = publisher.publish_today(session, writer)
    assert result["reason"] == "no_plan"


def test_parse_ref_roundtrip() -> None:
    parsed = publisher.parse_ref("ref:abc123;day:2026-12-05")
    assert parsed is not None
    assert parsed[0] == "abc123"
    assert parsed[1] == date(2026, 12, 5)


def test_get_plan_rebuilds_days_after_reload(client) -> None:
    """刷新页面走 GET，没有调度器输出，也必须能重建每日汇总。"""
    _seed(client, count=2, estimate_hours=(6, 4))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    client.post("/api/plan/regenerate", json={"scope": "all"})

    body = client.get("/api/plan/today").json()
    assert body["version"] == 1
    assert len(body["days"]) >= 2
    assert body["days"][0]["date"] == today.isoformat()
    assert body["planned_hours"] > 0


def test_replan_today_does_not_lose_items(client) -> None:
    """回归：反复重排不会把今天的任务"扣"没。

    历史 bug：取"未来已占位"时把 superseded 版本的 plan_item 也累加了，
    每多点一次重排就多扣一遍，任务的剩余被扣到 0，从今天的列表里静默消失。
    """
    _seed(client, count=2, estimate_hours=(1, 6))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    first = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    baseline = [i["task_id"] for i in first["items"]]
    assert len(baseline) == 2

    # 反复全量重排，堆出多个带未来项的旧版本
    for _ in range(3):
        client.post("/api/plan/regenerate", json={"scope": "all", "force": True})

    out = client.post("/api/plan/regenerate", json={"scope": "today", "force": True}).json()
    assert sorted(i["task_id"] for i in out["items"]) == sorted(baseline)
    assert out["unplanned"] == []


def test_replan_today_keeps_future_days(client) -> None:
    """只重排今天不该把"接下来几天"的重排结果一起清空。"""
    _seed(client, count=2, estimate_hours=(1, 6))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    client.post("/api/plan/regenerate", json={"scope": "all"})

    out = client.post("/api/plan/regenerate", json={"scope": "today", "force": True}).json()
    future = [d for d in out["days"] if d["date"] > today.isoformat()]
    assert future, "重排今天后未来几天不该变空"
    assert future[0]["planned_hours"] > 0

    # 继承是原样复制：再来一次结果依然一致
    again = client.post("/api/plan/regenerate", json={"scope": "today", "force": True}).json()
    assert [(d["date"], d["planned_hours"]) for d in again["days"]] == [
        (d["date"], d["planned_hours"]) for d in out["days"]
    ]


def test_replan_today_does_not_duplicate_published_tasks(client) -> None:
    """重排今天之后再次发布，不该在滴答里重复建任务。"""
    from app.db import session_scope

    _seed(client, count=2, estimate_hours=(1, 2))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    client.post("/api/plan/regenerate", json={"scope": "all"})

    writer = FakeWriter()
    with session_scope() as session:
        first = publisher.publish_today(session, writer, day=today)
    assert first["created"] == 2

    client.post("/api/plan/regenerate", json={"scope": "today", "force": True})

    with session_scope() as session:
        second = publisher.publish_today(session, writer, day=today)
    assert second["created"] == 0
    assert len(writer.tasks) == 2


def test_flags_come_from_facts_not_origin(client) -> None:
    """徽章依据必须来自字段事实。

    回归：以前前端用 `origin == 'frozen'` 推出"已发布"，
    只要今天勾了一项就会整天冻结，于是所有项都被标成"已发布"。
    测试数据从不写回滴答（dida_task_id 为空），正好能证明没有虚假标签。
    """
    _seed(client, count=2, estimate_hours=(1, 2))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    out = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    assert out["items"]
    # 全新排出来的项没有任何状态标签
    assert all(item["flags"] == [] for item in out["items"])

    first = out["items"][0]
    client.post(f"/api/plan/items/{first['id']}/status", params={"status": "done"})
    client.post("/api/plan/regenerate", json={"scope": "all", "force": True})

    after = client.get("/api/plan/today").json()
    by_task = {item["task_id"]: item for item in after["items"]}
    assert by_task[first["task_id"]]["flags"] == ["done"]
    assert by_task[first["task_id"]]["status"] == "done"
    # 其他项没有被整天冻结牵连：既没有 done 标签，也没有 frozen 标签
    for task_id, item in by_task.items():
        if task_id != first["task_id"]:
            assert item["flags"] == []


def test_locked_and_published_flags_are_independent(client) -> None:
    """锁定与发布是两件事：只锁定时只显示"已锁定"，不显示"已发布"。"""
    _seed(client, count=1, estimate_hours=(2,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    out = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    item = out["items"][0]

    client.post(f"/api/plan/items/{item['id']}/lock")
    after = client.get("/api/plan/today").json()
    flags = next(i for i in after["items"] if i["id"] == item["id"])["flags"]
    assert flags == ["locked"]


def test_frozen_at_recorded_when_today_has_finished_item(client) -> None:
    """回归：frozen_at 曾经永远是 None。

    因为它在把旧版标成 superseded 之后才去查 active 计划，那时已经查不到了。
    不影响排期，但审计/回溯里看不到"这天什么时候被冻结过"。
    """
    from app.db import session_scope
    from app.models import Plan
    from sqlalchemy import select

    _seed(client, count=1, estimate_hours=(2,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    out = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    client.post(f"/api/plan/items/{out['items'][0]['id']}/status", params={"status": "done"})
    client.post("/api/plan/regenerate", json={"scope": "all", "force": True})

    with session_scope() as session:
        plan = session.scalars(select(Plan).where(Plan.status == "active")).first()
        assert plan is not None
        assert plan.frozen_at is not None


def test_locked_item_keeps_original_reason(client) -> None:
    """锁定后重排，这一项的调度原因（截止/剩余）不能被"已锁定"覆盖。"""
    _seed(client, count=1, estimate_hours=(2,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    out = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    item = out["items"][0]
    original_reason = item["reason"]
    assert original_reason  # 有实质的调度原因

    client.post(f"/api/plan/items/{item['id']}/lock")
    client.post("/api/plan/regenerate", json={"scope": "all", "force": True})

    after = client.get("/api/plan/today").json()
    locked = next(i for i in after["items"] if i["task_id"] == item["task_id"])
    assert locked["flags"] == ["locked"]
    assert locked["reason"] == original_reason


def test_uncomplete_reverses_time_log(client) -> None:
    """取消完成要冲正勾选时记的工时，不能重复计费。"""
    from app.db import session_scope
    from app.models import Task, TimeLog
    from sqlalchemy import select

    _seed(client, count=1, estimate_hours=(2,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    out = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    item = out["items"][0]

    # 勾选完成 → 记一笔工时
    client.post(f"/api/plan/items/{item['id']}/status", params={"status": "done"})
    with session_scope() as session:
        logs = session.scalars(select(TimeLog)).all()
        assert len(logs) == 1
        task = session.get(Task, "t0")
        spent_after_done = task.spent_minutes

    # 取消完成 → 冲正
    client.post(f"/api/plan/items/{item['id']}/status", params={"status": "planned"})
    with session_scope() as session:
        logs = session.scalars(select(TimeLog)).all()
        assert len(logs) == 0
        task = session.get(Task, "t0")
        assert task.spent_minutes == spent_after_done - int(item["hours"] * 60)


def _one_row_per_task(items: list[dict]) -> None:
    counts: dict[str, int] = {}
    for item in items:
        counts[item["task_id"]] = counts.get(item["task_id"], 0) + 1
    assert all(v == 1 for v in counts.values()), counts


def test_complete_then_undo_keeps_single_item(client) -> None:
    """回归：「勾选完成 → 取消完成」不该让同一任务在列表里变成两行。

    旧行为：勾掉一片（3h 的任务今天排了 1h）之后重排，会把剩下的 2h
    再排一条到同一天，列表里就并肩出现"已完成 1h"和"待做 2h"两行同名任务。
    """
    from app.db import session_scope
    from app.models import Task

    _seed(client, count=2, estimate_hours=(3, 2))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    out = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    target = next(i for i in out["items"] if i["task_id"] == "t0")

    client.post(f"/api/plan/items/{target['id']}/status", params={"status": "done"})
    after_done = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    _one_row_per_task(after_done["items"])

    done_item = next(i for i in after_done["items"] if i["task_id"] == "t0")
    assert done_item["status"] == "done"
    client.post(f"/api/plan/items/{done_item['id']}/status", params={"status": "planned"})
    final = client.post("/api/plan/regenerate", json={"scope": "all"}).json()

    _one_row_per_task(final["items"])
    with session_scope() as session:
        task = session.get(Task, "t0")
        assert task.spent_minutes == 0, "取消完成必须把勾选工时冲回去"


def test_complete_replan_undo_keeps_single_item(client) -> None:
    """用户路径：勾选完成 → 重排今天 → 取消完成，列表不能多出重复项。

    重排会换一版 plan_item（id 全变），取消完成时手里的 id 已经是新版本的，
    按 id 找工时流水必然落空——所以勾选账必须按"任务+日期"记。
    """
    from app.db import session_scope
    from app.models import Task

    _seed(client, count=2, estimate_hours=(3, 2))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})

    out = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    target = next(i for i in out["items"] if i["task_id"] == "t0")
    client.post(f"/api/plan/items/{target['id']}/status", params={"status": "done"})

    replanned = client.post("/api/plan/regenerate", json={"scope": "today", "force": True}).json()
    _one_row_per_task(replanned["items"])

    done_item = next(i for i in replanned["items"] if i["task_id"] == "t0")
    assert done_item["id"] != target["id"], "重排后应该是一版新的计划项"
    client.post(f"/api/plan/items/{done_item['id']}/status", params={"status": "planned"})

    final = client.post("/api/plan/regenerate", json={"scope": "all", "force": True}).json()
    _one_row_per_task(final["items"])
    with session_scope() as session:
        assert session.get(Task, "t0").spent_minutes == 0


def test_undo_reverses_legacy_checkoff_log(client) -> None:
    """早期按 plan_item:<id> 记的流水，也要能被"取消完成"冲掉。"""
    from app.db import session_scope
    from app.models import Task, TimeLog
    from sqlalchemy import select

    _seed(client, count=1, estimate_hours=(2,))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    out = client.post("/api/plan/regenerate", json={"scope": "all"}).json()
    item = out["items"][0]

    with session_scope() as session:
        session.add(
            TimeLog(
                task_id="t0",
                minutes=60,
                source="plan_checkoff",
                external_ref=f"plan_item:{item['id']}",
                occurred_on=today,
            )
        )
        task = session.get(Task, "t0")
        task.spent_minutes = 60

    client.post(f"/api/plan/items/{item['id']}/status", params={"status": "done"})
    client.post(f"/api/plan/items/{item['id']}/status", params={"status": "planned"})
    with session_scope() as session:
        assert session.scalars(select(TimeLog)).all() == []
        assert session.get(Task, "t0").spent_minutes == 0


def test_future_view_ignores_superseded_versions(client) -> None:
    """回归：「接下来 7 天」不能随重排次数重复堆叠。

    旧实现直接扫全表 plan_item，而每次重排都会新存一版方案、
    旧版本的行永远不会删——于是重排两次，未来项就在列表里出现两遍。
    """
    _seed(client, count=2, estimate_hours=(1, 6))
    today = date.today()
    client.put(f"/api/capacity/{today}", json={"minutes": 240})
    client.post("/api/plan/regenerate", json={"scope": "all"})

    baseline = client.get("/api/plan/future").json()
    baseline_pairs = [(d["date"], sorted(i["task_id"] for i in d["items"])) for d in baseline]
    assert baseline_pairs, "应该有未来项可供对照"

    for _ in range(3):
        client.post("/api/plan/regenerate", json={"scope": "today", "force": True})

    after = client.get("/api/plan/future").json()
    after_pairs = [(d["date"], sorted(i["task_id"] for i in d["items"])) for d in after]
    assert after_pairs == baseline_pairs


def test_unconfirmed_not_repeated_per_version(client) -> None:
    """回归：昨天没勾选的项只列一次，不按方案版本数重复。"""
    from app.db import session_scope
    from app.models import Plan, PlanItem

    today = date.today()
    yesterday = today.fromordinal(today.toordinal() - 1)
    with session_scope() as session:
        for version in (1, 2, 3):
            plan = Plan(
                plan_date=yesterday,
                version=version,
                status="superseded" if version < 3 else "active",
                input_hash="x",
            )
            session.add(plan)
            session.flush()
            session.add(
                PlanItem(
                    plan_id=plan.id,
                    plan_date=yesterday,
                    task_id="t0",
                    minutes=60,
                    status="planned",
                )
            )
        session.commit()

    body = client.get("/api/plan/today").json()
    assert [row["task_id"] for row in body["unconfirmed"]] == ["t0"]
