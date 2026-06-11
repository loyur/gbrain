"""
止盈止损策略模块 — 决定何时卖出

纯计算模块，不直接操作 DB 或 QMT。

参数来源：均线止盈止损实盘集成（2026-04-21）
  - P1 固定止损 -5%
  - P2 MA60 跌破止损（收盘确认，次日卖出）
  - P3 BIAS20 >= 15% 减仓 50%
  - P4 浮盈 >= 5% 且峰值回撤 6% 追踪止盈
  - P5 MA20 连续 2 日跌破止损（收盘确认，次日卖出）
  - 首次上线默认 observe-only，仅记录 MA 新规则

可选高级功能：
  - ATR 波动率过滤（单笔风险 ≤ 0.8% 总资产）
  - 基于波动率的动态止损线调整
"""
from __future__ import annotations

import logging
import math
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from skills.SupremeFormless.modules.operations.trading_rules import BIAS5_THRESHOLD, check_stop_profit as evaluate_stop_profit

logger = logging.getLogger(__name__)

# ============ 均线止盈止损参数 ============

HARD_STOP_PCT = 0.05          # P1 固定止损 -5%
STANDALONE_TRAIL_ACTIVATE_PCT = 0.05     # standalone 追踪止盈激活 +5%
STANDALONE_TRAIL_DRAWDOWN_PCT = 0.06     # standalone 峰值回撤 6%
REVERSE_REPO_TS_CODES = {"131810.SZ", "131810"}

# ============ 可选：ATR 波动率过滤 ============

ATR_RISK_BUDGET_PCT = 0.008   # 单笔风险预算：总资产的 0.8%
ATR_MULTIPLIER = 1.5          # ATR 倍数（用于动态止损线）
ATR_PERIOD = 14               # ATR 计算周期（日线）


def _round2(value: float) -> float:
    """四舍五入到 2 位小数"""
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def calc_atr_stop(
    cost_price: float,
    atr_value: float,
    multiplier: float = ATR_MULTIPLIER,
) -> float:
    """
    基于 ATR 的动态止损线。

    止损价 = 成本价 - ATR × multiplier
    不低于固定止损线（cost × (1 - HARD_STOP_PCT)）。
    """
    if atr_value <= 0 or cost_price <= 0:
        return _round2(cost_price * (1 - HARD_STOP_PCT))

    atr_stop = cost_price - atr_value * multiplier
    hard_stop = cost_price * (1 - HARD_STOP_PCT)

    # ATR 止损不能比固定止损更宽松（但可以更紧）
    return _round2(max(atr_stop, hard_stop))


def calc_atr_position_size(
    account_total: float,
    entry_price: float,
    atr_value: float,
    risk_budget_pct: float = ATR_RISK_BUDGET_PCT,
) -> int:
    """
    基于 ATR 的仓位计算（单笔风险 ≤ risk_budget_pct × 总资产）。

    shares = (account × risk_budget_pct) / (ATR × multiplier)
    向下取整到 100 股。
    """
    if account_total <= 0 or entry_price <= 0 or atr_value <= 0:
        return 0

    risk_amount = account_total * risk_budget_pct
    risk_per_share = atr_value * ATR_MULTIPLIER
    if risk_per_share <= 0:
        return 0

    raw_shares = risk_amount / risk_per_share
    lot_shares = int(math.floor(raw_shares / 100)) * 100

    # 不超过总资产的 20%（单股上限）
    max_shares = int(math.floor((account_total * 0.20) / entry_price / 100)) * 100
    return min(lot_shares, max_shares)


def _is_reverse_repo_code(value: Any) -> bool:
    text = str(value or "").strip().upper()
    if not text:
        return False
    if text.startswith("R-"):
        return True
    digits = "".join(ch for ch in text if ch.isdigit())
    return text in REVERSE_REPO_TS_CODES or digits == "131810"


def _is_reverse_repo_position(position: Dict[str, Any]) -> bool:
    if bool(position.get("is_reverse_repo")):
        return True
    if str(position.get("asset_type") or "").strip().lower() == "reverse_repo":
        return True
    if _is_reverse_repo_code(position.get("ts_code") or position.get("code")):
        return True
    name = str(position.get("name") or "").strip().upper()
    if name.startswith("R-"):
        return True
    return "逆回购" in name


class StopLossProfitStrategy:
    """止盈止损策略 — 决定何时卖出

    支持两种模式：
    1. 标准模式：使用固定百分比止损/止盈
    2. ATR 模式：结合 ATR 动态止损线（可选，需传入 atr_value）
    """

    def __init__(
        self,
        hard_stop_pct: float = HARD_STOP_PCT,
        trail_activate_pct: float = STANDALONE_TRAIL_ACTIVATE_PCT,
        trail_drawdown_pct: float = STANDALONE_TRAIL_DRAWDOWN_PCT,
        use_atr: bool = False,
    ):
        self.hard_stop_pct = hard_stop_pct
        self.trail_activate_pct = trail_activate_pct
        self.trail_drawdown_pct = trail_drawdown_pct
        self.use_atr = use_atr

    def _build_signal(
        self,
        pos: Dict[str, Any],
        evaluation: Dict[str, Any],
        shares: int,
    ) -> Dict[str, Any]:
        trigger_type = str(evaluation.get("type") or "").strip()
        current = float(pos.get("current_price", 0) or 0)
        base = {
            "ts_code": pos["ts_code"],
            "name": pos.get("name", pos["ts_code"]),
            "action": "sell",
            "shares": shares,
            "price": current,
            "reason": evaluation.get("reason"),
            "trigger_type": trigger_type,
            "stop_price": evaluation.get("stop_price"),
            "profit_pct": round(float(evaluation.get("profit_pct", 0) or 0) * 100, 2),
            "peak_profit_pct": round(float(evaluation.get("peak_profit_pct", 0) or 0) * 100, 2),
            "ma_observe_only": bool(evaluation.get("ma_observe_only", False)),
            "bias20": evaluation.get("bias20"),
        }
        priority_map = {
            "hard_stop": 1,
            "ma60_stop": 2,
            "bias_profit_take": 3,
            "trailing": 4,
            "ma20_stop": 5,
            "hard_stop_observe": 11,
            "ma60_stop_observe": 12,
            "bias_profit_take_observe": 13,
            "ma20_stop_observe": 15,
        }
        base["priority"] = priority_map.get(trigger_type, 99)
        return base

    def generate_sell_signals(
        self,
        positions: List[Dict[str, Any]],
        market_data: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """综合 P1~P5，输出卖出/观察信号。"""
        sell_signals: List[Dict[str, Any]] = []

        for pos in positions:
            if _is_reverse_repo_position(pos):
                continue

            shares = int(pos.get("shares", 0) or pos.get("filled_shares", 0) or 0)
            cost = float(pos.get("cost_price", 0) or 0)
            current = float(pos.get("current_price", 0) or 0)
            peak = float(pos["peak_price"]) if str(pos.get("peak_price", "nan")).lower() not in ("nan", "none", "null", "") else cost
            if shares <= 0 or cost <= 0 or current <= 0:
                continue

            evaluation = evaluate_stop_profit(
                pos.get("ts_code", ""),
                current,
                cost,
                peak,
                ma20=float(pos.get("ma20", 0) or 0) or None,
                ma60=float(pos.get("ma60", 0) or 0) or None,
                bias5=(float(pos.get("bias5", 0) or 0) if pos.get("bias5") not in (None, "") else None),
                ma20_breach_days=int(pos.get("ma20_breach_days", 0) or 0),
                ma_observe_only=bool(pos.get("ma_observe_only", True)),
            )
            if evaluation.get("action") == "sell":
                signal_shares = shares
                if evaluation.get("type") == "bias_profit_take":
                    signal_shares = max(100, (shares // 2 // 100) * 100) if shares >= 200 else max(1, shares // 2)
                sell_signals.append(self._build_signal(pos, evaluation, signal_shares))
                continue

            observe_type = evaluation.get("type")
            if observe_type:
                observe_signal = self._build_signal(pos, evaluation, shares)
                observe_signal["action"] = "observe"
                sell_signals.append(observe_signal)

        sell_signals.sort(key=lambda s: s.get("priority", 99))
        logger.info("生成卖出/观察信号 %d 只", len(sell_signals))
        return sell_signals
