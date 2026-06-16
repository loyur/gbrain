#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_pnl_score_batch.py
对推荐池 + 备选池中的活跃股票批量计算 PnL Score（原型相似度评分），写入 stock_pnl_score_daily 表。

约束：
  - 只评分，不触发调池（不调用 batch_promote / batch_demote / classify_*）
  - 结果仅写入 stock_pnl_score_daily 表

用法:
  python scripts/scoring/run_pnl_score_batch.py [--dry-run] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import psycopg

from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score
from skills.SupremeFormless.scoring.pnl.pnl_factor import get_conn, put_conn


CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS public.stock_pnl_score_daily (
    id            SERIAL PRIMARY KEY,
    ts_code       VARCHAR(20) NOT NULL,
    trade_date    VARCHAR(8)  NOT NULL,
    score         NUMERIC(5,1),
    level         VARCHAR(20),
    detail        JSONB,
    created_at    TIMESTAMP DEFAULT NOW(),
    UNIQUE (ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS idx_pnl_score_ts_code
    ON public.stock_pnl_score_daily(ts_code);
CREATE INDEX IF NOT EXISTS idx_pnl_score_trade_date
    ON public.stock_pnl_score_daily(trade_date);
"""


def ensure_table(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(CREATE_TABLE_SQL)
    conn.commit()


def get_pool_ts_codes(conn: psycopg.Connection) -> list[str]:
    """从推荐池 + 备选池获取活跃股票 ts_code 列表（去重）"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT DISTINCT ts_code FROM (
                SELECT ts_code FROM public.pool_recommend WHERE active = true
                UNION
                SELECT ts_code FROM public.pool_candidate WHERE active = true
            ) t
            ORDER BY ts_code
        """)
        return [row[0] for row in cur.fetchall()]


def upsert_results(
    conn: psycopg.Connection,
    results: list[dict],
) -> int:
    """批量 upsert pnl_score 结果到 stock_pnl_score_daily"""
    rows = [
        (
            r["ts_code"],
            r["trade_date"],
            r["score"],
            r["level"],
            json.dumps(r.get("detail"), ensure_ascii=False, default=str),
        )
        for r in results
        if r.get("score") is not None
    ]
    if not rows:
        return 0

    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO public.stock_pnl_score_daily
                (ts_code, trade_date, score, level, detail)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (ts_code, trade_date)
            DO UPDATE SET
                score   = EXCLUDED.score,
                level   = EXCLUDED.level,
                detail  = EXCLUDED.detail
            """,
            rows,
        )
    conn.commit()
    return len(rows)


def run_batch(
    trade_date: str | None = None,
    dry_run: bool = False,
    limit: int | None = None,
) -> dict:
    if trade_date is None:
        trade_date = (date.today() - timedelta(days=1)).strftime("%Y%m%d")

    conn = get_conn()
    try:
        ensure_table(conn)
        ts_codes = get_pool_ts_codes(conn)
        if limit:
            ts_codes = ts_codes[:limit]

        print(f"[INFO] trade_date={trade_date}, pool stocks={len(ts_codes)}")

        results: list[dict] = []
        errors = 0
        for i, ts_code in enumerate(ts_codes):
            try:
                score, level, detail = calc_pnl_score(ts_code, trade_date=trade_date)
                results.append({
                    "ts_code": ts_code,
                    "trade_date": trade_date,
                    "score": score,
                    "level": level,
                    "detail": detail,
                })
            except Exception as e:
                print(f"[ERROR] {ts_code}: {e}")
                errors += 1
            if (i + 1) % 100 == 0:
                print(f"[PROGRESS] {i+1}/{len(ts_codes)} processed")

        scored = [r for r in results if r["score"] is not None]
        unavailable = [r for r in results if r["score"] is None]

        if not dry_run:
            rows_saved = upsert_results(conn, results)
        else:
            rows_saved = 0

        # 统计摘要
        from collections import Counter
        level_dist = Counter(r["level"] for r in scored)
        if scored:
            scores = [r["score"] for r in scored]
            avg_score = round(sum(scores) / len(scores), 1)
            min_score = min(scores)
            max_score = max(scores)
        else:
            avg_score = min_score = max_score = None

        summary = {
            "trade_date": trade_date,
            "total": len(ts_codes),
            "scored": len(scored),
            "unavailable": len(unavailable),
            "errors": errors,
            "rows_saved": rows_saved,
            "avg_score": avg_score,
            "min_score": min_score,
            "max_score": max_score,
            "level_distribution": dict(level_dist),
            "dry_run": dry_run,
        }
        print(f"\n[SUMMARY] {json.dumps(summary, ensure_ascii=False, indent=2)}")
        return summary
    finally:
        put_conn(conn)


def main() -> int:
    parser = argparse.ArgumentParser(description="批量 PnL Score 评分（推荐池+备选池）")
    parser.add_argument("--date", default=None, help="交易日期 YYYYMMDD (default: yesterday)")
    parser.add_argument("--dry-run", action="store_true", help="仅计算，不写库")
    parser.add_argument("--limit", type=int, default=None, help="限制处理数量（测试用）")
    args = parser.parse_args()

    run_batch(
        trade_date=args.date,
        dry_run=args.dry_run,
        limit=args.limit,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
