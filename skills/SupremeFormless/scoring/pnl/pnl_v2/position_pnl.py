"""
position_pnl.py — 维度 B: 当前持仓浮盈评分

基于 portfolio_holding 持仓数据 + stock_daily 实时收盘价
计算当前浮盈率 pnl_pct、持仓天数，并映射为浮盈分数。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row


def fetch_portfolio_holdings(
    conn: Optional[psycopg.Connection] = None,
) -> list[dict[str, Any]]:
    """获取当前所有活跃持仓。

    Returns:
        [
            {
                'ts_code': str,
                'shares': int,
                'cost_price': float,
                'buy_date': date,
            }, ...
        ]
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
            SELECT ts_code, shares, cost_price, buy_date
            FROM public.portfolio_holding
            WHERE status = 'active'
               OR status IS NULL
            """
        )
        rows = cur.fetchall()
    finally:
        if close_conn:
            conn.close()

    result = []
    for r in rows:
        result.append({
            "ts_code": str(r["ts_code"]),
            "shares": int(r["shares"]),
            "cost_price": float(r["cost_price"]),
            "buy_date": r["buy_date"] if isinstance(r["buy_date"], date) else r["buy_date"].date(),
        })
    return result


def get_latest_close_price(
    ts_code: str,
    trade_date: Optional[str] = None,
    conn: Optional[psycopg.Connection] = None,
) -> Optional[float]:
    """从 stock_daily 获取指定股票的最新收盘价。

    Args:
        ts_code: 股票代码
        trade_date: 可选，指定交易日（格式 'YYYYMMDD'）。None 则取最新。
        conn: 可选数据库连接

    Returns:
        最新收盘价（float），若无数据则返回 None。
    """
    close_conn = False
    if conn is None:
        from skills.SupremeFormless.core.settings import get_db_url
        conn = psycopg.connect(get_db_url(), row_factory=dict_row)
        close_conn = True

    try:
        cur = conn.cursor()
        if trade_date:
            cur.execute(
                """
                SELECT close FROM public.stock_daily
                WHERE ts_code = %s AND trade_date <= %s
                  AND close IS NOT NULL
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (ts_code, trade_date),
            )
        else:
            cur.execute(
                """
                SELECT close FROM public.stock_daily
                WHERE ts_code = %s AND close IS NOT NULL
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (ts_code,),
            )
        row = cur.fetchone()
        return float(row["close"]) if row else None
    finally:
        if close_conn:
            conn.close()


def calc_float_pnl_score(
    ts_code: str,
    trade_date: Optional[str] = None,
    conn: Optional[psycopg.Connection] = None,
) -> dict[str, Any]:
    """计算指定股票的当前浮盈评分（维度 B 分数）。

    Args:
        ts_code: 股票代码
        trade_date: 可选交易日，格式 'YYYYMMDD'
        conn: 可选数据库连接

    Returns:
        {
            'score': float,          # 浮盈分数 (0-30)
            'float_pnl_pct': float,  # 浮盈率（%）
            'hold_days': int,        # 已持仓天数
            'current_price': float,  # 当前价格
            'cost_price': float,     # 持仓成本
            'in_portfolio': bool,    # 是否在持仓中
        }
        若未持仓，返回 in_portfolio=False, score=0。
    """
    close_conn = False
    if conn is None:
        from skills.SupremeFormless.core.settings import get_db_url
        conn = psycopg.connect(get_db_url(), row_factory=dict_row)
        close_conn = True

    try:
        cur = conn.cursor()
        # 查询持仓
        cur.execute(
            """
            SELECT ts_code, shares, cost_price, buy_date
            FROM public.portfolio_holding
            WHERE ts_code = %s
              AND (status = 'active' OR status IS NULL)
            """,
            (ts_code,),
        )
        holding = cur.fetchone()
    finally:
        if close_conn:
            conn.close()

    if not holding:
        return {
            "score": 0.0,
            "float_pnl_pct": 0.0,
            "hold_days": 0,
            "current_price": 0.0,
            "cost_price": 0.0,
            "in_portfolio": False,
        }

    cost_price = float(holding["cost_price"])
    buy_date = holding["buy_date"] if isinstance(holding["buy_date"], date) else holding["buy_date"].date()

    # 获取最新收盘价
    current_price = get_latest_close_price(ts_code, trade_date)
    if current_price is None or current_price == 0:
        return {
            "score": 0.0,
            "float_pnl_pct": 0.0,
            "hold_days": 0,
            "current_price": 0.0,
            "cost_price": cost_price,
            "in_portfolio": True,
            "error": "no_price_data",
        }

    # 计算浮盈率
    float_pnl_pct = (current_price - cost_price) / cost_price * 100.0

    # 计算持仓天数
    ref_date = date.today()
    if trade_date:
        try:
            if len(trade_date) == 8:
                ref_date = date(int(trade_date[:4]), int(trade_date[4:6]), int(trade_date[6:8]))
            elif "-" in trade_date:
                ref_date = date.fromisoformat(trade_date)
        except (ValueError, IndexError):
            ref_date = date.today()
    hold_days = (ref_date - buy_date).days
    if hold_days < 0:
        hold_days = 0

    # 浮盈 -> 分数映射（0-25分，按计划公式）
    if float_pnl_pct >= 10:
        score_b1 = 25.0
    elif float_pnl_pct >= 5:
        score_b1 = 20.0 + (float_pnl_pct - 5.0) * 1.0
    elif float_pnl_pct >= 0:
        score_b1 = 15.0 + float_pnl_pct * 1.0
    elif float_pnl_pct >= -5:
        score_b1 = 10.0 + (float_pnl_pct + 5.0) * 1.0
    else:
        score_b1 = max(0.0, 10.0 + (float_pnl_pct + 5.0) * 0.5)

    # 持仓天数加成（0-5分）
    if hold_days < 3 and float_pnl_pct > 0:
        days_bonus = 2.0
    elif hold_days >= 10 and float_pnl_pct > 0:
        days_bonus = 5.0
    elif hold_days >= 10 and float_pnl_pct < 0:
        days_bonus = 0.0
    else:
        days_bonus = 3.0

    score_b = score_b1 + days_bonus
    score_b = max(0.0, min(30.0, score_b))

    return {
        "score": round(score_b, 2),
        "float_pnl_pct": round(float_pnl_pct, 4),
        "hold_days": hold_days,
        "current_price": round(current_price, 4),
        "cost_price": round(cost_price, 4),
        "in_portfolio": True,
    }
