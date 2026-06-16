# -*- coding: utf-8 -*-
"""QMT 买入策略轻量适配。"""

from __future__ import annotations

from typing import Any, Callable

from ..core.base_strategy import BacktestStrategy


class BuyStrategyAdapter(BacktestStrategy):
    """兼容真实 QMT 买入策略，失败时回退到简化评分逻辑。"""

    def __init__(
        self,
        candidate_provider: Callable[[str, dict[str, Any]], list[dict[str, Any]]] | None = None,
        market_provider: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
        max_candidates: int = 2,
        allocation_pct: float = 0.4,
    ) -> None:
        self.candidate_provider = candidate_provider or self._default_candidates
        self.market_provider = market_provider or self._default_market
        self.max_candidates = max_candidates
        self.allocation_pct = allocation_pct
        self._real_strategy = None

        try:
            from skills.SupremeFormless.qmt.strategies.buy_strategy import BuyStrategy

            self._real_strategy = BuyStrategy()
        except ImportError:
            self._real_strategy = None

    def get_name(self) -> str:
        return "BuyStrategyAdapter"

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        candidates = self.candidate_provider(trade_date, state) or []
        market_data = self.market_provider(trade_date, state) or {}
        positions = [
            {
                "ts_code": symbol,
                "shares": payload["shares"],
                "current_price": payload["last_price"],
            }
            for symbol, payload in state["positions"].items()
        ]
        if self._real_strategy is not None:
            try:
                raw_signals = self._real_strategy.generate_buy_signals(
                    market_data=market_data,
                    pool_stocks=candidates,
                    current_positions=positions,
                    available_cash=float(state["cash"]),
                )
                normalized = []
                for item in raw_signals:
                    symbol = item.get("symbol") or item.get("ts_code")
                    if not symbol:
                        continue
                    normalized.append(
                        {
                            "action": "buy",
                            "symbol": symbol,
                            "shares": int(item.get("shares") or 0),
                            "target_value": float(item.get("cost") or 0.0),
                            "reason": item.get("reason", "qmt buy strategy"),
                        }
                    )
                if normalized:
                    return normalized
            except Exception:
                pass

        return self._fallback_signals(trade_date, state, candidates, market_data)

    def _fallback_signals(
        self,
        trade_date: str,
        state: dict[str, Any],
        candidates: list[dict[str, Any]],
        market_data: dict[str, Any],
    ) -> list[dict[str, Any]]:
        del trade_date
        if not market_data.get("allow_buy", True):
            return []
        held_symbols = set(state["positions"])
        cash = float(state["cash"])
        ranked = sorted(
            (
                item for item in candidates
                if (item.get("symbol") or item.get("ts_code")) not in held_symbols
                and float(item.get("bias_pct", 0.0) or 0.0) <= 5.0
            ),
            key=lambda item: (
                float(item.get("trend_score", 0.0) or 0.0) + float(item.get("pnl_score", 0.0) or 0.0),
                float(item.get("market_score", 0.0) or 0.0),
            ),
            reverse=True,
        )
        signals = []
        for candidate in ranked[: self.max_candidates]:
            symbol = candidate.get("symbol") or candidate.get("ts_code")
            if not symbol:
                continue
            signals.append(
                {
                    "action": "buy",
                    "symbol": symbol,
                    "target_value": cash * self.allocation_pct / max(self.max_candidates, 1),
                    "reason": (
                        "fallback buy:"
                        f" trend={float(candidate.get('trend_score', 0.0) or 0.0):.1f},"
                        f" pnl={float(candidate.get('pnl_score', 0.0) or 0.0):.1f}"
                    ),
                }
            )
        return signals

    @staticmethod
    def _default_market(trade_date: str, state: dict[str, Any]) -> dict[str, Any]:
        del trade_date
        prices = state["prices"]
        rising = 0
        for row in prices.values():
            if float(row.get("close", 0.0)) >= float(row.get("open", row.get("close", 0.0))):
                rising += 1
        total = max(len(prices), 1)
        sentiment_score = rising / total * 100
        return {
            "allow_buy": sentiment_score >= 40,
            "sentiment_score": sentiment_score,
            "sentiment": "偏多" if sentiment_score >= 60 else "中性",
            "index_3d_change": 1.0 if sentiment_score >= 60 else -0.5,
        }

    @staticmethod
    def _default_candidates(trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        del trade_date
        candidates = []
        for symbol, row in state["prices"].items():
            close_price = float(row.get("close", 0.0))
            open_price = float(row.get("open", close_price))
            intraday_change = ((close_price / open_price) - 1.0) * 100 if open_price else 0.0
            candidates.append(
                {
                    "symbol": symbol,
                    "trend_score": 80 + intraday_change * 5,
                    "pnl_score": 80 + intraday_change * 4,
                    "market_score": 70 + intraday_change * 3,
                    "bias_pct": max(intraday_change, 0.0),
                }
            )
        return candidates
