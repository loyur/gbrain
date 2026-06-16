#!/usr/bin/env python3
"""
compute_pnl_factor_daily.py
每日批量计算 stock_pnl_factor_daily 表，仅处理目标日期在 stock_trades 中有实际交易的股票。

用法:
  python compute_pnl_factor_daily.py [--date YYYYMMDD] [--dry-run] [--limit N]

DB: (from skills.SupremeFormless.core.settings.get_db_url)
"""

from __future__ import annotations
import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ABS_WORKSPACE_ROOT = Path('/Users/loyuruan/.hermes/workspace')
DYNAMIC_WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
WORKSPACE_ROOT = ABS_WORKSPACE_ROOT if ABS_WORKSPACE_ROOT.exists() else DYNAMIC_WORKSPACE_ROOT
for path in (WORKSPACE_ROOT, DYNAMIC_WORKSPACE_ROOT, PROJECT_ROOT):
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)


def _maybe_print_help_and_exit(argv: list[str]) -> None:
    """Allow --help to work before optional runtime dependencies are imported."""
    if not any(arg in {"-h", "--help"} for arg in argv):
        return
    parser = argparse.ArgumentParser(description="Compute daily PnL Factor scores")
    parser.add_argument("--date", default=None, help="Trade date YYYYMMDD (default: yesterday)")
    parser.add_argument("--dry-run", action="store_true", help="Compute but don't write to DB")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of stocks (for testing)")
    parser.parse_args(argv)


_maybe_print_help_and_exit(sys.argv[1:])

import psycopg2
import numpy as np

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.scoring.pnl.pnl_factor import (
    compute_pnl_factor,
    get_conn as _pooled_get_conn,
    put_conn as _pooled_put_conn,
)


def get_conn():
    """获取数据库连接；显式依赖 settings.get_db_url，避免脚本内硬编码 DB URL。"""
    _ = get_db_url()
    return _pooled_get_conn()


def put_conn(conn):
    return _pooled_put_conn(conn)

# ------------------------------------------------------------------
# Table creation
# ------------------------------------------------------------------

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS public.stock_pnl_factor_daily (
    id            SERIAL PRIMARY KEY,
    ts_code       VARCHAR(20) NOT NULL,
    trade_date    VARCHAR(8)  NOT NULL,
    pnl_score     NUMERIC(6,2) NOT NULL,
    label         VARCHAR(10) NOT NULL,
    components    JSONB,
    created_at    TIMESTAMP DEFAULT NOW(),
    UNIQUE (ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS idx_pnl_factor_ts_code
    ON public.stock_pnl_factor_daily(ts_code);
CREATE INDEX IF NOT EXISTS idx_pnl_factor_trade_date
    ON public.stock_pnl_factor_daily(trade_date);
CREATE INDEX IF NOT EXISTS idx_pnl_factor_label
    ON public.stock_pnl_factor_daily(label);
"""


def ensure_table(conn: psycopg2.extensions.connection):
    with conn.cursor() as cur:
        cur.execute(CREATE_TABLE_SQL)
    conn.commit()


def upsert_result(conn: psycopg2.extensions.connection, r: dict):
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO public.stock_pnl_factor_daily
                (ts_code, trade_date, pnl_score, label, components)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (ts_code, trade_date)
            DO UPDATE SET
                pnl_score  = EXCLUDED.pnl_score,
                label      = EXCLUDED.label,
                components = EXCLUDED.components
        """, (
            r["ts_code"],
            r["trade_date"],
            r["pnl_score"],
            r["label"],
            json.dumps(r["components"]),
        ))
    conn.commit()


def get_active_ts_codes(conn: psycopg2.extensions.connection, trade_date: str) -> list[str]:
    """从 stock_trades 获取指定日期有实际交易的 ts_code 列表"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT DISTINCT ts_code
            FROM public.stock_trades
            WHERE trade_date::text LIKE %s
              AND ts_code IS NOT NULL
              AND ts_code <> ''
            ORDER BY ts_code
        """, (f"{trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:]}%",))
        return [r[0] for r in cur.fetchall()]


def main():
    parser = argparse.ArgumentParser(description="Compute daily PnL Factor scores")
    parser.add_argument("--date", default=None, help="Trade date YYYYMMDD (default: yesterday)")
    parser.add_argument("--dry-run", action="store_true", help="Compute but don't write to DB")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of stocks (for testing)")
    args = parser.parse_args()

    if args.date:
        trade_date = args.date
    else:
        trade_date = (date.today() - timedelta(days=1)).strftime("%Y%m%d")

    print(f"[INFO] Computing PnL Factor for {trade_date}")
    conn = get_conn()
    try:
        ensure_table(conn)
        ts_codes = get_active_ts_codes(conn, trade_date)
        if args.limit:
            ts_codes = ts_codes[:args.limit]
        print(f"[INFO] {len(ts_codes)} stocks to process")

        results = []
        errors = 0
        for i, ts_code in enumerate(ts_codes):
            try:
                r = compute_pnl_factor(conn, ts_code, trade_date)
                if "_error" not in r:
                    if not args.dry_run:
                        upsert_result(conn, r)
                    results.append(r)
                else:
                    print(f"[ERROR] {ts_code}: {r.get('_error')}")
                    errors += 1
            except Exception as e:
                print(f"[ERROR] {ts_code}: {e}")
                errors += 1
            if (i + 1) % 500 == 0:
                print(f"[PROGRESS] {i+1}/{len(ts_codes)} processed")

        print(f"[DONE] {len(results)} computed, {errors} errors")
        if args.dry_run:
            print("[DRY RUN] No DB writes performed")

        # Top / Bottom 5
        scored = [(r["ts_code"], r["pnl_score"], r["label"]) for r in results]
        scored.sort(key=lambda x: x[1], reverse=True)
        print("\n=== Top 5 ===")
        for ts, sc, lb in scored[:5]:
            print(f"  {ts}: {sc} [{lb}]")
        print("\n=== Bottom 5 ===")
        for ts, sc, lb in scored[-5:]:
            print(f"  {ts}: {sc} [{lb}]")

        # Label distribution
        from collections import Counter
        dist = Counter(lb for _, _, lb in scored)
        print(f"\n=== Label distribution ===")
        for label in ["negative", "neutral", "positive"]:
            print(f"  {label}: {dist.get(label, 0)}")

    finally:
        put_conn(conn)


if __name__ == "__main__":
    main()
