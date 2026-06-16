#!/usr/bin/env python3
"""
QMT Trader - QMT 交易接口模块

对接 MiniQMT xtquant 本地 IPC（2026-04-10 重构，替代损坏的 sidecar HTTP）。
本模块仅用于 sf live trading pool（AI 托管 QMT 账户）。

账户体系：sf schema（本地模拟盘）
- sf.live_trading_pool: 模拟持仓池
- sf.trade_records: 模拟成交流水，现金余额由该表在内存中汇总
"""
# =============================================================================
# QMT 连接架构说明（2026-04-10 重构后）
# =============================================================================
#
# 【宿主机架构】
#   OpenClaw 宿主：Mac mini（Darwin arm64）
#   QMT/MiniQMT 运行环境：Windows 服务器
#   xtquant 包：仅安装在 Windows 服务器上，Mac mini 上不存在
#
# 【连接方式】
#   xtquant 使用本地 IPC 通信，必须运行在 Windows 上。
#   QMTTrader 类的 dry_run=False（实盘）模式依赖 xtquant，
#   因此必须通过以下方式之一执行：
#     (a) SSH 到 Windows 服务器执行 Python 脚本
#     (b) 在 Windows 服务器上部署定时任务
#   注意：直接在 Mac mini 上运行 QMTTrader(dry_run=False) 会因
#   ModuleNotFoundError: No module named 'xtquant' 而失败。
#
# 【Windows QMT 配置】
#   QMT 数据路径（Windows 短路径格式）：
#     XTQUANT_PATH = r"C:\\国金证券QMT交易端\\userdata_mini"
#   账户 ID：8886680330
#   xtquant connect() 返回 0 表示连接成功（2026-04-10 SSH 直连验证 ✅）
#
# 【 sidecar 状态（已废弃）】
#   旧架构使用 HTTP sidecar（8.163.59.187:5001），该 sidecar 已损坏（连接被重置）。
#   2026-04-10 重构后切换为 xtquant IPC 直连，sidecar 仅保留 TCP 端口检测用途。
#
# 【盘后复盘任务（daily_market_review.py）】
#   当前 OpenClaw cron 任务直接在本机（Mac mini）运行：
#     /Users/loyuruan/.hermes/workspace/skills/SupremeFormless/venv/bin/python .../daily_market_review.py
#   由于本机无 xtquant，该任务 dry_run=False 时会失败。
#   如需实盘持仓数据，需修改为 SSH 到 Windows 服务器执行，或在 Windows 上部署定时任务。
#
# =============================================================================
from __future__ import annotations

import json
import logging
import os
import random
import subprocess
import textwrap
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# QMT 实盘已下线（2026-05-21），SSH 密钥加载已移除


def _as_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    """将各种数值字段安全转为 Decimal。"""
    if value in (None, ""):
        return default
    try:
        return Decimal(str(value))
    except Exception:
        return default


def _to_ratio(value: Any, default: Decimal) -> Decimal:
    """兼容 0.2 与 20 两种百分比写法，统一返回比例。"""
    ratio = _as_decimal(value, default)
    if ratio > 1:
        ratio = ratio / Decimal("100")
    return ratio


def _position_code(pos: dict) -> str:
    return str(
        pos.get("ts_code")
        or pos.get("stock_code")
        or pos.get("symbol")
        or pos.get("code")
        or ""
    ).strip()


def _position_shares(pos: dict) -> Decimal:
    return _as_decimal(
        pos.get("shares", pos.get("volume", pos.get("quantity", pos.get("can_use_volume", 0))))
    )


def _position_cost_price(pos: dict) -> Decimal:
    return _as_decimal(
        pos.get("cost_price", pos.get("avg_price", pos.get("open_price", pos.get("cost", 0))))
    )


def _position_current_price(pos: dict) -> Decimal:
    return _as_decimal(
        pos.get(
            "current_price",
            pos.get("last_price", pos.get("price", pos.get("market_price", pos.get("open_price", 0)))),
        )
    )


def _position_market_value(pos: dict) -> Decimal:
    value = _as_decimal(pos.get("market_value", pos.get("value", 0)))
    if value > 0:
        return value
    return _position_shares(pos) * _position_current_price(pos)


def _position_cost_value(pos: dict) -> Decimal:
    value = _as_decimal(pos.get("cost_value", 0))
    if value > 0:
        return value
    return _position_shares(pos) * _position_cost_price(pos)


def _risk_block(reason: str, **details: Any) -> dict:
    payload = {"allowed": False, "reason": reason}
    if details:
        payload["details"] = details
    return payload


def _risk_pass(reason: str = "风控检查通过", **details: Any) -> dict:
    payload = {"allowed": True, "reason": reason}
    if details:
        payload["details"] = details
    return payload


def _evaluate_order_risk(
    *,
    ts_code: str,
    action: str,
    shares: int,
    price: Decimal,
    positions: Iterable[dict],
    cash: Decimal,
    risk_params: Optional[dict[str, Any]] = None,
    total_asset: Optional[Decimal] = None,
) -> dict:
    """基于当前持仓/现金执行账户仓位、单票仓位和成本回撤检查。"""
    params = risk_params or RISK_PARAMS
    normalized_action = str(action or "").strip().lower()
    if normalized_action not in {"buy", "sell"}:
        return _risk_block(f"未知交易方向: {action}")

    order_shares = _as_decimal(shares)
    order_value = order_shares * _as_decimal(price)
    if order_shares <= 0 or order_value < 0:
        return _risk_block("下单数量或价格非法")

    rows = [dict(pos or {}) for pos in positions]
    market_values: dict[str, Decimal] = {}
    total_market_value = Decimal("0")
    total_cost_value = Decimal("0")
    max_single_drawdown = Decimal("0")

    for pos in rows:
        code = _position_code(pos)
        market_value = _position_market_value(pos)
        cost_value = _position_cost_value(pos)
        if market_value <= 0:
            continue
        total_market_value += market_value
        total_cost_value += cost_value
        if code:
            market_values[code] = market_values.get(code, Decimal("0")) + market_value
        if cost_value > 0:
            drawdown = (cost_value - market_value) / cost_value
            if drawdown > max_single_drawdown:
                max_single_drawdown = drawdown

    projected_total_market = total_market_value
    projected_cash = cash
    current_single_value = market_values.get(ts_code, Decimal("0"))
    projected_single_value = current_single_value

    if normalized_action == "buy":
        projected_total_market += order_value
        projected_single_value += order_value
        projected_cash -= order_value
        if cash > 0 and order_value > cash:
            return _risk_block(
                f"可用资金不足: 需 {order_value:.2f}, 可用 {cash:.2f}",
                order_value=float(order_value),
                cash=float(cash),
            )
    else:
        projected_total_market = max(Decimal("0"), projected_total_market - order_value)
        projected_single_value = max(Decimal("0"), projected_single_value - order_value)
        projected_cash += order_value

    if total_asset is None or total_asset <= 0:
        total_asset = total_market_value + cash
    if normalized_action == "buy" and total_asset < projected_total_market:
        total_asset = projected_total_market + max(projected_cash, Decimal("0"))

    if total_asset <= 0:
        if rows or normalized_action == "buy":
            return _risk_block("无法获取有效总资产，风控检查中止")
        return _risk_pass("空仓且无新增风险仓位", total_asset=0.0)

    max_position_pct = _to_ratio(
        params.get("max_position_pct", params.get("max_total_position_pct", Decimal("0.80"))),
        Decimal("0.80"),
    )
    max_single_position_pct = _to_ratio(
        params.get("max_single_position_pct", params.get("max_position_pct", Decimal("0.20"))),
        Decimal("0.20"),
    )
    max_drawdown_pct = _to_ratio(params.get("max_drawdown_pct", Decimal("0.08")), Decimal("0.08"))
    min_cash_pct = _to_ratio(params.get("min_cash_pct", Decimal("0")), Decimal("0"))

    position_pct = projected_total_market / total_asset
    if max_position_pct > 0 and position_pct > max_position_pct:
        return _risk_block(
            f"总持仓比例 {position_pct:.2%} 超过上限 {max_position_pct:.2%}",
            position_pct=float(position_pct),
            max_position_pct=float(max_position_pct),
        )

    single_position_pct = projected_single_value / total_asset
    if max_single_position_pct > 0 and single_position_pct > max_single_position_pct:
        return _risk_block(
            f"单票仓位 {single_position_pct:.2%} 超过上限 {max_single_position_pct:.2%}",
            single_position_pct=float(single_position_pct),
            max_single_position_pct=float(max_single_position_pct),
            ts_code=ts_code,
        )

    if total_cost_value > 0:
        drawdown_pct = max(Decimal("0"), (total_cost_value - total_market_value) / total_cost_value)
        effective_drawdown = max(drawdown_pct, max_single_drawdown)
        if max_drawdown_pct > 0 and effective_drawdown > max_drawdown_pct:
            return _risk_block(
                f"当前回撤 {effective_drawdown:.2%} 超过上限 {max_drawdown_pct:.2%}",
                drawdown_pct=float(effective_drawdown),
                max_drawdown_pct=float(max_drawdown_pct),
            )

    cash_pct = projected_cash / total_asset
    if normalized_action == "buy" and min_cash_pct > 0 and cash_pct < min_cash_pct:
        return _risk_block(
            f"下单后现金比例 {cash_pct:.2%} 低于下限 {min_cash_pct:.2%}",
            cash_pct=float(cash_pct),
            min_cash_pct=float(min_cash_pct),
        )

    return _risk_pass(
        "风控检查通过",
        position_pct=float(position_pct),
        single_position_pct=float(single_position_pct),
        drawdown_pct=float(max_single_drawdown),
        cash_pct=float(cash_pct),
        total_asset=float(total_asset),
    )


# ============ 风控参数（与 SKILL.md 一致） ============

RISK_PARAMS = {
    "max_position_pct": 0.80,       # 总持仓上限 80%
    "max_single_position_pct": 0.20, # 单股上限 20%
    "max_total_position_pct": 0.80, # 兼容旧字段：总持仓上限 80%
    "min_cash_pct": 0.20,           # 最低现金 20%
    "stop_loss_pct": 0.05,         # 固定止损 5%
    "trailing_activate_pct": 0.05,  # 动态止盈激活 5%
    "trailing_drawdown_pct": 0.06,  # 回撤触发 6%
    "max_drawdown_pct": 0.08,       # 账户最大回撤 -8%
    "no_chase_pct": 0.05,           # 追高限制 +5%
}


# ============ xtquant IPC 配置 ============

XTQUANT_PATH = r"C:\国金证券QMT交易端\userdata_mini"
XTQUANT_ACCOUNT = "8886680330"


@dataclass
class TradeOrder:
    """交易订单"""
    ts_code: str
    name: str
    action: str  # "buy" or "sell"
    shares: int
    price: Decimal
    trade_time: datetime
    order_id: Optional[str] = None


@dataclass
class TradeResult:
    """交易结果"""
    success: bool
    order: TradeOrder
    message: str
    realized_pnl: Optional[Decimal] = None
    fully_cleared: bool = False


class QMTTrader:
    """
    QMT 交易接口封装（QMT 实盘已下线 → 仅模拟盘模式）

    默认 dry_run=True（不连接，只模拟返回）。
    dry_run=False 已不可用，QMT SSH/xtquant 实盘连接已于 2026-05-21 移除。
    """

    ACCOUNT_ID = XTQUANT_ACCOUNT

    def __init__(self, dry_run: bool = True):
        if not dry_run:
            raise RuntimeError(
                "QMT 实盘已下线（2026-05-21），SSH/xtquant 实盘连接已移除。"
                "当前仅支持 dry_run=True 模拟盘模式。"
            )
        self.dry_run = dry_run
        self._connected = False
        self._xt: Optional[Any] = None
        self._account: Optional[Any] = None
        self._session_id: Optional[int] = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    @staticmethod
    def _to_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
        """将接口返回值安全转 Decimal。"""
        if value is None:
            return default
        try:
            return Decimal(str(value))
        except Exception:
            return default

    @staticmethod
    def _normalize_ts_code(stock_code: str) -> str:
        """将股票代码转换为标准格式（如 001338.SZ）。"""
        if not stock_code:
            return stock_code
        code = str(stock_code).strip()
        return code

    def connect(self) -> bool:
        """QMT 实盘已下线，仅 dry_run 模式可用。"""
        logger.info("[QMT] dry_run 模式（QMT 实盘已下线）")
        self._connected = True
        return True

    def disconnect(self) -> None:
        """断开 QMT 连接"""
        if self._xt is not None and self._connected:
            try:
                self._xt.stop()
            except Exception as exc:
                logger.warning("[QMT] xtquant stop() 异常: %s", exc)
        self._connected = False
        self._xt = None
        self._account = None

    def _ensure_connected(self) -> None:
        if not self._connected:
            raise RuntimeError("QMT 未连接，请先调用 connect()")

    def buy(
        self,
        ts_code: str,
        name: str,
        shares: int,
        price: Decimal,
        trade_time: Optional[datetime] = None,
    ) -> TradeResult:
        """
        买入股票

        Args:
            ts_code: 股票代码（带后缀，如 600519.SH）
            name: 股票名称
            shares: 买入股数
            price: 买入价格
            trade_time: 交易时间，默认当前

        Returns:
            TradeResult
        """
        if not self._connected:
            return TradeResult(
                success=False,
                order=TradeOrder(
                    ts_code=ts_code, name=name, action="buy",
                    shares=shares, price=price,
                    trade_time=trade_time or datetime.now(),
                ),
                message="QMT 未连接",
            )

        logger.info(f"[QMT] 买入: {name} {shares}股 @ {price}")
        if self.dry_run:
            return TradeResult(
                success=True,
                order=TradeOrder(
                    ts_code=ts_code, name=name, action="buy",
                    shares=shares, price=price,
                    trade_time=trade_time or datetime.now(),
                ),
                message="dry_run 模拟买入成功",
            )

        self._ensure_connected()

        try:
            risk = self.check_risk(ts_code, "buy", shares, price)
            if not risk.get("allowed"):
                return TradeResult(
                    success=False,
                    order=TradeOrder(
                        ts_code=ts_code, name=name, action="buy",
                        shares=shares, price=price,
                        trade_time=trade_time or datetime.now(),
                    ),
                    message=f"买入风控未通过: {risk.get('reason')}",
                )

            order_id = self._xt.order_stock(
                account=self._account,
                stock_code=ts_code,
                price=float(price),
                amount=0,  # 0 表示按数量下单
                quantity=shares,
                order_type=0,  # 0=上海 limit, 1=深圳 limit
                price_type=0,   # 0=普通 limit
            )
            logger.info(f"[QMT] 买入委托成功 order_id={order_id}")
            return TradeResult(
                success=True,
                order=TradeOrder(
                    ts_code=ts_code, name=name, action="buy",
                    shares=shares, price=price,
                    trade_time=trade_time or datetime.now(),
                    order_id=str(order_id) if order_id else None,
                ),
                message=f"买入委托已提交 order_id={order_id}",
            )
        except Exception as exc:
            logger.exception("[QMT] 买入失败 ts_code=%s", ts_code)
            return TradeResult(
                success=False,
                order=TradeOrder(
                    ts_code=ts_code, name=name, action="buy",
                    shares=shares, price=price,
                    trade_time=trade_time or datetime.now(),
                ),
                message=f"买入失败: {exc}",
            )

    def sell(
        self,
        ts_code: str,
        name: str,
        shares: int,
        price: Decimal,
        trade_time: Optional[datetime] = None,
        force_clear: bool = False,
    ) -> TradeResult:
        """
        卖出股票

        Args:
            ts_code: 股票代码
            name: 股票名称
            shares: 卖出股数
            price: 卖出价格
            trade_time: 交易时间
            force_clear: 是否强制清仓

        Returns:
            TradeResult
        """
        if not self._connected:
            return TradeResult(
                success=False,
                order=TradeOrder(
                    ts_code=ts_code, name=name, action="sell",
                    shares=shares, price=price,
                    trade_time=trade_time or datetime.now(),
                ),
                message="QMT 未连接",
            )

        logger.info(f"[QMT] 卖出: {name} {shares}股 @ {price}")
        if self.dry_run:
            return TradeResult(
                success=True,
                order=TradeOrder(
                    ts_code=ts_code, name=name, action="sell",
                    shares=shares, price=price,
                    trade_time=trade_time or datetime.now(),
                ),
                message="dry_run 模拟卖出成功",
                fully_cleared=force_clear,
            )

        self._ensure_connected()

        try:
            risk = self.check_risk(ts_code, "sell", shares, price)
            if not risk.get("allowed"):
                return TradeResult(
                    success=False,
                    order=TradeOrder(
                        ts_code=ts_code, name=name, action="sell",
                        shares=shares, price=price,
                        trade_time=trade_time or datetime.now(),
                    ),
                    message=f"卖出风控未通过: {risk.get('reason')}",
                )

            order_id = self._xt.order_stock(
                account=self._account,
                stock_code=ts_code,
                price=float(price),
                amount=0,
                quantity=shares,
                order_type=0,
                price_type=0,
            )
            logger.info(f"[QMT] 卖出委托成功 order_id={order_id}")
            result = TradeResult(
                success=True,
                order=TradeOrder(
                    ts_code=ts_code, name=name, action="sell",
                    shares=shares, price=price,
                    trade_time=trade_time or datetime.now(),
                    order_id=str(order_id) if order_id else None,
                ),
                message=f"卖出委托已提交 order_id={order_id}",
                fully_cleared=force_clear,
            )
            return result
        except Exception as exc:
            logger.exception("[QMT] 卖出失败 ts_code=%s", ts_code)
            return TradeResult(
                success=False,
                order=TradeOrder(
                    ts_code=ts_code, name=name, action="sell",
                    shares=shares, price=price,
                    trade_time=trade_time or datetime.now(),
                ),
                message=f"卖出失败: {exc}",
            )

    def cancel(self, order_id: str) -> dict:
        """撤单"""
        if self.dry_run:
            logger.info("[QMT] dry_run 撤单: %s", order_id)
            return {"success": True, "message": "dry_run 模拟撤单成功", "order_id": order_id}
        self._ensure_connected()
        try:
            ret = self._xt.cancel_order(order_id)
            return {"success": ret == 0, "message": f"撤单返回 {ret}", "order_id": order_id}
        except Exception as exc:
            logger.exception("[QMT] 撤单失败 order_id=%s", order_id)
            return {"success": False, "message": str(exc), "order_id": order_id}

    def query_asset(self) -> dict:
        """查询资产"""
        if self.dry_run:
            logger.info("[QMT] dry_run 查询资产")
            return {"account_id": self.ACCOUNT_ID, "cash": "0", "total_asset": "0"}
        self._ensure_connected()
        try:
            asset = self._xt.query_stock_asset(self._account)
            if asset is None:
                return {"account_id": self.ACCOUNT_ID, "cash": "0", "total_asset": "0"}
            return {
                "account_id": asset.account_id,
                "cash": str(asset.cash),
                "total_asset": str(asset.total_asset),
            }
        except Exception as exc:
            logger.exception("[QMT] query_asset 失败")
            raise RuntimeError(f"query_asset 失败: {exc}") from exc

    def query_positions(self) -> List[dict]:
        """查询全部持仓"""
        if self.dry_run:
            logger.info("[QMT] dry_run 查询持仓列表")
            return []
        self._ensure_connected()
        try:
            positions = self._xt.query_stock_positions(self._account)
            result = []
            for p in positions:
                result.append({
                    "ts_code": p.stock_code,
                    "volume": p.volume,
                    "can_use_volume": p.can_use_volume,
                    "open_price": p.open_price,
                })
            return result
        except Exception as exc:
            logger.exception("[QMT] query_positions 失败")
            raise RuntimeError(f"query_positions 失败: {exc}") from exc

    def query_orders(self) -> List[dict]:
        """查询委托订单"""
        if self.dry_run:
            logger.info("[QMT] dry_run 查询订单列表")
            return []
        self._ensure_connected()
        try:
            orders = self._xt.query_stock_orders(self._account)
            result = []
            for o in orders:
                result.append({
                    "order_id": str(o.order_id),
                    "stock_code": o.stock_code,
                    "quantity": o.quantity,
                    "price": o.price,
                    "status": o.status,
                })
            return result
        except Exception as exc:
            logger.exception("[QMT] query_orders 失败")
            return []

    def query_position(self, ts_code: str) -> Optional[dict]:
        """查询单只持仓（兼容旧接口）"""
        if self.dry_run:
            logger.info(f"[QMT] dry_run 查询持仓: {ts_code}")
            return None
        for pos in self.query_positions():
            if pos.get("ts_code") == ts_code or pos.get("symbol") == ts_code:
                return pos
        return None

    def query_cash(self) -> Decimal:
        """查询可用资金（兼容旧接口）"""
        if self.dry_run:
            logger.info("[QMT] dry_run 查询资金")
            return Decimal("0")
        asset = self.query_asset()
        return self._to_decimal(
            asset.get("cash", asset.get("available_cash", asset.get("available")))
        )

    def check_risk(self, ts_code: str, action: str, shares: int, price: Decimal) -> dict:
        """
        风控检查：校验总仓位、单票仓位、成本回撤和买入后现金比例。

        Returns:
            dict with keys: allowed, reason
        """
        if self.dry_run:
            return _risk_pass("QMT dry_run 模式，跳过实盘风控", mode="dry_run")
        self._ensure_connected()

        try:
            positions = self.query_positions()
            asset = self.query_asset()
            cash = self._to_decimal(asset.get("cash", asset.get("available_cash", asset.get("available"))))
            total_asset = self._to_decimal(asset.get("total_asset", asset.get("asset", 0)))
            if total_asset <= 0:
                total_asset = self._to_decimal(asset.get("market_value", 0)) + cash
            return _evaluate_order_risk(
                ts_code=ts_code,
                action=action,
                shares=shares,
                price=price,
                positions=positions,
                cash=cash,
                total_asset=total_asset,
                risk_params=getattr(self, "risk_params", RISK_PARAMS),
            )
        except RuntimeError:
            raise
        except Exception as exc:
            logger.exception("[QMT] 风控检查失败 ts_code=%s", ts_code)
            return _risk_block(f"风控检查失败: {exc}")


# ============ QMT 实盘已下线 ============


class QMTTraderSSH:
    """
    QMT 实盘已下线（2026-05-21），SSH 远程执行模式不可用。
    当前仅支持模拟盘（dry_run=True）模式。
    """

    def __init__(self, dry_run: bool = True):
        if not dry_run:
            raise RuntimeError(
                "QMT 实盘已下线（2026-05-21），SSH/xtquant 实盘连接已移除。"
                "请使用 dry_run=True 模拟盘模式。"
            )
        self.dry_run = dry_run
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> bool:
        logger.info("[QMT-SSH] dry_run 模式（QMT 实盘已下线）")
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def buy(self, *args, **kwargs):
        raise RuntimeError("QMT 实盘已下线，SSH 买入不可用")

    def sell(self, *args, **kwargs):
        raise RuntimeError("QMT 实盘已下线，SSH 卖出不可用")

    def cancel(self, *args, **kwargs):
        raise RuntimeError("QMT 实盘已下线，SSH 撤单不可用")

    def query_positions(self, *args, **kwargs):
        raise RuntimeError("QMT 实盘已下线，SSH 持仓查询不可用")

    def query_cash(self, *args, **kwargs):
        raise RuntimeError("QMT 实盘已下线，SSH 资金查询不可用")

    def check_risk(self, *args, **kwargs):
        raise RuntimeError("QMT 实盘已下线，SSH 风控检查不可用")
