# -*- coding: utf-8 -*-
"""回测核心组件。"""

from .backtest_engine import BacktestEngine, BacktestResult, TradeRecord
from .base_strategy import BacktestStrategy
from .data_fetcher import BacktestDataFetcher, create_demo_price_data
from .report_generator import ReportGenerator

__all__ = [
    "BacktestDataFetcher",
    "BacktestEngine",
    "BacktestResult",
    "BacktestStrategy",
    "ReportGenerator",
    "TradeRecord",
    "create_demo_price_data",
]
