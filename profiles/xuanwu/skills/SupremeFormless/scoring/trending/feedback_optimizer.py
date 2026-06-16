#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""趋势评分反馈优化器。"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import psycopg
from scipy.stats import spearmanr

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT.parent))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.scoring.trending.feedback_tracker import ensure_feedback_schema, get_score_param, upsert_score_param


class FeedbackOptimizer:
    def __init__(self) -> None:
        self.latest_ic: float | None = None
        self.latest_win_rates: dict[str, dict[str, float | int]] = {}
        self.latest_adjust_reason: str | None = None

    def compute_ic(self, conn: psycopg.Connection, lookback_days: int = 90) -> float:
        rows = self._fetch_completed_feedback(conn, lookback_days=lookback_days)
        if len(rows) < 2:
            self.latest_ic = math.nan
            return self.latest_ic

        scores = [float(row['initial_trend_score']) for row in rows]
        returns = [float(row['return_10d']) for row in rows]
        ic, _ = spearmanr(scores, returns)
        self.latest_ic = float(ic) if ic is not None else math.nan
        return self.latest_ic

    def compute_win_rates(self, conn: psycopg.Connection, lookback_days: int = 90) -> dict[str, dict[str, float | int]]:
        rows = self._fetch_completed_feedback(conn, lookback_days=lookback_days)
        buckets: dict[str, list[float]] = {}
        for row in rows:
            score = float(row['initial_trend_score'])
            lower = min(int(score // 10) * 10, 90)
            upper = 100 if lower == 90 else lower + 10
            label = f'{lower}-{upper}'
            buckets.setdefault(label, []).append(float(row['return_10d']))

        result: dict[str, dict[str, float | int]] = {}
        for label in sorted(buckets.keys(), key=lambda item: int(item.split('-')[0])):
            values = buckets[label]
            wins = sum(1 for item in values if item > 0)
            count = len(values)
            result[label] = {
                'count': count,
                'wins': wins,
                'win_rate': round(wins / count, 4) if count else 0.0,
                'avg_return_10d': round(sum(values) / count, 4) if count else 0.0,
            }

        self.latest_win_rates = result
        return result

    def should_adjust_params(self, ic_threshold: float = -0.05, win_rate_threshold: float = 0.40) -> bool:
        reasons: list[str] = []
        ic = self.latest_ic
        if ic is not None and not math.isnan(ic) and ic < ic_threshold:
            reasons.append(f'ic<{ic_threshold}')

        high_score_bins = [
            (label, stats)
            for label, stats in self.latest_win_rates.items()
            if int(label.split('-')[0]) >= 80 and int(stats.get('count', 0)) > 0
        ]
        weak_bins = [
            label
            for label, stats in high_score_bins
            if float(stats.get('win_rate', 0.0)) < win_rate_threshold
        ]
        if weak_bins:
            reasons.append(f'high_score_win_rate<{win_rate_threshold}:{"/".join(weak_bins)}')

        self.latest_adjust_reason = '; '.join(reasons) if reasons else None
        return bool(reasons)

    def adjust_deviation_penalty(
        self,
        conn: psycopg.Connection,
        new_multiplier: float = 1.2,
        reason: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ensure_feedback_schema(conn)
        old_value = get_score_param(conn, 'deviation_penalty_mult', default=1.0)
        written_value = upsert_score_param(
            conn,
            'deviation_penalty_mult',
            float(new_multiplier),
            '趋势评分乖离惩罚乘数，由反馈优化器维护',
        )
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.score_param_adjustment_log (
                    param_key, old_value, new_value, reason, meta
                )
                VALUES (%s, %s, %s, %s, %s::jsonb)
                RETURNING id, created_at
                """,
                (
                    'deviation_penalty_mult',
                    old_value,
                    written_value,
                    reason or self.latest_adjust_reason or 'feedback_optimizer_auto_adjust',
                    json.dumps(meta or {}, ensure_ascii=False),
                ),
            )
            row = cur.fetchone()
        conn.commit()
        return {
            'param_key': 'deviation_penalty_mult',
            'old_value': round(old_value, 4),
            'new_value': round(written_value, 4),
            'reason': reason or self.latest_adjust_reason or 'feedback_optimizer_auto_adjust',
            'log_id': int(row[0]) if row else None,
            'created_at': row[1].isoformat() if row else None,
        }

    def evaluate_and_adjust(
        self,
        conn: psycopg.Connection,
        lookback_days: int = 90,
        ic_threshold: float = -0.05,
        win_rate_threshold: float = 0.40,
        adjust_factor: float = 1.2,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        ensure_feedback_schema(conn)
        ic = self.compute_ic(conn, lookback_days=lookback_days)
        win_rates = self.compute_win_rates(conn, lookback_days=lookback_days)
        should_adjust = self.should_adjust_params(
            ic_threshold=ic_threshold,
            win_rate_threshold=win_rate_threshold,
        )
        current_multiplier = get_score_param(conn, 'deviation_penalty_mult', default=1.0)
        payload: dict[str, Any] = {
            'lookback_days': lookback_days,
            'ic': None if math.isnan(ic) else round(ic, 6),
            'win_rates': win_rates,
            'should_adjust': should_adjust,
            'current_multiplier': round(current_multiplier, 4),
            'reason': self.latest_adjust_reason,
        }
        if should_adjust:
            proposed_multiplier = round(current_multiplier * adjust_factor, 4)
            payload['proposed_multiplier'] = proposed_multiplier
            if not dry_run:
                payload['adjustment'] = self.adjust_deviation_penalty(
                    conn,
                    new_multiplier=proposed_multiplier,
                    meta={
                        'lookback_days': lookback_days,
                        'ic': payload['ic'],
                        'win_rates': win_rates,
                        'adjust_factor': adjust_factor,
                    },
                )
        return payload

    def _fetch_completed_feedback(self, conn: psycopg.Connection, lookback_days: int = 90) -> list[dict[str, Any]]:
        ensure_feedback_schema(conn)
        start_date = date.today() - timedelta(days=lookback_days)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ts_code, entry_date, initial_trend_score, return_10d, pattern_type
                FROM public.pool_recommendation_feedback
                WHERE tracking_status = 'COMPLETED'
                  AND initial_trend_score IS NOT NULL
                  AND return_10d IS NOT NULL
                  AND entry_date >= %s
                ORDER BY entry_date ASC, id ASC
                """,
                (start_date,),
            )
            rows = cur.fetchall()
        return [
            {
                'ts_code': str(item[0]),
                'entry_date': item[1],
                'initial_trend_score': float(item[2]),
                'return_10d': float(item[3]),
                'pattern_type': str(item[4]) if item[4] is not None else None,
            }
            for item in rows
        ]


def compute_ic(conn: psycopg.Connection, lookback_days: int = 90) -> float:
    return FeedbackOptimizer().compute_ic(conn, lookback_days=lookback_days)


def compute_win_rates(conn: psycopg.Connection, lookback_days: int = 90) -> dict[str, dict[str, float | int]]:
    return FeedbackOptimizer().compute_win_rates(conn, lookback_days=lookback_days)


def should_adjust_params(
    conn: psycopg.Connection,
    lookback_days: int = 90,
    ic_threshold: float = -0.05,
    win_rate_threshold: float = 0.40,
) -> bool:
    optimizer = FeedbackOptimizer()
    optimizer.compute_ic(conn, lookback_days=lookback_days)
    optimizer.compute_win_rates(conn, lookback_days=lookback_days)
    return optimizer.should_adjust_params(
        ic_threshold=ic_threshold,
        win_rate_threshold=win_rate_threshold,
    )


def adjust_deviation_penalty(conn: psycopg.Connection, new_multiplier: float = 1.2) -> dict[str, Any]:
    return FeedbackOptimizer().adjust_deviation_penalty(conn, new_multiplier=new_multiplier)


def run_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description='趋势评分反馈优化器')
    parser.add_argument('--lookback-days', type=int, default=90, help='回看窗口天数')
    parser.add_argument('--ic-threshold', type=float, default=-0.05, help='IC 触发阈值')
    parser.add_argument('--win-rate-threshold', type=float, default=0.40, help='高分档胜率触发阈值')
    parser.add_argument('--adjust-factor', '--mult', dest='adjust_factor', type=float, default=1.2, help='触发后乘到当前惩罚系数的倍数')
    parser.add_argument('--dry-run', action='store_true', help='只分析，不落库调参')
    parser.add_argument('--json', action='store_true', help='输出 JSON')
    args = parser.parse_args(argv)

    optimizer = FeedbackOptimizer()
    with psycopg.connect(get_db_url()) as conn:
        payload = optimizer.evaluate_and_adjust(
            conn,
            lookback_days=args.lookback_days,
            ic_threshold=args.ic_threshold,
            win_rate_threshold=args.win_rate_threshold,
            adjust_factor=args.adjust_factor,
            dry_run=args.dry_run,
        )

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            '✅ feedback optimizer done: '
            f"ic={payload.get('ic')}, "
            f"should_adjust={payload.get('should_adjust')}, "
            f"proposed={payload.get('proposed_multiplier')}"
        )
    return payload


def main() -> int:
    run_cli()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
