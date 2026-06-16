"""预期与实际偏差分析。"""

from __future__ import annotations

from datetime import datetime
from statistics import mean
from typing import Any

import psycopg

from skills.SupremeFormless.core.feedback import DecisionRecord
from skills.SupremeFormless.core.hindsight import HindsightStore


def _safe_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _pct_gap(actual: float | int | None, planned: float | int | None) -> float | None:
    if actual is None or planned in (None, 0):
        return None
    return round((float(actual) - float(planned)) / float(planned) * 100, 4)


def _normalize_text(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _trigger_match(expected: Any, actual: Any) -> bool | None:
    expected_text = _normalize_text(expected)
    actual_text = _normalize_text(actual)
    if not expected_text or not actual_text or actual_text == "not_triggered":
        return None
    return expected_text in actual_text or actual_text in expected_text


def _expected_numeric(record: DecisionRecord, key: str) -> float | None:
    direct_value = getattr(record, key, None)
    if direct_value is not None:
        return _safe_float(direct_value)
    return _safe_float(record.metadata.get(key))


def _is_uuid(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        from uuid import UUID

        UUID(text)
    except (TypeError, ValueError):
        return False
    return True


def _write_gap_validation(
    record: DecisionRecord,
    metrics: dict[str, Any],
    conn: psycopg.Connection | None = None,
) -> str | None:
    hindsight_id = record.metadata.get("hindsight_id")
    if not _is_uuid(hindsight_id):
        return None
    decision_id = record.metadata.get("hindsight_decision_id")
    if not _is_uuid(decision_id):
        decision_id = None
    result_status = "watch"
    if metrics.get("trigger_match") is False:
        result_status = "fail"
    elif metrics.get("price_gap_pct") is not None and abs(float(metrics["price_gap_pct"])) <= 1.0:
        result_status = "pass"
    try:
        store = HindsightStore(conn=conn)
        validation_id = store.write_validation(
            hindsight_id=str(hindsight_id),
            decision_id=str(decision_id) if decision_id else None,
            validation_type="gap",
            validator_role="system",
            tool_name="analysis.hindsight.gap_analyzer",
            result_status=result_status,
            metrics=metrics,
        )
        if conn is None:
            store.commit()
        return validation_id
    except Exception:
        return None


def analyze_gap(
    record: DecisionRecord | dict[str, Any],
    outcome: dict[str, Any],
) -> dict[str, Any]:
    normalized = record if isinstance(record, DecisionRecord) else DecisionRecord.from_dict(record)
    actual_price = _safe_float(outcome.get("actual_price"))
    actual_shares = _safe_int(outcome.get("actual_shares"))
    actual_pnl = _safe_float(outcome.get("pnl"))
    actual_pnl_pct = _safe_float(outcome.get("pnl_pct"))
    actual_holding_days = _safe_int(outcome.get("holding_days"))
    matched_trade_date = outcome.get("matched_trade_date")
    delay_days = None
    if isinstance(matched_trade_date, datetime):
        delay_days = (matched_trade_date.date() - datetime.fromisoformat(normalized.trade_date).date()).days

    expected_pnl = _expected_numeric(normalized, "expected_pnl")
    expected_pnl_pct = _expected_numeric(normalized, "expected_pnl_pct")
    expected_holding_days = _safe_int(
        normalized.expected_holding_days
        if normalized.expected_holding_days is not None
        else normalized.metadata.get("expected_holding_days")
    )

    price_gap = round(actual_price - normalized.planned_price, 4) if actual_price is not None else None
    shares_gap = actual_shares - normalized.planned_shares if actual_shares is not None else None
    pnl_gap = round(actual_pnl - expected_pnl, 4) if actual_pnl is not None and expected_pnl is not None else None
    pnl_gap_pct = (
        round(actual_pnl_pct - expected_pnl_pct, 4)
        if actual_pnl_pct is not None and expected_pnl_pct is not None
        else None
    )
    holding_days_gap = (
        actual_holding_days - expected_holding_days
        if actual_holding_days is not None and expected_holding_days is not None
        else None
    )
    trigger_match = _trigger_match(normalized.expected_trigger, outcome.get("actual_trigger"))

    metrics = {
        "decision_id": normalized.decision_id,
        "ts_code": normalized.ts_code,
        "strategy_type": normalized.strategy_type,
        "price_gap": price_gap,
        "price_gap_pct": _pct_gap(actual_price, normalized.planned_price),
        "shares_gap": shares_gap,
        "shares_gap_pct": _pct_gap(actual_shares, normalized.planned_shares),
        "fill_ratio": (
            round(actual_shares / normalized.planned_shares, 4)
            if actual_shares is not None and normalized.planned_shares > 0
            else None
        ),
        "trigger_match": trigger_match,
        "expected_pnl": expected_pnl,
        "actual_pnl": actual_pnl,
        "pnl_gap": pnl_gap,
        "expected_pnl_pct": expected_pnl_pct,
        "actual_pnl_pct": actual_pnl_pct,
        "pnl_gap_pct": pnl_gap_pct,
        "expected_holding_days": expected_holding_days,
        "actual_holding_days": actual_holding_days,
        "holding_days_gap": holding_days_gap,
        "execution_delay_days": delay_days,
        "position_status": outcome.get("position_status"),
        "actual_trigger": outcome.get("actual_trigger"),
    }
    validation_id = _write_gap_validation(normalized, metrics)
    if validation_id:
        metrics["hindsight_validation_id"] = validation_id
    return metrics


def summarize_gaps(gaps: list[dict[str, Any]]) -> dict[str, Any]:
    def avg(field: str) -> float | None:
        values = [float(item[field]) for item in gaps if item.get(field) is not None]
        return round(mean(values), 4) if values else None

    trigger_values = [item["trigger_match"] for item in gaps if item.get("trigger_match") is not None]
    trigger_match_rate = None
    if trigger_values:
        trigger_match_rate = round(sum(1 for item in trigger_values if item) / len(trigger_values), 4)

    return {
        "count": len(gaps),
        "avg_price_gap_pct": avg("price_gap_pct"),
        "avg_shares_gap_pct": avg("shares_gap_pct"),
        "avg_fill_ratio": avg("fill_ratio"),
        "avg_pnl_gap": avg("pnl_gap"),
        "avg_pnl_gap_pct": avg("pnl_gap_pct"),
        "avg_holding_days_gap": avg("holding_days_gap"),
        "avg_execution_delay_days": avg("execution_delay_days"),
        "trigger_match_rate": trigger_match_rate,
    }


def analyze_gaps(
    records: list[DecisionRecord | dict[str, Any]],
    outcomes: list[dict[str, Any]],
) -> dict[str, Any]:
    outcome_map = {str(item.get("decision_id")): item for item in outcomes}
    items = [
        analyze_gap(record, outcome_map[str(normalized.decision_id)])
        for record in records
        for normalized in [record if isinstance(record, DecisionRecord) else DecisionRecord.from_dict(record)]
        if str(normalized.decision_id) in outcome_map
    ]
    return {"items": items, "summary": summarize_gaps(items)}
