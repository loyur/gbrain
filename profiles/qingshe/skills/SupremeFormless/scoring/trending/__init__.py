"""sf.trending 短线趋势评分模块。"""

from .trend_signals import TrendSignal, batch_generate_signals, generate_signal
from .trending_scheduler import run
from .trending_score import (
    TrendInput,
    TrendScoreResult,
    compute_trend_score,
    score_single_stock,
    score_stock_pool,
    top_candidates,
)

__all__ = [
    "TrendInput",
    "TrendScoreResult",
    "TrendSignal",
    "compute_trend_score",
    "score_single_stock",
    "score_stock_pool",
    "top_candidates",
    "generate_signal",
    "batch_generate_signals",
    "run",
]
