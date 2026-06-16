# -*- coding: utf-8 -*-
"""评分验证与换股示例策略。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable

from ..core.base_strategy import BacktestStrategy
from ..core.dependencies import require_pandas


def _require_spearmanr():
    try:
        from scipy.stats import spearmanr
    except ModuleNotFoundError as exc:
        raise ImportError("calculate_ic 依赖 scipy，请先在当前环境安装 scipy") from exc
    return spearmanr


def calculate_ic(df, score_col: str, return_col: str) -> float:
    """
    用 scipy.stats.spearmanr 计算评分与收益率的 IC（等级相关系数）
    """

    require_pandas("评分验证函数")
    spearmanr = _require_spearmanr()
    clean = df[[score_col, return_col]].dropna()
    if len(clean) < 2:
        return float("nan")
    ic, _ = spearmanr(clean[score_col], clean[return_col])
    return float(ic)


def calculate_quantile_win_rate(df, score_col: str, return_col: str, bins=[60, 70, 80, 90, 100]):
    """
    按评分分档，计算各档胜率和平均涨幅
    bins: [60, 70, 80, 90, 100] → 档位: <60, 60-70, 70-80, 80-90, 90-100, >100
    返回 DataFrame：bin, count, win_rate, avg_return
    """

    pd = require_pandas("评分验证函数")
    thresholds = [float(item) for item in bins]
    if thresholds != sorted(thresholds):
        raise ValueError("bins 必须按从小到大排列")

    labels = [f"<{int(thresholds[0])}"]
    labels.extend(
        f"{int(left)}-{int(right)}"
        for left, right in zip(thresholds[:-1], thresholds[1:], strict=False)
    )
    labels.append(f">{int(thresholds[-1])}")

    clean = df[[score_col, return_col]].dropna().copy()
    clean["bin"] = pd.cut(
        clean[score_col],
        bins=[float("-inf"), *thresholds, float("inf")],
        labels=labels,
        right=False,
        include_lowest=True,
        ordered=True,
    )

    summary = (
        clean.groupby("bin", observed=False)[return_col]
        .agg(
            count="count",
            win_rate=lambda series: (series > 0).mean() if len(series) else 0.0,
            avg_return="mean",
        )
        .reset_index()
    )
    summary["count"] = summary["count"].fillna(0).astype(int)
    summary["win_rate"] = summary["win_rate"].fillna(0.0).astype(float)
    summary["avg_return"] = summary["avg_return"].astype(float)
    return summary[["bin", "count", "win_rate", "avg_return"]]


def _default_recommendations() -> dict[str, list[dict[str, Any]]]:
    return {
        "2024-01-02": [{"symbol": "AAA"}, {"symbol": "BBB"}, {"symbol": "CCC"}],
        "2024-01-03": [{"symbol": "BBB"}, {"symbol": "AAA"}, {"symbol": "CCC"}],
        "2024-01-04": [{"symbol": "BBB"}, {"symbol": "AAA"}, {"symbol": "CCC"}],
        "2024-01-05": [{"symbol": "BBB"}, {"symbol": "AAA"}, {"symbol": "CCC"}],
        "2024-01-08": [{"symbol": "BBB"}, {"symbol": "AAA"}, {"symbol": "CCC"}],
    }


def _default_scores() -> dict[str, dict[str, float]]:
    return {
        "2024-01-02": {"AAA": 95.0, "BBB": 88.0, "CCC": 60.0},
        "2024-01-03": {"AAA": 68.0, "BBB": 94.0, "CCC": 58.0},
        "2024-01-04": {"AAA": 66.0, "BBB": 96.0, "CCC": 55.0},
        "2024-01-05": {"AAA": 64.0, "BBB": 92.0, "CCC": 53.0},
        "2024-01-08": {"AAA": 62.0, "BBB": 90.0, "CCC": 50.0},
    }


class InMemoryScoreProvider:
    """默认内存评分和推荐池提供器。"""

    def __init__(
        self,
        pool_recommend: dict[str, list[dict[str, Any]]] | None = None,
        stock_scores: dict[str, dict[str, float]] | None = None,
    ) -> None:
        self.pool_recommend = deepcopy(pool_recommend or _default_recommendations())
        self.stock_scores = deepcopy(stock_scores or _default_scores())

    def get_candidates(self, trade_date: str) -> list[dict[str, Any]]:
        candidates = []
        for item in self.pool_recommend.get(trade_date, []):
            symbol = item.get("symbol") or item.get("ts_code")
            if not symbol:
                continue
            candidates.append(
                {
                    **item,
                    "symbol": symbol,
                    "score": self.get_score(symbol, trade_date),
                }
            )
        candidates.sort(key=lambda item: item.get("score", 0.0), reverse=True)
        return candidates

    def get_score(self, symbol: str, trade_date: str) -> float:
        return float(self.stock_scores.get(trade_date, {}).get(symbol, 0.0))


class ScoreValidateStrategy(BacktestStrategy):
    """持仓分低于 70 且候选分高于 90 时换股。"""

    def __init__(
        self,
        provider: InMemoryScoreProvider | None = None,
        pool_recommend_callback: Callable[[str, dict[str, Any]], list[dict[str, Any]]] | None = None,
        stock_score_callback: Callable[[str, str, dict[str, Any]], float] | None = None,
        initial_buy_fraction: float = 0.95,
    ) -> None:
        self.provider = provider or InMemoryScoreProvider()
        self.pool_recommend_callback = pool_recommend_callback
        self.stock_score_callback = stock_score_callback
        self.initial_buy_fraction = initial_buy_fraction

    def get_name(self) -> str:
        return "ScoreValidateStrategy"

    def _get_candidates(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        if self.pool_recommend_callback is not None:
            items = self.pool_recommend_callback(trade_date, state) or []
            normalized = []
            for item in items:
                symbol = item.get("symbol") or item.get("ts_code")
                if not symbol:
                    continue
                normalized.append({**item, "symbol": symbol, "score": self._get_score(symbol, trade_date, state)})
            normalized.sort(key=lambda item: item.get("score", 0.0), reverse=True)
            return normalized
        return self.provider.get_candidates(trade_date)

    def _get_score(self, symbol: str, trade_date: str, state: dict[str, Any]) -> float:
        if self.stock_score_callback is not None:
            return float(self.stock_score_callback(symbol, trade_date, state) or 0.0)
        return self.provider.get_score(symbol, trade_date)

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        positions = state["positions"]
        cash = float(state["cash"])
        portfolio_value = float(state["portfolio_value"])
        candidates = self._get_candidates(trade_date, state)
        if not candidates:
            return []

        held_symbols = set(positions)
        best_candidate = next((item for item in candidates if item["symbol"] not in held_symbols), candidates[0])
        best_score = float(best_candidate.get("score", 0.0))

        if not positions and best_score > 90:
            return [
                {
                    "action": "buy",
                    "symbol": best_candidate["symbol"],
                    "target_value": cash * self.initial_buy_fraction,
                    "reason": f"初始建仓，候选分 {best_score:.1f}",
                }
            ]

        if not positions:
            return []

        weakest_symbol, weakest_position = min(
            positions.items(),
            key=lambda item: self._get_score(item[0], trade_date, state),
        )
        weakest_score = self._get_score(weakest_symbol, trade_date, state)
        if weakest_score >= 70 or best_score <= 90 or best_candidate["symbol"] == weakest_symbol:
            return []

        allocation = max(float(weakest_position["market_value"]), portfolio_value / max(len(positions), 1))
        return [
            {
                "action": "sell",
                "symbol": weakest_symbol,
                "shares": int(weakest_position["shares"]),
                "reason": f"持仓分 {weakest_score:.1f} 低于 70",
            },
            {
                "action": "buy",
                "symbol": best_candidate["symbol"],
                "target_value": allocation,
                "reason": f"候选分 {best_score:.1f} 高于 90，执行换股",
            },
        ]
