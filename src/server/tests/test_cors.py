"""跨源配置：真实域名不进代码，全部通过 CORS_ORIGINS / CORS_ORIGIN_REGEX 注入。

前后端分离后前端在 CF Pages、后端在 ECS，两者不同源；预检（OPTIONS）必须放行，
否则浏览器连 401 都拿不到，只会报一句语焉不详的 CORS 错误。
"""

from __future__ import annotations

from tests.conftest import build_client

PREFLIGHT_HEADERS = {"Access-Control-Request-Method": "GET"}


def test_preflight_allowed_for_configured_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://front.example.com")

    with build_client(tmp_path, monkeypatch) as client:
        resp = client.options(
            "/api/me",
            headers={"Origin": "https://front.example.com", **PREFLIGHT_HEADERS},
        )

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "https://front.example.com"
    assert resp.headers["access-control-allow-credentials"] == "true"


def test_preflight_allowed_for_pages_preview_by_regex(tmp_path, monkeypatch):
    """CF Pages 的预览域名带随机 hash，只能靠正则放行。"""
    monkeypatch.setenv("CORS_ORIGIN_REGEX", r"https://([\w-]+\.)?demo\.pages\.dev")

    with build_client(tmp_path, monkeypatch) as client:
        resp = client.options(
            "/api/me",
            headers={"Origin": "https://a1b2c3.demo.pages.dev", **PREFLIGHT_HEADERS},
        )

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "https://a1b2c3.demo.pages.dev"


def test_unknown_origin_is_rejected(tmp_path, monkeypatch):
    """不在白名单里的来源不能拿到 ACAO 头，否则等于对全网放开。"""
    monkeypatch.setenv("CORS_ORIGINS", "https://front.example.com")

    with build_client(tmp_path, monkeypatch) as client:
        resp = client.options(
            "/api/me",
            headers={"Origin": "https://evil.example.com", **PREFLIGHT_HEADERS},
        )

    assert "access-control-allow-origin" not in resp.headers


def test_local_vite_origin_always_allowed(tmp_path, monkeypatch):
    """本地开发不该依赖任何环境变量。"""
    monkeypatch.setenv("CORS_ORIGINS", "")

    with build_client(tmp_path, monkeypatch) as client:
        resp = client.options(
            "/api/me",
            headers={"Origin": "http://localhost:5173", **PREFLIGHT_HEADERS},
        )

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "http://localhost:5173"
