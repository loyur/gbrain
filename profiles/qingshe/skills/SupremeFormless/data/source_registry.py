#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Data source registry with Tushare -> AKShare fallback ordering."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from skills.SupremeFormless.core.settings import get_db
from skills.SupremeFormless.data.akshare_client import AKSHARE_SOURCE, AKSHARE_TIER, AKShareClient, default_client
from skills.SupremeFormless.data.tushare_mcp_client import call_tushare

logger = logging.getLogger(__name__)

TUSHARE_SOURCE = "tushare"
TUSHARE_TIER = "T1"
SOURCE_PRIORITIES = (TUSHARE_SOURCE, AKSHARE_SOURCE)
SOURCE_TIERS = {TUSHARE_SOURCE: TUSHARE_TIER, AKSHARE_SOURCE: AKSHARE_TIER}


@dataclass(frozen=True)
class SourceMapping:
    table: str
    tushare_api: str | None
    akshare_api: str
    akshare_loader: str
    description: str


SOURCE_MAPPINGS: dict[str, SourceMapping] = {
    "stock_daily": SourceMapping(
        table="public.stock_daily",
        tushare_api="daily",
        akshare_api="stock_zh_a_hist",
        akshare_loader="fetch_stock_daily",
        description="A股日线缺口兜底",
    ),
    "public.stock_daily": SourceMapping(
        table="public.stock_daily",
        tushare_api="daily",
        akshare_api="stock_zh_a_hist",
        akshare_loader="fetch_stock_daily",
        description="A股日线缺口兜底",
    ),
    "moneyflow": SourceMapping(
        table="public.moneyflow",
        tushare_api="moneyflow",
        akshare_api="stock_individual_fund_flow",
        akshare_loader="fetch_fund_flow",
        description="个股资金流辅助兜底",
    ),
    "fund_flow": SourceMapping(
        table="public.moneyflow",
        tushare_api="moneyflow",
        akshare_api="stock_individual_fund_flow",
        akshare_loader="fetch_fund_flow",
        description="个股资金流辅助兜底",
    ),
    "industry_boards": SourceMapping(
        table="public.index_classify",
        tushare_api="index_classify",
        akshare_api="stock_board_industry_name_em",
        akshare_loader="fetch_eastmoney_boards",
        description="东方财富行业板块维表补充",
    ),
    "concept": SourceMapping(
        table="public.concept",
        tushare_api="concept",
        akshare_api="stock_board_concept_name_em",
        akshare_loader="fetch_eastmoney_boards",
        description="东方财富概念板块维表补充",
    ),
    "dc_concept": SourceMapping(
        table="public.dc_concept",
        tushare_api="dc_concept",
        akshare_api="stock_board_concept_name_em",
        akshare_loader="fetch_eastmoney_boards",
        description="东方财富概念板块维表补充",
    ),
}


def resolve_mapping(table: str) -> SourceMapping:
    key = table.strip()
    mapping = SOURCE_MAPPINGS.get(key)
    if mapping is None:
        raise KeyError(f"未注册数据源 fallback: {table}")
    return mapping


def _with_source(rows: list[dict[str, Any]], source: str, api_name: str) -> list[dict[str, Any]]:
    tier = SOURCE_TIERS[source]
    for row in rows:
        row.setdefault("data_source", source)
        row.setdefault("data_source_tier", tier)
        row.setdefault("source_api", api_name)
    return rows


def _fetch_tushare_rows(mapping: SourceMapping, **kwargs: Any) -> list[dict[str, Any]]:
    if mapping.tushare_api is None:
        return []
    params = dict(kwargs)
    params.pop("client", None)
    params.pop("adjust", None)
    rows = [dict(row) for row in call_tushare(mapping.tushare_api, **params)]
    return _with_source(rows, TUSHARE_SOURCE, mapping.tushare_api)


def _fetch_akshare_rows(mapping: SourceMapping, *, client: AKShareClient = default_client, **kwargs: Any) -> list[dict[str, Any]]:
    if mapping.akshare_loader == "fetch_stock_daily":
        ts_code = _require_ts_code(kwargs)
        rows = client.fetch_stock_daily(
            ts_code,
            start_date=kwargs.get("start_date"),
            end_date=kwargs.get("end_date"),
            adjust=kwargs.get("adjust", "qfq"),
        )
    elif mapping.akshare_loader == "fetch_fund_flow":
        rows = client.fetch_fund_flow(_require_ts_code(kwargs))
    elif mapping.akshare_loader == "fetch_eastmoney_boards":
        board_type = "industry" if mapping.akshare_api == "stock_board_industry_name_em" else "concept"
        rows = client.fetch_eastmoney_boards(board_type)
    else:
        raise KeyError(f"未注册 AKShare loader: {mapping.akshare_loader}")
    return _with_source([dict(row) for row in rows], AKSHARE_SOURCE, mapping.akshare_api)


def _require_ts_code(params: Mapping[str, Any]) -> str:
    ts_code = params.get("ts_code")
    if not ts_code:
        raise ValueError("AKShare fallback 需要 ts_code")
    return str(ts_code)


def get_data(
    table: str,
    ts_code: str | None = None,
    *,
    client: AKShareClient = default_client,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    """Fetch data by table alias with Tushare T1 first, AKShare T2 fallback."""
    mapping = resolve_mapping(table)
    params = dict(kwargs)
    if ts_code is not None:
        params["ts_code"] = ts_code

    last_error: Exception | None = None
    try:
        rows = _fetch_tushare_rows(mapping, **params)
        if rows:
            return rows
    except Exception as exc:
        last_error = exc
        logger.warning("Tushare primary failed table=%s api=%s error=%s", table, mapping.tushare_api, exc)

    try:
        rows = _fetch_akshare_rows(mapping, client=client, **params)
        if rows:
            return rows
    except Exception as exc:
        logger.error("AKShare fallback failed table=%s api=%s error=%s", table, mapping.akshare_api, exc)
        if last_error:
            raise RuntimeError(f"Tushare 和 AKShare 均失败: {last_error}; {exc}") from exc
        raise

    return []


def ensure_data_source_health_table(conn: Any | None = None) -> None:
    """Create sf.data_source_health for source health monitoring."""
    owns_conn = conn is None
    connection = conn or get_db()
    try:
        with connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS sf")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS sf.data_source_health (
                    id BIGSERIAL PRIMARY KEY,
                    table_name TEXT NOT NULL,
                    interface_name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    source_tier TEXT NOT NULL,
                    ts_code TEXT NOT NULL DEFAULT '',
                    last_success_at TIMESTAMPTZ,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (table_name, interface_name, source, ts_code)
                )
                """
            )
        if owns_conn:
            connection.commit()
    finally:
        if owns_conn:
            connection.close()


def record_source_health(
    *,
    table_name: str,
    interface_name: str,
    source: str,
    row_count: int,
    error_message: str | None = None,
    ts_code: str | None = None,
    conn: Any | None = None,
) -> None:
    """Upsert the latest health state for one data source call."""
    owns_conn = conn is None
    connection = conn or get_db()
    now = datetime.now(timezone.utc)
    try:
        ensure_data_source_health_table(connection)
        with connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO sf.data_source_health (
                    table_name, interface_name, source, source_tier, ts_code,
                    last_success_at, row_count, error_message, checked_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (table_name, interface_name, source, ts_code) DO UPDATE SET
                    source_tier = EXCLUDED.source_tier,
                    last_success_at = COALESCE(EXCLUDED.last_success_at, sf.data_source_health.last_success_at),
                    row_count = EXCLUDED.row_count,
                    error_message = EXCLUDED.error_message,
                    checked_at = NOW()
                """,
                (
                    table_name,
                    interface_name,
                    source,
                    SOURCE_TIERS.get(source, ""),
                    ts_code or "",
                    now if error_message is None else None,
                    int(row_count),
                    error_message,
                ),
            )
        if owns_conn:
            connection.commit()
    finally:
        if owns_conn:
            connection.close()


def fill_stock_daily_gaps(
    ts_code: str,
    *,
    start_date: str,
    end_date: str,
    conn: Any | None = None,
    client: AKShareClient = default_client,
) -> int:
    """Fill missing public.stock_daily rows with AKShare without overwriting Tushare data."""
    owns_conn = conn is None
    connection = conn or get_db()
    inserted = 0
    mapping = resolve_mapping("public.stock_daily")
    try:
        ensure_stock_daily_source_columns(connection)
        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT trade_date
                FROM public.stock_daily
                WHERE ts_code = %s AND trade_date BETWEEN %s AND %s
                """,
                (ts_code, start_date, end_date),
            )
            existing_dates = {str(row[0]) for row in cur.fetchall()}

            rows = [
                row
                for row in client.fetch_stock_daily(ts_code, start_date=start_date, end_date=end_date)
                if str(row.get("trade_date")) not in existing_dates
            ]
            for row in rows:
                cur.execute(
                    """
                    INSERT INTO public.stock_daily (
                        ts_code, trade_date, open, high, low, close, vol, amount,
                        data_source, source_api, source_updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'akshare', %s, NOW())
                    ON CONFLICT (ts_code, trade_date) DO NOTHING
                    """,
                    (
                        row.get("ts_code") or ts_code,
                        row.get("trade_date"),
                        row.get("open"),
                        row.get("high"),
                        row.get("low"),
                        row.get("close"),
                        row.get("vol"),
                        row.get("amount"),
                        row.get("source_api") or mapping.akshare_api,
                    ),
                )
                inserted += cur.rowcount or 0

        record_source_health(
            table_name=mapping.table,
            interface_name=mapping.akshare_api,
            source=AKSHARE_SOURCE,
            row_count=inserted,
            ts_code=ts_code,
            conn=connection,
        )
        if owns_conn:
            connection.commit()
        return inserted
    except Exception as exc:
        record_source_health(
            table_name=mapping.table,
            interface_name=mapping.akshare_api,
            source=AKSHARE_SOURCE,
            row_count=inserted,
            error_message=str(exc),
            ts_code=ts_code,
            conn=connection,
        )
        if owns_conn:
            connection.commit()
        raise
    finally:
        if owns_conn:
            connection.close()


def ensure_stock_daily_source_columns(conn: Any) -> None:
    """Add source metadata columns used by AKShare gap fills."""
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE public.stock_daily ADD COLUMN IF NOT EXISTS data_source VARCHAR(30) DEFAULT 'tushare'")
        cur.execute("ALTER TABLE public.stock_daily ADD COLUMN IF NOT EXISTS source_api VARCHAR(80)")
        cur.execute("ALTER TABLE public.stock_daily ADD COLUMN IF NOT EXISTS source_updated_at TIMESTAMPTZ")


def fallback_summary(rows: list[Mapping[str, Any]]) -> str:
    """Human-readable source marker for reports."""
    if not rows:
        return "无数据"
    sources = sorted({str(row.get("data_source") or "unknown") for row in rows})
    return ",".join(sources)


def registered_fallbacks() -> dict[str, dict[str, str | None]]:
    return {
        key: {
            "table": mapping.table,
            "primary": mapping.tushare_api,
            "fallback": mapping.akshare_api,
            "description": mapping.description,
        }
        for key, mapping in SOURCE_MAPPINGS.items()
    }
