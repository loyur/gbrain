# -*- coding: utf-8 -*-
"""最小可运行回测引擎。"""

from __future__ import annotations

from math import floor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from .base_strategy import BacktestStrategy
from .data_fetcher import BacktestDataFetcher


Observer = Callable[[str, dict[str, Any]], None]


@dataclass
class TradeRecord:
    trade_date: str
    action: str
    symbol: str
    price: float
    shares: int
    amount: float
    fee: float
    cash_after: float
    reason: str = ""
    pnl: float | None = None


@dataclass
class BacktestResult:
    strategy_name: str
    start_date: str
    end_date: str
    initial_capital: float
    final_value: float
    total_return: float
    annualized_return: float
    max_drawdown: float
    win_rate: float
    trade_count: int
    net_value_curve: list[dict[str, float | str]]
    trade_records: list[TradeRecord]
    metrics: dict[str, Any] = field(default_factory=dict)
    run_card: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_name": self.strategy_name,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "initial_capital": self.initial_capital,
            "final_value": self.final_value,
            "total_return": self.total_return,
            "annualized_return": self.annualized_return,
            "max_drawdown": self.max_drawdown,
            "win_rate": self.win_rate,
            "trade_count": self.trade_count,
            "net_value_curve": list(self.net_value_curve),
            "trade_records": [asdict(item) for item in self.trade_records],
            "metrics": dict(self.metrics),
            "run_card": dict(self.run_card) if self.run_card else None,
        }


class BacktestEngine:
    """按交易日迭代的轻量回测引擎。"""

    def __init__(
        self,
        strategy: BacktestStrategy,
        data_fetcher: BacktestDataFetcher,
        initial_capital: float = 100000.0,
        fee_rate: float = 0.0003,
        lot_size: int = 1,
    ) -> None:
        self.strategy = strategy
        self.data_fetcher = data_fetcher
        self.initial_capital = float(initial_capital)
        self.fee_rate = float(fee_rate)
        self.lot_size = max(int(lot_size), 1)
        self.observers: list[Observer] = []

    def add_observer(self, observer: Observer) -> None:
        self.observers.append(observer)

    def _notify(self, event: str, payload: dict[str, Any]) -> None:
        for observer in self.observers:
            observer(event, payload)

    def run(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        run_dir: str | Path | None = None,
        persist_run_card: bool = True,
        enable_validation: bool = False,
        validation_config: Mapping[str, Any] | None = None,
    ) -> BacktestResult:
        trading_dates = self.data_fetcher.get_trading_dates(start_date=start_date, end_date=end_date)
        if not trading_dates:
            raise ValueError("no trading dates available for backtest")

        cash = self.initial_capital
        positions: dict[str, dict[str, Any]] = {}
        trade_records: list[TradeRecord] = []
        net_value_curve: list[dict[str, float | str]] = []
        equity_peak = self.initial_capital
        max_drawdown = 0.0
        closed_pnls: list[float] = []

        for trade_date in trading_dates:
            prices = self.data_fetcher.get_market_snapshot(trade_date)
            portfolio_value = cash
            positions_view: dict[str, dict[str, Any]] = {}

            for symbol, position in positions.items():
                last_price = self.data_fetcher.get_latest_price(symbol, trade_date) or position["last_price"]
                position["last_price"] = last_price
                position["highest_price"] = max(position["highest_price"], last_price)
                market_value = position["shares"] * last_price
                portfolio_value += market_value
                positions_view[symbol] = {
                    "symbol": symbol,
                    "shares": position["shares"],
                    "cost_basis": position["cost_basis"],
                    "entry_date": position["entry_date"],
                    "last_price": last_price,
                    "highest_price": position["highest_price"],
                    "market_value": market_value,
                }

            state = {
                "cash": cash,
                "initial_capital": self.initial_capital,
                "portfolio_value": portfolio_value,
                "positions": positions_view,
                "prices": prices,
                "trade_records": list(trade_records),
                "data_fetcher": self.data_fetcher,
                "engine": self,
            }
            self._notify("before_signals", {"trade_date": trade_date, "state": state})
            signals = self.strategy.generate_signals(trade_date, state) or []

            sell_signals = [item for item in signals if item.get("action") == "sell"]
            buy_signals = [item for item in signals if item.get("action") == "buy"]

            for signal in sell_signals:
                symbol = signal.get("symbol") or signal.get("ts_code")
                if not symbol or symbol not in positions:
                    continue
                position = positions[symbol]
                price = self.data_fetcher.get_price(symbol, trade_date)
                if price is None:
                    continue
                available_shares = int(position["shares"])
                requested = int(signal.get("shares") or available_shares)
                shares = min(available_shares, requested)
                if shares <= 0:
                    continue
                gross_amount = shares * price
                fee = gross_amount * self.fee_rate
                cash += gross_amount - fee
                pnl = gross_amount - fee - position["cost_basis"] * shares
                closed_pnls.append(pnl)
                trade_records.append(
                    TradeRecord(
                        trade_date=trade_date,
                        action="sell",
                        symbol=symbol,
                        price=price,
                        shares=shares,
                        amount=gross_amount,
                        fee=fee,
                        cash_after=cash,
                        reason=str(signal.get("reason", "")),
                        pnl=pnl,
                    )
                )
                remaining = available_shares - shares
                if remaining <= 0:
                    positions.pop(symbol, None)
                else:
                    position["shares"] = remaining
                self._notify("after_trade", {"trade_date": trade_date, "trade": trade_records[-1]})

            for signal in buy_signals:
                symbol = signal.get("symbol") or signal.get("ts_code")
                if not symbol:
                    continue
                price = self.data_fetcher.get_price(symbol, trade_date)
                if price is None or price <= 0:
                    continue
                requested_shares = int(signal.get("shares") or 0)
                if requested_shares <= 0:
                    target_value = float(
                        signal.get("target_value")
                        or signal.get("amount")
                        or signal.get("allocation_pct", 0.0) * cash
                    )
                    if target_value <= 0:
                        continue
                    requested_shares = floor(target_value / (price * (1 + self.fee_rate)) / self.lot_size) * self.lot_size
                requested_shares = max(requested_shares, 0)
                if requested_shares <= 0:
                    continue
                cost = requested_shares * price
                fee = cost * self.fee_rate
                total_cost = cost + fee
                if total_cost > cash:
                    affordable = floor(cash / (price * (1 + self.fee_rate)) / self.lot_size) * self.lot_size
                    requested_shares = max(affordable, 0)
                    cost = requested_shares * price
                    fee = cost * self.fee_rate
                    total_cost = cost + fee
                if requested_shares <= 0 or total_cost > cash:
                    continue

                cash -= total_cost
                position = positions.get(symbol)
                if position is None:
                    positions[symbol] = {
                        "shares": requested_shares,
                        "cost_basis": total_cost / requested_shares,
                        "entry_date": trade_date,
                        "last_price": price,
                        "highest_price": price,
                    }
                else:
                    existing_cost = position["cost_basis"] * position["shares"]
                    new_total_shares = position["shares"] + requested_shares
                    position["cost_basis"] = (existing_cost + total_cost) / new_total_shares
                    position["shares"] = new_total_shares
                    position["last_price"] = price
                    position["highest_price"] = max(position["highest_price"], price)
                trade_records.append(
                    TradeRecord(
                        trade_date=trade_date,
                        action="buy",
                        symbol=symbol,
                        price=price,
                        shares=requested_shares,
                        amount=cost,
                        fee=fee,
                        cash_after=cash,
                        reason=str(signal.get("reason", "")),
                    )
                )
                self._notify("after_trade", {"trade_date": trade_date, "trade": trade_records[-1]})

            end_value = cash
            for symbol, position in positions.items():
                latest_price = self.data_fetcher.get_latest_price(symbol, trade_date) or position["last_price"]
                position["last_price"] = latest_price
                position["highest_price"] = max(position["highest_price"], latest_price)
                end_value += position["shares"] * latest_price

            equity_peak = max(equity_peak, end_value)
            drawdown = (end_value / equity_peak - 1.0) if equity_peak else 0.0
            max_drawdown = min(max_drawdown, drawdown)
            net_value_curve.append(
                {
                    "trade_date": trade_date,
                    "net_value": round(end_value, 4),
                    "cash": round(cash, 4),
                }
            )
            self._notify("end_of_day", {"trade_date": trade_date, "portfolio_value": end_value})

        final_value = float(net_value_curve[-1]["net_value"])
        total_return = final_value / self.initial_capital - 1.0 if self.initial_capital else 0.0
        day_count = max(len(trading_dates) - 1, 1)
        annualized_return = (1 + total_return) ** (252 / day_count) - 1 if total_return > -1 else -1.0
        win_rate = sum(1 for pnl in closed_pnls if pnl > 0) / len(closed_pnls) if closed_pnls else 0.0
        returns = _returns_from_curve(net_value_curve)
        result_sharpe = _annualized_sharpe(returns)
        result_calmar = total_return / abs(max_drawdown) if max_drawdown < 0 else 0.0

        metrics = {
            "ending_cash": round(cash, 4),
            "open_positions": len(positions),
            "closed_trade_count": len(closed_pnls),
            "winning_trade_count": sum(1 for pnl in closed_pnls if pnl > 0),
            "sharpe": result_sharpe,
            "calmar": result_calmar,
        }
        result = BacktestResult(
            strategy_name=self.strategy.get_name(),
            start_date=trading_dates[0],
            end_date=trading_dates[-1],
            initial_capital=self.initial_capital,
            final_value=final_value,
            total_return=total_return,
            annualized_return=annualized_return,
            max_drawdown=max_drawdown,
            win_rate=win_rate,
            trade_count=len(trade_records),
            net_value_curve=net_value_curve,
            trade_records=trade_records,
            metrics=metrics,
        )

        if enable_validation:
            try:
                from skills.SupremeFormless.analysis.backtest import run_validation

                result.metrics["validation"] = run_validation(
                    result,
                    monte_carlo=(validation_config or {}).get("monte_carlo", True),
                    bootstrap=(validation_config or {}).get("bootstrap", True),
                    walk_forward=(validation_config or {}).get("walk_forward", True),
                )
            except Exception as exc:  # pragma: no cover - defensive path
                result.metrics["validation_error"] = str(exc)

        if persist_run_card:
            try:
                from skills.SupremeFormless.analysis.backtest import create_run_card

                result.run_card = create_run_card(
                    result=result,
                    config=_build_run_config(
                        trading_dates[0],
                        trading_dates[-1],
                        strategy_name=self.strategy.get_name(),
                        strategy_object=self.strategy,
                        initial_capital=self.initial_capital,
                        fee_rate=self.fee_rate,
                        lot_size=self.lot_size,
                        validation=result.metrics.get("validation"),
                        user_config=validation_config,
                        run_dir=run_dir,
                    ),
                    strategy=self.strategy,
                    run_dir=Path(run_dir) if run_dir else None,
                )
            except Exception as exc:  # pragma: no cover - defensive path
                result.metrics["run_card_error"] = str(exc)
        return result


def _returns_from_curve(net_value_curve: list[dict[str, float | str]]) -> list[float]:
    values = [_as_float(item.get("net_value", 0)) for item in net_value_curve]
    if len(values) < 2:
        return []
    returns = []
    for index in range(1, len(values)):
        prev = values[index - 1]
        cur = values[index]
        if prev == 0:
            returns.append(0.0)
        else:
            returns.append((cur - prev) / prev)
    return returns


def _annualized_sharpe(returns: list[float], bars_per_year: int = 252) -> float:
    if len(returns) < 2:
        return 0.0
    if not returns:
        return 0.0
    mean_return = sum(returns) / len(returns)
    variance = sum((item - mean_return) ** 2 for item in returns) / len(returns)
    std = variance ** 0.5
    if std <= 0:
        return 0.0
    return mean_return / std * (bars_per_year ** 0.5)


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _build_run_config(
    start_date: str,
    end_date: str,
    *,
    strategy_name: str,
    strategy_object: Any,
    initial_capital: float,
    fee_rate: float,
    lot_size: int,
    validation: Any,
    user_config: Mapping[str, Any] | None,
    run_dir: str | Path | None = None,
) -> dict[str, Any]:
    strategy_snapshot = {}
    if hasattr(strategy_object, "__dict__"):
        strategy_snapshot = {
            key: value for key, value in strategy_object.__dict__.items() if not key.startswith("_")
        }
    config: dict[str, Any] = {
        "start_date": start_date,
        "end_date": end_date,
        "strategy_name": strategy_name,
        "strategy_class": f"{strategy_object.__class__.__module__}.{strategy_object.__class__.__qualname__}",
        "initial_capital": initial_capital,
        "fee_rate": fee_rate,
        "lot_size": lot_size,
        "run_dir": str(run_dir) if run_dir else None,
        "strategy_config": strategy_snapshot,
        "validation": validation,
        "validation_enabled": bool(user_config is not None or validation is not None),
        "validation_config": dict(user_config or {}),
    }
    return config
