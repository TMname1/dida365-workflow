"""滴答 Open API 探针：把"文档没写清"的部分一次性问清楚。

最要紧的问题是 `progress`（0-100 完成度）在官方 /open/v1 上到底能不能读、能不能写。
结论直接决定进度的记账方式，所以必须先跑这个。

用法：
    uv run python src/server/scripts/probe_dida.py               # 只读探测
    uv run python src/server/scripts/probe_dida.py --write       # 含写入测试
    uv run python src/server/scripts/probe_dida.py --rate-limit  # 含限流探测

报告落到 data/probe/dida-probe-<date>.json（已脱敏）。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from datetime import date
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_ROOT))

from app.config import get_settings  # noqa: E402
from app.dida.client import DidaClient  # noqa: E402
from app.dida.dto import parse_dida_datetime  # noqa: E402


def mask(value: str | None, keep: int = 6) -> str:
    if not value:
        return ""
    return value[:keep] + "…"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="执行写入测试（会建/删临时任务）")
    parser.add_argument("--rate-limit", action="store_true", help="探测限流阈值")
    args = parser.parse_args()

    settings = get_settings()
    report: dict = {"generated_at": date.today().isoformat(), "checks": {}}

    with DidaClient() as client:
        # 1. 授权与项目列表
        projects = client.list_projects()
        report["checks"]["projects"] = {
            "count": len(projects),
            "names": [p.get("name") for p in projects],
            "sample_keys": sorted(projects[0].keys()) if projects else [],
        }
        if not projects:
            print("✗ 没有拿到任何清单，检查 token 是否有效")
            return 1

        read_project = next(
            (p for p in projects if p.get("name") != settings_plan_name()), projects[0]
        )

        # 2. 清单数据与任务字段
        data = client.project_data(read_project["id"])
        tasks = data.get("tasks") or []
        report["checks"]["project_data"] = {
            "project": mask(read_project.get("id")),
            "undone_tasks": len(tasks),
            "task_keys": sorted(tasks[0].keys()) if tasks else [],
            "has_columns": bool(data.get("columns")),
        }

        progress_readable = False
        progress_values = []
        items_seen = 0
        for raw in tasks:
            if "progress" in raw:
                progress_readable = True
                progress_values.append(raw.get("progress"))
            items_seen += 1 if raw.get("items") else 0
        report["checks"]["progress_read"] = {
            "readable": progress_readable,
            "values_sample": progress_values[:5],
            "tasks_with_items": items_seen,
        }

        # 3. 单任务详情是否与列表一致（用于区分"完成 vs 删除"）
        if tasks:
            first = tasks[0]
            single = client.get_task(first["projectId"], first["id"])
            report["checks"]["single_task"] = {
                "ok": single is not None,
                "has_progress": bool(single and "progress" in single),
                "status": (single or {}).get("status"),
            }

        # 4. 时区：dueDate 解析后是否与"本地日期"一致
        due_sample = next((t.get("dueDate") for t in tasks if t.get("dueDate")), None)
        parsed = parse_dida_datetime(due_sample)
        report["checks"]["timezone"] = {
            "sample": due_sample,
            "parsed": parsed.isoformat() if parsed else None,
            "app_tz": settings.app_tz,
        }

        # 5. 写入测试（可选）：建临时任务 → 写 progress → 回读 → 完成 → 删除
        progress_write = "skipped"
        if args.write:
            progress_write = _probe_write(client, read_project["id"], report)

        # 6. 限流（可选）
        if args.rate_limit:
            statuses = []
            for _ in range(30):
                try:
                    client.list_projects()
                    statuses.append(200)
                except Exception as exc:  # noqa: BLE001
                    statuses.append(getattr(exc, "status_code", 0))
                    break
            report["checks"]["rate_limit"] = {
                "requests": len(statuses),
                "last_status": statuses[-1] if statuses else None,
                "hit_429": 429 in statuses,
            }

        # 结论
        if progress_write in {"created-and-verified", "created-and-verified-writable"}:
            mode = "progress_rw"
        elif progress_readable:
            mode = "progress_ro"
        else:
            mode = "no_progress"
        report["progress_mode"] = mode
        report["checks"]["progress_write"] = progress_write

    _save_report(report)
    _persist_mode(mode)
    _print_summary(report, mode)
    return 0


def settings_plan_name() -> str:
    try:
        from app.db import init_engine, session_scope
        from app.services import settings_store

        init_engine()
        with session_scope() as session:
            return str(settings_store.get_value(session, "plan_project_name"))
    except Exception:  # noqa: BLE001
        return "⏱ 今日计划"


def _probe_write(client: DidaClient, project_id: str, report: dict) -> str:
    """建一个临时任务写 progress，再回读确认是否真的持久化。"""
    created = client.create_task(
        {
            "projectId": project_id,
            "title": "[探针] 可安全删除",
            "content": "probe:progress",
            "isAllDay": True,
        }
    )
    task_id = created.get("id")
    if not task_id:
        return "create_failed"
    try:
        for value in (30, 70):
            try:
                client.update_task(task_id, {"projectId": project_id, "progress": value})
            except Exception as exc:  # noqa: BLE001
                report["checks"].setdefault("progress_write_errors", []).append(
                    {"value": value, "error": str(exc)[:200]}
                )
        back = client.get_task(project_id, task_id) or {}
        actual = back.get("progress")
        report["checks"]["progress_write_detail"] = {
            "expected": 70,
            "actual": actual,
            "persisted": actual == 70,
        }
        return "created-and-verified" if actual == 70 else "created-but-ignored"
    finally:
        with contextlib.suppress(Exception):
            client.delete_task(project_id, task_id)


def _save_report(report: dict) -> None:
    out_dir = get_settings().db_path.parent / "probe"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"dida-probe-{date.today().isoformat()}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\n报告已写入 {path}")


def _persist_mode(mode: str) -> None:
    try:
        from app.db import init_engine, session_scope
        from app.services import settings_store

        init_engine()
        with session_scope() as session:
            settings_store.update(session, {"progress_mode": mode})
        print(f"settings.progress_mode = {mode}")
    except Exception as exc:  # noqa: BLE001
        print(f"（未能写入 settings：{exc}）")


def _print_summary(report: dict, mode: str) -> None:
    checks = report["checks"]
    print("\n" + "=" * 56)
    print("探测结论")
    print("=" * 56)
    print(f"清单数            : {checks['projects']['count']}")
    print(f"未完成任务数      : {checks['project_data']['undone_tasks']}")
    print(f"progress 可读     : {checks['progress_read']['readable']}")
    print(f"progress 写入     : {checks.get('progress_write')}")
    print(f"带子任务的任务数  : {checks['progress_read']['tasks_with_items']}")
    print(f"→ 进度模式        : {mode}")
    if mode == "progress_rw":
        print("  剩余工时 = 预计 × (1 − progress%)，你只需在手机上拖进度条")
    elif mode == "progress_ro":
        print("  能读到进度但不能写，剩余工时按只读进度推算")
    else:
        print("  读不到进度，退回「计划项勾选累计 + 检查事项比例」")


if __name__ == "__main__":
    raise SystemExit(main())
