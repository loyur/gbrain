"""
止盈止损策略模块 — 决定何时卖出

纯计算模块，不直接操作 DB 或 QMT。

参数来源：共享配置 skills/SupremeFormless/config/stop_loss_config.json
  - P1 固定止损 hard_stop_pct
  - P2 MA60 跌破止损（收盘确认，次日卖出）
  - P3 BIAS20 >= 15% 减仓 50%
  - P4 浮盈 >= trail_activate_pct 且峰值回撤 trail_drawdown_pct 追踪止盈
  - P5 MA20 连续 2 日跌破止损（收盘确认，次日卖出）
  - 首次上线默认 observe-only，仅记录 MA 新规则

可选高级功能：
  - ATR 波动率过滤（单笔风险 ≤ 0.8% 总资产）
  - 基于波动率的动态止损线调整
"""
from __future__ import annotations

import json
import logging
import math
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Dict, List, Optional

from skills.SupremeFormless.qmt.strategies.load_config import load_qmt_strategy_config

logger = logging.getLogger(__name__)


_QMT_STRATEGY_CONFIG = load_qmt_strategy_config().get("stop", {})


def _load_stop_loss_config_fallback() -> dict[str, float]:
    config_path = Path(__file__).resolve().parents[2] / "config" / "stop_loss_config.json"
    defaults = {
        "hard_stop_pct": float(_QMT_STRATEGY_CONFIG.get("hard_stop_pct", 0.05)),
        "trail_activate_pct": float(_QMT_STRATEGY_CONFIG.get("trail_activate_pct", 0.08)),
        "trail_drawdown_pct": float(_QMT_STRATEGY_CONFIG.get("trail_drawdown_pct", 0.03)),
    }
    if not config_path.exists():
        return defaults
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    result = {
        key: float(payload.get(key, value))
        for key, value in defaults.items()
    }
    # If shared config has a value that differs from the legacy file, prefer shared config
    for key in ("hard_stop_pct", "trail_activate_pct", "trail_drawdown_pct"):
        if key in _QMT_STRATEGY_CONFIG:
            result[key] = float(_QMT_STRATEGY_CONFIG[key])
    return result


def _round_stop_price(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _evaluate_stop_profit_fallback(
    ts_code: str,
    current_price: float,
    entry_price: float,
    highest_since_entry: float,
    *,
    ma20: Optional[float] = None,
    ma60: Optional[float] = None,
    bias5: Optional[float] = None,
    bias20: Optional[float] = None,
    ma20_breach_days: int = 0,
    ma_observe_only: bool = True,
    hard_stop_pct: float = 0.05,
    trail_activate_pct: float = 0.08,
    trail_drawdown_pct: float = 0.03,
) -> Dict[str, Any]:
    """Local pure fallback for the operations.trading_rules stop check."""
    del ts_code
    if bias5 is None and bias20 is not None:
        bias5 = bias20
    profit_pct = (current_price - entry_price) / entry_price if entry_price > 0 else 0.0
    peak_profit_pct = (highest_since_entry - entry_price) / entry_price if entry_price > 0 else 0.0
    hard_stop_price = entry_price * (1 - hard_stop_pct)
    if entry_price > 0 and current_price <= hard_stop_price:
        return {
            "action": "sell",
            "type": "hard_stop",
            "reason": f"hard stop (loss {profit_pct*100:.2f}%, line {hard_stop_price:.2f})",
            "stop_price": _round_stop_price(hard_stop_price),
            "profit_pct": profit_pct,
            "peak_profit_pct": peak_profit_pct,
            "ma_observe_only": ma_observe_only,
        }

    observations: list[dict[str, Any]] = []
    if ma20 and ma20 > 0:
        effective_bias = bias5 if bias5 is not None else (current_price - ma20) / ma20
        if effective_bias >= BIAS5_THRESHOLD:
            rule_type = "bias_profit_take_observe" if ma_observe_only else "bias_profit_take"
            reason = f"P3 bias5 {effective_bias:.2%} >= {BIAS5_THRESHOLD:.0%}, reduce 50%"
            observations.append({"type": rule_type, "reason": reason, "stop_price": _round_stop_price(ma20)})
            if not ma_observe_only:
                return {
                    "action": "sell",
                    "type": "bias_profit_take",
                    "reason": reason,
                    "stop_price": _round_stop_price(ma20),
                    "profit_pct": profit_pct,
                    "peak_profit_pct": peak_profit_pct,
                    "ma_observe_only": False,
                    "bias5": effective_bias,
                }

    if ma60 and ma60 > 0 and current_price < ma60:
        rule_type = "ma60_stop_observe" if ma_observe_only else "ma60_stop"
        reason = f"P2 close {current_price:.2f} < MA60 {ma60:.2f}"
        observations.append({"type": rule_type, "reason": reason, "stop_price": _round_stop_price(ma60)})
        if not ma_observe_only:
            return {
                "action": "sell",
                "type": "ma60_stop",
                "reason": reason,
                "stop_price": _round_stop_price(ma60),
                "profit_pct": profit_pct,
                "peak_profit_pct": peak_profit_pct,
                "ma_observe_only": False,
            }

    if ma20 and ma20 > 0 and current_price < ma20 and ma20_breach_days >= 1:
        rule_type = "ma20_stop_observe" if ma_observe_only else "ma20_stop"
        reason = f"P5 close {current_price:.2f} < MA20 {ma20:.2f}, breach_days={ma20_breach_days}"
        observations.append({"type": rule_type, "reason": reason, "stop_price": _round_stop_price(ma20)})
        if not ma_observe_only:
            return {
                "action": "sell",
                "type": "ma20_stop",
                "reason": reason,
                "stop_price": _round_stop_price(ma20),
                "profit_pct": profit_pct,
                "peak_profit_pct": peak_profit_pct,
                "ma_observe_only": False,
            }

    activation = peak_profit_pct >= trail_activate_pct
    trail_stop_price = _round_stop_price(highest_since_entry * (1 - trail_drawdown_pct)) if activation else None
    if activation and trail_stop_price is not None and current_price <= trail_stop_price:
        return {
            "action": "sell",
            "type": "trailing",
            "reason": f"trailing stop (peak {highest_since_entry:.2f} pullback to {current_price:.2f}, line {trail_stop_price:.2f})",
            "stop_price": trail_stop_price,
            "profit_pct": profit_pct,
            "peak_profit_pct": peak_profit_pct,
            "ma_observe_only": ma_observe_only,
        }

    first = observations[0] if observations else None
    return {
        "action": "hold",
        "type": first["type"] if first else None,
        "reason": first["reason"] if first else f"hold (profit {profit_pct*100:.2f}%)",
        "stop_price": first["stop_price"] if first else trail_stop_price,
        "profit_pct": profit_pct,
        "peak_profit_pct": peak_profit_pct,
        "ma_observe_only": ma_observe_only,
    }


try:
    from skills.SupremeFormless.modules.operations.stop_loss_config import load_stop_loss_config
    from skills.SupremeFormless.modules.operations.trading_rules import BIAS5_THRESHOLD as _ORIG_BIAS5_THRESHOLD, check_stop_profit as evaluate_stop_profit
    BIAS5_THRESHOLD = _ORIG_BIAS5_THRESHOLD
except ImportError as exc:
    logger.debug("使用本地止盈止损纯计算 fallback: %s", exc)
    load_stop_loss_config = _load_stop_loss_config_fallback
    BIAS5_THRESHOLD = float(_QMT_STRATEGY_CONFIG.get("bias_profit_take_threshold", 0.10))
    evaluate_stop_profit = _evaluate_stop_profit_fallback

# ============ 均线止盈止损参数 ============

STOP_LOSS_PARAMS = load_stop_loss_config()
HARD_STOP_PCT = STOP_LOSS_PARAMS["hard_stop_pct"]          # P1 固定止损
TRAIL_ACTIVATE_PCT = STOP_LOSS_PARAMS["trail_activate_pct"] # P4 追踪止盈激活
TRAIL_DRAWDOWN_PCT = STOP_LOSS_PARAMS["trail_drawdown_pct"] # P4 峰值回撤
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
        trail_activate_pct: float = TRAIL_ACTIVATE_PCT,
        trail_drawdown_pct: float = TRAIL_DRAWDOWN_PCT,
        use_atr: bool = False,
        bias_profit_take_threshold: float = BIAS5_THRESHOLD,
        ma_observe_only: bool = bool(_QMT_STRATEGY_CONFIG.get("ma_observe_only_default", True)),
    ):
        self.hard_stop_pct = hard_stop_pct
        self.trail_activate_pct = trail_activate_pct
        self.trail_drawdown_pct = trail_drawdown_pct
        self.use_atr = use_atr
        self.bias_profit_take_threshold = bias_profit_take_threshold
        self.ma_observe_only = ma_observe_only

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
                hard_stop_pct=self.hard_stop_pct,
                trail_activate_pct=self.trail_activate_pct,
                trail_drawdown_pct=self.trail_drawdown_pct,
                ma20=float(pos.get("ma20", 0) or 0) or None,
                ma60=float(pos.get("ma60", 0) or 0) or None,
                bias5=(float(pos.get("bias5", 0) or 0) if pos.get("bias5") not in (None, "") else None),
                bias20=(float(pos.get("bias20", 0) or 0) if pos.get("bias20") not in (None, "") else None),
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


def _default_stop_param_grid() -> list[dict[str, float]]:
    """生成止损线、追踪激活线、回撤线的默认 sweep 参数网格。"""
    return [
        {
            "hard_stop_pct": hard / 100.0,
            "trail_activate_pct": activate / 100.0,
            "trail_drawdown_pct": drawdown / 100.0,
        }
        for hard in range(5, 11)
        for activate in range(8, 16)
        for drawdown in range(4, 9)
    ]


def _rank_stop_sweep(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按收益、回撤、胜率为止盈止损 sweep 结果排序。"""
    return sorted(
        results,
        key=lambda item: (
            float(item.get("total_return") or 0.0),
            -abs(float(item.get("max_drawdown") or 0.0)),
            float(item.get("win_rate") or 0.0),
        ),
        reverse=True,
    )


def sweep_stop_loss_params(
    parameter_sets: List[Dict[str, float]] | None = None,
    initial_capital: float = 100000.0,
) -> Dict[str, Any]:
    """用回望模块 sweep 止盈止损参数并输出最优组合。

    只读运行内存/行情回测，不写入 trading_rules 或实盘参数。
    默认范围：止损线 5%-10%、追踪激活线 8%-15%、回撤线 4%-8%。
    """
    try:
        from skills.SupremeFormless.backtest.core.data_fetcher import BacktestDataFetcher
        from skills.SupremeFormless.backtest.strategies.buy_strategy import BuyStrategyAdapter
        from skills.SupremeFormless.backtest.strategies.stop_loss_profit import sweep_stop_loss_profit
    except ModuleNotFoundError as exc:
        return {"module": "qmt_stop", "status": "error", "error": f"缺少依赖: {exc}"}

    params = parameter_sets or _default_stop_param_grid()
    data_fetcher = BacktestDataFetcher()
    entry_strategy = BuyStrategyAdapter(max_candidates=1, allocation_pct=0.6)
    sweep_results = sweep_stop_loss_profit(
        data_fetcher=data_fetcher,
        entry_strategy=entry_strategy,
        parameter_sets=params,
        initial_capital=initial_capital,
    )
    ranked = _rank_stop_sweep(sweep_results)
    current = {
        "hard_stop_pct": HARD_STOP_PCT,
        "trail_activate_pct": TRAIL_ACTIVATE_PCT,
        "trail_drawdown_pct": TRAIL_DRAWDOWN_PCT,
    }
    current_metrics = next((item for item in ranked if item.get("params") == current), None)
    best = ranked[0] if ranked else {}
    suggestions = []
    if best:
        suggestions.append(
            "历史回望最优组合为 "
            f"止损 {best['params']['hard_stop_pct']:.0%}、"
            f"激活 {best['params']['trail_activate_pct']:.0%}、"
            f"回撤 {best['params']['trail_drawdown_pct']:.0%}；回望后自动写入共享参数源"
        )
    return {
        "module": "qmt_stop",
        "status": "ok",
        "current_params": current,
        "current_metrics": current_metrics,
        "best_params": best.get("params"),
        "best_metrics": best,
        "top_results": ranked[:10],
        "sweep_count": len(sweep_results),
        "suggestions": suggestions,
    }
