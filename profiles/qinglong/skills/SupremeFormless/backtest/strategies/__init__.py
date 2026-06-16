# -*- coding: utf-8 -*-
"""内置回测策略。"""

from .buy_strategy import BuyStrategyAdapter
from .capital_management import CapitalManagementStrategy, compare_capital_management
from .fixed_stop_only import FixedStopLossOnlyStrategy
from .ma_stop_loss_profit import MAStopLossProfitStrategy
from .score_validate import InMemoryScoreProvider, ScoreValidateStrategy
from .stop_loss_profit import StopLossProfitStrategy, sweep_stop_loss_profit
from .xingxuan_validate import XingxuanValidateStrategy

__all__ = [
    "BuyStrategyAdapter",
    "CapitalManagementStrategy",
    "FixedStopLossOnlyStrategy",
    "InMemoryScoreProvider",
    "MAStopLossProfitStrategy",
    "ScoreValidateStrategy",
    "StopLossProfitStrategy",
    "XingxuanValidateStrategy",
    "compare_capital_management",
    "sweep_stop_loss_profit",
]
