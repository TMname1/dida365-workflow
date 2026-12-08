"""应用配置：全部来自环境变量 / .env，单用户本地部署无需数据库存配置。"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 目录约定：配置在最外层（pyproject.toml / .env / .venv），src/ 只放代码，data/ 放运行期数据
REPO_ROOT = Path(__file__).resolve().parents[3]
SERVER_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    dida_client_id: str = ""
    dida_client_secret: str = ""
    dida_redirect_uri: str = "http://127.0.0.1:8000/api/auth/callback"

    # 授权完成后的回跳地址。
    # 开发期是 vite 的 5173，回调（8000）拿到的相对 "/" 会把浏览器带到后端端口，
    # 而后端托管的是 dist/（可能过期）——那样"授权完就看到旧界面"。
    # 留空则回跳自身 origin，适用于 FastAPI 单端口托管的生产模式。
    frontend_origin: str = "http://127.0.0.1:5173"

    app_db_path: str = "data/app.db"
    app_tz: str = "Asia/Shanghai"

    # —— 登录（单用户）——
    # 账号密码只认 .env。两者任一为空 → 登录接口一律拒绝（fail closed），
    # 避免"忘了配置反而变成谁都能进"。
    auth_username: str = ""
    auth_password: str = ""
    # 走 HTTPS 反代（如 nginx / Caddy）时设为 true，Cookie 才会带 Secure
    auth_cookie_secure: bool = False

    # —— 跨源（前后端分离）——
    # 前端来源白名单，逗号分隔。留空 = 只有下面代码里写死的本地 vite（5173）。
    # 生产必须配，否则浏览器会拦掉登录请求（表现是"密码对但一直回登录页"）。
    cors_origins: str = ""
    # CF Pages 的预览域名每次部署带随机 hash，列不全，用正则兜住。留空 = 不启用。
    cors_origin_regex: str = ""

    # token 落盘位置（refresh_token 可能轮换，故不写回 .env）
    token_file: str = "data/token.json"

    # 网页版私有 API 的 Cookie：浏览器里那个 t= 的值。
    # 官方 Open API 没有专注记录接口，写专注记录只能走这条路。
    dida_web_token: str = ""

    # 每天 00:00 的「任务配对 → 专注记录」自动迁移
    focus_cron_enabled: bool = True
    focus_min_minutes: int = 1  # 短于这个时长的配对视为误配，跳过
    focus_max_minutes: int = 720  # 长于这个时长（12h）视为跨天误配，跳过

    # 前端构建产物，存在时由 FastAPI 直接托管（单端口模式）
    static_dir: str = "dist"

    @property
    def db_path(self) -> Path:
        p = Path(self.app_db_path)
        return p if p.is_absolute() else REPO_ROOT / p

    @property
    def token_path(self) -> Path:
        p = Path(self.token_file)
        return p if p.is_absolute() else REPO_ROOT / p

    @property
    def static_path(self) -> Path:
        p = Path(self.static_dir)
        return p if p.is_absolute() else REPO_ROOT / p

    @property
    def dida_configured(self) -> bool:
        return bool(self.dida_client_id and self.dida_client_secret)

    @property
    def auth_configured(self) -> bool:
        return bool(self.auth_username.strip() and self.auth_password)

    @property
    def dida_web_configured(self) -> bool:
        return bool(self.dida_web_token.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    """测试/配置变更后重新读取。"""
    get_settings.cache_clear()
    os.environ.pop("_NOOP", None)
    return get_settings()
