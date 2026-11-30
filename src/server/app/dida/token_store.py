"""token 持久化。

refresh_token 可能被服务端轮换，所以不能只写 .env（会被下次启动覆盖），
统一落到 data/token.json；.env 里的 DIDA_REFRESH_TOKEN 只作为首次种子。
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from dataclasses import asdict, dataclass

from app.config import get_settings


@dataclass
class Token:
    access_token: str = ""
    refresh_token: str = ""
    expires_at: float = 0.0  # unix 秒
    scope: str = "tasks:read tasks:write"

    @property
    def expired(self) -> bool:
        return self.expires_at > 0 and time.time() > self.expires_at - 60


def load() -> Token | None:
    path = get_settings().token_path
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return Token(**{k: v for k, v in data.items() if k in Token.__annotations__})
        except (json.JSONDecodeError, TypeError):
            return None
    seed = os.environ.get("DIDA_REFRESH_TOKEN", "").strip()
    if seed:
        return Token(refresh_token=seed, expires_at=0.0)
    return None


def save(token: Token) -> None:
    path = get_settings().token_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(token), ensure_ascii=False, indent=2), encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def clear() -> None:
    path = get_settings().token_path
    if path.exists():
        path.unlink()


def is_ready() -> bool:
    token = load()
    return bool(token and (token.access_token or token.refresh_token))
