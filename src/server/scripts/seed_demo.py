"""播种 / 清除示例数据，用来看 UI / 跑演示（不碰滴答）。

uv run python src/server/scripts/seed_demo.py --reset   # 清空后重新播种
uv run python src/server/scripts/seed_demo.py --clear   # 只删示例数据，不再播种
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select

SERVER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_ROOT))

from app.db import init_engine, session_scope  # noqa: E402
from app.models import DailyCapacity, Plan, PlanItem, Task, TimeLog  # noqa: E402
from app.services import settings_store  # noqa: E402

DEMO_PROJECT_ID = "demo"

DEMO = [
    # (id, 标题, due 偏移, 预计分钟, 已花分钟, 进度)
    ("demo-weekly", "写周报", 0, 60, 0, None),
    ("demo-material", "准备项目材料", 4, 360, 0, 50),
    ("demo-reading", "阅读学习资料", 9, 240, 0, None),
    ("demo-report", "完成研究报告", 14, 600, 120, 20),
    ("demo-photos", "整理旧照片", None, 120, 0, None),
]


def clear_demo(session) -> dict[str, int]:
    """只删示例数据：demo-* 任务及其计划项、工时、示例容量，不碰真实任务与设置。"""
    demo_ids = [
        row[0] for row in session.execute(select(Task.id).where(Task.project_id == DEMO_PROJECT_ID))
    ]
    stats = {"task": len(demo_ids)}

    if demo_ids:
        stats["plan_item"] = (
            session.query(PlanItem).filter(PlanItem.task_id.in_(demo_ids)).delete(False)
        )
        stats["time_log"] = (
            session.query(TimeLog).filter(TimeLog.task_id.in_(demo_ids)).delete(False)
        )
        stats["task"] = session.query(Task).filter(Task.id.in_(demo_ids)).delete(False)

    # 计划项被删空的方案一并清掉，否则「今日计划」会显示一个空版本
    empty_plans = [
        plan.id
        for plan in session.execute(select(Plan)).scalars()
        if session.query(PlanItem).filter(PlanItem.plan_id == plan.id).count() == 0
    ]
    if empty_plans:
        stats["plan"] = session.query(Plan).filter(Plan.id.in_(empty_plans)).delete(False)

    stats["daily_capacity"] = (
        session.query(DailyCapacity).filter(DailyCapacity.note == "demo").delete(False)
    )
    session.commit()
    return stats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="先清空任务/计划/工时")
    parser.add_argument("--clear", action="store_true", help="只删除示例数据，不再播种")
    args = parser.parse_args()

    init_engine()
    today = date.today()

    with session_scope() as session:
        if args.clear:
            stats = clear_demo(session)
            print("✓ 已清除示例数据：" + "，".join(f"{k} {v} 条" for k, v in stats.items()))
            print("  你的真实任务（滴答同步来的）不受影响")
            return 0

        settings_store.seed(session)
        if args.reset:
            for model in (PlanItem, Plan, TimeLog, Task):
                session.query(model).delete()
            session.commit()

        for task_id, title, offset, estimate, spent, progress in DEMO:
            task = session.get(Task, task_id)
            if task is None:
                task = Task(id=task_id, project_id="demo", title=title)
                session.add(task)
            task.priority = 3
            task.status = 0
            task.tags = ["sched"]
            task.due_date = None if offset is None else today + timedelta(days=offset)
            task.estimate_minutes = estimate
            task.spent_minutes = spent
            task.progress = progress
            task.in_schedule = True
            task.excluded_reason = None

        # 今天 3h，之后按默认 4h
        row = session.get(DailyCapacity, today)
        if row is None:
            session.add(DailyCapacity(day=today, minutes=180, note="demo"))
        else:
            row.minutes = 180
        session.commit()

    print("✓ 已写入 5 个示例任务，今天可用 3h")
    print("  打开 http://localhost:5173 看待生成的计划")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
