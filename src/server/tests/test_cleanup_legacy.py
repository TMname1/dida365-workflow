"""清理脚本：旧结构能收敛成新结构，且绝不碰真实数据。

脚本用原生 sqlite3 直连文件，所以这里自己造一个旧结构的库，
不走 conftest 的 `client`（那条路径用的是新建的干净库，测不到"老库"）。
"""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cleanup_legacy.py"

# 旧库结构：5 张废弃表 + task 带 9 个死列 + settings 混着孤儿键
OLD_SCHEMA = """
create table plan (id varchar(64) primary key, plan_date date, status varchar(16));
create table plan_item (
    id varchar(64) primary key,
    plan_id varchar(64) references plan(id),
    task_id varchar(64),
    minutes integer
);
create table daily_capacity (day date primary key, minutes integer, note text);
create table dida_project (id varchar(64) primary key, name varchar(64), is_plan_list boolean);
create table time_log (id integer primary key autoincrement, task_id varchar(64), minutes integer);

create table settings (key varchar(64) primary key, value text not null, updated_at datetime);

create table task (
    id varchar(64) primary key,
    project_id varchar(64) not null,
    title varchar(512) not null,
    content text,
    priority integer not null,
    status integer not null,
    due_date date,
    is_all_day boolean not null,
    tags json not null,
    items_total integer not null,
    items_done integer not null,
    progress integer,
    estimate_minutes integer,
    spent_minutes integer not null,
    remaining_minutes integer,
    remaining_source varchar(16) not null,
    in_schedule boolean not null,
    excluded_reason varchar(32),
    completed_at datetime,
    deleted_at datetime,
    synced_at datetime,
    raw json
);

create table task_pref (task_id varchar(64) primary key, reveal_days integer, updated_at datetime);
create table task_order (
    task_id varchar(64) primary key,
    position integer not null,
    updated_at datetime
);
create table sync_log (
    id integer primary key autoincrement,
    trigger varchar(24) not null,
    status varchar(16) not null,
    started_at datetime not null,
    finished_at datetime,
    stats json,
    error text
);
create table focus_migration (
    id integer primary key autoincrement,
    title varchar(512) not null,
    project_id varchar(64) not null,
    start_task_id varchar(64) not null unique,
    end_task_id varchar(64) not null,
    start_at datetime not null,
    end_at datetime not null,
    focus_id varchar(32) not null unique,
    state varchar(16) not null,
    attempts integer not null,
    last_error text,
    created_at datetime not null,
    updated_at datetime not null
);
"""

NEW_TASK_COLUMNS = {
    "id",
    "project_id",
    "title",
    "content",
    "priority",
    "status",
    "due_date",
    "is_all_day",
    "tags",
    "completed_at",
    "deleted_at",
    "synced_at",
    "raw",
}


MODULE_NAME = "cleanup_legacy_under_test"


def _load_module():
    """按路径加载脚本模块。

    必须先注册进 `sys.modules`：脚本里用了 `from __future__ import annotations`，
    dataclass 解析字符串注解时要靠 `sys.modules[cls.__module__]`，否则报 AttributeError。
    """
    if MODULE_NAME in sys.modules:
        return sys.modules[MODULE_NAME]
    spec = importlib.util.spec_from_file_location(MODULE_NAME, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[MODULE_NAME] = module
    spec.loader.exec_module(module)
    return module


def _build_old_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(OLD_SCHEMA)
    con.executemany(
        "insert into task (id, project_id, title, content, priority, status, due_date,"
        " is_all_day, tags, items_total, items_done, progress, spent_minutes,"
        " remaining_source, in_schedule) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "t1",
                "p1",
                "真任务一",
                "描述一",
                3,
                0,
                "2026-12-05",
                1,
                '["sched"]',
                2,
                1,
                50,
                0,
                "none",
                1,
            ),
            ("t2", "p1", "真任务二", None, 1, 0, None, 1, "[]", 0, 0, None, 0, "none", 1),
        ],
    )
    con.execute("insert into task_pref (task_id, reveal_days) values ('t1', 3)")
    con.execute("insert into task_order (task_id, position) values ('t2', 0)")
    con.executemany(
        "insert into settings (key, value) values (?, ?)",
        [
            ("list_id", '"p1"'),
            ("filter_tag", '"sched"'),
            ("focus_list_id", '""'),
            ("buffer_ratio", "0.8"),
            ("workday", '["09:00", "21:00"]'),
        ],
    )
    con.execute("insert into plan (id, plan_date, status) values ('pl1', '2026-12-04', 'done')")
    con.execute(
        "insert into plan_item (id, plan_id, task_id, minutes) values ('pi1', 'pl1', 't1', 30)"
    )
    con.execute("insert into daily_capacity (day, minutes, note) values ('2026-12-04', 240, null)")
    con.execute("insert into dida_project (id, name, is_plan_list) values ('p1', '清单', 0)")
    con.commit()
    con.close()


@pytest.fixture()
def old_db(tmp_path: Path) -> Path:
    path = tmp_path / "app.db"
    _build_old_db(path)
    return path


def _snapshot(path: Path):
    con = sqlite3.connect(path)
    try:
        return _load_module().read_snapshot(con)
    finally:
        con.close()


def _apply(path: Path):
    module = _load_module()
    before = _snapshot(path)
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.execute("PRAGMA foreign_keys=ON")
        applied = module.apply(con, before)
        after = module.read_snapshot(con)
    finally:
        con.close()
    return applied, after


def test_snapshot_finds_every_legacy_item(old_db: Path) -> None:
    snapshot = _snapshot(old_db)

    # 顺序即删除顺序：plan_item 必须在 plan 之前（有外键）
    assert snapshot.legacy_tables == [
        "plan_item",
        "plan",
        "daily_capacity",
        "dida_project",
        "time_log",
    ]
    assert snapshot.legacy_columns == [
        "items_total",
        "items_done",
        "progress",
        "estimate_minutes",
        "spent_minutes",
        "remaining_minutes",
        "remaining_source",
        "in_schedule",
        "excluded_reason",
    ]
    assert snapshot.orphan_keys == ["buffer_ratio", "workday"]
    assert not snapshot.is_clean


def test_apply_removes_legacy_but_keeps_real_data(old_db: Path) -> None:
    applied, after = _apply(old_db)

    assert len(applied["tables"]) == 5
    assert len(applied["columns"]) == 9
    assert applied["setting_keys"] == ["buffer_ratio", "workday"]

    assert after.is_clean
    assert after.legacy_tables == []
    assert set(after.task_columns) == NEW_TASK_COLUMNS, "task 表应只剩 13 个在用的列"
    assert after.setting_keys == {"list_id", "filter_tag", "focus_list_id"}

    # 真实数据一行都不能少
    assert after.counts["task"] == 2
    assert after.counts["task_pref"] == 1
    assert after.counts["task_order"] == 1
    assert after.counts["sync_log"] == 0
    assert after.counts["focus_migration"] == 0

    con = sqlite3.connect(old_db)
    try:
        assert con.execute("select title, content from task where id = 't1'").fetchone() == (
            "真任务一",
            "描述一",
        )
        assert con.execute("select reveal_days from task_pref where task_id = 't1'").fetchone() == (
            3,
        )
        assert con.execute("select position from task_order where task_id = 't2'").fetchone() == (
            0,
        )
    finally:
        con.close()


def test_apply_twice_is_a_noop(old_db: Path) -> None:
    _apply(old_db)
    applied, after = _apply(old_db)

    assert applied == {"tables": [], "columns": [], "setting_keys": []}
    assert after.is_clean
    assert after.counts["task"] == 2


def test_backup_snapshots_the_database(old_db: Path) -> None:
    module = _load_module()
    target = module.backup(old_db)

    assert target.exists()
    assert target.parent.name == "backups"
    con = sqlite3.connect(target)
    try:
        assert con.execute("select count(*) from task").fetchone()[0] == 2
        # 备份里仍是旧结构，说明备份发生在清理之前
        assert "items_total" in [row[1] for row in con.execute("PRAGMA table_info(task)")]
    finally:
        con.close()


def test_cli_dry_run_changes_nothing(old_db: Path, monkeypatch, capsys) -> None:
    module = _load_module()
    monkeypatch.setattr(sys, "argv", ["cleanup_legacy", "--db", str(old_db)])

    assert module.main() == 0

    assert "dry-run" in capsys.readouterr().out
    assert not (old_db.parent / "backups").exists()
    assert "items_total" in _snapshot(old_db).task_columns


def test_cli_apply_then_reports_clean(old_db: Path, monkeypatch, capsys) -> None:
    module = _load_module()
    monkeypatch.setattr(sys, "argv", ["cleanup_legacy", "--db", str(old_db), "--apply"])

    assert module.main() == 0

    out = capsys.readouterr().out
    assert "已备份到" in out
    assert "结构已收敛" in out
    assert _snapshot(old_db).is_clean


def test_model_matches_cleaned_schema() -> None:
    """模型里不能把这些列再声明回来，否则新库又会带上它们。"""
    from app.models import Task

    assert set(Task.__table__.columns.keys()) == NEW_TASK_COLUMNS
