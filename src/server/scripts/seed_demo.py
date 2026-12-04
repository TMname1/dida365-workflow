"""播种 / 清除示例任务，用来看 UI（不碰滴答）。

uv run python src/server/scripts/seed_demo.py --reset   # 清空后重新播种
uv run python src/server/scripts/seed_demo.py --clear   # 只删示例数据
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
from app.models import Task  # noqa: E402
from app.services import settings_store  # noqa: E402

DEMO_LIST_ID = "demo"

# (id, 标题, due 偏移天数（None=无到期日）, 标签)
DEMO = [
    ("demo-weekly", "写周报", -1, ["sched"]),
    ("demo-material", "准备项目材料", 0, ["sched"]),
    ("demo-reading", "阅读学习资料", 2, ["sched"]),
    ("demo-report", "完成研究报告", 5, ["sched"]),
    ("demo-photos", "整理旧照片", None, ["sched"]),
    ("demo-other", "不带标签的任务（不该出现）", 1, ["other"]),
]


def clear_demo(session) -> dict[str, int]:
    """只删示例数据，不碰真实任务与设置。"""
    demo_ids = [
        row[0] for row in session.execute(select(Task.id).where(Task.project_id == DEMO_LIST_ID))
    ]
    if not demo_ids:
        return {"task": 0}
    count = session.query(Task).filter(Task.id.in_(demo_ids)).delete(False)
    session.commit()
    return {"task": count}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="先清空示例任务再播种")
    parser.add_argument("--clear", action="store_true", help="只删除示例数据")
    args = parser.parse_args()

    init_engine()
    today = date.today()

    with session_scope() as session:
        settings_store.seed(session)

        if args.clear:
            stats = clear_demo(session)
            print(f"✓ 已清除示例数据：{stats['task']} 条任务")
            print("  真实任务与设置不受影响")
            return 0

        if args.reset:
            clear_demo(session)

        for task_id, title, offset, tags in DEMO:
            task = session.get(Task, task_id)
            if task is None:
                task = Task(id=task_id, project_id=DEMO_LIST_ID, title=title)
                session.add(task)
            task.title = title
            task.status = 0
            task.tags = tags
            task.priority = 3
            task.due_date = None if offset is None else today + timedelta(days=offset)
            task.deleted_at = None

        # 只在用户还没配置清单时写入示例配置，避免覆盖真实设置
        if not str(settings_store.get_value(session, "list_id") or "").strip():
            settings_store.update(session, {"list_id": DEMO_LIST_ID, "filter_tag": "sched"})
        session.commit()

    print(f"✓ 已写入 {len(DEMO)} 个示例任务（清单 ID: {DEMO_LIST_ID}，标签: sched）")
    print("  打开 http://localhost:5173 查看待办列表")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
