# -*- coding: utf-8 -*-
"""纯固定止损基准策略（仅P1）。"""

from __future__ import annotations

from typing import Any

from ..core.base_strategy import BacktestStrategy


class FixedStopLossOnlyStrategy(BacktestStrategy):
    """仅固定止损-5%，无其他止盈止损规则，作为基准对比。"""

    def __init__(self, hard_stop_pct: float = 0.05) -> None:
        self.hard_stop_pct = hard_stop_pct

    def get_name(self) -> str:
        return "FixedStopLossOnly"

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        signals = []
        for symbol, payload in state.get("positions", {}).items():
            shares = int(payload["shares"])
            cost_basis = float(payload["cost_basis"])
            last_price = float(payload["last_price"])

            if shares <= 0 or cost_basis <= 0 or last_price <= 0:
                continue

            if last_price <= cost_basis * (1 - self.hard_stop_pct):
                signals.append({
                    "action": "sell",
                    "symbol": symbol,
                    "shares": shares,
                    "reason": f"固定止损 -{self.hard_stop_pct:.0%}",
                })

        return signals
