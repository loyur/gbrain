# -*- coding: utf-8 -*-
"""
数据获取层 — 从 DB 拉取交易记录、持仓、历史持仓。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
import sys
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url

ensure_project_paths()


def fetch_trades(limit: int = 5000) -> list[dict]:
    """从 stock_trades 获取交易记录。

    trade_type 包含：买入、卖出、融资买入、融资卖出等。
    """
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, ts_code, code, name, trade_type, quantity, price, trade_date, notes
                   FROM stock_trades
                   ORDER BY trade_date DESC LIMIT %s""",
                (limit,),
            )
            return cur.fetchall()


def fetch_current_holdings() -> list[dict]:
    """获取当前持仓。"""
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT ts_code, name, shares, cost_price, current_price, pnl, pnl_pct, status
                   FROM portfolio_holding
                   WHERE status = 'active' AND shares > 0
                   ORDER BY (pnl_pct::numeric) DESC"""
            )
            return cur.fetchall()


def fetch_historical_holdings() -> list[dict]:
    """获取历史持仓（已平仓）。"""
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT ts_code, name, shares, cost_price, current_price, pnl, pnl_pct,
                          buy_date, sell_date, status, close_reason, closed_at
                   FROM portfolio_holding_history
                   WHERE status = 'closed'
                   ORDER BY closed_at DESC"""
            )
            return cur.fetchall()


def fetch_wisdom_trades() -> list[dict]:
    """获取外部交易的智慧记录。"""
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, ts_code, name, buy_date, sell_date, buy_price, sell_price, quantity,
                          pnl_pct, pnl_category, pattern, volume_profile
                   FROM trade_wisdom
                   ORDER BY buy_date DESC"""
            )
            return cur.fetchall()
