#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""趋势晋升：备选池升推荐池。"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parents[1]
for p in (str(WORKSPACE_ROOT), str(PROJECT_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url
from skills.SupremeFormless.scoring.trending.bull_stock_analyzer import main as refresh_bull_stock_factors
from skills.SupremeFormless.scoring.trending.trending_score import TrendScoreResult, score_stock_pool

ensure_project_paths()


def _score_map(results: list[TrendScoreResult]) -> dict[str, float]:
    return {result.ts_code: float(result.score) for result in results}


def _fetch_recent_week_dates(conn: psycopg.Connection, weeks: int) -> list[date]:
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH wk AS (
                SELECT
                    date_trunc('week', trade_date::timestamp)::date AS week_start,
                    MAX(trade_date)::date AS latest_date
                FROM public.stock_daily
                WHERE trade_date::date >= (CURRENT_DATE - (%s * INTERVAL '7 days'))::date
                GROUP BY 1
                ORDER BY 1 DESC
                LIMIT %s
            )
            SELECT latest_date
            FROM wk
            WHERE latest_date IS NOT NULL
            ORDER BY latest_date ASC
            """,
            (weeks, weeks),
        )
        return [row[0] for row in cur.fetchall() if row[0] is not None]


def _build_weekly_score_maps(week_dates: list[date]) -> list[tuple[date, dict[str, float]]]:
    history: list[tuple[date, dict[str, float]]] = []
    for as_of_date in week_dates:
        history.append((as_of_date, _score_map(score_stock_pool(as_of_date=as_of_date))))
    return history


def _weekly_series(
    ts_code: str,
    weekly_scores: list[tuple[date, dict[str, float]]],
) -> list[float]:
    series: list[float] = []
    for _, score_map in weekly_scores:
        score = score_map.get(ts_code)
        if score is not None:
            series.append(float(score))
    return series


def _fetch_latest_total_scores(conn: psycopg.Connection, ts_codes: list[str]) -> dict[str, float]:
    if not ts_codes:
        return {}

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ts_code, COALESCE(total_score, 50)::float
            FROM (
                SELECT DISTINCT ON (ts_code)
                    ts_code,
                    total_score
                FROM stock_score
                WHERE ts_code = ANY(%s)
                  AND active = TRUE
                ORDER BY ts_code, trade_date DESC NULLS LAST, created_at DESC NULLS LAST
            ) ranked
            """,
            (ts_codes,),
        )
        rows = cur.fetchall()
    return {str(ts_code): float(score) for ts_code, score in rows}


def _fetch_latest_pnl_scores(conn: psycopg.Connection, ts_codes: list[str]) -> dict[str, float]:
    if not ts_codes:
        return {}

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ts_code, pnl_score::float
            FROM (
                SELECT DISTINCT ON (ts_code)
                    ts_code,
                    pnl_score
                FROM public.stock_pnl_factor_daily
                WHERE ts_code = ANY(%s)
                ORDER BY ts_code, trade_date DESC, created_at DESC
            ) ranked
            """,
            (ts_codes,),
        )
        rows = cur.fetchall()
    return {str(ts_code): float(score) for ts_code, score in rows}


def _assign_grade(total_score: float | None, trend_score: float | None, pnl_score: float | None) -> str | None:
    scores = (total_score, trend_score, pnl_score)
    strong_count = sum(1 for score in scores if score is not None and score > 80)
    if strong_count == 3:
        return 'S'
    if strong_count >= 2:
        return 'A'
    return None


def _pool_recommend_has_grade(conn: psycopg.Connection) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'pool_recommend'
              AND column_name = 'grade'
            LIMIT 1
            """
        )
        return cur.fetchone() is not None


def _is_rising(series: list[float], min_improve: float) -> bool:
    if len(series) < 3:
        return False
    for i in range(1, len(series)):
        if series[i] < series[i - 1] + min_improve:
            return False
    return True


def run(weeks: int, min_improve: float) -> int:
    print('📈 开始执行趋势晋升...')
    print('🐂 更新牛股因子库...')
    refresh_bull_stock_factors()
    promoted: list[tuple[str, str, float, list[float], str | None]] = []

    with psycopg.connect(get_db_url()) as conn:
        week_dates = _fetch_recent_week_dates(conn, weeks=max(3, weeks))
        weekly_scores = _build_weekly_score_maps(week_dates)
        latest_scores = weekly_scores[-1][1] if weekly_scores else {}
        grade_enabled = _pool_recommend_has_grade(conn)
        if not grade_enabled:
            print('⚠️ pool_recommend 当前无 grade 字段，评级会计算但不会写库，需要单独 ALTER TABLE。')

        with conn.cursor() as cur:
            # 从 pool_candidate 获取备选池股票
            cur.execute(
                """
                SELECT ts_code, name
                FROM pool_candidate
                WHERE active = TRUE
                ORDER BY created_at DESC
                """
            )
            candidates = cur.fetchall()
            print(f'📦 备选池候选: {len(candidates)} 只')

            candidate_codes = [str(ts_code) for ts_code, _ in candidates]
            total_score_map = _fetch_latest_total_scores(conn, candidate_codes)
            pnl_score_map = _fetch_latest_pnl_scores(conn, candidate_codes)

            for ts_code, name in candidates:
                series = _weekly_series(
                    ts_code,
                    weekly_scores=weekly_scores,
                )
                if not series:
                    continue
                last_score = series[-1]
                if last_score < 70:
                    continue
                if not _is_rising(series, min_improve=min_improve):
                    continue

                total_score = total_score_map.get(str(ts_code))
                pnl_score = pnl_score_map.get(str(ts_code))
                trend_score = latest_scores.get(str(ts_code), last_score)
                grade = _assign_grade(total_score, trend_score, pnl_score)

                # 从备选池移除（先清旧 inactive 记录避免唯一约束冲突）
                cur.execute(
                    "DELETE FROM pool_candidate WHERE ts_code = %s AND active = FALSE",
                    (ts_code,),
                )
                cur.execute(
                    "UPDATE pool_candidate SET active = FALSE, remove_date = CURRENT_DATE, updated_at = NOW() WHERE ts_code = %s AND active = TRUE",
                    (ts_code,),
                )
                # 添加到推荐池（互斥：确保不在备选池）
                reason = f'趋势晋升: 最近{len(series)}周连续上升, 当前{last_score:.1f}分'
                if grade_enabled:
                    cur.execute(
                        """
                        INSERT INTO pool_recommend
                        (ts_code, name, source, reason, grade, active, created_at)
                        VALUES (%s, %s, 'trend_promote', %s, %s, TRUE, NOW())
                        ON CONFLICT (ts_code, active) DO UPDATE SET
                            active = TRUE,
                            reason = EXCLUDED.reason,
                            grade = EXCLUDED.grade,
                            updated_at = NOW()
                        """,
                        (ts_code, name, reason, grade),
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO pool_recommend
                        (ts_code, name, source, reason, active, created_at)
                        VALUES (%s, %s, 'trend_promote', %s, TRUE, NOW())
                        ON CONFLICT (ts_code, active) DO UPDATE SET
                            active = TRUE,
                            reason = EXCLUDED.reason,
                            updated_at = NOW()
                        """,
                        (ts_code, name, reason),
                    )
                display_name = name or ts_code
                promoted.append((ts_code, display_name, float(last_score), series, grade))

            conn.commit()

    print('📊 晋升结果')
    if not promoted:
        print('ℹ️ 本轮无符合条件的晋升股票')
    else:
        for idx, (ts_code, name, last_score, series, grade) in enumerate(promoted, start=1):
            seq = ' -> '.join(f'{x:.1f}' for x in series)
            grade_text = f'，评级 {grade}' if grade else ''
            print(f'{idx}. ✅ {ts_code} {name} 晋升推荐池，当前分 {last_score:.1f}{grade_text}，序列: {seq}')
    print(f'🎯 共晋升: {len(promoted)} 只')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='📈 趋势晋升脚本')
    parser.add_argument('--weeks', type=int, default=4, help='检查最近 N 周，默认4')
    parser.add_argument('--min-improve', type=float, default=0.0, help='每周最低提升阈值，默认0')
    args = parser.parse_args()
    return run(weeks=args.weeks, min_improve=args.min_improve)


if __name__ == '__main__':
    raise SystemExit(main())
