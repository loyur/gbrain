"""Readonly research report MCP tools backed by existing crawler output."""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from skills.SupremeFormless.core.settings import get_db_url

from .contracts import JSONDict, MCPContext
from .errors import ErrorCode, MCPToolError
from .provenance import success_envelope

SOURCE_ID = "research_crawler_news_data"
REPORT_SOURCES = ("eastmoney_report", "fxbaogao", "iwencai_report", "cninfo_announcement")


def _connect(context: MCPContext):
    if context.db_connect:
        return context.db_connect()
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=5)


def _as_jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _as_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_jsonable(item) for item in value]
    return value


def _infer_doc_type(row: Mapping[str, Any]) -> str:
    text = " ".join(
        str(row.get(key) or "").lower()
        for key in ("source", "category", "title")
    )
    if "annual" in text or "financial" in text or "finance" in text or "year" in text:
        return "financial_report"
    if "announcement" in text or "notice" in text or "cninfo" in text:
        return "announcement"
    return "research_report"


def _source_filter_sql() -> str:
    return """
        (
            source = ANY(%(report_sources)s)
            OR category ILIKE '%%report%%'
            OR category ILIKE '%%研报%%'
            OR category ILIKE '%%公告%%'
            OR title ILIKE '%%年报%%'
            OR title ILIKE '%%季报%%'
        )
    """


def _query_rows(payload: JSONDict, context: MCPContext) -> list[Mapping[str, Any]]:
    if context.research_search_provider:
        return context.research_search_provider(payload)

    limit = min(max(int(payload.get("limit") or 20), 1), 100)
    query = str(payload.get("query") or "").strip()
    symbols = [str(item).strip().upper() for item in payload.get("symbols") or [] if str(item).strip()]
    date_range = payload.get("date_range") or {}

    clauses = [_source_filter_sql()]
    params: dict[str, Any] = {"report_sources": list(REPORT_SOURCES), "limit": limit}
    if query:
        clauses.append("(title ILIKE %(query)s OR content ILIKE %(query)s OR author ILIKE %(query)s)")
        params["query"] = f"%{query}%"
    if symbols:
        symbol_clauses = []
        for idx, symbol in enumerate(symbols):
            key = f"symbol_{idx}"
            params[key] = f"%{symbol}%"
            symbol_clauses.append(f"stock_codes::text ILIKE %({key})s")
        clauses.append("(" + " OR ".join(symbol_clauses) + ")")
    if date_range.get("from"):
        clauses.append("pub_date >= %(date_from)s")
        params["date_from"] = date_range["from"]
    if date_range.get("to"):
        clauses.append("pub_date <= %(date_to)s")
        params["date_to"] = date_range["to"]

    sql = f"""
        SELECT
            msg_id, source, group_name, author, title, content, pub_date,
            stocks, stock_codes, stock_names, category, url, source_url,
            fetched_at, extended_fields
        FROM {os.environ.get("MCP_RESEARCH_TABLE", "news_data")}
        WHERE {" AND ".join(clauses)}
        ORDER BY pub_date DESC NULLS LAST, fetched_at DESC NULLS LAST
        LIMIT %(limit)s
    """
    try:
        with _connect(context) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall()
    except Exception as exc:
        raise MCPToolError(
            ErrorCode.SOURCE_UNAVAILABLE,
            f"research report source unavailable: {exc}",
            source_id=SOURCE_ID,
        ) from exc


def search_reports(payload: JSONDict, context: MCPContext) -> JSONDict:
    started_at = time.perf_counter()
    rows = _query_rows(payload, context)
    if not rows:
        raise MCPToolError(ErrorCode.NO_DATA, "no research reports matched the query", source_id=SOURCE_ID, retryable=False)

    need_snippets = bool(payload.get("need_snippets", True))
    requested_doc_types = {
        str(item).strip()
        for item in payload.get("doc_types") or []
        if str(item).strip()
    }
    data: list[dict[str, Any]] = []
    for row in rows:
        content = str(row.get("content") or "")
        fetched_at = _as_jsonable(row.get("fetched_at"))
        doc_type = _infer_doc_type(row)
        if requested_doc_types and doc_type not in requested_doc_types:
            continue
        item = {
            "doc_id": row.get("msg_id"),
            "title": row.get("title"),
            "doc_type": doc_type,
            "publish_date": _as_jsonable(row.get("pub_date")),
            "source": row.get("source"),
            "category": row.get("category"),
            "symbols": _as_jsonable(row.get("stock_codes") or []),
            "score": None,
            "provenance": {
                "source_id": str(row.get("source") or SOURCE_ID),
                "crawler": row.get("source"),
                "retrieved_at": fetched_at,
                "raw_url": row.get("source_url") or row.get("url"),
            },
        }
        if need_snippets:
            item["snippet"] = content[:500]
        data.append(item)
    if not data:
        raise MCPToolError(ErrorCode.NO_DATA, "no research reports matched the requested doc_types", source_id=SOURCE_ID, retryable=False)
    return success_envelope(data, source_id=SOURCE_ID, query=payload, started_at=started_at, freshness="P1D")


def _fetch_row(doc_id: str, context: MCPContext) -> Mapping[str, Any] | None:
    if context.research_fetch_provider:
        return context.research_fetch_provider(doc_id)

    try:
        with _connect(context) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        msg_id, source, group_name, author, title, content, pub_date,
                        stocks, stock_codes, stock_names, category, url, source_url,
                        fetched_at, extended_fields
                    FROM {os.environ.get("MCP_RESEARCH_TABLE", "news_data")}
                    WHERE msg_id = %s
                    LIMIT 1
                    """,
                    (doc_id,),
                )
                return cur.fetchone()
    except Exception as exc:
        raise MCPToolError(
            ErrorCode.SOURCE_UNAVAILABLE,
            f"research report source unavailable: {exc}",
            source_id=SOURCE_ID,
        ) from exc


def fetch_report(payload: JSONDict, context: MCPContext) -> JSONDict:
    started_at = time.perf_counter()
    doc_id = str(payload.get("doc_id") or "").strip()
    row = _fetch_row(doc_id, context)
    if not row:
        raise MCPToolError(ErrorCode.NO_DATA, f"research report not found: {doc_id}", source_id=SOURCE_ID, retryable=False)

    include_content = bool(payload.get("include_content", True))
    content_limit = min(max(int(payload.get("content_limit") or 20000), 1), 200000)
    content = str(row.get("content") or "")
    data = {
        "doc_id": row.get("msg_id"),
        "title": row.get("title"),
        "doc_type": _infer_doc_type(row),
        "publish_date": _as_jsonable(row.get("pub_date")),
        "source": row.get("source"),
        "category": row.get("category"),
        "author": row.get("author"),
        "symbols": _as_jsonable(row.get("stock_codes") or []),
        "extended_fields": _as_jsonable(row.get("extended_fields") or {}),
        "provenance": {
            "source_id": str(row.get("source") or SOURCE_ID),
            "crawler": row.get("source"),
            "retrieved_at": _as_jsonable(row.get("fetched_at")),
            "raw_url": row.get("source_url") or row.get("url"),
        },
    }
    if include_content:
        data["content"] = content[:content_limit]
        data["truncated"] = len(content) > content_limit
    return success_envelope([data], source_id=SOURCE_ID, query=payload, started_at=started_at, freshness="P1D")
