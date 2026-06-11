# -*- coding: utf-8 -*-
"""SupremeFormless backtest package."""

from skills.SupremeFormless.backtest.core.backtest_engine import BacktestEngine, BacktestResult
from skills.SupremeFormless.backtest.core.base_strategy import BacktestStrategy
from skills.SupremeFormless.backtest.reports.markdown_report import generate_markdown_report
from skills.SupremeFormless.backtest.strategies.score_validate import ScoreValidateStrategy

__all__ = [
    "BacktestEngine",
    "BacktestResult",
    "BacktestStrategy",
    "ScoreValidateStrategy",
    "generate_markdown_report",
]
