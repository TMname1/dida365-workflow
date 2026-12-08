"""登录门禁：没登录什么都不能调，密码错了要锁，登出立刻失效。"""

from __future__ import annotations

from app.services import sessions

GOOD = {"username": "tester", "password": "test-pass"}


def test_api_requires_login(anon_client):
    resp = anon_client.get("/api/tasks")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthenticated"


def test_me_reports_not_authenticated(anon_client):
    """前端启动靠它判断要不要跳登录页，未登录要 200 而不是 401。"""
    resp = anon_client.get("/api/me")
    assert resp.status_code == 200
    assert resp.json() == {"authenticated": False, "username": None}


def test_docs_are_protected(anon_client):
    assert anon_client.get("/openapi.json").status_code == 401


def test_wrong_password_rejected(anon_client):
    resp = anon_client.post("/api/login", json={"username": "tester", "password": "nope"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_credentials"
    # 失败之后仍然进不去
    assert anon_client.get("/api/tasks").status_code == 401


def test_login_sets_httponly_cookie(anon_client):
    resp = anon_client.post("/api/login", json=GOOD)
    assert resp.status_code == 200
    assert resp.json()["authenticated"] is True

    cookie = resp.headers["set-cookie"].lower()
    assert "dida_session=" in cookie
    assert "httponly" in cookie  # 前端 JS 读不到
    assert "samesite=lax" in cookie

    assert anon_client.get("/api/health").status_code == 200


def test_secure_cookie_uses_samesite_none(anon_client, monkeypatch):
    """跨源部署（CF Pages ↔ Cloudflare Tunnel）必须 SameSite=None，它依赖 Secure 同时出现。"""
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "1")

    from app.config import reload_settings

    reload_settings()
    try:
        resp = anon_client.post("/api/login", json=GOOD)
        assert resp.status_code == 200

        cookie = resp.headers["set-cookie"].lower()
        assert "samesite=none" in cookie
        assert "secure" in cookie
    finally:
        monkeypatch.undo()
        reload_settings()


def test_logout_revokes_session(client):
    assert client.get("/api/tasks").status_code == 200
    assert client.post("/api/logout").status_code == 200
    assert client.get("/api/tasks").status_code == 401


def test_tampered_cookie_rejected(anon_client):
    anon_client.cookies.set("dida_session", "forged-token")
    assert anon_client.get("/api/tasks").status_code == 401


def test_lockout_after_five_failures(anon_client):
    for _ in range(sessions.MAX_FAILURES):
        resp = anon_client.post("/api/login", json={"username": "tester", "password": "bad"})
        assert resp.status_code == 401

    # 锁定期内即使密码正确也拒绝，挡住脚本暴力猜
    resp = anon_client.post("/api/login", json=GOOD)
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "too_many_attempts"


def test_login_refused_when_credentials_not_configured(anon_client, monkeypatch):
    monkeypatch.setenv("AUTH_USERNAME", "")
    monkeypatch.setenv("AUTH_PASSWORD", "")

    from app.config import reload_settings

    reload_settings()
    try:
        resp = anon_client.post("/api/login", json=GOOD)
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "auth_not_configured"
    finally:
        # 恢复环境并把配置缓存刷回来，免得污染后续用例
        monkeypatch.undo()
        reload_settings()
