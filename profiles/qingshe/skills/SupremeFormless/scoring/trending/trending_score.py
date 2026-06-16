#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""短线趋势评分核心。"""

from __future__ import annotations

import json
import math
import os
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT.parent))

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.settings import get_db_url, load_project_env
from skills.SupremeFormless.scoring.trending.bull_stock_analyzer import (
    PriceVolumeBar,
    analyze_stock_features,
    fetch_concept_map,
    fetch_price_volume_series,
    load_bull_stock_factors,
)

load_project_env()
DEVIATION_PENALTY_MULTIPLIER = float(os.environ.get('DEVIATION_PENALTY_MULT', 1.0))

TREND_SCORE_BASELINE = 44.0
TREND_M5_WEIGHT = 11.0
TREND_M10_WEIGHT = 16.0
TREND_M20_WEIGHT = 18.0
TREND_STRENGTH_WEIGHT = 11.0
TREND_M5_SCALE = 8.0
TREND_M10_SCALE = 15.0
TREND_M20_SCALE = 24.0
DEVIATION_PENALTY_FREE_RETURN_20D = 18.0
DEVIATION_PENALTY_SLOPE = 0.4
BULL_MATCH_BONUS_WEIGHT = 3.5


def _canonical_ts_code(ts_code: str) -> str:
    return normalize_ts_code(ts_code) or str(ts_code or "").strip().upper()


@dataclass
class TrendInput:
    ts_code: str
    name: str
    closes: list[float]


@dataclass
class TrendScoreResult:
    ts_code: str
    name: str
    score: float
    momentum_5d: float
    momentum_10d: float
    momentum_20d: float
    trend_strength: float
    base_score: float = 0.0
    bull_factor_match: float = 0.0
    startup_coeff: float = 1.0
    bull_rank: int | None = None
    raw_adjusted_score: float = 0.0
    deviation_penalty: float = 0.0
    recent_return_20d: float = 0.0
    is_valid: bool = True
    reason: str | None = None


def _pct_change(new: float, old: float) -> float:
    if old == 0:
        return 0.0
    return (new / old - 1.0) * 100.0


def _window_change(closes: list[float], window: int) -> float:
    if len(closes) <= window:
        return 0.0
    return _pct_change(closes[-1], closes[-1 - window])


def get_deviation_penalty_multiplier(conn: psycopg.Connection | None = None) -> float:
    env_value = os.environ.get('DEVIATION_PENALTY_MULT')
    if env_value is not None:
        try:
            return float(env_value)
        except ValueError:
            return DEVIATION_PENALTY_MULTIPLIER

    if conn is None:
        return DEVIATION_PENALTY_MULTIPLIER

    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.sys_score_params')")
        table_exists = cur.fetchone()
        if not table_exists or table_exists[0] is None:
            return DEVIATION_PENALTY_MULTIPLIER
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
            cur.execute(
                "SELECT value FROM public.sys_score_params WHERE key = ANY(%s) ORDER BY CASE WHEN key = %s THEN 0 ELSE 1 END LIMIT 1",
                (['deviation_penalty_mult', 'deviation_penalty_multiplier'], 'deviation_penalty_mult'),
            )
        elif {'param_key', 'param_value'}.issubset(columns):
            cur.execute(
                "SELECT param_value FROM public.sys_score_params WHERE param_key = ANY(%s) ORDER BY CASE WHEN param_key = %s THEN 0 ELSE 1 END LIMIT 1",
                (['deviation_penalty_mult', 'deviation_penalty_multiplier'], 'deviation_penalty_mult'),
            )
        else:
            return DEVIATION_PENALTY_MULTIPLIER
        row = cur.fetchone()
    if not row or row[0] is None:
        return DEVIATION_PENALTY_MULTIPLIER
    try:
        return float(row[0])
    except (TypeError, ValueError):
        return DEVIATION_PENALTY_MULTIPLIER



def _base_deviation_penalty(closes: list[float]) -> float:
    """根据 20 日累计涨幅对趋势分施加连续型乖离惩罚。"""
    change_20d = _window_change(closes, 20)
    if change_20d <= DEVIATION_PENALTY_FREE_RETURN_20D:
        return 0.0
    return max(0.0, (change_20d - DEVIATION_PENALTY_FREE_RETURN_20D) * DEVIATION_PENALTY_SLOPE)



def _deviation_penalty(
    closes: list[float],
    multiplier: float = DEVIATION_PENALTY_MULTIPLIER,
) -> float:
    penalty = _base_deviation_penalty(closes)
    return penalty * multiplier


def _trend_strength(closes: list[float]) -> float:
    """简化趋势强度：上涨天数占比映射到[-1, 1]。"""
    if len(closes) < 3:
        return 0.0

    up_days = 0
    total = 0
    for idx in range(1, len(closes)):
        total += 1
        if closes[idx] > closes[idx - 1]:
            up_days += 1

    ratio = up_days / total if total else 0.0
    return (ratio - 0.5) * 2


def _bounded_momentum(change: float, scale: float) -> float:
    if scale <= 0:
        return 0.0
    return math.tanh(change / scale)


def compute_trend_score(
    closes: list[float],
    deviation_penalty_multiplier: float = DEVIATION_PENALTY_MULTIPLIER,
) -> tuple[float, dict[str, float]]:
    """计算 0~100 趋势分，越高代表短线趋势越强。"""
    if len(closes) < 6:
        return 50.0, {
            "is_valid": False,
            "reason": "insufficient_data",
            "momentum_5d": 0.0,
            "momentum_10d": 0.0,
            "momentum_20d": 0.0,
            "trend_strength": 0.0,
            "deviation_penalty": 0.0,
            "recent_return_20d": 0.0,
        }

    m5 = _window_change(closes, 5)
    m10 = _window_change(closes, 10)
    m20 = _window_change(closes, 20)
    strength = _trend_strength(closes[-20:])
    deviation_penalty = _deviation_penalty(closes, multiplier=deviation_penalty_multiplier)

    raw = (
        TREND_SCORE_BASELINE
        + _bounded_momentum(m5, TREND_M5_SCALE) * TREND_M5_WEIGHT
        + _bounded_momentum(m10, TREND_M10_SCALE) * TREND_M10_WEIGHT
        + _bounded_momentum(m20, TREND_M20_SCALE) * TREND_M20_WEIGHT
        + strength * TREND_STRENGTH_WEIGHT
    )
    score = max(0.0, min(100.0, round(raw, 2)))
    return score, {
        "is_valid": True,
        "reason": None,
        "momentum_5d": round(m5, 4),
        "momentum_10d": round(m10, 4),
        "momentum_20d": round(m20, 4),
        "trend_strength": round(strength, 4),
        "deviation_penalty": round(deviation_penalty, 4),
        "recent_return_20d": round(m20, 4),
    }


def fetch_active_stock_pool(conn: psycopg.Connection) -> list[tuple[str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT ts_code, COALESCE(name, ts_code) AS name
            FROM (
                SELECT ts_code, name FROM pool_recommend WHERE active = TRUE
                UNION ALL
                SELECT ts_code, name FROM pool_candidate WHERE active = TRUE
            ) sub
            ORDER BY ts_code
            """
        )
        seen: set[str] = set()
        targets: list[tuple[str, str]] = []
        for row in cur.fetchall():
            ts_code = _canonical_ts_code(str(row[0]))
            if not ts_code or ts_code in seen:
                continue
            seen.add(ts_code)
            targets.append((ts_code, str(row[1] or ts_code)))
        return targets


def fetch_stock_name(conn: psycopg.Connection, ts_code: str) -> str:
    ts_code = _canonical_ts_code(ts_code)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT name
            FROM (
                SELECT name, 1 AS ord FROM stock_basic WHERE ts_code = %s
                UNION ALL
                SELECT name, 2 AS ord FROM pool_recommend WHERE ts_code = %s AND active = TRUE
                UNION ALL
                SELECT name, 3 AS ord FROM pool_candidate WHERE ts_code = %s AND active = TRUE
            ) t
            WHERE name IS NOT NULL AND BTRIM(name) <> ''
            ORDER BY ord
            LIMIT 1
            """,
            (ts_code, ts_code, ts_code),
        )
        row = cur.fetchone()
    return str(row[0]) if row and row[0] else ts_code


def fetch_stock_targets(conn: psycopg.Connection, stock_codes: list[str] | None = None) -> list[tuple[str, str]]:
    if not stock_codes:
        return fetch_active_stock_pool(conn)

    seen: set[str] = set()
    targets: list[tuple[str, str]] = []
    for raw_code in stock_codes:
        ts_code = _canonical_ts_code(str(raw_code))
        if not ts_code or ts_code in seen:
            continue
        seen.add(ts_code)
        targets.append((ts_code, fetch_stock_name(conn, ts_code)))
    return targets


def fetch_close_series(
    conn: psycopg.Connection,
    ts_code: str,
    lookback_days: int = 60,
    as_of_date: date | None = None,
) -> list[float]:
    ts_code = _canonical_ts_code(ts_code)
    with conn.cursor() as cur:
        if as_of_date is None:
            cur.execute(
                """
                SELECT close
                FROM public.stock_daily
                WHERE ts_code = %s
                ORDER BY trade_date DESC
                LIMIT %s
                """,
                (ts_code, lookback_days),
            )
        else:
            cur.execute(
                """
                SELECT close
                FROM public.stock_daily
                WHERE ts_code = %s
                  AND trade_date <= %s
                ORDER BY trade_date DESC
                LIMIT %s
                """,
                (ts_code, as_of_date, lookback_days),
            )

        rows = [float(r[0]) for r in cur.fetchall() if r[0] is not None]
    return list(reversed(rows))


def score_one_stock(
    data: TrendInput,
    deviation_penalty_multiplier: float = DEVIATION_PENALTY_MULTIPLIER,
) -> TrendScoreResult:
    base_score, details = compute_trend_score(
        data.closes,
        deviation_penalty_multiplier=deviation_penalty_multiplier,
    )
    score = max(0.0, min(100.0, round(base_score - details["deviation_penalty"], 2)))
    return TrendScoreResult(
        ts_code=data.ts_code,
        name=data.name,
        score=score,
        momentum_5d=details["momentum_5d"],
        momentum_10d=details["momentum_10d"],
        momentum_20d=details["momentum_20d"],
        trend_strength=details["trend_strength"],
        base_score=base_score,
        raw_adjusted_score=score,
        deviation_penalty=details["deviation_penalty"],
        recent_return_20d=details["recent_return_20d"],
    )


def _apply_percentile_scores(results: list[TrendScoreResult]) -> list[TrendScoreResult]:
    total = len(results)
    if total <= 1:
        return sorted(results, key=lambda item: item.score, reverse=True)

    ranked = sorted(results, key=lambda item: (item.raw_adjusted_score, item.ts_code))
    start = 0
    while start < total:
        end = start + 1
        current_score = ranked[start].raw_adjusted_score
        while end < total and ranked[end].raw_adjusted_score == current_score:
            end += 1

        avg_rank = ((start + 1) + end) / 2.0
        percentile_score = round(avg_rank / total * 100.0, 2)
        for result in ranked[start:end]:
            result.score = percentile_score
        start = end

    return sorted(ranked, key=lambda item: (item.score, item.raw_adjusted_score), reverse=True)


def _build_bull_library_profile(factors: list[dict[str, object]]) -> dict[str, object]:
    tag_counter: Counter[str] = Counter()
    sector_counter: Counter[str] = Counter()
    streaks: list[float] = []
    volatilities: list[float] = []
    rank_map: dict[str, dict[str, object]] = {}

    for item in factors:
        ts_code = str(item.get("ts_code", ""))
        if ts_code:
            rank_map[ts_code] = item

        tag_counter.update(item.get("feature_tags", []))
        sector_counter.update([sector for sector in item.get("sectors", []) if sector != "NA"])

        streak = item.get("streak_days")
        volatility = item.get("volatility")
        if isinstance(streak, (int, float)):
            streaks.append(float(streak))
        if isinstance(volatility, (int, float)) and volatility > 0:
            volatilities.append(float(volatility))

    return {
        "count": len(factors),
        "tag_counter": tag_counter,
        "sector_counter": sector_counter,
        "avg_streak": sum(streaks) / len(streaks) if streaks else 0.0,
        "avg_volatility": sum(volatilities) / len(volatilities) if volatilities else 0.0,
        "rank_map": rank_map,
    }


def _normalize_positive_percent(value: object, scale: float) -> float:
    """Map a positive percentage-like value into [0, 1]."""
    try:
        numeric_value = float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if scale <= 0:
        return 0.0
    return max(0.0, min(1.0, numeric_value / scale))


def _compute_bull_match(candidate: dict[str, object], profile: dict[str, object]) -> float:
    library_count = int(profile.get("count", 0))
    if library_count <= 0:
        return 0.0

    concepts = {concept for concept in candidate.get("concepts", []) if concept != "NA"}
    sector_counter: Counter[str] = profile["sector_counter"]  # type: ignore[assignment]

    concept_match = 0.0
    if concepts and sector_counter:
        strongest = max(sector_counter.values(), default=1)
        concept_match = max(sector_counter.get(concept, 0) / strongest for concept in concepts)

    trend_match = _normalize_positive_percent(candidate.get("trend_strength"), 12.0)
    return_match = _normalize_positive_percent(candidate.get("return_20d"), 20.0)

    try:
        deviation = abs(float(candidate.get("deviation", 0.0) or 0.0))
    except (TypeError, ValueError):
        deviation = 0.0
    deviation_match = 1.0 - min(1.0, deviation / 12.0)

    raw_concept_match = _normalize_positive_percent(candidate.get("concept_match"), library_count)

    match = (
        trend_match * 0.4
        + return_match * 0.25
        + deviation_match * 0.2
        + max(concept_match, raw_concept_match) * 0.15
    )
    return max(0.0, min(1.0, round(match, 4)))


def _startup_coefficient(candidate: dict[str, object]) -> float:
    # This is a generic trend score. Startup-shape matching must not hard-gate
    # the base trend score, otherwise most non-startup stocks are written as 0.
    return 1.0


def _score_stock_from_records(
    *,
    ts_code: str,
    name: str,
    records: list[PriceVolumeBar],
    bull_profile: dict[str, object],
    concepts: list[str],
    min_history: int,
    deviation_penalty_multiplier: float = DEVIATION_PENALTY_MULTIPLIER,
    skip_top_bull: bool = False,
    original_ts_code: str | None = None,
) -> TrendScoreResult | None:
    bull_rank_map = bull_profile["rank_map"]  # type: ignore[assignment]
    bull_entry = bull_rank_map.get(ts_code, {})
    bull_rank = bull_entry.get("bull_rank")
    if skip_top_bull and isinstance(bull_rank, int) and bull_rank <= 30:
        return None

    closes = [bar.close for bar in records]
    if len(closes) < min_history:
        reason = "no_stock_daily_rows" if len(closes) == 0 else "insufficient_history"
        if original_ts_code and original_ts_code != ts_code:
            reason = f"normalized_{reason}"
        print(
            "[trending] skip_stock "
            f"ts_code={ts_code} "
            f"original_ts_code={original_ts_code or ts_code} "
            f"records={len(closes)} min_history={min_history} "
            f"reason={reason}",
            file=sys.stderr,
            flush=True,
        )
        return None

    candidate_features = analyze_stock_features(
        bars=records,
        concepts=concepts,
        bull_factors=None,
    )

    base_score, details = compute_trend_score(
        closes,
        deviation_penalty_multiplier=deviation_penalty_multiplier,
    )
    bull_match = _compute_bull_match(candidate_features, bull_profile)
    startup_coeff = _startup_coefficient(candidate_features)
    adjusted_score = base_score - details["deviation_penalty"]
    adjusted_score = max(0.0, min(100.0, adjusted_score))
    raw_adjusted_score = round(adjusted_score, 2)

    return TrendScoreResult(
        ts_code=ts_code,
        name=name,
        score=raw_adjusted_score,
        momentum_5d=details["momentum_5d"],
        momentum_10d=details["momentum_10d"],
        momentum_20d=details["momentum_20d"],
        trend_strength=details["trend_strength"],
        base_score=round(base_score, 2),
        bull_factor_match=bull_match,
        startup_coeff=startup_coeff,
        bull_rank=bull_rank if isinstance(bull_rank, int) else None,
        raw_adjusted_score=raw_adjusted_score,
        deviation_penalty=details["deviation_penalty"],
        recent_return_20d=details["recent_return_20d"],
        is_valid=bool(details.get("is_valid", True)),
        reason=details.get("reason"),
    )


def score_single_stock(
    ts_code: str,
    name: str | None = None,
    as_of_date: date | None = None,
    lookback_days: int = 60,
    min_history: int = 20,
    *,
    conn: psycopg.Connection | None = None,
    records: list[PriceVolumeBar] | None = None,
    cache: dict[str, Any] | None = None,
) -> TrendScoreResult | None:
    """只评分一只股票，不遍历池。"""

    original_ts_code = str(ts_code or "").strip().upper()
    ts_code = _canonical_ts_code(ts_code)

    owned_conn = conn is None
    if conn is None:
        conn = psycopg.connect(get_db_url())

    try:
        bull_profile: dict[str, object] | None = None
        if cache is not None:
            cached_profile = cache.get("bull_profile")
            if isinstance(cached_profile, dict):
                bull_profile = cached_profile
        if bull_profile is None:
            bull_profile = _build_bull_library_profile(load_bull_stock_factors())
            if cache is not None:
                cache["bull_profile"] = bull_profile

        concepts = ["NA"]
        if cache is not None:
            concept_cache = cache.setdefault("concept_map", {})
            if isinstance(concept_cache, dict):
                cached_concepts = concept_cache.get(ts_code)
                if isinstance(cached_concepts, list) and cached_concepts:
                    concepts = [str(item) for item in cached_concepts]
                else:
                    concepts = fetch_concept_map(conn).get(ts_code, ["NA"])
                    concept_cache[ts_code] = concepts
        else:
            concepts = fetch_concept_map(conn).get(ts_code, ["NA"])

        if records is None:
            records = fetch_price_volume_series(conn, ts_code, lookback_days=lookback_days, as_of_date=as_of_date)

        multiplier = None
        if cache is not None:
            cached_multiplier = cache.get('deviation_penalty_multiplier')
            if cached_multiplier is not None:
                multiplier = float(cached_multiplier)
        if multiplier is None:
            multiplier = get_deviation_penalty_multiplier(conn)
            if cache is not None:
                cache['deviation_penalty_multiplier'] = multiplier

        return _score_stock_from_records(
            ts_code=ts_code,
            name=name or ts_code,
            records=records,
            bull_profile=bull_profile,
            concepts=concepts,
            min_history=min_history,
            deviation_penalty_multiplier=multiplier,
            skip_top_bull=False,
            original_ts_code=original_ts_code,
        )
    finally:
        if owned_conn:
            conn.close()


def score_stock_pool(
    conn: psycopg.Connection | None = None,
    lookback_days: int = 60,
    min_history: int = 20,
    as_of_date: date | None = None,
    stock_codes: list[str] | None = None,
) -> list[TrendScoreResult]:
    results: list[TrendScoreResult] = []
    owned_conn = conn is None
    if owned_conn:
        conn = psycopg.connect(get_db_url())
    try:
        bull_factors = load_bull_stock_factors()
        bull_profile = _build_bull_library_profile(bull_factors)
        deviation_penalty_multiplier = get_deviation_penalty_multiplier(conn)

        targets = fetch_stock_targets(conn, stock_codes=stock_codes)
        concept_map = fetch_concept_map(conn)

        for ts_code, name in targets:
            original_ts_code = ts_code
            ts_code = _canonical_ts_code(ts_code)
            records = fetch_price_volume_series(conn, ts_code, lookback_days=lookback_days, as_of_date=as_of_date)
            concepts = concept_map.get(ts_code, ["NA"])
            result = _score_stock_from_records(
                ts_code=ts_code,
                name=name,
                records=records,
                bull_profile=bull_profile,
                concepts=concepts,
                min_history=min_history,
                deviation_penalty_multiplier=deviation_penalty_multiplier,
                skip_top_bull=stock_codes is None,
                original_ts_code=original_ts_code,
            )
            if result is None:
                continue
            results.append(result)
    finally:
        if owned_conn:
            conn.close()

    if stock_codes is not None:
        return sorted(results, key=lambda x: x.score, reverse=True)
    return _apply_percentile_scores(results)


def top_candidates(results: Iterable[TrendScoreResult], threshold: float = 70.0) -> list[TrendScoreResult]:
    return [r for r in results if r.score >= threshold]


def ensure_pattern_score_schema(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.stock_pattern_score_daily (
                id BIGSERIAL PRIMARY KEY,
                ts_code VARCHAR(20) NOT NULL,
                trade_date DATE NOT NULL,
                name VARCHAR(64),
                pattern_score NUMERIC(6,2) NOT NULL,
                confidence NUMERIC(6,4) NOT NULL,
                pattern_type VARCHAR(32),
                pattern_key VARCHAR(255),
                veto BOOLEAN DEFAULT FALSE,
                flags JSONB,
                components JSONB,
                meta JSONB,
                raw_payload JSONB,
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW()
            )
            """
        )
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS name VARCHAR(64)")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS pattern_score NUMERIC(6,2)")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS confidence NUMERIC(6,4)")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS pattern_type VARCHAR(32)")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS pattern_key VARCHAR(255)")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS veto BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS flags JSONB")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS components JSONB")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS meta JSONB")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS raw_payload JSONB")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT NOW()")
        cur.execute("ALTER TABLE public.stock_pattern_score_daily ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()")
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_stock_pattern_score_daily_ts_trade_date
            ON public.stock_pattern_score_daily (ts_code, trade_date)
            """
        )
    conn.commit()


def _normalize_confidence(trend_strength: float) -> float:
    normalized = (trend_strength + 1.0) / 2.0
    return round(max(0.0, min(1.0, normalized)), 4)


def _pattern_type(result: TrendScoreResult) -> str:
    if result.score >= 80:
        return "多头趋势"
    if result.score <= 35:
        return "空头趋势"
    if result.momentum_5d > 0 and result.momentum_10d > 0 and result.momentum_20d > 0:
        return "趋势走强"
    if result.momentum_5d < 0 and result.momentum_10d < 0 and result.momentum_20d < 0:
        return "趋势转弱"
    return "震荡整理"


def _pattern_key(result: TrendScoreResult) -> str:
    score_band = "strong" if result.score >= 80 else "weak" if result.score <= 35 else "mid"
    m5 = "pos" if result.momentum_5d > 0 else "neg" if result.momentum_5d < 0 else "flat"
    m10 = "pos" if result.momentum_10d > 0 else "neg" if result.momentum_10d < 0 else "flat"
    m20 = "pos" if result.momentum_20d > 0 else "neg" if result.momentum_20d < 0 else "flat"
    strength = "up" if result.trend_strength > 0 else "down" if result.trend_strength < 0 else "flat"
    return f"trend_{score_band}|m5_{m5}|m10_{m10}|m20_{m20}|strength_{strength}"


def _should_veto(result: TrendScoreResult) -> bool:
    return bool(result.score < 35 and result.momentum_10d < 0 and result.trend_strength < 0)


def build_pattern_score_record(result: TrendScoreResult, trade_date: date) -> dict[str, Any]:
    confidence = _normalize_confidence(result.trend_strength)
    pattern_type = _pattern_type(result)
    pattern_key = _pattern_key(result)
    veto = _should_veto(result)
    flags = {
        "source": "trending_module",
        "is_valid": result.is_valid,
        "reason": result.reason,
        "has_bull_factor": result.bull_factor_match > 0,
        "bull_rank_in_library": result.bull_rank,
    }
    components = {
        "momentum_5d": result.momentum_5d,
        "momentum_10d": result.momentum_10d,
        "momentum_20d": result.momentum_20d,
        "trend_strength": result.trend_strength,
        "base_score": result.base_score,
        "bull_factor_match": result.bull_factor_match,
        "startup_coeff": result.startup_coeff,
        "bull_rank": result.bull_rank,
        "raw_adjusted_score": result.raw_adjusted_score,
        "deviation_penalty": result.deviation_penalty,
        "recent_return_20d": result.recent_return_20d,
    }
    score_method = (
        "single_stock_absolute_score"
        if abs(result.score - result.raw_adjusted_score) < 1e-9
        else "percentile_rank_when_pool_scoring"
    )
    meta = {
        "model": "sf.trending.trending_score_v2",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "score_scale": "0-100",
        "confidence_scale": "0-1",
        "score_method": score_method,
        "is_valid": result.is_valid,
        "reason": result.reason,
    }
    raw_payload = {
        "ts_code": result.ts_code,
        "name": result.name,
        "score": result.score,
        "momentum_5d": result.momentum_5d,
        "momentum_10d": result.momentum_10d,
        "momentum_20d": result.momentum_20d,
        "trend_strength": result.trend_strength,
        "base_score": result.base_score,
        "bull_factor_match": result.bull_factor_match,
        "startup_coeff": result.startup_coeff,
        "bull_rank": result.bull_rank,
        "raw_adjusted_score": result.raw_adjusted_score,
        "deviation_penalty": result.deviation_penalty,
        "recent_return_20d": result.recent_return_20d,
        "is_valid": result.is_valid,
        "reason": result.reason,
    }
    return {
        "ts_code": result.ts_code,
        "trade_date": trade_date,
        "name": result.name,
        "pattern_score": result.score,
        "confidence": confidence,
        "pattern_type": pattern_type,
        "pattern_key": pattern_key,
        "veto": veto,
        "flags": flags,
        "components": components,
        "meta": meta,
        "raw_payload": raw_payload,
    }


def validate_with_backtest() -> dict[str, Any]:
    """使用回望模块验证趋势评分与后续 10 日收益的 IC 与分档胜率。"""
    from skills.SupremeFormless.scoring.backtest_feedback import (
        get_score_optimization_suggestions,
        validate_score_ic,
        validate_score_quantile,
    )

    score_table = "public.stock_pattern_score_daily"
    score_col = "pattern_score"
    horizon_days = 10
    ic = validate_score_ic(score_table, score_col, days=horizon_days)
    quantile = validate_score_quantile(score_table, score_col, days=horizon_days)
    suggestions = get_score_optimization_suggestions(score_table, score_col, days=horizon_days)
    factor_effective = ic.get("ic") is not None and float(ic["ic"]) > 0.05
    suggestions.append(
        "趋势因子对 10 日收益具备正向有效性" if factor_effective else "趋势因子 10 日区分度不足，建议复核乖离惩罚和启动系数"
    )
    return {
        "score": "trending",
        "score_table": score_table,
        "score_col": score_col,
        "horizon_days": horizon_days,
        "ic": ic,
        "quantile": quantile,
        "factor_effective": factor_effective,
        "suggestions": suggestions,
    }


_DEPRECATED_VALIDATE_BACKTEST = validate_with_backtest


def upsert_pattern_score_records(
    conn: psycopg.Connection,
    results: Iterable[TrendScoreResult],
    trade_date: date,
) -> int:
    rows = [build_pattern_score_record(result, trade_date) for result in results]
    if not rows:
        return 0

    sql = """
    INSERT INTO public.stock_pattern_score_daily (
        ts_code, trade_date, name, pattern_score, confidence,
        pattern_type, pattern_key, veto, flags, components, meta, raw_payload
    )
    VALUES (
        %(ts_code)s, %(trade_date)s, %(name)s, %(pattern_score)s, %(confidence)s,
        %(pattern_type)s, %(pattern_key)s, %(veto)s,
        %(flags)s::jsonb, %(components)s::jsonb, %(meta)s::jsonb, %(raw_payload)s::jsonb
    )
    ON CONFLICT (ts_code, trade_date)
    DO UPDATE SET
        name = EXCLUDED.name,
        pattern_score = EXCLUDED.pattern_score,
        confidence = EXCLUDED.confidence,
        pattern_type = EXCLUDED.pattern_type,
        pattern_key = EXCLUDED.pattern_key,
        veto = EXCLUDED.veto,
        flags = EXCLUDED.flags,
        components = EXCLUDED.components,
        meta = EXCLUDED.meta,
        raw_payload = EXCLUDED.raw_payload,
        updated_at = NOW()
    """
    payload = [
        {
            **row,
            "flags": json.dumps(row["flags"], ensure_ascii=False),
            "components": json.dumps(row["components"], ensure_ascii=False),
            "meta": json.dumps(row["meta"], ensure_ascii=False),
            "raw_payload": json.dumps(row["raw_payload"], ensure_ascii=False),
        }
        for row in rows
    ]
    with conn.cursor() as cur:
        cur.executemany(sql, payload)
    conn.commit()
    return len(rows)


def sync_trending_scores_to_stock_score(
    conn: psycopg.Connection,
    results: Iterable[TrendScoreResult],
    trade_date: date,
) -> int:
    rows = [
        {"ts_code": result.ts_code, "trade_date": trade_date, "trending_score": float(result.score)}
        for result in results
        if result.is_valid
    ]
    if not rows:
        return 0

    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO public.stock_score (ts_code, trade_date, trending_score)
            VALUES (%(ts_code)s, %(trade_date)s, %(trending_score)s)
            ON CONFLICT (ts_code, trade_date)
            DO UPDATE SET trending_score = EXCLUDED.trending_score
            """,
            rows,
        )
    conn.commit()
    return len(rows)
