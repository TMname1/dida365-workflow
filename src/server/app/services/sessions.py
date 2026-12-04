"""登录会话：只活在进程内存里，重启即全部失效。

为什么不用 JWT / 数据库：
- 单用户本地部署，"重启服务就要重新登录"是刻意要的语义；
- 内存 dict 天然满足，而且退出登录能**立刻**失效（无状态 token 做不到）；
- 代价是多 worker 之间不共享会话，所以启动命令必须单 worker（uvicorn 默认就是）。

失败限流也放这里：单用户场景不需要 Redis，一把进程锁足够。
"""

from __future__ import annotations

import secrets
import threading
import time

# 32 字节 ≈ 43 字符的 URL 安全随机串，暴力猜中概率可忽略
TOKEN_BYTES = 32

# 连续失败多少次后锁多久（按客户端 IP 计）
MAX_FAILURES = 5
LOCKOUT_SECONDS = 60

_lock = threading.Lock()

# token -> 创建时间戳（时间戳只用于排查问题，不参与校验）
_sessions: dict[str, float] = {}
# client key -> 最近失败时间列表
_failures: dict[str, list[float]] = {}


# —— 会话 ——


def create_session() -> str:
    token = secrets.token_urlsafe(TOKEN_BYTES)
    with _lock:
        _sessions[token] = time.time()
    return token


def is_valid(token: str | None) -> bool:
    if not token:
        return False
    with _lock:
        return token in _sessions


def revoke(token: str | None) -> None:
    if not token:
        return
    with _lock:
        _sessions.pop(token, None)


def session_count() -> int:
    with _lock:
        return len(_sessions)


# —— 失败限流 ——


def _prune(key: str, now: float) -> None:
    """丢掉锁定期之外的失败记录；调用方需持有 _lock。"""
    hits = _failures.get(key)
    if not hits:
        return
    keep = [at for at in hits if now - at < LOCKOUT_SECONDS]
    if keep:
        _failures[key] = keep
    else:
        _failures.pop(key, None)


def is_locked(key: str) -> bool:
    now = time.monotonic()
    with _lock:
        _prune(key, now)
        return len(_failures.get(key, ())) >= MAX_FAILURES


def record_failure(key: str) -> None:
    now = time.monotonic()
    with _lock:
        _prune(key, now)
        _failures.setdefault(key, []).append(now)


def reset_failures(key: str) -> None:
    with _lock:
        _failures.pop(key, None)


def clear_all() -> None:
    """测试用：清空会话和限流记录，避免用例之间互相污染。"""
    with _lock:
        _sessions.clear()
        _failures.clear()
