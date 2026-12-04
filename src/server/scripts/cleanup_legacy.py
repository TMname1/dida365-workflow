"""一次性清理：删掉代码里早已废弃的表、`task` 的遗留死列、`settings` 的孤儿键。

背景：`db.py` 只做 `Base.metadata.create_all`（只建不删），项目也没有 Alembic，
所以功能删掉之后，表和列会一直留在库里变成垃圾。

用法：

    uv run python src/server/scripts/cleanup_legacy.py            # 默认 dry-run，只打印清单
    uv run python src/server/scripts/cleanup_legacy.py --apply    # 执行（先自动备份）
    uv run python src/server/scripts/cleanup_legacy.py --apply --vacuum   # 顺带回收文件空间

**顺序要求**：本脚本必须先于新版本代码上线。新模型不再写这 9 个死列，而老库里
它们是 `NOT NULL` 且没有 DEFAULT，先换代码会在插入时报 `NOT NULL constraint failed`。

脚本本身幂等：跑过一次之后再跑，什么都不做。
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_ROOT))

from app.config import get_settings  # noqa: E402
from app.services.settings_store import DEFAULTS  # noqa: E402

# 已删除功能的遗留表。`plan_item` 必须排在 `plan` 前面：
# 它带 FK 指向 plan，而连接上开了 PRAGMA foreign_keys=ON。
LEGACY_TABLES: tuple[str, ...] = (
    "plan_item",
    "plan",
    "daily_capacity",
    "dida_project",
    "time_log",
)

# 旧版本的排期 / 估时 / 进度字段，现在的同步代码一个都不写。
LEGACY_TASK_COLUMNS: tuple[str, ...] = (
    "items_total",
    "items_done",
    "progress",
    "estimate_minutes",
    "spent_minutes",
    "remaining_minutes",
    "remaining_source",
    "in_schedule",
    "excluded_reason",
)

# 白名单从 settings_store 取，不硬编码：以后新增设置项时，脚本不会把它当孤儿删掉。
ALLOWED_SETTING_KEYS = tuple(DEFAULTS)

# 清理对象之外、需要留下来并报告行数的表
KEPT_TABLES: tuple[str, ...] = (
    "task",
    "task_pref",
    "task_order",
    "sync_log",
    "focus_migration",
    "settings",
)

# DROP COLUMN 从 3.35 起才支持
MIN_SQLITE = (3, 35, 0)


@dataclass
class Snapshot:
    """清理前后的库结构快照。"""

    tables: set[str]
    task_columns: list[str]
    setting_keys: set[str]
    counts: dict[str, int]

    @property
    def legacy_tables(self) -> list[str]:
        return [name for name in LEGACY_TABLES if name in self.tables]

    @property
    def legacy_columns(self) -> list[str]:
        return [name for name in LEGACY_TASK_COLUMNS if name in self.task_columns]

    @property
    def orphan_keys(self) -> list[str]:
        return sorted(self.setting_keys - set(ALLOWED_SETTING_KEYS))

    @property
    def is_clean(self) -> bool:
        return not (self.legacy_tables or self.legacy_columns or self.orphan_keys)


def _table_names(con: sqlite3.Connection) -> set[str]:
    return {row[0] for row in con.execute("select name from sqlite_master where type='table'")}


def read_snapshot(con: sqlite3.Connection) -> Snapshot:
    """读一次结构与行数。不存在的表一律当空。"""
    tables = _table_names(con)
    task_columns = [row[1] for row in con.execute('PRAGMA table_info("task")')]

    setting_keys: set[str] = set()
    if "settings" in tables:
        setting_keys = {row[0] for row in con.execute("select key from settings")}

    counts: dict[str, int] = {}
    for name in (*KEPT_TABLES, *LEGACY_TABLES):
        if name in tables:
            counts[name] = con.execute(f'select count(*) from "{name}"').fetchone()[0]
    return Snapshot(
        tables=tables,
        task_columns=task_columns,
        setting_keys=setting_keys,
        counts=counts,
    )


def describe(snapshot: Snapshot) -> list[str]:
    """要做什么，人来读。"""
    lines: list[str] = []
    for name in snapshot.legacy_tables:
        lines.append(f"DROP TABLE {name}（{snapshot.counts.get(name, 0)} 行）")
    for name in snapshot.legacy_columns:
        lines.append(f"ALTER TABLE task DROP COLUMN {name}")
    for key in snapshot.orphan_keys:
        lines.append(f"DELETE FROM settings WHERE key = '{key}'")
    return lines


def apply(
    con: sqlite3.Connection, snapshot: Snapshot, *, vacuum: bool = False
) -> dict[str, list[str]]:
    """按快照执行 DDL。整段一个事务，中途失败全部回滚。"""
    dropped_tables = snapshot.legacy_tables
    dropped_columns = snapshot.legacy_columns
    dropped_keys = snapshot.orphan_keys

    con.execute("BEGIN IMMEDIATE")
    try:
        for name in dropped_tables:
            con.execute(f'DROP TABLE IF EXISTS "{name}"')
        for name in dropped_columns:
            con.execute(f'ALTER TABLE "task" DROP COLUMN "{name}"')
        if dropped_keys:
            placeholders = ",".join("?" * len(dropped_keys))
            con.execute(f"DELETE FROM settings WHERE key IN ({placeholders})", dropped_keys)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise

    # VACUUM 不能在事务里跑
    if vacuum:
        con.execute("VACUUM")

    return {
        "tables": dropped_tables,
        "columns": dropped_columns,
        "setting_keys": dropped_keys,
    }


def backup(db_path: Path) -> Path:
    """用 sqlite 的 backup API 打快照，落到 data/backups/。

    不要用文件复制：WAL 模式下 `cp app.db` 会漏掉 `-wal` 里已提交的内容。
    """
    target_dir = db_path.parent / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"app-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"

    source = sqlite3.connect(db_path)
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()
    return target


def _connect_readonly(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)


def _print_snapshot(title: str, snapshot: Snapshot) -> None:
    print(f"\n{title}")
    print(f"  表数量      {len(snapshot.tables)}")
    print(f"  task 列数   {len(snapshot.task_columns)}")
    print(f"  settings 键 {len(snapshot.setting_keys)}")
    kept = "、".join(
        f"{name} {snapshot.counts[name]} 行" for name in KEPT_TABLES if name in snapshot.counts
    )
    if kept:
        print(f"  保留数据    {kept}")


def main() -> int:
    parser = argparse.ArgumentParser(description="清理数据库里已废弃的表、死列和孤儿设置键")
    parser.add_argument("--apply", action="store_true", help="真正执行；不加这个参数只打印清单")
    parser.add_argument("--vacuum", action="store_true", help="结束后 VACUUM 回收文件空间")
    parser.add_argument("--db", help="数据库文件路径，默认取 APP_DB_PATH")
    args = parser.parse_args()

    if sqlite3.sqlite_version_info < MIN_SQLITE:
        print(
            f"✗ 当前 SQLite {sqlite3.sqlite_version} 太旧，"
            f"DROP COLUMN 需要 {'.'.join(map(str, MIN_SQLITE))}+"
        )
        return 1

    db_path = Path(args.db) if args.db else get_settings().db_path
    if not db_path.exists():
        print(f"✗ 数据库不存在：{db_path}")
        print("  单用户本地部署不需要预先建库，启动后端会自动创建；无需清理。")
        return 1

    con = _connect_readonly(db_path)
    try:
        before = read_snapshot(con)
    finally:
        con.close()

    print(f"数据库：{db_path}")
    print(f"SQLite：{sqlite3.sqlite_version}")
    _print_snapshot("清理前", before)

    if before.is_clean:
        print("\n✓ 已经是干净结构，无需清理。")
        return 0

    actions = describe(before)
    print(f"\n计划执行 {len(actions)} 项：")
    for line in actions:
        print(f"  · {line}")

    if not args.apply:
        print("\n这是 dry-run，什么都没有改。确认无误后加 --apply 执行（会先自动备份）。")
        print("提示：执行前最好先停掉后端，避免 SQLite 写锁冲突。")
        return 0

    backup_path = backup(db_path)
    print(f"\n已备份到：{backup_path}")

    con = sqlite3.connect(db_path, isolation_level=None)
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=5000")
        applied = apply(con, before, vacuum=args.vacuum)
        after = read_snapshot(con)
    finally:
        con.close()

    print(f"\n✓ 已删除 {len(applied['tables'])} 张废弃表：{'、'.join(applied['tables']) or '无'}")
    print(f"✓ 已删除 {len(applied['columns'])} 个死列：{'、'.join(applied['columns']) or '无'}")
    print(
        f"✓ 已删除 {len(applied['setting_keys'])} 个孤儿设置键："
        f"{'、'.join(applied['setting_keys']) or '无'}"
    )
    if args.vacuum:
        print("✓ 已 VACUUM 回收文件空间")

    _print_snapshot("清理后", after)
    if after.is_clean:
        print("\n结构已收敛。可以启动/部署新版本代码了。")
    else:
        print("\n⚠ 还有遗留项没清掉，请检查上面的输出。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
