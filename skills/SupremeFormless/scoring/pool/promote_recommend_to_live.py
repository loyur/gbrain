#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""将推荐池前 10 名（综合评分）晋升到实盘候选池。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

ROOT_DIR = Path(__file__).resolve().parents[5]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from skills.SupremeFormless.core.settings import get_db_url

LIMIT = 10
DEFAULT_SIGNAL_SOURCE = "pool_recommend"
ALLOW_EXTEND_LIVE_POOL_COLUMNS = os.getenv("ALLOW_EXTEND_LIVE_POOL_COLUMNS", "0").lower() in {
    "1", "true", "yes", "on"
}


def _fetch_table_columns(conn: psycopg.Connection, schema: str, table: str) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s
              AND table_name = %s
            """,
            (schema, table),
        )
        return {str(row[0]) for row in cur.fetchall()}


def _table_exists(conn: psycopg.Connection, schema: str, table: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"{schema}.{table}",))
        row = cur.fetchone()
        return bool(row and row[0] is not None)


def _resolve_stock_score_table(conn: psycopg.Connection) -> str | None:
    if _table_exists(conn, "sf", "stock_score"):
        return "sf.stock_score"
    if _table_exists(conn, "public", "stock_score"):
        return "public.stock_score"
    return None


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _ensure_live_pool_score_columns(
    conn: psycopg.Connection,
    live_columns: set[str],
) -> set[str]:
    required = {"three_dim_score", "trend_score", "pnl_score"}
    missing = sorted(required - live_columns)
    if not missing:
        return live_columns
    if not ALLOW_EXTEND_LIVE_POOL_COLUMNS:
        print("ℹ️ sf.live_trading_pool 缺失评分字段: " + ", ".join(missing))
        print("⚠️ 未开启 ALLOW_EXTEND_LIVE_POOL_COLUMNS，已保留已有列写入策略（仅写 ts_code/name）")
        return live_columns
    with conn.cursor() as cur:
        for col in missing:
            print(f"🛠️ 增补 sf.live_trading_pool 字段: {col}")
            cur.execute(
                f"ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS {col} numeric(6,2)"
            )
        conn.commit()
    live_columns |= set(missing)
    return live_columns


def _fetch_recommend_candidates(conn: psycopg.Connection) -> list[dict[str, Any]]:
    score_table = _resolve_stock_score_table(conn)
    if not score_table:
        print("❌ 未找到 sf.stock_score / public.stock_score")
        return []

    score_schema, _ = score_table.split(".")
    score_cols = _fetch_table_columns(conn, score_schema, "stock_score")
    three_expr = (
        "ss.three_dim_score::float"
        if "three_dim_score" in score_cols
        else "NULL::float"
    )
    trend_expr = (
        "ss.trend_score::float"
        if "trend_score" in score_cols
        else "NULL::float"
    )
    pnl_expr = (
        "ss.pnl_score::float"
        if "pnl_score" in score_cols
        else "NULL::float"
    )

    with conn.cursor(row_factory=dict_row) as cur:
        # Use LEFT JOIN LATERAL to eliminate cartesian product when
        # pool_recommend joins stock_score with multiple rows per ts_code.
        # The subquery returns at most 1 row per ts_code (latest score).
        score_order_cols = "ss.trade_date DESC NULLS LAST"
        if "updated_at" in score_cols:
            score_order_cols += ", ss.updated_at DESC NULLS LAST"
        cur.execute(
            f"""
            SELECT
                COALESCE(NULLIF(pr.ts_code, ''), '') AS ts_code,
                COALESCE(NULLIF(pr.name, ''), pr.ts_code) AS name,
                ss.three_dim_score,
                ss.trend_score,
                ss.pnl_score,
                ss.score_trade_date
            FROM public.pool_recommend pr
            LEFT JOIN LATERAL (
                SELECT
                    {three_expr} AS three_dim_score,
                    {trend_expr} AS trend_score,
                    {pnl_expr} AS pnl_score,
                    ss.trade_date AS score_trade_date
                FROM {score_table} ss
                WHERE ss.ts_code = pr.ts_code
                  AND (ss.active IS NULL OR ss.active = TRUE)
                ORDER BY {score_order_cols}
                LIMIT 1
            ) ss ON TRUE
            WHERE COALESCE(pr.active, TRUE) = TRUE
            ORDER BY ss.three_dim_score DESC NULLS LAST
            LIMIT %s
            """,
            (LIMIT,),
        )
        rows = [dict(row) for row in cur.fetchall()]

    candidates: list[dict[str, Any]] = []
    for row in rows:
        ts_code = str(row.get("ts_code") or "").strip().upper()
        if not ts_code:
            continue
        three_dim = _safe_float(row.get("three_dim_score"))
        trend = _safe_float(row.get("trend_score"))
        pnl = _safe_float(row.get("pnl_score"))
        if three_dim is None or trend is None or pnl is None:
            print(
                f"⏭️ 跳过 {ts_code}: 缺失评分字段 "
                f"(three_dim={row.get('three_dim_score')}, trend={row.get('trend_score')}, pnl={row.get('pnl_score')})"
            )
            continue
        print(
            f"✅ 候选 {ts_code}: three_dim={three_dim:.2f}, trend={trend:.2f}, pnl={pnl:.2f}"
            f" score_date={row.get('score_trade_date')}"
        )
        candidates.append(
            {
                "ts_code": ts_code,
                "name": str(row.get("name") or ts_code).strip(),
                "three_dim_score": three_dim,
                "trend_score": trend,
                "pnl_score": pnl,
            }
        )
    return candidates


def _exists_in_live_pool(
    conn: psycopg.Connection,
    ts_code: str,
    live_columns: set[str],
) -> bool:
    query = "SELECT 1 FROM sf.live_trading_pool WHERE ts_code=%s"
    if "status" in live_columns:
        query += " AND COALESCE(status, 'holding') IN ('pending', 'holding')"
    query += " LIMIT 1"

    with conn.cursor() as cur:
        cur.execute(query, (ts_code,))
        return cur.fetchone() is not None


def _insert_live_pool_row(
    conn: psycopg.Connection,
    row: dict[str, Any],
    live_columns: set[str],
) -> None:
    columns = ["ts_code", "name", "status", "signal_source"]
    values: list[Any] = [row["ts_code"], row["name"], "pending", DEFAULT_SIGNAL_SOURCE]
    placeholders: list[str] = ["%s", "%s", "%s", "%s"]

    if "created_at" in live_columns:
        columns.append("created_at")
        values.append("NOW()")
        placeholders.append("NOW()")
    if "three_dim_score" in live_columns:
        columns.append("three_dim_score")
        values.append(row.get("three_dim_score", 0.0))
        placeholders.append("%s")
    if "trend_score" in live_columns:
        columns.append("trend_score")
        values.append(row.get("trend_score", 0.0))
        placeholders.append("%s")
    if "pnl_score" in live_columns:
        columns.append("pnl_score")
        values.append(row.get("pnl_score", 0.0))
        placeholders.append("%s")

    if "filled_shares" in live_columns:
        columns.append("filled_shares")
        values.append(0)
        placeholders.append("%s")
    elif "shares" in live_columns:
        columns.append("shares")
        values.append(0)
        placeholders.append("%s")

    if "cost_price" in live_columns:
        columns.append("cost_price")
        values.append(0.0)
        placeholders.append("%s")
    if "current_price" in live_columns:
        columns.append("current_price")
        values.append(0.0)
        placeholders.append("%s")

    params: list[Any] = []
    for value in values:
        if value == "NOW()":
            continue
        params.append(value)

    sql = f"""
        INSERT INTO sf.live_trading_pool ({", ".join(columns)})
        VALUES ({", ".join(placeholders)})
    """
    with conn.cursor() as cur:
        cur.execute(sql, tuple(params))


def main() -> int:
    conn = psycopg.connect(get_db_url())
    try:
        if not _table_exists(conn, "sf", "live_trading_pool"):
            print("⏭️ 模拟盘(sf.live_trading_pool)已退役，promote_recommend_to_live 跳过（推荐池产出仍由评分体系保留）")
            return 0
        if not _table_exists(conn, "public", "pool_recommend"):
            print("❌ public.pool_recommend 不存在")
            return 1

        live_columns = _fetch_table_columns(conn, "sf", "live_trading_pool")
        live_columns = _ensure_live_pool_score_columns(conn, live_columns)
        candidates = _fetch_recommend_candidates(conn)
        if not candidates:
            print("ℹ️ 推荐池无候选记录")
            return 0

        inserted = 0
        skipped = 0
        for candidate in candidates:
            ts_code = candidate["ts_code"]
            if _exists_in_live_pool(conn, ts_code, live_columns):
                print(f"{ts_code} 已存在")
                skipped += 1
                continue
            _insert_live_pool_row(conn, candidate, live_columns)
            print(
                f"写入 {ts_code}: three_dim={candidate['three_dim_score']:.2f}, "
                f"trend={candidate['trend_score']:.2f}, pnl={candidate['pnl_score']:.2f}"
            )
            inserted += 1

        conn.commit()
        print(f"新写入 {inserted} 只，已跳过 {skipped} 只")
        return 0
    except Exception as exc:
        conn.rollback()
        print(f"执行失败: {exc}")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
