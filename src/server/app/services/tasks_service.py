"""任务列表：把设置范围内的未完成任务按到期时间排好。

范围规则与同步一致（`dto.in_scope`）：只看标签——留空不过滤，填了只留带该标签的。

每个任务可以单独设一个「还剩 N 天起才显示」：`reveal_days`。列表接口如实返回它，
**折叠由前端做**——前端才知道"今天是几号"，后端只存配置，免得跨时区/跨天算错。

无到期日的任务没有天然先后，顺序取 `task_order` 里用户拖出来的 `position`；
没拖过的（表里没有行）按原次序排在前面——新同步进来的任务出现在顶部，不会被
压在已经排好的长列表底下。

任务描述只在聚焦时才按需读取（`get_detail`），列表接口不带正文，免得一次拉全量正文。
"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dida.dto import in_scope
from app.errors import AppError, NotFound
from app.models import Task, TaskOrder, TaskPref
from app.services import settings_store

# 阈值上限：一年。再大就没意义了，也顺手挡住手滑输入 999999。
MAX_REVEAL_DAYS = 365


class TaskFetcher(Protocol):
    """只需要单查一个任务的能力，方便测试里替换掉真实的滴答客户端。"""

    def get_task(self, project_id: str, task_id: str) -> dict | None: ...


def to_out(task: Task, reveal_days: int | None = None, sort_order: int | None = None) -> dict:
    """把镜像行转成前端要的结构。

    `parent_id` 从 `raw` 里读，**不建列**：项目启动只 create_all、不做 ALTER，
    给老表加列不会生效，而 raw 是每次同步整体重写的，一定是最新的。
    滴答的 `parentId` 对顶级任务可能是缺省、也可能是空串，统一归一成 None，
    否则前端会把一堆顶级任务误判成子任务。
    """
    return {
        "id": task.id,
        "title": task.title,
        "project_id": task.project_id,
        "due": task.due_date,
        "priority": task.priority,
        "status": task.status,
        "tags": task.tags or [],
        "is_all_day": task.is_all_day,
        "parent_id": (task.raw or {}).get("parentId") or None,
        "reveal_days": reveal_days,
        "sort_order": sort_order,
    }


def _reveal_map(session: Session) -> dict[str, int]:
    """task_id → reveal_days。没设过的任务不在表里。"""
    rows = session.scalars(select(TaskPref)).all()
    return {row.task_id: row.reveal_days for row in rows if row.reveal_days is not None}


def _order_map(session: Session) -> dict[str, int]:
    """task_id → position。没拖过的任务不在表里。"""
    return {row.task_id: row.position for row in session.scalars(select(TaskOrder)).all()}


def order_undated(tasks: list[Task], order: dict[str, int]) -> list[Task]:
    """无日期段的次序：没拖过的占最前（保持传入次序），拖过的按 position 升序跟在后。"""
    fresh = [task for task in tasks if task.id not in order]
    ranked = sorted((task for task in tasks if task.id in order), key=lambda task: order[task.id])
    return [*fresh, *ranked]


def list_todo(session: Session) -> list[dict]:
    """未完成 + 未消失 + 在范围内；到期时间升序，没有到期日的排最后（按手动顺序）。"""
    list_id = str(settings_store.get_value(session, "list_id") or "").strip()
    tag = str(settings_store.get_value(session, "filter_tag") or "").strip()

    stmt = select(Task).where(Task.deleted_at.is_(None), Task.status == 0)
    if list_id and list_id != settings_store.ALL_LISTS:
        stmt = stmt.where(Task.project_id == list_id)
    stmt = stmt.order_by(
        Task.due_date.asc().nulls_last(),
        Task.priority.desc(),
        Task.title.asc(),
    )
    # 标签存在 JSON 列里，跨库做不了稳定的大小写无关比较，统一在 Python 侧过滤
    tasks = session.scalars(stmt).all()
    reveal = _reveal_map(session)
    order = _order_map(session)

    in_scope_tasks = [t for t in tasks if in_scope(t.tags or [], tag=tag)]
    dated = [t for t in in_scope_tasks if t.due_date is not None]
    undated = [t for t in in_scope_tasks if t.due_date is None]
    ordered = [*dated, *order_undated(undated, order)]
    return [to_out(t, reveal.get(t.id), order.get(t.id)) for t in ordered]


def set_undated_order(session: Session, ids: list[str]) -> list[str]:
    """按传入次序重写无日期任务的 position，返回落库后的顺序。

    `ids` 应当是前端当前看到的那一整段无日期任务（从前往后的完整次序）；
    只更新传入的这些任务，没传的旧行原样留着——它们的 position 只会和
    本次的值撞上，而撞上的行不在这一段里，不影响这一段的相对次序。
    """
    unique = list(dict.fromkeys(ids))
    if not unique:
        return []

    found = {task.id: task for task in session.scalars(select(Task).where(Task.id.in_(unique)))}
    for task_id in unique:
        task = found.get(task_id)
        if task is None or task.deleted_at is not None:
            raise NotFound("任务不存在（可能已经被删除或完成）")
        if task.due_date is not None:
            # 有到期日的任务由到期时间决定位置，混进来会把"排序"和"到期"两套规则搅在一起
            raise AppError("not_undated", "只有无日期的任务可以拖动排序", status_code=409)

    for position, task_id in enumerate(unique):
        row = session.get(TaskOrder, task_id)
        if row is None:
            session.add(TaskOrder(task_id=task_id, position=position))
        else:
            row.position = position
    session.commit()
    return unique


def set_reveal_days(session: Session, task_id: str, days: int | None) -> int | None:
    """设置/清除某个任务的显示阈值。`days=None` 表示清除（永远显示）。

    校验：0 ≤ days ≤ MAX_REVEAL_DAYS；0 表示只在到期当天及逾期时显示。
    """
    if days is not None and not 0 <= days <= MAX_REVEAL_DAYS:
        raise AppError(
            "invalid_days",
            f"天数要在 0 到 {MAX_REVEAL_DAYS} 之间",
            status_code=422,
        )

    task = session.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        raise NotFound("任务不存在（可能已经被删除或完成）")
    if task.due_date is None:
        # 没有到期日就谈不上"还剩几天"，直接拒绝，免得前端展示和实际行为对不上
        raise AppError("no_due_date", "这个任务没有到期日，无法按剩余天数折叠", status_code=409)

    pref = session.get(TaskPref, task_id)
    if days is None:
        if pref is not None:
            session.delete(pref)
    elif pref is None:
        session.add(TaskPref(task_id=task_id, reveal_days=days))
    else:
        pref.reveal_days = days
    session.commit()
    return days


def get_detail(session: Session, task_id: str, client: TaskFetcher | None = None) -> dict:
    """某个任务的详细描述：优先问滴答要最新的，问不到就退回同步镜像。

    聚焦时才调用，所以可以接受一次单查请求；拿不到（没授权、限流、网络不通、
    任务已在滴答里消失）都不算错误，退回镜像里的旧描述即可，别让点一下任务就弹报错。

    返回 `content=None` 表示"确实没有描述"（空串、全空白），前端据此显示「没有描述」。
    """
    task = session.get(Task, task_id)
    if task is None or task.deleted_at is not None:
        raise NotFound("任务不存在（可能已经被删除或完成）")

    content = task.content
    if client is not None:
        try:
            raw = client.get_task(task.project_id, task_id)
        except AppError:
            raw = None
        if raw:
            # 滴答里被清空的描述就是空串，这里如实覆盖，不要沿用旧镜像
            content = raw.get("content")

    text = (content or "").strip()
    return {"id": task.id, "content": text or None}
