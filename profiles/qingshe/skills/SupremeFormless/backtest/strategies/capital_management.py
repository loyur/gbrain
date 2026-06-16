# -*- coding: utf-8 -*-
"""资金管理适配与参数比较。"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from ..core.backtest_engine import BacktestEngine
from ..core.base_strategy import BacktestStrategy
from ..core.data_fetcher import BacktestDataFetcher


class CapitalManagementStrategy(BacktestStrategy):
    """按市场环境和单股上限控制买入规模。"""

    def __init__(
        self,
        candidate_provider: Callable[[str, dict[str, Any]], list[dict[str, Any]]] | None = None,
        market_environment_provider: Callable[[str, dict[str, Any]], str] | None = None,
        env_position_factors: dict[str, float] | None = None,
        single_position_limit: float = 0.2,
        max_holdings: int = 999,  # 满仓操作，不做持仓数量限制（主公指令 2026-04-21）
    ) -> None:
        self.candidate_provider = candidate_provider or self._default_candidates
        self.market_environment_provider = market_environment_provider or self._default_environment
        self.env_position_factors = env_position_factors or {"strong": 1.0, "neutral": 0.6, "weak": 0.0}
        self.single_position_limit = single_position_limit
        self.max_holdings = max_holdings
        self._real_strategy = None
        try:
            from skills.SupremeFormless.qmt.strategies.capital_management import CapitalManagement

            self._real_strategy = CapitalManagement(
                max_single_pct=single_position_limit,
                max_holdings=max_holdings,
            )
        except ImportError:
            self._real_strategy = None

    def get_name(self) -> str:
        return "CapitalManagementStrategy"

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        candidates = self.candidate_provider(trade_date, state) or []
        if not candidates:
            return []
        market_environment = self.market_environment_provider(trade_date, state)
        positions = state["positions"]
        if len(positions) >= self.max_holdings:
            return []

        base_buy_signals = [
            {
                "symbol": item.get("symbol") or item.get("ts_code"),
                "price": item.get("price") or state["data_fetcher"].get_price(item.get("symbol") or item.get("ts_code"), trade_date),
                "priority": item.get("priority", 50),
                "reason": item.get("reason", "capital allocation"),
            }
            for item in candidates
            if (item.get("symbol") or item.get("ts_code")) not in positions
        ]
        base_buy_signals = [item for item in base_buy_signals if item["symbol"] and item["price"]]
        if not base_buy_signals:
            return []

        available_cash = float(state["cash"])
        total_asset = float(state["portfolio_value"])
        if self._real_strategy is not None:
            try:
                sized = self._real_strategy.calculate_position_sizes(
                    buy_signals=base_buy_signals,
                    available_cash=available_cash,
                    current_positions=[
                        {
                            "ts_code": symbol,
                            "shares": payload["shares"],
                            "current_price": payload["last_price"],
                        }
                        for symbol, payload in positions.items()
                    ],
                    account_state={
                        "total_asset": total_asset,
                        "cash": available_cash,
                        "positions_value": total_asset - available_cash,
                        "holding_count": len(positions),
                    },
                    market_environment=market_environment,
                )
                return [
                    {
                        "action": "buy",
                        "symbol": item.get("symbol") or item.get("ts_code"),
                        "shares": int(item.get("shares") or 0),
                        "target_value": float(item.get("cost") or 0.0),
                        "reason": item.get("reason", "capital management"),
                    }
                    for item in sized
                    if item.get("symbol") or item.get("ts_code")
                ]
            except Exception:
                pass

        env_factor = float(self.env_position_factors.get(market_environment, 0.0))
        if env_factor <= 0:
            return []
        remaining_slots = max(self.max_holdings - len(positions), 0)
        allocation = total_asset * self.single_position_limit * env_factor
        signals = []
        for item in sorted(base_buy_signals, key=lambda payload: payload["priority"])[:remaining_slots]:
            signals.append(
                {
                    "action": "buy",
                    "symbol": item["symbol"],
                    "target_value": min(allocation, available_cash / max(remaining_slots, 1)),
                    "reason": f"env={market_environment}, factor={env_factor:.2f}",
                }
            )
        return signals

    @staticmethod
    def _default_candidates(trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        candidates = []
        for symbol, row in state["prices"].items():
            close_price = float(row.get("close", 0.0))
            open_price = float(row.get("open", close_price))
            candidates.append(
                {
                    "symbol": symbol,
                    "price": close_price,
                    "priority": 100 - int(((close_price / open_price) if open_price else 1.0) * 10),
                    "reason": f"default candidate on {trade_date}",
                }
            )
        return candidates

    def _default_environment(self, trade_date: str, state: dict[str, Any]) -> str:
        del trade_date
        prices = state["prices"]
        if not prices:
            return "weak"
        positive = 0
        for row in prices.values():
            open_price = float(row.get("open", row.get("close", 0.0)))
            close_price = float(row.get("close", 0.0))
            if close_price >= open_price:
                positive += 1
        ratio = positive / len(prices)
        if ratio >= 0.67:
            return "strong"
        if ratio >= 0.34:
            return "neutral"
        return "weak"


def compare_capital_management(
    data_fetcher: BacktestDataFetcher,
    parameter_sets: Iterable[dict[str, Any]],
    initial_capital: float = 100000.0,
) -> list[dict[str, Any]]:
    """比较不同仓位系数和单股上限。"""

    results = []
    for params in parameter_sets:
        strategy = CapitalManagementStrategy(
            env_position_factors=params.get("env_position_factors"),
            single_position_limit=float(params.get("single_position_limit", 0.2)),
            max_holdings=int(params.get("max_holdings", 999)),
        )
        engine = BacktestEngine(
            strategy=strategy,
            data_fetcher=data_fetcher,
            initial_capital=initial_capital,
        )
        result = engine.run()
        results.append(
            {
                "params": dict(params),
                "final_value": result.final_value,
                "total_return": result.total_return,
                "annualized_return": result.annualized_return,
                "max_drawdown": result.max_drawdown,
                "trade_count": result.trade_count,
            }
        )
    return results
