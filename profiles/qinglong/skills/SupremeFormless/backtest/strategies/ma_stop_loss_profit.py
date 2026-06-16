# -*- coding: utf-8 -*-
"""均线止盈止损策略（P1~P5）。"""

from __future__ import annotations

from typing import Any

import numpy as np

from ..core.base_strategy import BacktestStrategy


class MAStopLossProfitStrategy(BacktestStrategy):
    """
    均线止盈止损策略
    P1: 固定止损 -5%（最高优先级）
    P2: MA60跌破止损
    P3: BIAS(20) ≥ 15% → 减仓50%
    P4: 追踪止盈：浮盈≥5%后回撤-6%
    P5: MA20跌破止损（收盘价跌破MA20且持续1日确认→次日卖出）
    """

    def __init__(
        self,
        hard_stop_pct: float = 0.05,
        trail_activate_pct: float = 0.05,
        trail_drawdown_pct: float = 0.06,
        bias_threshold: float = 0.15,
        bias_period: int = 20,
        ma20_period: int = 20,
        ma60_period: int = 60,
    ) -> None:
        self.hard_stop_pct = hard_stop_pct
        self.trail_activate_pct = trail_activate_pct
        self.trail_drawdown_pct = trail_drawdown_pct
        self.bias_threshold = bias_threshold
        self.bias_period = bias_period
        self.ma20_period = ma20_period
        self.ma60_period = ma60_period

    def get_name(self) -> str:
        return "MAStopLossProfitStrategy"

    def _calc_ma(self, closes: list[float], period: int) -> float | None:
        if len(closes) < period:
            return None
        return sum(closes[-period:]) / period

    def _calc_bias(self, close: float, ma: float) -> float | None:
        if ma is None or ma == 0:
            return None
        return (close - ma) / ma

    def _get_hist_closes(self, symbol: str, trade_date: str, data_fetcher, period: int) -> list[float]:
        """获取 symbol 到 trade_date 为止的复权收盘价序列（含当日）。"""
        trading_dates = data_fetcher.get_trading_dates()
        closes = []
        for td in trading_dates:
            if td > trade_date:
                break
            price = data_fetcher.get_price(symbol, td, field="close")
            if price is not None:
                closes.append(price)
        return closes

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        signals: list[dict[str, Any]] = []
        data_fetcher = state.get("data_fetcher")
        positions = state.get("positions", {})

        for symbol, payload in positions.items():
            shares = int(payload["shares"])
            cost_basis = float(payload["cost_basis"])
            last_price = float(payload["last_price"])
            highest_price = float(payload["highest_price"])

            if shares <= 0 or cost_basis <= 0 or last_price <= 0:
                continue

            hist = self._get_hist_closes(symbol, trade_date, data_fetcher, max(self.ma60_period, self.bias_period))

            # P1: 固定止损 -5%（最高优先级）
            if last_price <= cost_basis * (1 - self.hard_stop_pct):
                signals.append({
                    "action": "sell",
                    "symbol": symbol,
                    "shares": shares,
                    "reason": f"P1固定止损 -{self.hard_stop_pct:.0%}",
                })
                continue

            # P4: 追踪止盈（浮盈≥5%后回撤-6%）
            if highest_price >= cost_basis * (1 + self.trail_activate_pct):
                trail_stop = max(cost_basis, highest_price * (1 - self.trail_drawdown_pct))
                if last_price <= trail_stop:
                    signals.append({
                        "action": "sell",
                        "symbol": symbol,
                        "shares": shares,
                        "reason": f"P4追踪止盈 回撤-{self.trail_drawdown_pct:.0%}",
                    })
                    continue

            # P3: 乖离率止盈 BIAS(20) ≥ 15% → 减仓50%
            if len(hist) >= self.bias_period:
                ma20 = self._calc_ma(hist, self.bias_period)
                bias = self._calc_bias(last_price, ma20)
                if bias is not None and bias >= self.bias_threshold:
                    sell_shares = max(1, shares // 2)
                    signals.append({
                        "action": "sell",
                        "symbol": symbol,
                        "shares": sell_shares,
                        "reason": f"P3乖离率止盈 BIAS={bias:.2%}",
                    })
                    # 不 continue，P3 只减仓，不阻止后续 P2/P5 止损
                    # 但减仓后 shares 已变，这里需要重新考虑逻辑
                    # 简化处理：P3 减仓后继续检查 P2/P5（对剩余仓位）
                    shares = shares - sell_shares
                    if shares <= 0:
                        continue

            # P2: MA60跌破止损 → 次日卖出（在当天收盘后判断，次日执行）
            if len(hist) >= self.ma60_period:
                ma60 = self._calc_ma(hist, self.ma60_period)
                if ma60 is not None and last_price < ma60:
                    signals.append({
                        "action": "sell",
                        "symbol": symbol,
                        "shares": shares,
                        "reason": "P2 MA60跌破止损",
                    })
                    continue

            # P5: MA20跌破止损（收盘价跌破MA20且持续1日确认→次日卖出）
            # "持续1日确认" = 昨日跌破MA20且今日仍跌破MA20
            if len(hist) >= self.ma20_period + 1:
                ma20_today = self._calc_ma(hist, self.ma20_period)
                ma20_yesterday = self._calc_ma(hist[:-1], self.ma20_period)
                if ma20_today is not None and ma20_yesterday is not None:
                    prev_close = hist[-2]
                    if prev_close < ma20_yesterday and last_price < ma20_today:
                        signals.append({
                            "action": "sell",
                            "symbol": symbol,
                            "shares": shares,
                            "reason": "P5 MA20跌破止损",
                        })
                        continue

        return signals
