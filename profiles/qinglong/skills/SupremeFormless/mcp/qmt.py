"""Readonly QMT-backed MCP tools."""

from __future__ import annotations

import time
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .contracts import JSONDict, MCPContext
from .errors import ErrorCode, MCPToolError
from .provenance import success_envelope

SOURCE_ID = "qmt_readonly"


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _positions(source: str, status: str | None, limit: int | None, context: MCPContext) -> list[Mapping[str, Any]]:
    if context.qmt_position_provider:
        return context.qmt_position_provider(source, status, limit)
    try:
        from skills.SupremeFormless.qmt.qmt_snapshot import get_positions_from_db

        rows = get_positions_from_db(status=status, limit=limit)
    except Exception as exc:
        raise MCPToolError(ErrorCode.SOURCE_UNAVAILABLE, f"QMT readonly source unavailable: {exc}", source_id=SOURCE_ID) from exc
    if limit:
        rows = rows[:limit]
    return rows


def get_positions(payload: JSONDict, context: MCPContext) -> JSONDict:
    started_at = time.perf_counter()
    source = str(payload.get("source") or "db_snapshot")
    if source not in {"db_snapshot"}:
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "source must be db_snapshot (QMT SSH 实盘已下线)", source_id=SOURCE_ID, retryable=False)
    status = payload.get("status")
    status = str(status) if status is not None else None
    limit = payload.get("limit")
    limit = min(max(int(limit), 1), 500) if limit is not None else None
    rows = [_jsonable(dict(row)) for row in _positions(source, status, limit, context)]
    if not rows:
        raise MCPToolError(ErrorCode.NO_DATA, "QMT position source returned no rows", source_id=SOURCE_ID, retryable=False)
    data = []
    for row in rows:
        row["provenance"] = {
            "source_id": SOURCE_ID,
            "crawler": "qmt_snapshot",
            "retrieved_at": row.get("updated_at"),
            "raw_url": None,
        }
        data.append(row)
    return success_envelope(data, source_id=SOURCE_ID, query=payload, started_at=started_at, freshness="realtime")


def get_cash(payload: JSONDict, context: MCPContext) -> JSONDict:
    started_at = time.perf_counter()
    source = str(payload.get("source") or "db_snapshot")
    if source not in {"db_snapshot"}:
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "source must be db_snapshot (QMT SSH 实盘已下线)", source_id=SOURCE_ID, retryable=False)
    try:
        if context.qmt_cash_provider:
            cash = context.qmt_cash_provider(source)
        else:
            from skills.SupremeFormless.qmt.qmt_snapshot import get_cash_from_db

            cash = get_cash_from_db()
    except Exception as exc:
        raise MCPToolError(ErrorCode.SOURCE_UNAVAILABLE, f"QMT cash source unavailable: {exc}", source_id=SOURCE_ID) from exc
    return success_envelope({"cash": float(cash), "currency": "CNY"}, source_id=SOURCE_ID, query=payload, started_at=started_at, freshness="realtime")


def get_quotes(payload: JSONDict, context: MCPContext) -> JSONDict:
    started_at = time.perf_counter()
    symbols = [str(item).strip().upper() for item in payload.get("symbols") or [] if str(item).strip()]
    if not symbols:
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "symbols must not be empty", source_id=SOURCE_ID, retryable=False)
    source = str(payload.get("source") or "db_snapshot")
    rows = _positions(source, "holding", None, context)
    wanted = set(symbols)
    quotes: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        ts_code = str(item.get("ts_code") or "").upper()
        if ts_code not in wanted:
            continue
        price = item.get("current_price")
        if price in (None, ""):
            continue
        quotes.append(
            {
                "ts_code": ts_code,
                "price": float(price),
                "name": item.get("name"),
                "event_time": _jsonable(item.get("updated_at")),
                "provenance": {
                    "source_id": SOURCE_ID,
                    "crawler": "qmt_snapshot",
                    "retrieved_at": _jsonable(item.get("updated_at")),
                    "raw_url": None,
                },
            }
        )
    if not quotes:
        raise MCPToolError(ErrorCode.NO_DATA, "no QMT quotes matched requested symbols", source_id=SOURCE_ID, retryable=False)
    return success_envelope(quotes, source_id=SOURCE_ID, query=payload, started_at=started_at, freshness="realtime")
