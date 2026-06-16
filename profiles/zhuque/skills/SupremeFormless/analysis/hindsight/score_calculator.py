"""Verified-score calculator for hindsight claims.

The hindsight schema stores all scores in ``hindsight_score``.  For the
verified score, rows are written with ``score_kind='verified'`` and the
numeric score in ``total_score``; the public view exposes that value as
``verified_score``.
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import mean
from typing import Any

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.hindsight import HindsightStore
from skills.SupremeFormless.core.settings import get_db_url

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ScoreWeights:
    """Component weights for the 0-10 verified score."""

    deviation: float = 0.4
    attribution: float = 0.3
    trade_success: float = 0.3

    def normalized(self) -> "ScoreWeights":
        total = self.deviation + self.attribution + self.trade_success
        if total <= 0:
            return ScoreWeights()
        return ScoreWeights(
            deviation=self.deviation / total,
            attribution=self.attribution / total,
            trade_success=self.trade_success / total,
        )


DEFAULT_WEIGHTS = ScoreWeights()
METHOD = "hindsight_verified_v1"


def _safe_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _metric(metrics: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in metrics and metrics[key] not in (None, ""):
            return metrics[key]
    return None


def _boolish(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "hit", "match", "matched", "命中"}:
        return True
    if text in {"0", "false", "no", "n", "miss", "mismatch", "not_match", "未命中"}:
        return False
    return None


def _load_validations(conn: psycopg.Connection, hindsight_id: str) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT validation_id, validation_type, result_status, metrics, created_at
            FROM hindsight.hindsight_validation
            WHERE hindsight_id = %s
            ORDER BY created_at ASC
            """,
            (hindsight_id,),
        )
        return [dict(row) for row in cur.fetchall()]


def _deviation_component(validations: list[dict[str, Any]]) -> dict[str, Any]:
    """Score deviation on a 0-10 scale, where smaller gaps score higher."""

    gaps: list[float] = []
    for row in validations:
        metrics = dict(row.get("metrics") or {})
        for key in (
            "price_gap_pct",
            "shares_gap_pct",
            "pnl_gap_pct",
            "holding_days_gap_pct",
            "deviation_pct",
            "bias_gap_pct",
            "avg_price_gap_pct",
            "avg_pnl_gap_pct",
        ):
            value = _safe_float(metrics.get(key))
            if value is not None:
                gaps.append(abs(value))

    if not gaps:
        return {"score": 0.0, "sample_count": 0, "avg_abs_gap_pct": None}

    avg_abs_gap = mean(gaps)
    score = max(0.0, min(10.0, 10.0 - avg_abs_gap))
    return {
        "score": round(score, 4),
        "sample_count": len(gaps),
        "avg_abs_gap_pct": round(avg_abs_gap, 4),
    }


def _attribution_component(validations: list[dict[str, Any]]) -> dict[str, Any]:
    """Score attribution accuracy by hit ratio in validation metrics."""

    hits: list[bool] = []
    for row in validations:
        metrics = dict(row.get("metrics") or {})
        hit = _boolish(
            _metric(
                metrics,
                "attribution_hit",
                "analysis_hit",
                "trigger_match",
                "matched",
                "hit",
            )
        )
        if hit is None and row.get("validation_type") in {"gap", "strategy_review"}:
            status = str(row.get("result_status") or "").lower()
            if status in {"pass", "success"}:
                hit = True
            elif status in {"fail", "failed"}:
                hit = False
        if hit is not None:
            hits.append(hit)

    if not hits:
        return {"score": 0.0, "sample_count": 0, "hit_rate": None}

    hit_rate = sum(1 for item in hits if item) / len(hits)
    return {
        "score": round(hit_rate * 10.0, 4),
        "sample_count": len(hits),
        "hit_rate": round(hit_rate, 4),
    }


def _trade_success_component(validations: list[dict[str, Any]]) -> dict[str, Any]:
    """Score simulated-trade success by profitable outcome ratio."""

    successes: list[bool] = []
    pnl_values: list[float] = []
    for row in validations:
        metrics = dict(row.get("metrics") or {})
        pnl_pct = _safe_float(
            _metric(
                metrics,
                "simulated_pnl_pct",
                "backtest_pnl_pct",
                "actual_pnl_pct",
                "pnl_pct",
                "return_pct",
                "ret_20d",
            )
        )
        if pnl_pct is None:
            pnl = _safe_float(_metric(metrics, "simulated_pnl", "backtest_pnl", "actual_pnl", "pnl"))
            if pnl is not None:
                successes.append(pnl > 0)
                pnl_values.append(pnl)
            continue
        successes.append(pnl_pct > 0)
        pnl_values.append(pnl_pct)

    if not successes:
        return {"score": 0.0, "sample_count": 0, "win_rate": None, "avg_pnl_pct": None}

    win_rate = sum(1 for item in successes if item) / len(successes)
    return {
        "score": round(win_rate * 10.0, 4),
        "sample_count": len(successes),
        "win_rate": round(win_rate, 4),
        "avg_pnl_pct": round(mean(pnl_values), 4) if pnl_values else None,
    }


def _calculate_components(validations: list[dict[str, Any]], weights: ScoreWeights) -> dict[str, Any]:
    normalized = weights.normalized()
    deviation = _deviation_component(validations)
    attribution = _attribution_component(validations)
    trade_success = _trade_success_component(validations)
    total_score = (
        deviation["score"] * normalized.deviation
        + attribution["score"] * normalized.attribution
        + trade_success["score"] * normalized.trade_success
    )
    return {
        "verified_score": round(total_score, 4),
        "weights": {
            "deviation": normalized.deviation,
            "attribution": normalized.attribution,
            "trade_success": normalized.trade_success,
        },
        "deviation": deviation,
        "attribution": attribution,
        "trade_success": trade_success,
        "validation_count": len(validations),
        "calculated_at": datetime.now(timezone.utc).isoformat(),
    }


def calculate_verified_score(
    hindsight_id: str,
    *,
    weights: ScoreWeights = DEFAULT_WEIGHTS,
    min_validation_count: int = 1,
    conn: psycopg.Connection | None = None,
) -> dict[str, Any]:
    """Calculate and persist a 0-10 verified score for one hindsight claim."""

    should_close = conn is None
    db = conn or psycopg.connect(get_db_url(), row_factory=dict_row)
    try:
        validations = _load_validations(db, str(hindsight_id))
        if len(validations) < min_validation_count:
            return {
                "hindsight_id": str(hindsight_id),
                "status": "skipped",
                "reason": "insufficient_validation_count",
                "validation_count": len(validations),
                "min_validation_count": min_validation_count,
            }

        components = _calculate_components(validations, weights)
        store = HindsightStore(conn=db)
        score_id = store.write_score(
            hindsight_id=str(hindsight_id),
            score_kind="verified",
            method=METHOD,
            total_score=components["verified_score"],
            confidence=min(100.0, 50.0 + len(validations) * 10.0),
            component_scores=components,
            evidence_ids=[str(row["validation_id"]) for row in validations],
        )
        db.commit()
        return {
            "hindsight_id": str(hindsight_id),
            "score_id": score_id,
            "status": "ok",
            **components,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        if should_close:
            db.close()


def _claim_ids_with_validations(conn: psycopg.Connection, min_validation_count: int) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT hindsight_id::text AS hindsight_id
            FROM hindsight.hindsight_validation
            GROUP BY hindsight_id
            HAVING COUNT(*) >= %s
            ORDER BY MAX(created_at) DESC
            """,
            (min_validation_count,),
        )
        return [str(row["hindsight_id"]) for row in cur.fetchall()]


def batch_calculate_scores(
    min_validation_count: int = 1,
    *,
    weights: ScoreWeights = DEFAULT_WEIGHTS,
) -> dict[str, Any]:
    """Calculate verified scores for every claim with enough validations."""

    results: list[dict[str, Any]] = []
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        for hindsight_id in _claim_ids_with_validations(conn, min_validation_count):
            try:
                results.append(
                    calculate_verified_score(
                        hindsight_id,
                        weights=weights,
                        min_validation_count=min_validation_count,
                        conn=conn,
                    )
                )
            except Exception as exc:
                logger.exception("verified score calculation failed: %s", hindsight_id)
                results.append(
                    {
                        "hindsight_id": hindsight_id,
                        "status": "error",
                        "error": str(exc),
                    }
                )
    return {
        "status": "ok",
        "processed": len(results),
        "ok": sum(1 for item in results if item.get("status") == "ok"),
        "skipped": sum(1 for item in results if item.get("status") == "skipped"),
        "errors": sum(1 for item in results if item.get("status") == "error"),
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Calculate hindsight verified scores.")
    parser.add_argument("--hindsight-id", help="Calculate one hindsight claim only.")
    parser.add_argument("--min-validation-count", type=int, default=1)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.hindsight_id:
        result = calculate_verified_score(
            args.hindsight_id,
            min_validation_count=args.min_validation_count,
        )
    else:
        result = batch_calculate_scores(min_validation_count=args.min_validation_count)
    print(result)
    return 0 if result.get("status") != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
