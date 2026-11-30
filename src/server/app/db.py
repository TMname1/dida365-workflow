"""SQLite 引擎与会话。单用户本地部署，启动即建表，不做迁移。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import Base

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _apply_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_connection, _record) -> None:  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


def init_engine(db_path: Path | str | None = None, *, create: bool = True) -> Engine:
    """初始化全局引擎。测试可传 :memory: 或临时路径。

    注意：SQLite 内存库在连接间不共享，测试请用临时文件。
    """
    global _engine, _session_factory

    if db_path is None:
        path = get_settings().db_path
    else:
        path = Path(db_path) if str(db_path) != ":memory:" else Path(db_path)
    if isinstance(path, Path):
        path.parent.mkdir(parents=True, exist_ok=True)

    url = f"sqlite:///{path}" if str(path) != ":memory:" else "sqlite://"
    engine = create_engine(
        url, connect_args={"check_same_thread": False}, future=True, pool_pre_ping=True
    )
    _apply_pragmas(engine)
    _engine = engine
    _session_factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    if create:
        Base.metadata.create_all(engine)
    return engine


def get_engine() -> Engine:
    if _engine is None:
        return init_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    if _session_factory is None:
        init_engine()
    assert _session_factory is not None
    return _session_factory


@contextmanager
def session_scope() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI 依赖：每请求一个会话。"""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
