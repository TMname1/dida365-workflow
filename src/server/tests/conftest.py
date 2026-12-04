from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, time

import pytest
from fastapi.testclient import TestClient

# 测试用的登录凭证：与 .env 无关，client fixture 会把它写进环境变量
TEST_USER = "tester"
TEST_PASSWORD = "test-pass"


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    """把"现在"固定在当天 09:00，避免"过了 21 点容量归零"导致用例随机失败。"""
    from app.utils import timeutil

    real_today = timeutil.local_today()
    fixed = datetime.combine(real_today, time(9, 0), tzinfo=timeutil.tz())
    monkeypatch.setattr(timeutil, "local_now", lambda: fixed)
    yield fixed


@pytest.fixture(autouse=True)
def reset_login_state():
    """内存会话跨用例共享，必须每个用例前清空，否则上一个用例的登录态会漏过来。"""
    from app.services import sessions

    sessions.clear_all()
    yield
    sessions.clear_all()


@contextmanager
def build_client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("APP_DB_PATH", str(db_file))
    monkeypatch.setenv("APP_TZ", "Asia/Shanghai")
    # 隔离 token 文件：否则真实授权过之后（data/token.json 存在），
    # 断言"未授权"的用例会随本机状态漂移。
    monkeypatch.setenv("TOKEN_FILE", str(tmp_path / "token.json"))
    # 关掉 00:00 的专注迁移调度：TestClient 会进 lifespan，否则每个用例都起一个
    # 睡到半夜的后台任务。
    monkeypatch.setenv("FOCUS_CRON_ENABLED", "0")
    monkeypatch.setenv("DIDA_WEB_TOKEN", "")
    # 登录凭证也走环境变量，测试不依赖本机 .env
    monkeypatch.setenv("AUTH_USERNAME", TEST_USER)
    monkeypatch.setenv("AUTH_PASSWORD", TEST_PASSWORD)

    from app.config import reload_settings

    reload_settings()

    from app import db as dbmod

    dbmod.init_engine(db_file)
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client

    dbmod._engine = None
    dbmod._session_factory = None


@pytest.fixture()
def anon_client(tmp_path, monkeypatch):
    """未登录的客户端：用来验证"没登录什么都调不了"。"""
    with build_client(tmp_path, monkeypatch) as test_client:
        yield test_client


@pytest.fixture()
def client(anon_client):
    """已登录的客户端：原有业务用例都靠它，不必每条都写登录。"""
    resp = anon_client.post("/api/login", json={"username": TEST_USER, "password": TEST_PASSWORD})
    assert resp.status_code == 200, resp.text
    return anon_client
