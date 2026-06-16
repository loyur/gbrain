"""Hindsight validation layer public API."""

from skills.SupremeFormless.core.hindsight import HindsightStore, hindsight_connection
from skills.SupremeFormless.core.feedback import (
    DEFAULT_LOG_PATH,
    DecisionLogStore,
    DecisionRecord,
    load_decisions,
    query_decisions,
    upsert_decision,
)
from .gap_analyzer import analyze_gap, analyze_gaps, summarize_gaps
from .outcome_tracker import track_outcome, track_outcomes
from .report import generate_feedback_report, generate_hindsight_report
from .strategy_evaluator import evaluate_strategy_performance

__all__ = [
    "DEFAULT_LOG_PATH",
    "DecisionLogStore",
    "DecisionRecord",
    "HindsightStore",
    "hindsight_connection",
    "load_decisions",
    "query_decisions",
    "upsert_decision",
    "track_outcome",
    "track_outcomes",
    "analyze_gap",
    "analyze_gaps",
    "summarize_gaps",
    "evaluate_strategy_performance",
    "generate_feedback_report",
    "generate_hindsight_report",
]
