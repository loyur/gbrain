"""Standard MCP error codes and response helpers."""

from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    AUTH_REQUIRED = "AUTH_REQUIRED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    RATE_LIMITED = "RATE_LIMITED"
    TIMEOUT = "TIMEOUT"
    NO_DATA = "NO_DATA"
    PARTIAL_DATA = "PARTIAL_DATA"
    SCHEMA_MISMATCH = "SCHEMA_MISMATCH"
    STALE_DATA = "STALE_DATA"
    INTERNAL_ERROR = "INTERNAL_ERROR"


RETRYABLE_CODES = {
    ErrorCode.SOURCE_UNAVAILABLE,
    ErrorCode.RATE_LIMITED,
    ErrorCode.TIMEOUT,
    ErrorCode.PARTIAL_DATA,
    ErrorCode.STALE_DATA,
}


class MCPToolError(Exception):
    """Exception mapped to the standard MCP error envelope."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        source_id: str | None = None,
        retryable: bool | None = None,
        retry_after_ms: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.source_id = source_id
        self.retryable = code in RETRYABLE_CODES if retryable is None else retryable
        self.retry_after_ms = retry_after_ms
        self.details = details or {}


def error_payload(error: MCPToolError) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "code": error.code.value,
        "message": error.message,
        "retryable": error.retryable,
        "retry_after_ms": error.retry_after_ms,
        "source_id": error.source_id,
    }
    if error.details:
        payload["details"] = error.details
    return payload
