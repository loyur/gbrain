"""
trade_stats.py — 维度 A: 基于 stock_position_cycles 的历史交易盈亏统计

按 ts_code 从 stock_position_cycles 聚合历史已闭仓周期的统计指标：
  - avg_pnl_pct: 平均盈利率
  - win_rate: 胜率
  - profit_factor: 盈亏比（平均盈利 / 平均亏损）
  - sharpness: 修正波动指标
  - total_trades: 总样本量
  - confidence_weight: 样本置信度权重
"""

from __future__ import annotations

from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row


def fetch_trade_stats(
    ts_code: str,
    conn: Optional[psycopg.Connection] = None,
) -> dict[str, Any]:
    """从 stock_position_cycles 拉取指定股票的历史已闭仓统计数据。

    Args:
        ts_code: 股票代码（如 '300723.SZ'）
        conn: 可选数据库连接；None 时自动创建新连接

    Returns:
        包含统计指标的 dict:
        {
            'avg_pnl_pct': float,          # 平均盈利率（%）
            'win_rate': float,              # 胜率
            'profit_factor': float,         # 盈亏比
            'total_trades': int,            # 总样本量
            'confidence_weight': float,     # 样本置信度权重 [0, 1]
            'stddev_pnl': float,            # 收益率标准差
            'sharpness': float,             # 修正波动指标
            'pnl_values': list[float],      # 全部 pnl_pct 值
        }
        若该股票无记录，返回全零值但 total_trades=0。
    """
    close_conn = False
    if conn is None:
        from skills.SupremeFormless.core.settings import get_db_url
        conn = psycopg.connect(get_db_url(), row_factory=dict_row)
        close_conn = True

    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT pnl_pct
            FROM public.stock_position_cycles
            WHERE ts_code = %s
              AND pnl_pct IS NOT NULL
            ORDER BY open_date ASC
            """,
            (ts_code,),
        )
        rows = cur.fetchall()
    finally:
        if close_conn:
            conn.close()

    pnl_values = [float(r["pnl_pct"]) for r in rows]
    n = len(pnl_values)

    if n == 0:
        return {
            "avg_pnl_pct": 0.0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "total_trades": 0,
            "confidence_weight": 0.0,
            "stddev_pnl": 0.0,
            "sharpness": 0.0,
            "pnl_values": [],
        }

    from statistics import mean, stdev

    avg_pnl = mean(pnl_values)
    # 胜率
    win_count = sum(1 for p in pnl_values if p > 0)
    win_rate = win_count / n

    # 盈亏比
    win_values = [p for p in pnl_values if p > 0]
    loss_values = [p for p in pnl_values if p < 0]
    avg_win = mean(win_values) if win_values else 0.0
    avg_loss = abs(mean(loss_values)) if loss_values else 1.0
    profit_factor = avg_win / max(avg_loss, 0.01)

    # 标准差
    stddev_pnl = stdev(pnl_values) if n >= 2 else 0.0

    # 修正波动指标
    sharpness = avg_pnl / stddev_pnl if stddev_pnl > 0.0 else 0.0

    # 样本置信度权重（10 笔满权）
    confidence_weight = min(1.0, n / 10.0)

    return {
        "avg_pnl_pct": round(avg_pnl, 4),
        "win_rate": round(win_rate, 4),
        "profit_factor": round(profit_factor, 4),
        "total_trades": n,
        "confidence_weight": round(confidence_weight, 4),
        "stddev_pnl": round(stddev_pnl, 4),
        "sharpness": round(sharpness, 4),
        "pnl_values": [round(p, 4) for p in pnl_values],
    }


def fetch_all_stock_stats(
    conn: Optional[psycopg.Connection] = None,
    min_trades: int = 1,
) -> dict[str, dict[str, Any]]:
    """批量获取所有有交易记录的股票的统计指标。

    Args:
        conn: 可选数据库连接
        min_trades: 最小交易笔数过滤

    Returns:
        {ts_code: trade_stats_dict, ...}
    """
    close_conn = False
    if conn is None:
        from skills.SupremeFormless.core.settings import get_db_url
        conn = psycopg.connect(get_db_url(), row_factory=dict_row)
        close_conn = True

    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT ts_code, pnl_pct
            FROM public.stock_position_cycles
            WHERE pnl_pct IS NOT NULL
            ORDER BY ts_code, open_date ASC
            """
        )
        rows = cur.fetchall()
    finally:
        if close_conn:
            conn.close()

    # 按 ts_code 分组
    from collections import defaultdict
    from statistics import mean, stdev

    grouped: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        grouped[r["ts_code"]].append(float(r["pnl_pct"]))

    result: dict[str, dict[str, Any]] = {}
    for ts_code, pnl_values in grouped.items():
        n = len(pnl_values)
        if n < min_trades:
            continue

        avg_pnl = mean(pnl_values)
        win_count = sum(1 for p in pnl_values if p > 0)
        win_rate = win_count / n

        win_values = [p for p in pnl_values if p > 0]
        loss_values = [p for p in pnl_values if p < 0]
        avg_win = mean(win_values) if win_values else 0.0
        avg_loss = abs(mean(loss_values)) if loss_values else 1.0
        profit_factor = avg_win / max(avg_loss, 0.01)

        stddev_pnl = stdev(pnl_values) if n >= 2 else 0.0
        sharpness = avg_pnl / stddev_pnl if stddev_pnl > 0.0 else 0.0
        confidence_weight = min(1.0, n / 10.0)

        result[ts_code] = {
            "avg_pnl_pct": round(avg_pnl, 4),
            "win_rate": round(win_rate, 4),
            "profit_factor": round(profit_factor, 4),
            "total_trades": n,
            "confidence_weight": round(confidence_weight, 4),
            "stddev_pnl": round(stddev_pnl, 4),
            "sharpness": round(sharpness, 4),
        }

    return result
