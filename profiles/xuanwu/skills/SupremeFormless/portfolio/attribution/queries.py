from __future__ import annotations

from datetime import date

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.portfolio.cash_balance import read_cash_breakdown


def get_holding_snapshot(snapshot_date: date | None = None) -> list[dict]:
    """查询某日持仓快照；默认查询最新一日。"""
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            if snapshot_date is None:
                cur.execute("SELECT MAX(snapshot_date) FROM public.portfolio_snapshot_daily")
                row = cur.fetchone()
                snapshot_date = row[0] if row and row[0] else None
                if snapshot_date is None:
                    return []

            cur.execute(
                """
                SELECT snapshot_date, ts_code, name, quantity, cost_price,
                       current_price, market_value, position_weight
                FROM public.portfolio_snapshot_daily
                WHERE snapshot_date = %s
                ORDER BY position_weight DESC, ts_code
                """,
                (snapshot_date,),
            )
            return [dict(r) for r in cur.fetchall()]


def get_latest_cash_balance() -> float:
    """读取最新自有可用现金余额。"""
    with psycopg.connect(get_db_url()) as conn:
        return float(read_cash_breakdown(conn).own_cash)


def get_cash_balance_breakdown() -> dict[str, float | bool]:
    """读取自有资金、融资使用额和净现金。"""
    with psycopg.connect(get_db_url()) as conn:
        return read_cash_breakdown(conn).as_float_dict()


def get_capital_events(limit: int = 50, event_type: str | None = None) -> list[dict]:
    """查询资金事件（按时间倒序）。"""
    safe_limit = max(1, min(int(limit), 500))
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            if event_type:
                cur.execute(
                    """
                    SELECT id, event_time, event_type, amount, affects_available_cash, note
                    FROM public.portfolio_capital_events
                    WHERE event_type = %s
                    ORDER BY event_time DESC, id DESC
                    LIMIT %s
                    """,
                    (event_type, safe_limit),
                )
            else:
                cur.execute(
                    """
                    SELECT id, event_time, event_type, amount, affects_available_cash, note
                    FROM public.portfolio_capital_events
                    ORDER BY event_time DESC, id DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
            return [dict(r) for r in cur.fetchall()]


def get_pnl_attribution(ts_code: str | None = None, limit: int = 100) -> list[dict]:
    """查询持仓盈亏归因记录（按日期倒序）。"""
    safe_limit = max(1, min(int(limit), 500))
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            if ts_code:
                cur.execute(
                    """
                    SELECT id, ts_code, as_of_date, holding_pnl, dominant_driver, commentary
                    FROM public.position_pnl_attribution
                    WHERE ts_code = %s
                    ORDER BY as_of_date DESC, id DESC
                    LIMIT %s
                    """,
                    (ts_code, safe_limit),
                )
            else:
                cur.execute(
                    """
                    SELECT id, ts_code, as_of_date, holding_pnl, dominant_driver, commentary
                    FROM public.position_pnl_attribution
                    ORDER BY as_of_date DESC, id DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
            return [dict(r) for r in cur.fetchall()]
