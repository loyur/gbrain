#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""趋势评分反馈跟踪。"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT.parent))

from skills.SupremeFormless.core.settings import get_db_url

DEFAULT_DEVIATION_PENALTY_MULT = 1.0


@dataclass
class FeedbackRecord:
    id: int
    ts_code: str
    entry_date: date
    price_at_entry: float | None


def _score_param_columns(conn: psycopg.Connection) -> tuple[str, str, str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'sys_score_params'
            """
        )
        columns = {str(row[0]) for row in cur.fetchall()}
    if {'key', 'value'}.issubset(columns):
        return 'key', 'value', 'description' if 'description' in columns else 'description'
    if {'param_key', 'param_value'}.issubset(columns):
        return 'param_key', 'param_value', 'note' if 'note' in columns else 'note'
    return 'key', 'value', 'description'



def ensure_feedback_schema(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.pool_recommendation_feedback (
                id BIGSERIAL PRIMARY KEY,
                ts_code VARCHAR(20) NOT NULL,
                entry_date DATE NOT NULL,
                initial_trend_score NUMERIC(6,2),
                pattern_type VARCHAR(32),
                price_at_entry NUMERIC(10,4),
                price_10d NUMERIC(10,4),
                return_10d NUMERIC(8,4),
                tracking_status VARCHAR(20) DEFAULT 'PENDING',
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW(),
                UNIQUE(ts_code, entry_date)
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_pool_recommendation_feedback_status_entry_date "
            "ON public.pool_recommendation_feedback (tracking_status, entry_date)"
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.sys_score_params (
                key VARCHAR(64) PRIMARY KEY,
                value NUMERIC(10,4),
                description TEXT,
                updated_at TIMESTAMP DEFAULT NOW()
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.score_param_adjustment_log (
                id BIGSERIAL PRIMARY KEY,
                param_key VARCHAR(64) NOT NULL,
                old_value NUMERIC(10,4),
                new_value NUMERIC(10,4) NOT NULL,
                reason TEXT,
                meta JSONB,
                created_at TIMESTAMP DEFAULT NOW()
            )
            """
        )
    key_col, value_col, desc_col = _score_param_columns(conn)
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT 1 FROM public.sys_score_params WHERE {key_col} = %s LIMIT 1",
            ('deviation_penalty_mult',),
        )
        has_new_key = cur.fetchone() is not None
        cur.execute(
            f"SELECT 1 FROM public.sys_score_params WHERE {key_col} = %s LIMIT 1",
            ('deviation_penalty_multiplier',),
        )
        has_old_key = cur.fetchone() is not None
        if not has_new_key and not has_old_key:
            cur.execute(
                f"INSERT INTO public.sys_score_params ({key_col}, {value_col}, {desc_col}) VALUES (%s, %s, %s)",
                ('deviation_penalty_mult', DEFAULT_DEVIATION_PENALTY_MULT, '趋势评分乖离惩罚乘数'),
            )
    conn.commit()



def get_score_param(conn: psycopg.Connection, key: str, default: float = DEFAULT_DEVIATION_PENALTY_MULT) -> float:
    ensure_feedback_schema(conn)
    key_col, value_col, _ = _score_param_columns(conn)
    aliases = [key]
    if key == 'deviation_penalty_mult':
        aliases.append('deviation_penalty_multiplier')
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {value_col} FROM public.sys_score_params WHERE {key_col} = ANY(%s) ORDER BY CASE WHEN {key_col} = %s THEN 0 ELSE 1 END LIMIT 1",
            (aliases, key),
        )
        row = cur.fetchone()
    if not row or row[0] is None:
        return float(default)
    return float(row[0])



def upsert_score_param(
    conn: psycopg.Connection,
    key: str,
    value: float,
    description: str,
) -> float:
    ensure_feedback_schema(conn)
    key_col, value_col, desc_col = _score_param_columns(conn)
    aliases = [key]
    if key == 'deviation_penalty_mult':
        aliases.append('deviation_penalty_multiplier')
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {key_col} FROM public.sys_score_params WHERE {key_col} = ANY(%s) ORDER BY CASE WHEN {key_col} = %s THEN 0 ELSE 1 END LIMIT 1",
            (aliases, key),
        )
        row = cur.fetchone()
        target_key = str(row[0]) if row and row[0] is not None else key
        cur.execute(
            f"INSERT INTO public.sys_score_params ({key_col}, {value_col}, {desc_col}, updated_at) VALUES (%s, %s, %s, NOW()) "
            f"ON CONFLICT ({key_col}) DO UPDATE SET {value_col} = EXCLUDED.{value_col}, {desc_col} = EXCLUDED.{desc_col}, updated_at = NOW() RETURNING {value_col}",
            (target_key, value, description),
        )
        row = cur.fetchone()
    conn.commit()
    return float(row[0]) if row and row[0] is not None else float(value)


class FeedbackTracker:
    def track_new_entries(self, conn: psycopg.Connection, as_of_date: date | None = None) -> dict[str, Any]:
        ensure_feedback_schema(conn)
        trade_date = as_of_date or date.today()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.pool_recommendation_feedback (
                    ts_code,
                    entry_date,
                    initial_trend_score,
                    pattern_type,
                    price_at_entry,
                    tracking_status,
                    created_at,
                    updated_at
                )
                SELECT
                    p.ts_code,
                    COALESCE(p.add_date, COALESCE(p.updated_at, p.created_at)::date) AS entry_date,
                    score.pattern_score,
                    score.pattern_type,
                    px.close,
                    'PENDING',
                    NOW(),
                    NOW()
                FROM public.pool_recommend p
                LEFT JOIN LATERAL (
                    SELECT s.pattern_score, s.pattern_type
                    FROM public.stock_pattern_score_daily s
                    WHERE s.ts_code = p.ts_code
                      AND s.trade_date <= COALESCE(p.add_date, COALESCE(p.updated_at, p.created_at)::date)
                    ORDER BY s.trade_date DESC
                    LIMIT 1
                ) score ON TRUE
                LEFT JOIN LATERAL (
                    SELECT d.close
                    FROM public.stock_daily d
                    WHERE d.ts_code = p.ts_code
                      AND REPLACE(d.trade_date::text, '-', '') >= TO_CHAR(COALESCE(p.add_date, COALESCE(p.updated_at, p.created_at)::date), 'YYYYMMDD')
                    ORDER BY REPLACE(d.trade_date::text, '-', '') ASC
                    LIMIT 1
                ) px ON TRUE
                WHERE p.active = TRUE
                  AND (
                    COALESCE(p.updated_at, p.created_at)::date = %s
                    OR p.add_date = %s
                  )
                ON CONFLICT (ts_code, entry_date) DO NOTHING
                RETURNING ts_code, entry_date
                """,
                (trade_date, trade_date),
            )
            inserted_rows = cur.fetchall()
        conn.commit()
        return {
            'trade_date': trade_date.isoformat(),
            'inserted': len(inserted_rows),
            'rows': [
                {'ts_code': str(ts_code), 'entry_date': entry_date.isoformat()}
                for ts_code, entry_date in inserted_rows
            ],
        }

    def complete_pending_tracking(self, conn: psycopg.Connection, as_of_date: date | None = None) -> dict[str, Any]:
        ensure_feedback_schema(conn)
        trade_date = as_of_date or date.today()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, ts_code, entry_date, price_at_entry
                FROM public.pool_recommendation_feedback
                WHERE tracking_status = 'PENDING'
                  AND entry_date <= %s
                ORDER BY entry_date ASC, id ASC
                """,
                (trade_date,),
            )
            pending = [FeedbackRecord(int(r[0]), str(r[1]), r[2], float(r[3]) if r[3] is not None else None) for r in cur.fetchall()]

        completed = 0
        waiting = 0
        skipped = 0
        trade_date_cache: dict[date, date | None] = {}
        for row in pending:
            cache_key = row.entry_date
            if cache_key not in trade_date_cache:
                trade_date_cache[cache_key] = self._nth_market_trade_date(conn, row.entry_date, steps=10)
            target_trade_date = trade_date_cache[cache_key]
            if target_trade_date is None or target_trade_date > trade_date:
                waiting += 1
                continue

            price_10d = self._fetch_close_on_or_after(conn, row.ts_code, target_trade_date)
            if row.price_at_entry is None or price_10d is None or row.price_at_entry <= 0:
                skipped += 1
                continue

            return_10d = round(price_10d / row.price_at_entry - 1.0, 4)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.pool_recommendation_feedback
                    SET price_10d = %s,
                        return_10d = %s,
                        tracking_status = 'COMPLETED',
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (round(price_10d, 4), return_10d, row.id),
                )
            completed += 1

        conn.commit()
        return {
            'trade_date': trade_date.isoformat(),
            'completed': completed,
            'waiting': waiting,
            'skipped': skipped,
        }

    def _nth_market_trade_date(self, conn: psycopg.Connection, start_date: date, steps: int = 10) -> date | None:
        start_text = start_date.strftime('%Y%m%d')
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT REPLACE(trade_date::text, '-', '') AS trade_date
                FROM public.stock_daily
                WHERE REPLACE(trade_date::text, '-', '') > %s
                ORDER BY trade_date ASC
                LIMIT %s
                """,
                (start_text, steps),
            )
            rows = [str(item[0]) for item in cur.fetchall()]
        if len(rows) < steps:
            return None
        return datetime.strptime(rows[-1], '%Y%m%d').date()

    def _fetch_close_on_or_after(self, conn: psycopg.Connection, ts_code: str, target_date: date) -> float | None:
        target_text = target_date.strftime('%Y%m%d')
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT close
                FROM public.stock_daily
                WHERE ts_code = %s
                  AND REPLACE(trade_date::text, '-', '') >= %s
                ORDER BY REPLACE(trade_date::text, '-', '') ASC
                LIMIT 1
                """,
                (ts_code, target_text),
            )
            row = cur.fetchone()
        if not row or row[0] is None:
            return None
        return float(row[0])


def track_new_entries(conn: psycopg.Connection, as_of_date: date | None = None) -> dict[str, Any]:
    return FeedbackTracker().track_new_entries(conn, as_of_date=as_of_date)


def complete_pending_tracking(conn: psycopg.Connection, as_of_date: date | None = None) -> dict[str, Any]:
    return FeedbackTracker().complete_pending_tracking(conn, as_of_date=as_of_date)


def run_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description='趋势评分反馈跟踪')
    parser.add_argument('--date', '--as-of-date', dest='date', type=str, default=date.today().isoformat(), help='执行日期 YYYY-MM-DD')
    parser.add_argument('--track-only', action='store_true', help='只写入新入池记录')
    parser.add_argument('--complete-only', action='store_true', help='只完成到期跟踪')
    parser.add_argument('--json', action='store_true', help='输出 JSON')
    args = parser.parse_args(argv)

    as_of_date = date.fromisoformat(args.date)
    tracker = FeedbackTracker()
    with psycopg.connect(get_db_url()) as conn:
        ensure_feedback_schema(conn)
        payload: dict[str, Any] = {'trade_date': as_of_date.isoformat()}
        if not args.complete_only:
            payload['tracked'] = tracker.track_new_entries(conn, as_of_date=as_of_date)
        if not args.track_only:
            payload['completed'] = tracker.complete_pending_tracking(conn, as_of_date=as_of_date)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            '✅ feedback tracker done: '
            f"inserted={payload.get('tracked', {}).get('inserted', 0)}, "
            f"completed={payload.get('completed', {}).get('completed', 0)}"
        )
    return payload


def main() -> int:
    run_cli()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
