"""Score actionability helpers for pool movement decisions."""

from __future__ import annotations

from typing import Any


def is_score_result_actionable(result: Any) -> tuple[bool, str | None]:
    def _score_value(name: str, default: float = 50.0) -> float:
        value = getattr(result, name, default)
        if value is None:
            return default
        return float(value)

    if getattr(result, "error", None):
        return False, "score_error"
    if bool(getattr(result, "used_tushare_fallback", False)):
        return False, "tushare_fallback"

    dimension_values = [
        _score_value("tech_score"),
        _score_value("news_score"),
        _score_value("data_score"),
        _score_value("fund_score"),
        _score_value("total_score"),
    ]
    all_neutral = all(abs(value - 50.0) < 0.0001 for value in dimension_values)
    trend_invalid = not bool(getattr(result, "trending_is_valid", False))
    trend_zero = abs(_score_value("trending_score", 0.0)) < 0.0001
    pnl_neutral = abs(_score_value("pnl_score") - 50.0) < 0.0001

    if all_neutral and (trend_invalid or trend_zero) and pnl_neutral:
        return False, "neutral_default_score"

    return True, None
