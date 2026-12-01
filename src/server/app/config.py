"""应用配置：全部来自环境变量 / .env，单用户本地部署无需数据库存配置。"""

from __future__ import annotations

import os
from datetime import time
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 目录约定：配置在最外层（pyproject.toml / .env / .venv），src/ 只放代码，data/ 放运行期数据
REPO_ROOT = Path(__file__).resolve().parents[3]
SERVER_ROOT = Path(__file__).resolve().parents[1]


def _parse_hhmm(value: str, fallback: time) -> time:
    try:
        hour, minute = value.strip().split(":")
        return time(int(hour), int(minute))
    except (ValueError, AttributeError):
        return fallback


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
    app_work_start: str = "09:00"
    app_work_end: str = "21:00"

    # token 落盘位置（refresh_token 可能轮换，故不写回 .env）
    token_file: str = "data/token.json"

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
    def work_start(self) -> time:
        return _parse_hhmm(self.app_work_start, time(9, 0))

    @property
    def work_end(self) -> time:
        return _parse_hhmm(self.app_work_end, time(21, 0))

    @property
    def dida_configured(self) -> bool:
        return bool(self.dida_client_id and self.dida_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    """测试/配置变更后重新读取。"""
    get_settings.cache_clear()
    os.environ.pop("_NOOP", None)
    return get_settings()
