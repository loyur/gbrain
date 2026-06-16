"""Helpers for removing text values PostgreSQL cannot store."""

from __future__ import annotations

from typing import Any


def sanitize_postgres_text(value: Any) -> Any:
    """Recursively remove NUL bytes before values are sent through psycopg."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {
            sanitize_postgres_text(key) if isinstance(key, str) else key: sanitize_postgres_text(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize_postgres_text(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_postgres_text(item) for item in value)
    return value


def remove_nul_bytes(value: Any) -> str:
    return str(sanitize_postgres_text(value) or "")
