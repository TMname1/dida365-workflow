"""把「开始/结束」成对任务迁移成滴答专注记录。

为什么需要这一层：滴答官方 Open API 没有专注记录接口，只能走网页版私有 API
（`dida/web_client.py`）。而任务本身可以用官方 API 删除。于是"写记录用
Cookie、删任务用 Bearer"两套凭据在这里汇合。

两条铁律：
1. **专注记录写成功之后，才允许删除任务**。任何一步失败都不动任务。
2. **删任务，不标记完成**。清单里只留还在进行中的任务，不堆历史。
   专注记录自带 title / projectName 快照，删了任务记录照样显示；但记录里
   `taskId` 会指向一条已删除的任务（滴答进回收站，可恢复）。

状态机见 `models.FocusMigration`。整个流程刻意不持有长事务 —— 网络调用期间
不带 session，否则 SQLite 会在"读快照后想升级写"时抛 BUSY_SNAPSHOT。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.dida.client import DidaClient
from app.dida.dto import parse_dida_datetime
from app.dida.web_client import (
    WebAuthError,
    WebDidaClient,
    build_focus_record,
    build_focus_task,
    new_object_id,
)
from app.errors import DidaError, NotConfigured, NotFound
from app.models import FocusMigration, SyncLog, Task
from app.services import settings_store
from app.utils import timeutil

# 同一进程内只允许一轮在跑：00:00 的定时任务和设置页的「立即执行」很容易撞车
_LOCK = threading.Lock()

# 专注记录的 note 存「开始任务」的描述；滴答没有明说长度上限，按经验截断
_NOTE_LIMIT = 500


class _DidaTaskClient(Protocol):
    def get_project(self, project_id: str) -> dict | None: ...
    def project_data(self, project_id: str) -> dict: ...
    def delete_task(self, project_id: str, task_id: str) -> None: ...


class _FocusWriter(Protocol):
    def add_pomodoro(self, record: dict) -> dict: ...
    def exists(self, focus_id: str, *, max_pages: int = 5) -> bool: ...


# —— 数据结构 ——


@dataclass(frozen=True)
class FocusTask:
    id: str
    title: str
    content: str  # 任务描述，写进专注记录的 note
    due: datetime | None  # 带时区的本地时间；None = 这条任务没有到期时间，无法定序
    is_all_day: bool
    project_id: str


@dataclass(frozen=True)
class Pair:
    title: str
    start: FocusTask
    end: FocusTask

    @property
    def minutes(self) -> int:
        assert self.start.due and self.end.due
        return int((self.end.due - self.start.due).total_seconds() // 60)


@dataclass
class Plan:
    pairs: list[Pair] = field(default_factory=list)
    skipped: list[tuple[FocusTask, str]] = field(default_factory=list)
    project_name: str = ""  # 写进专注记录的 projectName 快照


# —— 纯函数：配对 ——


def tasks_from_raw(raws: list[dict], *, project_id: str) -> list[FocusTask]:
    """滴答原始 JSON → 配对用的任务。时间取 `dueDate`（带时分）。

    注意不能读 `Task.due_date` 列：那一列被 `dto.to_local_date` 截成了纯日期，
    时分已经丢了。
    """
    tasks: list[FocusTask] = []
    for raw in raws:
        raw_project = raw.get("projectId") or project_id
        if raw_project != project_id:
            continue  # 双保险：按清单读的接口理论上不会混入别的清单
        tasks.append(
            FocusTask(
                id=str(raw.get("id") or ""),
                title=str(raw.get("title") or ""),
                content=str(raw.get("content") or ""),
                due=_local_datetime(raw.get("dueDate")),
                is_all_day=bool(raw.get("isAllDay", True)),
                project_id=raw_project,
            )
        )
    return [t for t in tasks if t.id]


def pair_tasks(
    tasks: list[FocusTask],
    *,
    now: datetime,
    min_minutes: int = 1,
    max_minutes: int = 720,
) -> Plan:
    """同名任务按到期时间升序两两配对：1&2、3&4，奇数条时最后一条落单。

    标题严格相等才算同名 —— 不做 trim / 大小写 / 全半角归一，避免把不相干的任务
    凑成一对、写进一条错误的专注记录。
    """
    plan = Plan()
    buckets: dict[str, list[FocusTask]] = {}
    for task in tasks:
        if task.due is None:
            plan.skipped.append((task, "no_due_date"))
            continue
        buckets.setdefault(task.title, []).append(task)

    for title, group in buckets.items():
        group.sort(key=lambda t: (t.due, t.id))
        for index in range(0, len(group) - 1, 2):
            start, end = group[index], group[index + 1]
            reason = _reject_reason(
                start, end, now=now, min_minutes=min_minutes, max_minutes=max_minutes
            )
            if reason:
                plan.skipped.extend([(start, reason), (end, reason)])
                continue
            plan.pairs.append(Pair(title=title, start=start, end=end))
        if len(group) % 2:
            plan.skipped.append((group[-1], "unpaired"))
    return plan


def _reject_reason(
    start: FocusTask, end: FocusTask, *, now: datetime, min_minutes: int, max_minutes: int
) -> str | None:
    assert start.due and end.due
    # 全天任务的时刻恒为 00:00，配对出来的时长没有意义
    if start.is_all_day or end.is_all_day:
        return "all_day"
    # 关键护栏：00:00 跑的时候，绝不能把"今天 09:00"这种还没发生的配对提前消费掉
    if start.due > now or end.due > now:
        return "future"
    seconds = (end.due - start.due).total_seconds()
    if seconds < min_minutes * 60:
        return "too_short"
    if seconds > max_minutes * 60:
        return "too_long"
    return None


def _local_datetime(value: Any) -> datetime | None:
    parsed = parse_dida_datetime(value if isinstance(value, str) else None)
    return parsed.astimezone(timeutil.tz()) if parsed else None


# —— 有状态流程 ——


def _now_naive() -> datetime:
    """数据库里的时间一律 naive 本地时间（与 reconcile 一致）。"""
    return timeutil.local_now().replace(tzinfo=None)


def _log_open(trigger: str) -> int:
    with session_scope() as session:
        log = SyncLog(trigger=trigger, status="running")
        session.add(log)
        session.flush()
        return int(log.id)


def _log_finish(
    log_id: int, *, status: str, stats: dict | None = None, error: str | None = None
) -> None:
    with session_scope() as session:
        log = session.get(SyncLog, log_id)
        if log is None:
            return
        log.status = status
        log.stats = stats
        log.error = (error or "")[:1000] or None
        log.finished_at = _now_naive()


def _focus_list_id() -> str:
    with session_scope() as session:
        return str(settings_store.get_all(session).get("focus_list_id") or "").strip()


def _ensure_row(pair: Pair, *, project_id: str) -> tuple[str, str, bool]:
    """取台账行；没有就建一条 pending。返回 (state, focus_id, 是否已存在)。"""
    with session_scope() as session:
        row = session.scalar(
            select(FocusMigration).where(FocusMigration.start_task_id == pair.start.id)
        )
        if row is not None:
            return row.state, row.focus_id, True
        focus_id = new_object_id()
        assert pair.start.due and pair.end.due
        session.add(
            FocusMigration(
                title=pair.title,
                project_id=project_id,
                start_task_id=pair.start.id,
                end_task_id=pair.end.id,
                start_at=pair.start.due.replace(tzinfo=None),
                end_at=pair.end.due.replace(tzinfo=None),
                focus_id=focus_id,
                state="pending",
            )
        )
        return "pending", focus_id, False


def _set_state(start_task_id: str, state: str, error: str | None = None) -> None:
    with session_scope() as session:
        row = session.scalar(
            select(FocusMigration).where(FocusMigration.start_task_id == start_task_id)
        )
        if row is None:
            return
        row.state = state
        row.attempts = (row.attempts or 0) + 1
        if error is not None:
            row.last_error = error[:1000]


def _mark_removed(start_task_id: str, end_task_id: str) -> None:
    """两条任务都删掉了：台账收尾 + 本地镜像跟着标删除。

    不刷本地行的话，`/api/tasks` 在下次同步前还会把这两条任务列出来
    （读侧过滤 `deleted_at is None and status == 0`）。所以 `deleted_at` 和
    `status` 一起写，两条路径都堵住。
    """
    now = _now_naive()
    with session_scope() as session:
        row = session.scalar(
            select(FocusMigration).where(FocusMigration.start_task_id == start_task_id)
        )
        if row is not None:
            row.state = "done"
            row.attempts = (row.attempts or 0) + 1
            row.last_error = None
        for task_id in (start_task_id, end_task_id):
            task = session.get(Task, task_id)
            if task is not None:
                task.status = 2
                task.deleted_at = now


def _remove_task(client: _DidaTaskClient, project_id: str, task_id: str) -> str:
    """返回 ok / missing / failed。

    404 算成功：任务本来就不在了（被手动删掉或同步里消失），目标已达成 ——
    否则昨天只删掉一条的情况会永远卡住。滴答删除进回收站，误删还能找回。
    """
    try:
        client.delete_task(project_id, task_id)
        return "ok"
    except DidaError as exc:
        body = str((exc.details or {}).get("body", ""))
        if "resource_not_found" in body or "404" in body:
            return "missing"
        return "failed"


def _note_text(task: FocusTask) -> str:
    """专注记录的备注 = 「开始」那条任务的描述（`content`）。"""
    return task.content.strip()[:_NOTE_LIMIT]


def _process_pair(
    pair: Pair,
    *,
    list_id: str,
    project_name: str,
    client: _DidaTaskClient,
    web: _FocusWriter,
    stats: dict[str, int],
) -> None:
    state, focus_id, existed = _ensure_row(pair, project_id=list_id)

    if state == "done":
        stats["skipped"] += 1
        return

    # ① 写专注记录（网络阶段，不持 session）
    if state in ("pending", "failed"):
        assert pair.start.due and pair.end.due
        # 只有"重试"才需要回查：新记录不可能已经在线上
        already_written = existed and state == "pending" and web.exists(focus_id)
        if not already_written:
            try:
                response = web.add_pomodoro(
                    build_focus_record(
                        focus_id,
                        pair.start.due,
                        pair.end.due,
                        note=_note_text(pair.start),
                        task=build_focus_task(
                            task_id=pair.start.id,
                            title=pair.start.title,
                            project_name=project_name,
                            start=pair.start.due,
                            end=pair.end.due,
                        ),
                    )
                )
            except WebAuthError as exc:
                _set_state(pair.start.id, "failed", error=exc.message)
                raise  # Cookie 挂了，整轮没意义，交给上层记 error
            except DidaError as exc:
                _set_state(pair.start.id, "failed", error=str(exc))
                stats["failed"] += 1
                return
            error = (response.get("id2error") or {}).get(focus_id)
            if error:
                _set_state(pair.start.id, "failed", error=str(error))
                stats["failed"] += 1
                return
            # 服务端会"假成功"：漏字段时照样回 200 + id2etag，但记录不生效。
            # 所以写完必须回读确认 —— 否则就是"任务做了、记录没有"的半截状态。
            if not web.exists(focus_id, max_pages=2):
                _set_state(
                    pair.start.id,
                    "failed",
                    error="专注记录写入后回读不到（服务端丢弃），已保留任务",
                )
                stats["failed"] += 1
                return
        _set_state(pair.start.id, "recorded")
        stats["recorded"] += 1
    # state == "recorded"：上次专注记录已写入，本轮只补删除任务，不重复计数

    # ② 删掉这两条任务（不标记完成：清单里不留历史，专注记录自带 title 快照）
    results = [
        _remove_task(client, pair.start.project_id or list_id, pair.start.id),
        _remove_task(client, pair.end.project_id or list_id, pair.end.id),
    ]
    if "failed" in results:
        _set_state(
            pair.start.id,
            "recorded",
            error="删除任务失败，下次只补删除，不会重复写专注记录",
        )
        stats["failed"] += 1
        return

    _mark_removed(pair.start.id, pair.end.id)
    stats["deleted"] += sum(1 for r in results if r == "ok")


def _resume_recorded(client: _DidaTaskClient, stats: dict[str, int]) -> None:
    """收尾上一轮「专注记录已写、任务没删完」的残留：只补删除，绝不重复写记录。

    为什么必须单独扫一遍：只删掉一条的时候，配对已经凑不齐（只剩一条未完成任务），
    光靠重跑配对永远补不上这个结尾 —— 那条任务会一直躺在清单里。
    """
    with session_scope() as session:
        rows = [
            (row.start_task_id, row.end_task_id, row.project_id)
            for row in session.scalars(
                select(FocusMigration).where(FocusMigration.state == "recorded")
            ).all()
        ]

    for start_id, end_id, project_id in rows:
        results = [
            _remove_task(client, project_id, start_id),
            _remove_task(client, project_id, end_id),
        ]
        if "failed" in results:
            stats["failed"] += 1
            continue
        _mark_removed(start_id, end_id)
        stats["deleted"] += sum(1 for r in results if r == "ok")


def _load_plan(client: _DidaTaskClient, list_id: str) -> Plan:
    project = client.get_project(list_id)
    if project is None:
        raise NotFound(f"{list_id} 不是清单 ID，请在设置里从「我的清单」重新选一个")
    raws = client.project_data(list_id).get("tasks") or []
    cfg = get_settings()
    plan = pair_tasks(
        tasks_from_raw(raws, project_id=list_id),
        now=timeutil.local_now(),
        min_minutes=cfg.focus_min_minutes,
        max_minutes=cfg.focus_max_minutes,
    )
    plan.project_name = str(project.get("name") or "")
    return plan


def preview_focus_migration(*, client: _DidaTaskClient | None = None) -> dict[str, Any]:
    """只读预览：配对结果 + 被拦下的任务，不写记录也不改任务。"""
    list_id = _focus_list_id()
    if not list_id:
        raise NotConfigured("请先在设置里选择「专注清单」")

    with _client_scope(client) as dida:
        plan = _load_plan(dida, list_id)

    return {
        "list_id": list_id,
        "web_token_ready": get_settings().dida_web_configured,
        "pairs": [
            {
                "title": pair.title,
                "start_at": pair.start.due,
                "end_at": pair.end.due,
                "minutes": pair.minutes,
                "start_task_id": pair.start.id,
                "end_task_id": pair.end.id,
            }
            for pair in plan.pairs
        ],
        "skipped": [
            {"title": task.title, "task_id": task.id, "reason": reason}
            for task, reason in plan.skipped
        ],
    }


def run_focus_migration(
    *,
    trigger: str = "focus-manual",
    client: _DidaTaskClient | None = None,
    web: _FocusWriter | None = None,
) -> dict[str, Any]:
    if not _LOCK.acquire(blocking=False):
        return {"status": "running", "message": "上一轮还没跑完", "stats": None}
    try:
        return _run(trigger=trigger, client=client, web=web)
    finally:
        _LOCK.release()


def _run(
    *, trigger: str, client: _DidaTaskClient | None, web: _FocusWriter | None
) -> dict[str, Any]:
    log_id = _log_open(trigger)
    stats = {"pairs": 0, "recorded": 0, "deleted": 0, "skipped": 0, "failed": 0}
    try:
        list_id = _focus_list_id()
        if not list_id:
            raise NotConfigured("请先在设置里选择「专注清单」")

        with _client_scope(client) as dida, _web_scope(web) as writer:
            plan = _load_plan(dida, list_id)
            stats["pairs"] = len(plan.pairs)
            stats["skipped"] = len(plan.skipped)

            _resume_recorded(dida, stats)
            for pair in plan.pairs:
                _process_pair(
                    pair,
                    list_id=list_id,
                    project_name=plan.project_name,
                    client=dida,
                    web=writer,
                    stats=stats,
                )

        status = "partial" if stats["failed"] else "ok"
        _log_finish(log_id, status=status, stats=stats)
        return {"status": status, "message": _summary(stats), "stats": stats}
    except Exception as exc:  # noqa: BLE001
        _log_finish(log_id, status="error", stats=stats, error=f"{type(exc).__name__}: {exc}")
        raise


def _summary(stats: dict[str, int]) -> str:
    return (
        f"配对 {stats['pairs']} 组，写入专注记录 {stats['recorded']} 条，"
        f"删除任务 {stats['deleted']} 条，跳过 {stats['skipped']} 条，失败 {stats['failed']} 组"
    )


class _client_scope:
    """没传 client 就自己开一个（生产路径），传了就借用（测试路径）。"""

    def __init__(self, client: _DidaTaskClient | None) -> None:
        self._given = client
        self._owned: DidaClient | None = None

    def __enter__(self) -> _DidaTaskClient:
        if self._given is not None:
            return self._given
        self._owned = DidaClient()
        return self._owned

    def __exit__(self, *exc) -> None:
        if self._owned is not None:
            self._owned.close()


class _web_scope:
    def __init__(self, web: _FocusWriter | None) -> None:
        self._given = web
        self._owned: WebDidaClient | None = None

    def __enter__(self) -> _FocusWriter:
        if self._given is not None:
            return self._given
        self._owned = WebDidaClient()
        return self._owned

    def __exit__(self, *exc) -> None:
        if self._owned is not None:
            self._owned.close()
