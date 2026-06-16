# -*- coding: utf-8 -*-
"""
行为偏差检测 — 处置效应、过度交易、追涨杀跌、锚定效应等。

参考 vibe-trading behavioral-finance skill 的思路，
结合 SupremeFormless 交易数据实现。
"""

from __future__ import annotations

import logging
from collections import defaultdict
import datetime
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


def detect_disposition_effect(trades: list[dict]) -> dict:
    """检测处置效应：盈利票持有短 vs 亏损票持有长。

    通过分析买入-卖出配对，比较盈利持仓和亏损持仓的平均天数。
    """
    result = {
        "detected": False,
        "details": {},
        "score": 5,
    }

    # 配对买入卖出
    buy_sells = _pair_buy_sells(trades)
    if len(buy_sells) < 3:
        result["details"]["note"] = "配对交易不足，无法评估"
        return result

    win_holdings = []
    loss_holdings = []
    for pair in buy_sells:
        pnl = (pair["sell_price"] / pair["buy_price"] - 1) * 100
        hold_days = pair["hold_days"]
        if pnl > 0:
            win_holdings.append(hold_days)
        else:
            loss_holdings.append(hold_days)

    if win_holdings and loss_holdings:
        avg_win = np.mean(win_holdings)
        avg_loss = np.mean(loss_holdings)
        ratio = avg_loss / max(avg_win, 1)
        result["details"] = {
            "avg_win_holding_days": round(avg_win, 1),
            "avg_loss_holding_days": round(avg_loss, 1),
            "win_count": len(win_holdings),
            "loss_count": len(loss_holdings),
            "loss_win_ratio": round(ratio, 2),
        }
        if ratio > 1.5:
            result["detected"] = True
            result["score"] = 4
            result["details"]["judgment"] = "⚠️ 存在处置效应倾向（亏损持仓天数显著大于盈利持仓）"
        elif ratio > 1.2:
            result["detected"] = True
            result["score"] = 5
            result["details"]["judgment"] = "⚠️ 轻微处置效应（亏损持仓略长于盈利）"
        else:
            result["details"]["judgment"] = "✅ 持仓天数无明显偏差"
    else:
        result["details"]["note"] = f"盈利配对={len(win_holdings)}，亏损配对={len(loss_holdings)}"

    return result


def detect_overtrading(trades: list[dict]) -> dict:
    """检测过度交易：日交易频次过高。"""
    result = {"detected": False, "details": {}, "score": 7}

    daily_counts = defaultdict(int)
    for t in trades:
        if t.get("trade_date"):
            d = str(t["trade_date"])[:10]
            daily_counts[d] += 1

    if not daily_counts:
        return result

    counts = list(daily_counts.values())
    avg_daily = np.mean(counts)
    max_daily = max(counts)
    high_days = sum(1 for c in counts if c >= 10)

    result["details"] = {
        "avg_daily_trades": round(avg_daily, 1),
        "max_daily_trades": int(max_daily),
        "trading_days": len(daily_counts),
        "high_volume_days_10plus": high_days,
    }

    if avg_daily > 15:
        result["detected"] = True
        result["score"] = 3
        result["details"]["judgment"] = "🔴 交易频率极高，日均15笔+，注意过度交易风险"
    elif avg_daily > 8:
        result["detected"] = True
        result["score"] = 5
        result["details"]["judgment"] = "🟡 交易频率偏高，日均" + str(round(avg_daily, 1)) + "笔"
    else:
        result["details"]["judgment"] = "✅ 交易频率正常"

    return result


def detect_chasing(trades: list[dict]) -> dict:
    """检测追涨杀跌：通过分析 trade_type 和 notes 中的方向判断。"""
    result = {"detected": False, "details": {}, "score": 5}

    buys = [t for t in trades if "买" in t.get("trade_type", "")]
    sells = [t for t in trades if "卖" in t.get("trade_type", "") or t.get("trade_type") == "sell"]

    if not buys and not sells:
        # fallback: 使用 quantity > 0 / < 0 判断
        buys = [t for t in trades if t.get("quantity", 0) > 0]
        sells = [t for t in trades if t.get("quantity", 0) < 0]

    result["details"] = {
        "total_buys": len(buys),
        "total_sells": len(sells),
        "buy_sell_ratio": round(len(buys) / max(len(sells), 1), 2),
    }

    # 检查 notes 中是否有追涨/恐慌相关字眼
    chase_keywords = ["追", "突破", "追涨", "怕踏空"]
    panic_keywords = ["慌", "跌", "止损", "受不了", "割"]

    chase_notes = []
    panic_notes = []
    for t in trades:
        note = str(t.get("notes", ""))
        action = "买" if "买" in t.get("trade_type", "") else "卖"
        if any(kw in note for kw in chase_keywords) and "买" in action:
            chase_notes.append(t)
        if any(kw in note for kw in panic_keywords) and "卖" in action:
            panic_notes.append(t)

    result["details"]["chase_buys"] = len(chase_notes)
    result["details"]["panic_sells"] = len(panic_notes)

    if len(chase_notes) > 5:
        result["detected"] = True
        result["score"] = 4
        result["details"]["judgment"] = "🟡 存在追涨倾向（" + str(len(chase_notes)) + "笔买入含追涨描述）"
    elif len(panic_notes) > 5:
        result["detected"] = True
        result["score"] = 4
        result["details"]["judgment"] = "🟡 存在恐慌卖出倾向（" + str(len(panic_notes)) + "笔卖出含恐慌描述）"
    else:
        result["details"]["judgment"] = "✅ 未发现明显追涨杀跌描述"

    return result


def detect_concentration(holdings: list[dict], history: list[dict]) -> dict:
    """检测集中度风险。"""
    result = {"detected": False, "details": {}, "score": 7}

    all_positions = list(holdings)
    if history:
        # 只取最新的历史记录
        seen = set()
        for h in history:
            code = h.get("ts_code", "")
            if code not in seen:
                seen.add(code)
                all_positions.append(h)

    if not all_positions:
        return result

    risk_stocks = []
    for h in all_positions:
        try:
            pnl = float(h.get("pnl_pct", 0) or 0)
            shares = float(h.get("shares", 0) or 0)
        except (ValueError, TypeError):
            continue
        if pnl < -20:
            risk_stocks.append({"code": h.get("ts_code", ""), "name": h.get("name", ""), "pnl_pct": pnl})
        if shares > 100000:
            if "large_position" not in result["details"]:
                result["details"]["large_position"] = []
            result["details"]["large_position"].append({"code": h.get("ts_code", ""), "name": h.get("name", ""), "shares": int(shares)})

    result["details"]["risk_stocks"] = risk_stocks[:5]

    if len(risk_stocks) >= 3:
        result["detected"] = True
        result["score"] = 4
        result["details"]["judgment"] = "🔴 多个标的亏损超过20%，注意集中度风险"
    elif risk_stocks:
        result["detected"] = True
        result["score"] = 5
        result["details"]["judgment"] = "🟡 有" + str(len(risk_stocks)) + "个标的亏损超20%"
    else:
        result["details"]["judgment"] = "✅ 集中度风险可控"

    return result


# ── 辅助 ──


def _pair_buy_sells(trades: list[dict]) -> list[dict]:
    """简单配对同一标的的买入-卖出。"""
    from collections import defaultdict

    code_trades = defaultdict(list)
    for t in trades:
        code = t.get("ts_code", t.get("code", ""))
        if code:
            code_trades[code].append(t)

    pairs = []
    for code, cts in code_trades.items():
        # 按时间排序
        cts_sorted = sorted(cts, key=lambda x: x.get("trade_date") or datetime.datetime.min)
        buys = [t for t in cts_sorted if "买" in str(t.get("trade_type", "")) or t.get("quantity", 0) > 0]
        sells = [t for t in cts_sorted if "卖" in str(t.get("trade_type", "")) or t.get("quantity", 0) < 0]

        for b, s in zip(buys, sells):
            bd = b.get("trade_date")
            sd = s.get("trade_date")
            if bd and sd and isinstance(bd, (datetime.datetime,)) and isinstance(sd, (datetime.datetime,)):
                hold_days = max((sd - bd).days, 1)
                pairs.append({
                    "code": code,
                    "buy_price": float(b.get("price", 0)),
                    "sell_price": float(s.get("price", 0)),
                    "buy_qty": float(b.get("quantity", 0)),
                    "sell_qty": float(s.get("quantity", 0)),
                    "hold_days": hold_days,
                })

    return pairs


def run_all_detections(trades: list[dict], holdings: list[dict], history: list[dict]) -> dict:
    """运行所有行为偏差检测，返回汇总结果。"""
    return {
        "disposition_effect": detect_disposition_effect(trades),
        "overtrading": detect_overtrading(trades),
        "chasing": detect_chasing(trades),
        "concentration": detect_concentration(holdings, history),
    }
