"""HTTP API v2 response helpers and application exception types."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any


class ApiError(Exception):
    """Structured error mapped cleanly to an HTTP response."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def json_response(status_code: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Return an API Gateway HTTP API v2 proxy JSON response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
        },
        "body": json.dumps(payload, default=_json_default),
    }


def error_response(status_code: int, code: str, message: str) -> dict[str, Any]:
    """Return a consistent safe error payload without leaking internals."""
    return json_response(status_code, {"error": {"code": code, "message": message}})
