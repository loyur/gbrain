"""
资金管理策略模块 — 决定仓位分配

纯计算模块，不直接操作 DB 或 QMT。

风控体系（白起学习报告多层风险管理）：
  第一层：战略配置 — 强势满仓、中性≤60%、弱势空仓
  第二层：战术仓位 — 单股上限 20%、默认 4 只持仓
  第三层：个股风险 — 基于风险预算的动态仓位计算

可选高级功能：
  - ATR 波动率过滤（单笔风险 ≤ 0.8% 总资产）
  - 多因子仓位调整（市场环境 → 仓位系数）
"""
from __future__ import annotations

import logging
import math
from typing import Any, Dict, List

from skills.SupremeFormless.qmt.strategies.load_config import load_qmt_strategy_config

logger = logging.getLogger(__name__)

# ============ 风控参数（与 SKILL.md / trading_rules.py 一致） ============

# ============ 风控参数（与 SKILL.md / trading_rules.py 一致） ============
_CAPITAL_STRATEGY_CONFIG = load_qmt_strategy_config().get("capital", {})

MAX_SINGLE_POSITION_PCT = float(_CAPITAL_STRATEGY_CONFIG.get("max_single_position_pct", 0.20))   # 单股上限 20%
MAX_TOTAL_POSITION_PCT = float(_CAPITAL_STRATEGY_CONFIG.get("max_total_position_pct", 1.00))  # 强势满仓，中性由 env_factor 控制
MIN_CASH_PCT = 0.00             # 强势不留最低现金，中性由 env_factor 控制
MAX_DRAWDOWN_PCT = float(_CAPITAL_STRATEGY_CONFIG.get("max_drawdown_pct", -8.0)) # 最大回撤红线 -8%
DEFAULT_MAX_HOLDINGS = 999      # 满仓操作，不做持仓数量限制（主公指令 2026-04-21）
LOT_SIZE = 100                  # A 股最小交易单位

# ============ 多层风险管理参数 ============

# 市场环境 → 仓位系数（第二层调整）
ENV_POSITION_FACTORS = _CAPITAL_STRATEGY_CONFIG.get(
    "env_position_factors",
    {
        "strong": 1.0,
        "neutral": 0.7,
        "weak": 0.0,
    },
)

# ATR 波动率过滤
ATR_RISK_BUDGET_PCT = 0.008     # 单笔风险预算：0.8%
ATR_MULTIPLIER = 1.5            # ATR 倍数


class CapitalManagement:
    """资金管理策略 — 决定仓位分配

    支持两层模式：
    1. 标准模式：按固定百分比分配
    2. ATR 模式：结合波动率动态调整（可选）
    """

    def __init__(
        self,
        max_single_pct: float = MAX_SINGLE_POSITION_PCT,
        max_total_pct: float = MAX_TOTAL_POSITION_PCT,
        min_cash_pct: float = MIN_CASH_PCT,
        max_drawdown_pct: float = MAX_DRAWDOWN_PCT,
        max_holdings: int = DEFAULT_MAX_HOLDINGS,
        lot_size: int = LOT_SIZE,
        env_position_factors: dict[str, float] | None = None,
        use_atr: bool = False,
    ):
        self.max_single_pct = max_single_pct
        self.max_total_pct = max_total_pct
        self.min_cash_pct = min_cash_pct
        self.max_drawdown_pct = max_drawdown_pct
        self.max_holdings = max_holdings
        self.lot_size = lot_size
        self.env_position_factors = {key: float(value) for key, value in (env_position_factors or ENV_POSITION_FACTORS).items()}
        self.use_atr = use_atr

    def check_risk_limits(self, account_state: Dict[str, Any]) -> Dict[str, Any]:
        """
        检查账户级风控红线（第一层：战略配置）。

        Args:
            account_state:
                - total_asset: float, 总资产
                - cash: float, 可用资金
                - positions_value: float, 持仓市值
                - max_drawdown_pct: float, 当前最大回撤百分比
                - holding_count: int, 当前持仓数量

        Returns:
            {"ok": True/False, "reasons": [...], "max_drawdown": float}
        """
        reasons: List[str] = []
        total_asset = float(account_state.get("total_asset", 0) or 0)
        cash = float(account_state.get("cash", 0) or 0)
        positions_value = float(account_state.get("positions_value", 0) or 0)
        max_drawdown = float(account_state.get("max_drawdown_pct", 0) or 0)
        holding_count = int(account_state.get("holding_count", 0) or 0)

        # 1. 最大回撤检查
        if max_drawdown <= self.max_drawdown_pct:
            reasons.append(
                f"账户最大回撤 {max_drawdown:.1f}% 已触发 {self.max_drawdown_pct}% 红线，暂停新增风险仓位"
            )

        # 2. 最低现金检查
        if total_asset > 0:
            cash_pct = cash / total_asset
            if cash_pct < self.min_cash_pct * 0.5:
                reasons.append(
                    f"现金占比 {cash_pct*100:.1f}% 接近底线，不建议新增买入"
                )

        # 3. 最大仓位检查
        if total_asset > 0:
            position_pct = positions_value / total_asset
            if position_pct >= self.max_total_pct:
                reasons.append(
                    f"当前仓位 {position_pct*100:.1f}% 已达上限 {self.max_total_pct*100:.0f}%，暂停买入"
                )

        # 4. 持仓数量检查
        if holding_count >= self.max_holdings:
            reasons.append(
                f"当前持仓 {holding_count} 只已达上限 {self.max_holdings} 只，需先卖出才能买入"
            )

        return {
            "ok": len(reasons) == 0,
            "reasons": reasons,
            "max_drawdown": max_drawdown,
        }

    def calculate_position_sizes(
        self,
        buy_signals: List[Dict[str, Any]],
        available_cash: float,
        current_positions: List[Dict[str, Any]],
        account_state: Dict[str, Any],
        market_environment: str = "neutral",
    ) -> List[Dict[str, Any]]:
        """
        根据风控参数计算每笔买入的实际股数。

        多层风险管理：
          第一层（战略）：总仓位 / 现金比例
          第二层（战术）：市场环境 → 仓位系数
          第三层（个股）：单股上限 / ATR 风险预算

        Args:
            buy_signals: BuyStrategy 产出的买入信号列表
            available_cash: 可用资金（元）
            current_positions: 当前持仓列表
            account_state: 账户状态
            market_environment: "strong" | "neutral" | "weak"

        Returns:
            买入信号列表（补充 shares / cost / position_pct）
        """
        positions_value = sum(
            float(p.get("current_price", 0) or 0)
            * int(p.get("shares", 0) or p.get("filled_shares", 0) or 0)
            for p in current_positions
        )
        total_asset = float(account_state.get("total_asset", 0)) or (available_cash + positions_value)
        if total_asset <= 0:
            total_asset = available_cash + positions_value
        if total_asset <= 0:
            total_asset = available_cash

        holding_count = len(current_positions)
        remaining_slots = max(0, self.max_holdings - holding_count)

        # 第二层：市场环境 → 仓位系数
        env_factor = self.env_position_factors.get(market_environment, 0.7)
        logger.info("市场环境=%s, 仓位系数=%.1f", market_environment, env_factor)

        # 剩余可买入资金
        min_cash_reserve = total_asset * self.min_cash_pct
        current_cash = float(account_state.get("cash", available_cash))
        if current_cash <= min_cash_reserve * 0.5:
            logger.warning("可用资金 %.0f 低于安全线 %.0f，取消所有买入", current_cash, min_cash_reserve)
            return []

        positions_value = float(account_state.get("positions_value", 0) or 0)
        max_buy_value = total_asset * self.max_total_pct - positions_value
        effective_budget = min(available_cash, max_buy_value) * env_factor
        effective_budget -= min_cash_reserve * 0.3  # 预留缓冲
        if effective_budget <= 0:
            logger.info("有效买入预算不足，取消所有买入")
            return []

        # 按优先级排序
        sorted_signals = sorted(buy_signals, key=lambda s: s.get("priority", 99))

        result: List[Dict[str, Any]] = []
        allocated_value = 0.0

        for signal in sorted_signals:
            if len(result) >= remaining_slots:
                logger.info("持仓槽位已满 (%d/%d)，停止分配", len(result), remaining_slots)
                break

            price = float(signal.get("price", 0))
            if price <= 0:
                continue

            remaining_budget = effective_budget - allocated_value
            remaining_targets = remaining_slots - len(result)
            if remaining_targets <= 0 or remaining_budget <= 0:
                break

            # ATR 模式：基于风险预算计算
            if self.use_atr and signal.get("atr_value"):
                from skills.SupremeFormless.modules.strategies.stop_loss_profit import calc_atr_position_size
                shares = calc_atr_position_size(total_asset, price, signal["atr_value"])
                cost = shares * price
                # 验证不超过剩余预算
                if cost > remaining_budget:
                    shares = int(math.floor(remaining_budget / price / self.lot_size)) * self.lot_size
                    cost = shares * price
            else:
                # 标准模式：平均分配
                avg_target = remaining_budget / remaining_targets
                single_target = min(total_asset * self.max_single_pct * env_factor, avg_target)
                raw_shares = single_target / price
                shares = int(math.floor(raw_shares / self.lot_size)) * self.lot_size
                cost = shares * price

            # 如果信号已有 shares 且 > 0，取两者较小值
            if signal.get("shares") and signal["shares"] > 0:
                shares = min(shares, signal["shares"])
                cost = shares * price

            # 最少 100 股
            if shares < self.lot_size:
                logger.debug("跳过资金不足信号: %s", signal.get("ts_code"))
                continue

            allocated_value += cost

            result.append({
                **signal,
                "shares": shares,
                "cost": round(cost, 2),
                "position_pct": round(cost / total_asset * 100, 2) if total_asset > 0 else 0,
                "env_factor": env_factor,
            })

        logger.info(
            "仓位分配完成: %d 只, 总预算 %.0f, 实际分配 %.0f (系数=%.1f)",
            len(result), effective_budget, allocated_value, env_factor,
        )
        return result


def validate_position_sizing(
    env_factors: List[float] | None = None,
    single_position_limits: List[float] | None = None,
    initial_capital: float = 100000.0,
) -> Dict[str, Any]:
    """用回望模块验证不同仓位系数和单股上限的历史表现。

    只读比较 0.6/0.8/1.0 仓位系数与 15%/20%/25% 单股上限，不修改资金管理参数。
    """
    try:
        from skills.SupremeFormless.backtest.core.data_fetcher import BacktestDataFetcher
        from skills.SupremeFormless.backtest.strategies.capital_management import compare_capital_management
    except ModuleNotFoundError as exc:
        return {"module": "qmt_capital", "status": "error", "error": f"缺少依赖: {exc}"}

    factors = env_factors or [0.6, 0.8, 1.0]
    limits = single_position_limits or [0.15, 0.20, 0.25]
    parameter_sets = [
        {
            "env_position_factors": {"strong": float(factor), "neutral": float(factor), "weak": 0.0},
            "single_position_limit": float(limit),
            # 回望样本使用 4 个槽位，避免 999 槽位导致单笔预算低于 A 股最小交易单位。
            "max_holdings": 4,
        }
        for factor in factors
        for limit in limits
    ]
    results = compare_capital_management(
        data_fetcher=BacktestDataFetcher(),
        parameter_sets=parameter_sets,
        initial_capital=initial_capital,
    )
    ranked = sorted(
        results,
        key=lambda item: (
            float(item.get("total_return") or 0.0),
            -abs(float(item.get("max_drawdown") or 0.0)),
            float(item.get("annualized_return") or 0.0),
        ),
        reverse=True,
    )
    best = ranked[0] if ranked else {}
    best_params = best.get("params") or {}
    suggestions = []
    if best_params:
        suggestions.append(
            "资金管理回望最优参数为 "
            f"仓位系数 {best_params.get('env_position_factors', {}).get('strong')}、"
            f"单股上限 {float(best_params.get('single_position_limit', 0)):.0%}；应用前需主公确认"
        )
    return {
        "module": "qmt_capital",
        "status": "ok",
        "current_params": {
            "strong_factor": ENV_POSITION_FACTORS.get("strong"),
            "neutral_factor": ENV_POSITION_FACTORS.get("neutral"),
            "single_position_limit": MAX_SINGLE_POSITION_PCT,
        },
        "best_params": best_params,
        "best_metrics": best,
        "results": ranked,
        "sweep_count": len(results),
        "suggestions": suggestions,
    }
