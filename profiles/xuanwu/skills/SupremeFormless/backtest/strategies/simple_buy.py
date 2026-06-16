# -*- coding: utf-8 -*-
"""简单买入策略：在回测起始日买入全部标的并持有。"""

from __future__ import annotations

from typing import Any

from ..core.base_strategy import BacktestStrategy


class SimpleBuyAndHoldStrategy(BacktestStrategy):
    """指定标的在起始日等权买入并持有，供止盈止损策略叠加测试。"""

    def __init__(self, symbols: list[str], allocation_pct: float = 1.0 / 6.0) -> None:
        self.symbols = list(symbols)
        self.allocation_pct = allocation_pct
        self._bought = False

    def get_name(self) -> str:
        return "SimpleBuyAndHold"

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        if self._bought:
            return []
        signals = []
        for symbol in self.symbols:
            signals.append({
                "action": "buy",
                "symbol": symbol,
                "allocation_pct": self.allocation_pct,
                "reason": "初始建仓",
            })
        self._bought = True
        return signals
