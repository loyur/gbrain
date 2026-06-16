"""Whitelisted readonly PostgreSQL query MCP tool."""

from __future__ import annotations

import os
import re
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from skills.SupremeFormless.core.settings import get_db_url

from .contracts import JSONDict, MCPContext
from .errors import ErrorCode, MCPToolError
from .provenance import success_envelope

SOURCE_ID = "postgres_readonly_whitelist"

DEFAULT_WHITELIST = {
    "public.news_data",
    "public.stock_basic",
    "public.stock_daily",
    "public.portfolio_holding",
    "public.stock_trades",
    "sf.live_trading_pool",
}

_DML_RE = re.compile(
    r"\b(insert|update|delete|merge|copy|create|alter|drop|truncate|grant|revoke|vacuum|analyze|call|do)\b",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(
    r'"(?:[^"]|"")*"'
    r"|'(?:[^']|'')*'"
    r"|%\([a-zA-Z_][\w$]*\)s"
    r"|%s"
    r"|[a-zA-Z_][\w$]*"
    r"|\d+(?:\.\d+)?"
    r"|::|<=|>=|<>|!="
    r"|[(),.;*]"
    r"|\S"
)
_CLAUSE_TERMINATORS = {
    "where",
    "group",
    "order",
    "having",
    "limit",
    "offset",
    "fetch",
    "union",
    "intersect",
    "except",
    "returning",
}
_JOIN_WORDS = {"join", "inner", "left", "right", "full", "cross", "natural"}
_RELATION_MODIFIERS = {"only", "lateral"}


def _connect(context: MCPContext):
    if context.db_connect:
        return context.db_connect()
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=5)


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _allowed_tables() -> set[str]:
    raw = os.environ.get("MCP_DB_WHITELIST_TABLES", "")
    if not raw.strip():
        return {_canonical_table_name(item) for item in DEFAULT_WHITELIST}
    return {_canonical_table_name(item) for item in raw.split(",") if item.strip()}


def _normalize_table(value: str) -> str:
    return ".".join(part.strip('"').lower() for part in value.strip().split("."))


def _canonical_table_name(value: str) -> str:
    normalized = _normalize_table(value)
    if "." not in normalized:
        return f"public.{normalized}"
    return normalized


def _tokenize_sql(sql: str) -> list[str]:
    return _TOKEN_RE.findall(sql)


def _is_identifier(token: str) -> bool:
    return bool(re.fullmatch(r"[a-zA-Z_][\w$]*", token) or re.fullmatch(r'"(?:[^"]|"")*"', token))


def _identifier_value(token: str) -> str:
    if token.startswith('"') and token.endswith('"'):
        return token[1:-1].replace('""', '"')
    return token


def _token_depths(tokens: list[str]) -> list[int]:
    depths: list[int] = []
    depth = 0
    for token in tokens:
        if token == ")":
            depth = max(0, depth - 1)
        depths.append(depth)
        if token == "(":
            depth += 1
    return depths


def _find_matching_paren(tokens: list[str], start: int) -> int:
    depth = 0
    for index in range(start, len(tokens)):
        if tokens[index] == "(":
            depth += 1
        elif tokens[index] == ")":
            depth -= 1
            if depth == 0:
                return index
    return len(tokens) - 1


def _parse_qualified_identifier(tokens: list[str], start: int) -> tuple[str | None, int]:
    if start >= len(tokens) or not _is_identifier(tokens[start]):
        return None, start
    parts = [_identifier_value(tokens[start])]
    index = start + 1
    while index + 1 < len(tokens) and tokens[index] == "." and _is_identifier(tokens[index + 1]):
        parts.append(_identifier_value(tokens[index + 1]))
        index += 2
    return _normalize_table(".".join(parts)), index


def _extract_cte_names(tokens: list[str]) -> set[str]:
    if not tokens or tokens[0].lower() != "with":
        return set()
    names: set[str] = set()
    index = 1
    if index < len(tokens) and tokens[index].lower() == "recursive":
        index += 1
    while index < len(tokens):
        name, index = _parse_qualified_identifier(tokens, index)
        if not name:
            break
        names.add(name)
        if index < len(tokens) and tokens[index] == "(":
            index = _find_matching_paren(tokens, index) + 1
        if index >= len(tokens) or tokens[index].lower() != "as":
            break
        index += 1
        if index >= len(tokens) or tokens[index] != "(":
            break
        index = _find_matching_paren(tokens, index) + 1
        if index < len(tokens) and tokens[index] == ",":
            index += 1
            continue
        break
    return names


def _extract_table_references(sql: str) -> list[str]:
    tokens = _tokenize_sql(sql)
    depths = _token_depths(tokens)
    cte_names = _extract_cte_names(tokens)
    tables: list[str] = []

    for index, token in enumerate(tokens):
        if token.lower() != "from":
            continue
        base_depth = depths[index]
        cursor = index + 1
        expect_relation = True
        while cursor < len(tokens):
            token = tokens[cursor]
            lowered = token.lower()
            depth = depths[cursor]
            if depth < base_depth:
                break
            if depth == base_depth and lowered in _CLAUSE_TERMINATORS:
                break
            if depth == base_depth and lowered in _JOIN_WORDS:
                expect_relation = lowered == "join"
                cursor += 1
                continue
            if depth == base_depth and token == ",":
                expect_relation = True
                cursor += 1
                continue
            if depth == base_depth and lowered in {"on", "using"}:
                expect_relation = False
                cursor += 1
                continue

            if expect_relation:
                while cursor < len(tokens) and tokens[cursor].lower() in _RELATION_MODIFIERS:
                    cursor += 1
                if cursor >= len(tokens):
                    break
                if tokens[cursor] == "(":
                    cursor = _find_matching_paren(tokens, cursor) + 1
                    expect_relation = False
                    continue
                table, next_cursor = _parse_qualified_identifier(tokens, cursor)
                if table:
                    if table not in cte_names:
                        tables.append(table)
                    cursor = next_cursor
                    expect_relation = False
                    continue

            cursor += 1

    return tables


def _validate_readonly_sql(sql: str) -> tuple[str, list[str]]:
    text = sql.strip()
    if not text:
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "sql must not be empty", source_id=SOURCE_ID, retryable=False)
    if ";" in text.rstrip(";"):
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "multiple SQL statements are not allowed", source_id=SOURCE_ID, retryable=False)
    text = text.rstrip(";").strip()
    lowered = text.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "only SELECT/WITH readonly queries are allowed", source_id=SOURCE_ID, retryable=False)
    if "--" in text or "/*" in text or "*/" in text:
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "SQL comments are not allowed", source_id=SOURCE_ID, retryable=False)
    if _DML_RE.search(text):
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "mutating SQL keywords are not allowed", source_id=SOURCE_ID, retryable=False)

    tables = _extract_table_references(text)
    if not tables:
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "query must reference at least one table", source_id=SOURCE_ID, retryable=False)
    allowed = _allowed_tables()
    denied = [table for table in tables if _canonical_table_name(table) not in allowed]
    if denied:
        raise MCPToolError(
            ErrorCode.PERMISSION_DENIED,
            "query references non-whitelisted table(s): " + ", ".join(sorted(set(denied))),
            source_id=SOURCE_ID,
            retryable=False,
        )
    return text, tables


def query_db(payload: JSONDict, context: MCPContext) -> JSONDict:
    started_at = time.perf_counter()
    sql_text, tables = _validate_readonly_sql(str(payload.get("sql") or ""))
    params = payload.get("params") or []
    if not isinstance(params, list):
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, "params must be an array", source_id=SOURCE_ID, retryable=False)

    limit = min(max(int(payload.get("limit") or 100), 1), 500)
    timeout_ms = min(max(int(payload.get("timeout_ms") or 5000), 100), 30000)
    executable = f"SELECT * FROM ({sql_text}) AS mcp_readonly_subquery LIMIT %s"
    executable_params = tuple(params) + (limit,)

    try:
        with _connect(context) as conn:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL search_path = public")
                cur.execute(f"SET LOCAL statement_timeout = {timeout_ms}")
                cur.execute(executable, executable_params)
                rows = cur.fetchall()
                columns = [desc.name for desc in (cur.description or [])]
    except MCPToolError:
        raise
    except Exception as exc:
        raise MCPToolError(ErrorCode.SOURCE_UNAVAILABLE, f"postgres query failed: {exc}", source_id=SOURCE_ID) from exc

    data = {
        "columns": columns,
        "rows": [_jsonable(dict(row)) for row in rows],
        "row_count": len(rows),
        "tables": tables,
    }
    if not rows:
        raise MCPToolError(ErrorCode.NO_DATA, "query returned no rows", source_id=SOURCE_ID, retryable=False)
    return success_envelope(data, source_id=SOURCE_ID, query=payload, started_at=started_at, freshness="realtime")
