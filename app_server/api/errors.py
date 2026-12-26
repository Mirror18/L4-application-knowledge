"""统一错误响应体：`{"error": {"code", "message", "type"}}`（与 L2/L3 风格一致）。"""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


def error_response(
    status_code: int,
    message: str,
    *,
    code: str = "error",
    error_type: str = "api_error",
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    payload: dict[str, Any] = {
        "error": {"code": code, "message": message, "type": error_type}
    }
    if extra:
        payload.update(extra)
    return JSONResponse(status_code=status_code, content=payload)


def bad_request(message: str, *, code: str = "bad_request") -> JSONResponse:
    return error_response(400, message, code=code, error_type="invalid_request_error")


def not_found(message: str, *, code: str = "not_found") -> JSONResponse:
    return error_response(404, message, code=code, error_type="not_found")


def conflict(message: str, *, code: str = "conflict") -> JSONResponse:
    return error_response(409, message, code=code, error_type="conflict")


def upstream_unavailable(message: str) -> JSONResponse:
    return error_response(502, message, code="upstream_unavailable", error_type="upstream_error")


__all__ = [
    "error_response",
    "bad_request",
    "not_found",
    "conflict",
    "upstream_unavailable",
]
