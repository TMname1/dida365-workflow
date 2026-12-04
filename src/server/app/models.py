"""数据模型。

约定：
- 时间字段一律使用 **本地日期(local_date)** 语义，时区折算在 dida 层完成。
- 业务表六张：KV 配置、镜像滴答任务、任务级显示阈值、无日期任务顺序、同步日志、专注记录迁移台账。

注意：`DateTime` 列一律存 **naive 本地时间**。SQLite 存 tz-aware 值后回读解析会失败。
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Setting(Base):
    """KV 配置，value 为 JSON 文本。"""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Task(Base):
    """滴答任务镜像（只读）。

    只保留真正在用的字段：同步写入、读侧展示、以及详情接口的降级兜底。
    旧版本遗留的排期/估时/进度列已随 `scripts/cleanup_legacy.py` 从库中删除，
    这里也不再声明——再声明回去就等于把垃圾请回来。
    """

    __tablename__ = "task"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # 滴答 task id
    project_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    content: Mapped[str | None] = mapped_column(Text)

    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 0 未完成 2 完成
    due_date: Mapped[date | None] = mapped_column(Date, index=True)
    is_all_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime)
    raw: Mapped[dict | None] = mapped_column(JSON)


class TaskPref(Base):
    """任务级的「还剩几天才显示」配置。

    单独一张表，不往 `task` 上加列：`task` 是滴答镜像，同步会重写、任务消失会被标删；
    配置按 task id 存在这里，任务回来时配置还在，任务真没了也不会串到别的任务上。
    `reveal_days is NULL` 或没有这一行 = 不折叠，一直显示。
    """

    __tablename__ = "task_pref"

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    reveal_days: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class TaskOrder(Base):
    """无到期日任务的手动顺序（拖动排序的结果）。

    有到期日的任务永远按到期时间排，谈不上"顺序"；无日期任务没有天然先后，
    用户拖出来的次序就存在这张表里。`position` 越小越靠前。

    和 `TaskPref` 一样单独一张表：`task` 是滴答镜像，同步会重写、任务消失会被
    标删；顺序按 task id 记在这里，任务回来时顺序还在。
    """

    __tablename__ = "task_order"

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SyncLog(Base):
    """每次同步一行，用于排查"上次什么时候拉过、拉到什么"。"""

    __tablename__ = "sync_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    started_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    stats: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)


class FocusMigration(Base):
    """一对「开始/结束」任务 → 一条专注记录的迁移台账。

    这张表只做两件事：**幂等**（同一个 start_task_id 只处理一次）和**追溯**
    （出了错还知道原本是哪两条任务、对应哪条专注记录）。

    状态机（顺序不可颠倒：专注记录写成功才允许删除任务）：

        pending ──add 成功──▶ recorded ──两条都删掉──▶ done
           │                      │
           └── add 失败 ──▶ failed └── 删除失败 ──▶ 停在 recorded，次日只补删除
    """

    __tablename__ = "focus_migration"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    project_id: Mapped[str] = mapped_column(String(64), nullable=False)

    # 配对的两条任务 id：起始那条做唯一键，保证一对只会入账一次
    start_task_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    end_task_id: Mapped[str] = mapped_column(String(64), nullable=False)

    start_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # naive 本地时间
    end_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # 我们自己生成的 24 位 hex，重试时复用，用于识别"写了但没落库"
    focus_id: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)

    state: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
