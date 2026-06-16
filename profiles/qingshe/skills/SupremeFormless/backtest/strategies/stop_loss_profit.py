# -*- coding: utf-8 -*-
"""止盈止损适配与参数扫描。"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from ..core.backtest_engine import BacktestEngine
from ..core.base_strategy import BacktestStrategy
from ..core.data_fetcher import BacktestDataFetcher


class StopLossProfitStrategy(BacktestStrategy):
    """把止损止盈逻辑适配到统一回测接口。"""

    def __init__(
        self,
        hard_stop_pct: float = 0.07,
        trail_activate_pct: float = 0.10,
        trail_drawdown_pct: float = 0.06,
    ) -> None:
        self.hard_stop_pct = hard_stop_pct
        self.trail_activate_pct = trail_activate_pct
        self.trail_drawdown_pct = trail_drawdown_pct
        self._real_strategy = None
        try:
            from skills.SupremeFormless.qmt.strategies.stop_loss_profit import StopLossProfitStrategy as RealStrategy

            self._real_strategy = RealStrategy(
                hard_stop_pct=hard_stop_pct,
                trail_activate_pct=trail_activate_pct,
                trail_drawdown_pct=trail_drawdown_pct,
            )
        except ImportError:
            self._real_strategy = None

    def get_name(self) -> str:
        return "StopLossProfitStrategy"

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        del trade_date
        positions = [
            {
                "ts_code": symbol,
                "shares": payload["shares"],
                "cost_price": payload["cost_basis"],
                "current_price": payload["last_price"],
                "peak_price": payload["highest_price"],
            }
            for symbol, payload in state["positions"].items()
        ]
        if self._real_strategy is not None:
            try:
                raw_signals = self._real_strategy.generate_sell_signals(positions)
                return [
                    {
                        "action": "sell",
                        "symbol": item.get("symbol") or item.get("ts_code"),
                        "shares": int(item.get("shares") or 0),
                        "reason": item.get("reason", "stop loss/profit"),
                    }
                    for item in raw_signals
                    if item.get("symbol") or item.get("ts_code")
                ]
            except Exception:
                pass

        signals = []
        for position in positions:
            symbol = position["ts_code"]
            shares = int(position["shares"])
            cost_price = float(position["cost_price"])
            current_price = float(position["current_price"])
            peak_price = float(position["peak_price"])
            if shares <= 0 or cost_price <= 0 or current_price <= 0:
                continue
            if current_price <= cost_price * (1 - self.hard_stop_pct):
                signals.append(
                    {
                        "action": "sell",
                        "symbol": symbol,
                        "shares": shares,
                        "reason": f"触发止损 {self.hard_stop_pct:.1%}",
                    }
                )
                continue
            if peak_price >= cost_price * (1 + self.trail_activate_pct):
                trail_stop = max(cost_price, peak_price * (1 - self.trail_drawdown_pct))
                if current_price <= trail_stop:
                    signals.append(
                        {
                            "action": "sell",
                            "symbol": symbol,
                            "shares": shares,
                            "reason": f"触发止盈，峰值回撤 {self.trail_drawdown_pct:.1%}",
                        }
                    )
        return signals


class _CompositeStrategy(BacktestStrategy):
    def __init__(self, *strategies: BacktestStrategy) -> None:
        self.strategies = strategies

    def get_name(self) -> str:
        return "+".join(item.get_name() for item in self.strategies)

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        signals: list[dict[str, Any]] = []
        for strategy in self.strategies:
            signals.extend(strategy.generate_signals(trade_date, state))
        return signals


def sweep_stop_loss_profit(
    data_fetcher: BacktestDataFetcher,
    entry_strategy: BacktestStrategy,
    parameter_sets: Iterable[dict[str, float]],
    initial_capital: float = 100000.0,
) -> list[dict[str, Any]]:
    """比较不同止盈止损参数。"""

    results = []
    for params in parameter_sets:
        stop_strategy = StopLossProfitStrategy(**params)
        engine = BacktestEngine(
            strategy=_CompositeStrategy(entry_strategy, stop_strategy),
            data_fetcher=data_fetcher,
            initial_capital=initial_capital,
        )
        result = engine.run()
        results.append(
            {
                "params": dict(params),
                "strategy_name": result.strategy_name,
                "final_value": result.final_value,
                "total_return": result.total_return,
                "max_drawdown": result.max_drawdown,
                "win_rate": result.win_rate,
                "trade_count": result.trade_count,
            }
        )
    return results
