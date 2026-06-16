from __future__ import annotations

import psycopg

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.portfolio.cash_balance import read_cash_breakdown, write_cash_breakdown


def write_cash_balance(cash_amount: float) -> float:
    """写入现金余额到 public.portfolio_cash_balance。"""
    amount = float(cash_amount)
    with psycopg.connect(get_db_url()) as conn:
        current = read_cash_breakdown(conn)
        write_cash_breakdown(conn, amount, current.margin_debt)
        conn.commit()
    return amount
