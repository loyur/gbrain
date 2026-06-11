"""Verified-score gate for QMT simulated buys."""

from __future__ import annotations

import logging
import os
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLD = 6.0


def _threshold() -> float:
    # SF_VERIFIED_SCORE_GATE uses the same 0-10 range as verified_score.
    raw_value = os.environ.get("SF_VERIFIED_SCORE_GATE", str(DEFAULT_THRESHOLD))
    try:
        return float(raw_value)
    except (TypeError, ValueError):
        logger.warning("invalid SF_VERIFIED_SCORE_GATE=%r, fallback to %.1f", raw_value, DEFAULT_THRESHOLD)
        return DEFAULT_THRESHOLD


def _normalize_stock_code(stock_code: str) -> str:
    text = str(stock_code or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        return text
    return f"{text}.SH" if text.startswith("6") else f"{text}.SZ"


def _base_code(stock_code: str) -> str:
    return _normalize_stock_code(stock_code).split(".", 1)[0]


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _score_passes(score: float, threshold: float) -> bool:
    return score >= threshold


def _fetch_gate_rows(stock_code: str) -> list[dict[str, Any]]:
    normalized = _normalize_stock_code(stock_code)
    base_code = _base_code(normalized)
    if not base_code:
        return []
    with psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT hindsight_id::text AS hindsight_id,
                       g.ts_code,
                       g.hypothesis,
                       g.artifact_score,
                       g.verified_score,
                       g.allow_sim_buy,
                       g.gate_reason,
                       s.verified_at
                FROM hindsight.v_hindsight_trade_gate g
                LEFT JOIN hindsight.v_hindsight_latest_score s USING (hindsight_id)
                WHERE split_part(COALESCE(g.ts_code, ''), '.', 1) = %s
                   OR g.ts_code = %s
                ORDER BY s.verified_at DESC NULLS LAST, g.verified_score DESC NULLS LAST
                """,
                (base_code, normalized),
            )
            return [dict(row) for row in cur.fetchall()]


def get_gate_status(stock_code: str) -> dict[str, Any]:
    """Return detailed verified-score gate status for one stock."""

    threshold = _threshold()
    normalized = _normalize_stock_code(stock_code)
    try:
        rows = _fetch_gate_rows(normalized)
    except Exception as exc:
        logger.warning("verified-score gate query failed for %s: %s", normalized, exc)
        return {
            "stock_code": normalized,
            "allow": False,
            "reason": "gate_query_failed",
            "error": str(exc),
            "threshold": threshold,
            "updated_at": None,
        }

    if not rows:
        return {
            "stock_code": normalized,
            "allow": False,
            "reason": "missing_verified_score",
            "threshold": threshold,
            "verified_score": None,
            "updated_at": None,
        }

    candidates: list[dict[str, Any]] = []
    for row in rows:
        score = row.get("verified_score")
        allow_sim_buy = bool(row.get("allow_sim_buy"))
        if not allow_sim_buy or score is None:
            allow = False
        else:
            allow = _score_passes(float(score), threshold)
        candidates.append({**row, "allow": allow})

    selected = next((row for row in candidates if row["allow"]), candidates[0])
    score = selected.get("verified_score")
    if not bool(selected.get("allow_sim_buy")):
        reason = "allow_sim_buy_false"
    elif score is None:
        reason = "missing_verified_score"
    elif selected["allow"]:
        reason = "pass"
    else:
        reason = "verified_score_below_threshold"

    return {
        "stock_code": normalized,
        "allow": bool(selected["allow"]),
        "reason": reason,
        "threshold": threshold,
        "verified_score": float(score) if score is not None else None,
        "hindsight_id": selected.get("hindsight_id"),
        "hypothesis": selected.get("hypothesis"),
        "updated_at": _json_safe(selected.get("verified_at")),
        "view_gate_reason": selected.get("gate_reason"),
        "matched_claims": len(rows),
    }


def check_score_gate(stock_code: str) -> bool:
    """Return True only when verified_score exists and passes threshold."""

    return bool(get_gate_status(stock_code).get("allow"))
