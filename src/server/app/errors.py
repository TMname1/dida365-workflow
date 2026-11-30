"""统一错误：前端只需要认 code，message 直接可展示。"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class NotConfigured(AppError):
    def __init__(self, message: str = "尚未完成滴答清单授权") -> None:
        super().__init__("not_configured", message, status_code=409)


class DidaError(AppError):
    def __init__(self, message: str, status_code: int = 502, details: dict | None = None) -> None:
        super().__init__("dida_error", message, status_code=status_code, details=details)


class NotFound(AppError):
    def __init__(self, message: str = "资源不存在") -> None:
        super().__init__("not_found", message, status_code=404)


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
    )
