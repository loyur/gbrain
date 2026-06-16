# -*- coding: utf-8 -*-
"""
交易指标计算 — 胜率、盈亏比、持仓天数分布、交易频次等。
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


def compute_metrics(trades: list[dict], holdings: list[dict], history: list[dict]) -> dict:
    """计算交易统计指标。

    Args:
        trades: stock_trades 原始记录
        holdings: 当前持仓
        history: 历史持仓

    Returns:
        各项指标的 dict。
    """
    metrics = {}

    # 交易总量
    total_trades = len(trades)
    metrics["total_trades"] = total_trades

    # 按类型分类
    type_counter = Counter(t.get("trade_type", "") for t in trades)
    metrics["trade_type_distribution"] = dict(type_counter)

    # 交易标的数
    stock_counter = Counter(t.get("ts_code", t.get("code", "")) for t in trades)
    metrics["total_stocks"] = len(stock_counter)
    metrics["most_traded_stocks"] = stock_counter.most_common(10)

    # 时间范围
    dates = [t["trade_date"] for t in trades if t.get("trade_date")]
    if dates:
        metrics["earliest_date"] = str(min(dates))[:10]
        metrics["latest_date"] = str(max(dates))[:10]
        days_span = (max(dates) - min(dates)).days
        metrics["span_days"] = days_span
        metrics["avg_daily_trades"] = round(total_trades / max(days_span, 1), 2)

    # 历史持仓胜率/盈亏比
    if history:
        wins = [h for h in history if h.get("pnl_pct") is not None and float(h["pnl_pct"]) > 0]
        losses = [h for h in history if h.get("pnl_pct") is not None and float(h["pnl_pct"]) <= 0]
        total_closed = len(wins) + len(losses)
        metrics["closed_trades"] = total_closed
        metrics["wins"] = len(wins)
        metrics["losses"] = len(losses)
        metrics["win_rate"] = round(len(wins) / max(total_closed, 1) * 100, 1)

        # 盈亏比
        win_pnl = [float(h["pnl_pct"]) for h in wins]
        loss_pnl = [abs(float(h["pnl_pct"])) for h in losses]
        avg_win = np.mean(win_pnl) if win_pnl else 0
        avg_loss = np.mean(loss_pnl) if loss_pnl else 0
        metrics["avg_win_pct"] = round(avg_win, 2)
        metrics["avg_loss_pct"] = round(avg_loss, 2)
        metrics["profit_loss_ratio"] = round(avg_win / max(avg_loss, 0.01), 2)

        # 持仓天数分布
        holding_days_list = []
        for h in history:
            if h.get("buy_date") and h.get("sell_date"):
                try:
                    bd = h["buy_date"] if isinstance(h["buy_date"], (datetime,)) else h["buy_date"]
                    sd = h["sell_date"] if isinstance(h["sell_date"], (datetime,)) else h["sell_date"]
                    if isinstance(bd, str):
                        bd = datetime.strptime(bd[:10], "%Y-%m-%d")
                    if isinstance(sd, str):
                        sd = datetime.strptime(sd[:10], "%Y-%m-%d")
                    days = (sd - bd).days
                    if days > 0:
                        holding_days_list.append(days)
                except (ValueError, TypeError):
                    pass
        if holding_days_list:
            metrics["avg_holding_days"] = round(np.mean(holding_days_list), 1)
            metrics["median_holding_days"] = round(float(np.median(holding_days_list)), 1)
            metrics["max_holding_days"] = int(max(holding_days_list))
            metrics["min_holding_days"] = int(min(holding_days_list))

            # 分组
            bins = [0, 3, 7, 15, 30, 60, 999]
            labels = ["1-3天", "4-7天", "8-15天", "16-30天", "31-60天", "60天+"]
            dist = [0] * len(labels)
            for d in holding_days_list:
                for i, (lo, hi) in enumerate(zip(bins[:-1], bins[1:])):
                    if lo < d <= hi:
                        dist[i] += 1
                        break
            metrics["holding_days_distribution"] = dict(zip(labels, dist))

    # 当前持仓摘要
    if holdings:
        metrics["current_holdings_count"] = len(holdings)
        total_pnl = sum(float(h.get("pnl", 0) or 0) for h in holdings)
        metrics["current_total_pnl"] = round(total_pnl, 2)
        # 集中度
        if len(holdings) > 1:
            shares_list = [float(h["shares"]) for h in holdings]
            total_shares = sum(shares_list)
            top3 = sorted(holdings, key=lambda h: float(h["shares"]), reverse=True)[:3]
            top3_pct = sum(float(h["shares"]) for h in top3) / max(total_shares, 1) * 100
            metrics["top3_concentration_pct"] = round(top3_pct, 1)

    return metrics
