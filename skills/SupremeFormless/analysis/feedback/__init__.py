"""[DEPRECATED] Use skills.SupremeFormless.analysis.hindsight instead.

This module is retained for backward compatibility only.
All functionality has been merged into analysis.hindsight.
"""

from skills.SupremeFormless.analysis.hindsight import (  # re-export from unified module
    DEFAULT_LOG_PATH,
    DecisionLogStore,
    DecisionRecord,
    HindsightStore,
    analyze_gap,
    analyze_gaps,
    evaluate_strategy_performance,
    generate_feedback_report,
    generate_hindsight_report,
    hindsight_connection,
    load_decisions,
    query_decisions,
    summarize_gaps,
    track_outcome,
    track_outcomes,
    upsert_decision,
)

__all__ = [
    "DEFAULT_LOG_PATH",
    "DecisionLogStore",
    "DecisionRecord",
    "HindsightStore",
    "analyze_gap",
    "analyze_gaps",
    "evaluate_strategy_performance",
    "generate_feedback_report",
    "generate_hindsight_report",
    "hindsight_connection",
    "load_decisions",
    "query_decisions",
    "summarize_gaps",
    "track_outcome",
    "track_outcomes",
    "upsert_decision",
]
