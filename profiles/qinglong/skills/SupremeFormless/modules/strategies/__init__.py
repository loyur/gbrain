"""
SupremeFormless 三大策略模块

- BuyStrategy: 买入策略 — 决定买什么、买多少（含市场环境判断 + 学习报告方向）
- CapitalManagement: 资金管理策略 — 决定仓位分配（多层风险管理 + ATR 可选）
- StopLossProfitStrategy: 止盈止损策略 — 决定何时卖出（白起中线参数 + ATR 可选）

所有策略模块为纯计算模块，不直接操作 DB 或 QMT。

实盘中线参数（依 trading_rules.py）：
  HARD_STOP_PCT = 0.05   # 固定止损 5%
  TRAIL_ACTIVATE_PCT = 0.08  # 追踪激活 8%
  TRAIL_DRAWDOWN_PCT = 0.03  # 峰值回撤 3%
"""

from .buy_strategy import BuyStrategy
from .capital_management import CapitalManagement
from .stop_loss_profit import (
    StopLossProfitStrategy,
    calc_atr_position_size,
    calc_atr_stop,
)

__all__ = [
    "BuyStrategy",
    "CapitalManagement",
    "StopLossProfitStrategy",
    "calc_atr_position_size",
    "calc_atr_stop",
]
