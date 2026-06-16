"""策略评分与参数建议。"""

from __future__ import annotations

from statistics import mean, median
from typing import Any

import psycopg

from skills.SupremeFormless.core.feedback import DecisionRecord
from skills.SupremeFormless.core.hindsight import HindsightStore


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _safe_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _strategy_rows(
    strategy_type: str,
    records: list[DecisionRecord],
    outcomes: dict[str, dict[str, Any]],
    gaps: dict[str, dict[str, Any]],
) -> list[tuple[DecisionRecord, dict[str, Any], dict[str, Any]]]:
    rows = []
    for record in records:
        if record.strategy_type != strategy_type:
            continue
        outcome = outcomes.get(record.decision_id, {})
        gap = gaps.get(record.decision_id, {})
        rows.append((record, outcome, gap))
    return rows


def _entry_metrics(rows: list[tuple[DecisionRecord, dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    correct = 0
    wrong = 0
    pending = 0
    slippages: list[float] = []
    for _record, outcome, gap in rows:
        pnl_pct = _safe_float(outcome.get("pnl_pct"))
        if pnl_pct is None:
            pending += 1
        elif pnl_pct >= 0:
            correct += 1
        else:
            wrong += 1
        if gap.get("price_gap_pct") is not None:
            slippages.append(abs(float(gap["price_gap_pct"])))
    decided = correct + wrong
    accuracy = round(correct / decided, 4) if decided else None
    score = round(_clamp(100 - mean(slippages or [0]) * 2 + (accuracy or 0) * 20, 0, 100), 2)
    return {
        "correct": correct,
        "wrong": wrong,
        "pending": pending,
        "accuracy": accuracy,
        "score": score,
    }


def _exit_metrics(rows: list[tuple[DecisionRecord, dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    triggered = 0
    false_alarm = 0
    missed = 0
    slippages: list[float] = []
    for record, outcome, gap in rows:
        executed = outcome.get("matched_trade_id") is not None or outcome.get("actual_price") is not None
        pnl_pct = _safe_float(outcome.get("pnl_pct"))
        trigger_match = gap.get("trigger_match")
        position_status = str(outcome.get("position_status") or "")
        if executed and trigger_match is not False:
            triggered += 1
        elif executed and trigger_match is False:
            false_alarm += 1
        elif not executed and position_status in {"holding", "waiting", "pending"}:
            missed += 1
        if record.strategy_type == "stop_loss" and pnl_pct is not None and pnl_pct > 0:
            false_alarm += 1
        if gap.get("price_gap_pct") is not None:
            slippages.append(abs(float(gap["price_gap_pct"])))
    total = max(len(rows), 1)
    score = round(
        _clamp(100 - false_alarm * 15 - missed * 12 - mean(slippages or [0]) * 1.5 + triggered * 4 / total, 0, 100),
        2,
    )
    return {
        "triggered_as_expected": triggered,
        "false_alarm": false_alarm,
        "missed": missed,
        "score": score,
    }


def _profit_take_metrics(rows: list[tuple[DecisionRecord, dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    correct = 0
    wrong = 0
    pending = 0
    for _record, outcome, _gap in rows:
        pnl_pct = _safe_float(outcome.get("pnl_pct"))
        if pnl_pct is None:
            pending += 1
        elif pnl_pct > 0:
            correct += 1
        else:
            wrong += 1
    decided = correct + wrong
    accuracy = round(correct / decided, 4) if decided else None
    score = round(_clamp((accuracy or 0.5) * 100 - wrong * 8, 0, 100), 2)
    return {
        "correct": correct,
        "wrong": wrong,
        "pending": pending,
        "accuracy": accuracy,
        "score": score,
    }


def _capital_management(
    records: list[DecisionRecord],
    outcomes: dict[str, dict[str, Any]],
    gaps: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    fill_ratios = [float(item["fill_ratio"]) for item in gaps.values() if item.get("fill_ratio") is not None]
    share_gap_values = [abs(float(item["shares_gap_pct"])) for item in gaps.values() if item.get("shares_gap_pct") is not None]
    base_sizes = [
        float(record.metadata["position_size_pct"])
        for record in records
        if record.metadata.get("position_size_pct") not in (None, "")
    ]
    avg_fill_ratio = round(mean(fill_ratios), 4) if fill_ratios else None
    score = round(_clamp(100 - mean(share_gap_values or [0]) * 1.5, 0, 100), 2)
    oversize_count = sum(1 for item in fill_ratios if item > 1.1)
    undersize_count = sum(1 for item in fill_ratios if item < 0.9)

    entry_accuracy = _entry_metrics(_strategy_rows("entry", records, outcomes, gaps)).get("accuracy") or 0.5
    base_position_size = mean(base_sizes) if base_sizes else 0.10
    if entry_accuracy < 0.45:
        position_size_pct = _clamp(base_position_size * 0.85, 0.03, 0.25)
    elif entry_accuracy > 0.60:
        position_size_pct = _clamp(base_position_size * 1.05, 0.03, 0.25)
    else:
        position_size_pct = _clamp(base_position_size, 0.03, 0.25)

    return {
        "avg_fill_ratio": avg_fill_ratio,
        "oversize_count": oversize_count,
        "undersize_count": undersize_count,
        "score": score,
        "position_size_pct": round(position_size_pct, 4),
    }


def _parameter_suggestions(
    records: list[DecisionRecord],
    outcomes: dict[str, dict[str, Any]],
    gaps: dict[str, dict[str, Any]],
) -> dict[str, float]:
    stop_losses = [
        abs(float(outcome["pnl_pct"])) / 100.0
        for record in records
        for outcome in [outcomes.get(record.decision_id, {})]
        if record.strategy_type == "stop_loss" and _safe_float(outcome.get("pnl_pct")) is not None and float(outcome["pnl_pct"]) < 0
    ]
    trailing_gains = [
        max(float(outcome["pnl_pct"]), 0.0) / 100.0
        for record in records
        for outcome in [outcomes.get(record.decision_id, {})]
        if record.strategy_type in {"trailing_stop", "profit_take"} and _safe_float(outcome.get("pnl_pct")) is not None
    ]
    trailing_slippages = [
        abs(float(gap["price_gap_pct"])) / 100.0
        for record in records
        for gap in [gaps.get(record.decision_id, {})]
        if record.strategy_type == "trailing_stop" and gap.get("price_gap_pct") is not None
    ]
    capital = _capital_management(records, outcomes, gaps)

    stop_loss_pct = _clamp(median(stop_losses) if stop_losses else 0.05, 0.02, 0.12)
    trail_activate_pct = _clamp((median(trailing_gains) * 0.5) if trailing_gains else 0.08, 0.03, 0.20)
    trail_drawdown_pct = _clamp(median(trailing_slippages) if trailing_slippages else 0.05, 0.02, 0.12)
    return {
        "stop_loss_pct": round(stop_loss_pct, 4),
        "trail_activate_pct": round(trail_activate_pct, 4),
        "trail_drawdown_pct": round(trail_drawdown_pct, 4),
        "position_size_pct": float(capital["position_size_pct"]),
    }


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


def _write_strategy_review(
    records: list[DecisionRecord],
    evaluation: dict[str, Any],
    conn: psycopg.Connection | None = None,
) -> list[str]:
    validation_ids: list[str] = []
    store = HindsightStore(conn=conn)
    seen: set[str] = set()
    for record in records:
        hindsight_id = record.metadata.get("hindsight_id")
        if not _is_uuid(hindsight_id) or str(hindsight_id) in seen:
            continue
        seen.add(str(hindsight_id))
        decision_id = record.metadata.get("hindsight_decision_id")
        if not _is_uuid(decision_id):
            decision_id = None
        try:
            validation_id = store.write_validation(
                hindsight_id=str(hindsight_id),
                decision_id=str(decision_id) if decision_id else None,
                validation_type="strategy_review",
                validator_role="system",
                tool_name="analysis.hindsight.strategy_evaluator",
                result_status="watch",
                metrics=evaluation,
            )
            validation_ids.append(validation_id)
            # Skip task creation if an active task already exists
            # (prevents cross-run duplicate insertion)
            if store.has_active_task(
                hindsight_id=str(hindsight_id),
                source_type="strategy_review",
            ):
                continue
            store.write_task(
                hindsight_id=str(hindsight_id),
                source_type="strategy_review",
                source_ref=validation_id,
                trigger_reason="参数建议需人工复核，不自动生效",
                assignee_role="zhangliang",
                command_hint=str(evaluation.get("parameter_suggestions", {})),
                acceptance_check="复核参数建议与回测/模拟交易结果是否一致",
            )
        except Exception:
            continue
    store.commit()
    return validation_ids


def evaluate_strategy_performance(
    records: list[DecisionRecord | dict[str, Any]],
    outcomes_list: list[dict[str, Any]],
    gaps_list: list[dict[str, Any]],
) -> dict[str, Any]:
    normalized_records = [
        record if isinstance(record, DecisionRecord) else DecisionRecord.from_dict(record)
        for record in records
    ]
    outcomes = {str(item.get("decision_id")): item for item in outcomes_list}
    gaps = {str(item.get("decision_id")): item for item in gaps_list}

    by_strategy_type = {
        "entry": _entry_metrics(_strategy_rows("entry", normalized_records, outcomes, gaps)),
        "stop_loss": _exit_metrics(_strategy_rows("stop_loss", normalized_records, outcomes, gaps)),
        "trailing_stop": _exit_metrics(_strategy_rows("trailing_stop", normalized_records, outcomes, gaps)),
        "profit_take": _profit_take_metrics(_strategy_rows("profit_take", normalized_records, outcomes, gaps)),
    }
    capital_management = _capital_management(normalized_records, outcomes, gaps)

    evaluation = {
        "by_strategy_type": by_strategy_type,
        "capital_management": capital_management,
        "parameter_suggestions": _parameter_suggestions(normalized_records, outcomes, gaps),
    }
    validation_ids = _write_strategy_review(normalized_records, evaluation)
    if validation_ids:
        evaluation["hindsight_validation_ids"] = validation_ids
    return evaluation
