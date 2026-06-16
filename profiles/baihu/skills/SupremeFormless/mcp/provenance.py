"""Provenance and diagnostics helpers for MCP tool responses."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping
from datetime import datetime, timezone, timedelta
from typing import Any

CST = timezone(timedelta(hours=8))


def now_cst_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def query_hash(payload: Mapping[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def make_provenance(
    *,
    source_id: str,
    query: Mapping[str, Any],
    retrieved_at: str | None = None,
    version: str | None = None,
    freshness: str = "unknown",
    raw_url: str | None = None,
) -> dict[str, Any]:
    payload = {
        "source_id": source_id,
        "retrieved_at": retrieved_at or now_cst_iso(),
        "query_hash": query_hash(query),
        "version": version or "snapshot-" + datetime.now(CST).strftime("%Y%m%d"),
        "freshness": freshness,
    }
    if raw_url:
        payload["raw_url"] = raw_url
    return payload


def diagnostics(started_at: float, *, partial: bool = False, warnings: list[str] | None = None) -> dict[str, Any]:
    return {
        "partial": partial,
        "warnings": warnings or [],
        "latency_ms": max(0, int((time.perf_counter() - started_at) * 1000)),
    }


def success_envelope(
    data: Any,
    *,
    source_id: str,
    query: Mapping[str, Any],
    started_at: float,
    retrieved_at: str | None = None,
    freshness: str = "unknown",
    warnings: list[str] | None = None,
    partial: bool = False,
) -> dict[str, Any]:
    return {
        "data": data,
        "provenance": make_provenance(
            source_id=source_id,
            query=query,
            retrieved_at=retrieved_at,
            freshness=freshness,
        ),
        "diagnostics": diagnostics(started_at, partial=partial, warnings=warnings),
    }
