"""回望摘要报告生成。"""

from __future__ import annotations

from datetime import date
from typing import Any

from skills.SupremeFormless.core.feedback import DEFAULT_LOG_PATH, DecisionRecord, load_decisions
from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score
from .gap_analyzer import analyze_gaps
from .outcome_tracker import track_outcomes
from .strategy_evaluator import evaluate_strategy_performance


def _avg_pnl_vs_expected(gap_summary: dict[str, Any]) -> float:
    value = gap_summary.get("avg_pnl_gap")
    if value is None:
        value = gap_summary.get("avg_pnl_gap_pct") or 0.0
    return round(float(value), 4)


import logging

def _build_pnl_context(records: list[DecisionRecord]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    contexts: list[dict[str, Any]] = []
    for record in records:
        if record.ts_code in seen:
            continue
        seen.add(record.ts_code)
        try:
            score, level, detail = calc_pnl_score(record.ts_code)
        except Exception as exc:
            logging.getLogger("feedback_report").error("calc_pnl_score 失败 %s: %s", record.ts_code, exc, exc_info=True)
            score, level, detail = None, None, {}
        contexts.append(
            {
                "ts_code": record.ts_code,
                "score": score,
                "level": level,
                "operable": detail.get("operable") if isinstance(detail, dict) else None,
            }
        )
    return contexts


def _build_key_insights(
    evaluation: dict[str, Any],
    gap_summary: dict[str, Any],
    pnl_context: list[dict[str, Any]],
) -> list[str]:
    insights: list[str] = []
    entry_accuracy = evaluation["by_strategy_type"]["entry"].get("accuracy")
    if entry_accuracy is not None:
        insights.append(f"入场策略命中率 {entry_accuracy:.1%}，可优先复盘低命中样本。")

    stop_loss = evaluation["by_strategy_type"]["stop_loss"]
    if stop_loss.get("missed", 0) > 0:
        insights.append(f"止损策略存在 {stop_loss['missed']} 次 missed，需检查触发与执行链路。")

    avg_price_gap_pct = gap_summary.get("avg_price_gap_pct")
    if avg_price_gap_pct is not None:
        insights.append(f"平均价格偏差 {avg_price_gap_pct:.2f}% ，应优化挂单与执行时点。")

    weak = [item["ts_code"] for item in pnl_context if item.get("score") is not None and float(item["score"]) < 30]
    if weak:
        insights.append(f"{', '.join(weak[:3])} 当前 PnL Score 偏弱，建议降低优先级或收紧仓位。")

    return insights[:3]


def generate_feedback_report(
    records: list[DecisionRecord | dict[str, Any]] | None = None,
    *,
    as_of_date: str | None = None,
    log_path=DEFAULT_LOG_PATH,
) -> dict[str, Any]:
    normalized_records = [
        record if isinstance(record, DecisionRecord) else DecisionRecord.from_dict(record)
        for record in (records if records is not None else load_decisions(log_path))
    ]
    outcomes = track_outcomes(normalized_records, as_of_date=as_of_date)
    gaps_payload = analyze_gaps(normalized_records, outcomes)
    evaluation = evaluate_strategy_performance(normalized_records, outcomes, gaps_payload["items"])
    pnl_context = _build_pnl_context(normalized_records)

    report = {
        "report_date": as_of_date or date.today().isoformat(),
        "total_decisions": len(normalized_records),
        "by_strategy_type": evaluation["by_strategy_type"],
        "avg_pnl_vs_expected": _avg_pnl_vs_expected(gaps_payload["summary"]),
        "parameter_suggestions": evaluation["parameter_suggestions"],
        "key_insights": _build_key_insights(evaluation, gaps_payload["summary"], pnl_context),
        "capital_management": evaluation["capital_management"],
        "gap_summary": gaps_payload["summary"],
        "pnl_context": pnl_context,
    }
    return report


def generate_hindsight_report(
    records: list[DecisionRecord | dict[str, Any]] | None = None,
    *,
    as_of_date: str | None = None,
    log_path=DEFAULT_LOG_PATH,
) -> dict[str, Any]:
    return generate_feedback_report(records=records, as_of_date=as_of_date, log_path=log_path)
