#!/usr/bin/env python3
"""Intraday simulated stop-profit/stop-loss checker."""
from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes
from skills.SupremeFormless.qmt.sim_trader import QMTSimTrader
from skills.SupremeFormless.qmt.strategies.stop_loss_profit import StopLossProfitStrategy

logger = logging.getLogger(__name__)


def is_trading_day(today: date | None = None) -> bool:
    """Trading-day gate using Tushare trade calendar with weekday fallback."""
    current = today or date.today()
    try:
        from skills.SupremeFormless.data.pipeline.update_tushare import is_trade_day
        if today is None:
            return is_trade_day()
        # is_trade_day() only checks today; for explicit dates use weekday fallback
        return current.weekday() < 5
    except Exception:
        return current.weekday() < 5


def _normalize_code(code: str) -> str:
    upper = code.strip().upper()
    if upper.endswith(".SH") or upper.endswith(".SZ"):
        return upper[:-3]
    if upper.startswith("SH") or upper.startswith("SZ"):
        return upper[2:]
    return upper


def enrich_positions_with_quotes(positions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    codes = [str(item["ts_code"]) for item in positions if item.get("ts_code")]
    if not codes:
        return []
    try:
        quotes = get_realtime_quotes(codes)
    except Exception as exc:
        logger.warning("实时行情获取失败，使用持仓当前价: %s", exc)
        quotes = []
    quote_map = {_normalize_code(str(q.get("code", ""))): q for q in quotes}
    enriched: list[dict[str, Any]] = []
    for position in positions:
        quote = quote_map.get(_normalize_code(str(position.get("ts_code", ""))), {})
        current_price = float(quote.get("price") or position.get("current_price") or 0)
        if current_price <= 0:
            logger.warning("跳过无有效价格持仓: %s", position.get("ts_code"))
            continue
        enriched.append(
            {
                **position,
                "name": quote.get("name") or position.get("name") or position.get("ts_code"),
                "current_price": current_price,
                "price": current_price,
                "change_pct": quote.get("change_pct"),
            }
        )
    return enriched


def run(dry_run: bool) -> dict[str, Any]:
    if not is_trading_day():
        return {"status": "skipped", "reason": "非交易日", "signals": [], "orders": []}

    trader = QMTSimTrader(dry_run=dry_run)
    positions = trader.query_positions()
    if not positions:
        return {"status": "ok", "reason": "无持仓", "signals": [], "orders": []}

    priced_positions = enrich_positions_with_quotes(positions)
    if not priced_positions:
        return {"status": "ok", "reason": "持仓无有效行情价格", "signals": [], "orders": []}

    strategy = StopLossProfitStrategy()
    signals = strategy.generate_sell_signals(priced_positions)

    # ---- ma_observe_only mode stats ----
    observe_signals = [s for s in signals if s.get("action") == "observe"]
    sell_signals = [s for s in signals if s.get("action") == "sell"]
    has_observe_only = any(s.get("ma_observe_only", False) for s in signals)

    if observe_signals or sell_signals:
        # Count by trigger type
        from collections import Counter
        observe_type_counts: Counter[str] = Counter()
        sell_type_counts: Counter[str] = Counter()
        for s in observe_signals:
            observe_type_counts[str(s.get("trigger_type", "unknown"))] += 1
        for s in sell_signals:
            sell_type_counts[str(s.get("trigger_type", "unknown"))] += 1

        logger.info(
            "📊 止盈止损信号统计: observe_only=%s, 观察信号=%d种(%s), 卖出信号=%d种(%s)",
            has_observe_only,
            len(observe_type_counts),
            dict(observe_type_counts),
            len(sell_type_counts),
            dict(sell_type_counts),
        )
        print(
            f"📊 止盈止损信号统计: observe_only={has_observe_only}, "
            f"观察信号={dict(observe_type_counts)}, "
            f"卖出信号={dict(sell_type_counts)}"
        )
    else:
        logger.info("✅ 本周期所有持仓均未触发止盈止损信号")
        print("✅ 本周期所有持仓均未触发止盈止损信号")

    # ---- Process sell signals ----
    ORDINARY_LOT = 100
    orders = []
    for signal in signals:
        if signal.get("action") != "sell":
            continue
        raw_qty = int(signal["shares"])
        # 卖出数量按 100 股向下取整（A 股最小交易单位）
        qty = (raw_qty // ORDINARY_LOT) * ORDINARY_LOT
        if qty <= 0:
            logger.info("跳过数量不足 100 股的卖出信号: %s %s",
                        signal.get("ts_code"), signal.get("reason", ""))
            continue
        result = trader.sell(
            signal["ts_code"],
            signal.get("name", signal["ts_code"]),
            qty,
            signal["price"],
        )
        orders.append(result.to_dict())

    return {
        "status": "ok",
        "dry_run": dry_run,
        "position_count": len(positions),
        "signal_count": len(signals),
        "order_count": len(orders),
        "signals": signals,
        "orders": orders,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run simulated stop-profit/stop-loss check.")
    parser.add_argument("--dry-run", action="store_true", help="Do not write DB.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    summary = run(dry_run=args.dry_run)
    print("模拟止盈止损检查摘要:")
    for key, value in summary.items():
        if key not in {"signals", "orders"}:
            print(f"- {key}: {value}")
    for signal in summary.get("signals", []):
        print(
            f"- signal: {signal.get('action')} {signal.get('ts_code')} "
            f"{signal.get('shares')} @ {signal.get('price')} reason={signal.get('reason')}"
        )
    for order in summary.get("orders", []):
        print(
            f"- order: {order['action']} {order['ts_code']} "
            f"{order['quantity']} @ {order['price']} success={order['success']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
