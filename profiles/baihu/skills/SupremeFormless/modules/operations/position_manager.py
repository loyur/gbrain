from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row

import sys
from pathlib import Path

WORKSPACE_ROOT = Path.home() / '.hermes' / 'workspace'
# Add workspace root first for SupremeFormless as the package, not a directory
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

try:
    from skills.SupremeFormless.core.settings import get_db_url
except ImportError:
    get_db_url = None  # Graceful fallback when SupremeFormless not available

from .position_lifecycle import ensure_lifecycle_schema
from skills.SupremeFormless.portfolio.cash_balance import read_cash_breakdown


def _get_conn(conn=None) -> psycopg.Connection:
    if conn is not None:
        return conn
    return psycopg.connect(get_db_url())


def ensure_schemas(conn: psycopg.Connection, commit: bool = True) -> None:
    """Create all required portfolio tables if they do not exist."""
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS public.portfolio_holding (
                id BIGSERIAL PRIMARY KEY,
                ts_code TEXT NOT NULL,
                name TEXT,
                shares INT DEFAULT 0,
                cost_price NUMERIC(14,4) DEFAULT 0,
                current_price NUMERIC(14,4) DEFAULT 0,
                pnl NUMERIC(14,2) DEFAULT 0,
                pnl_pct NUMERIC(8,4) DEFAULT 0,
                update_time TIMESTAMP DEFAULT now(),
                peak_price NUMERIC(14,4),
                trailing_stop_price NUMERIC(14,4)
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS public.portfolio_cash_balance (
                ts_code TEXT PRIMARY KEY DEFAULT 'FUND_CASH',
                cash_amount NUMERIC(14,2) DEFAULT 0,
                update_time TIMESTAMP DEFAULT now()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS public.portfolio_capital_events (
                event_time TIMESTAMP DEFAULT now(),
                account_name TEXT,
                note TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS public.stock_trades (
                id SERIAL PRIMARY KEY,
                ts_code TEXT NOT NULL,
                name TEXT,
                trade_type TEXT NOT NULL,
                shares INT NOT NULL,
                price NUMERIC(14,4) NOT NULL,
                trade_time TIMESTAMP,
                notes TEXT,
                source_trade_id TEXT,
                fee NUMERIC(14,4),
                net_amount NUMERIC(14,4),
                created_at TIMESTAMP DEFAULT now()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS public.pending_carry (
                id SERIAL PRIMARY KEY,
                ts_code TEXT NOT NULL,
                name TEXT,
                carry_shares INT NOT NULL,
                carry_amount NUMERIC(14,2) NOT NULL,
                status TEXT DEFAULT 'pending',
                source_trade_id TEXT,
                sell_trade_time TIMESTAMP,
                created_at TIMESTAMP DEFAULT now(),
                cleared_at TIMESTAMP
            )
        """)
        cur.execute("""
            ALTER TABLE public.pending_carry
                ADD COLUMN IF NOT EXISTS source_trade_id TEXT,
                ADD COLUMN IF NOT EXISTS sell_trade_time TIMESTAMP
        """)
        ensure_lifecycle_schema(conn, commit=False)
    if commit:
        conn.commit()


def _get_all_holdings(conn: psycopg.Connection) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            SELECT ts_code, name, shares, cost_price, current_price,
                   pnl, pnl_pct, update_time, peak_price, trailing_stop_price,
                   buy_date, sell_date, status
            FROM public.portfolio_holding
            WHERE COALESCE(status, 'active') = 'active'
              AND shares > 0
            ORDER BY ts_code, buy_date DESC NULLS LAST, id DESC
        """)
        return [dict(row) for row in cur.fetchall()]


def get_all_holdings(conn=None) -> list[dict]:
    """Query all portfolio holdings with shares > 0."""
    if conn is not None:
        return _get_all_holdings(conn)
    with psycopg.connect(get_db_url()) as db_conn:
        return _get_all_holdings(db_conn)


def _get_cash_balance(conn: psycopg.Connection) -> float:
    return float(read_cash_breakdown(conn).own_cash)


def get_cash_balance(conn=None) -> float:
    """Get current cash balance from portfolio_cash_balance."""
    if conn is not None:
        return _get_cash_balance(conn)
    with psycopg.connect(get_db_url()) as db_conn:
        return _get_cash_balance(db_conn)


def _get_cash_balance_breakdown(conn: psycopg.Connection) -> dict[str, float | bool]:
    return read_cash_breakdown(conn).as_float_dict()


def get_cash_balance_breakdown(conn=None) -> dict[str, float | bool]:
    """Get own cash, margin usage, and net cash for margin accounts."""
    if conn is not None:
        return _get_cash_balance_breakdown(conn)
    with psycopg.connect(get_db_url()) as db_conn:
        return _get_cash_balance_breakdown(db_conn)


def _get_total_assets(conn: psycopg.Connection) -> float:
    holdings = _get_all_holdings(conn)
    cash = _get_cash_balance(conn)
    total = cash
    for h in holdings:
        price = float(h.get('current_price') or 0)
        shares = int(h.get('shares') or 0)
        total += price * shares
    return total


def get_total_assets(conn=None) -> float:
    """Sum of all holding market values + cash balance."""
    if conn is not None:
        return _get_total_assets(conn)
    with psycopg.connect(get_db_url()) as db_conn:
        return _get_total_assets(db_conn)


def _get_position_weight(ts_code: str, conn: psycopg.Connection) -> float:
    total = _get_total_assets(conn)
    if total <= 0:
        return 0.0
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            SELECT COALESCE(SUM(shares * current_price), 0) AS market_value
            FROM public.portfolio_holding
            WHERE ts_code = %s
              AND COALESCE(status, 'active') = 'active'
              AND shares > 0
        """, (ts_code,))
        row = cur.fetchone()
    if not row:
        return 0.0
    market_value = float(row['market_value'] or 0)
    return market_value / total * 100


def get_position_weight(ts_code: str, conn=None) -> float:
    """Single stock weight as percentage of total assets."""
    if conn is not None:
        return _get_position_weight(ts_code, conn)
    with psycopg.connect(get_db_url()) as db_conn:
        return _get_position_weight(ts_code, db_conn)

def update_realtime_prices(conn, holdings: list[dict], price_map: dict) -> None:
    """Update current_price, pnl, pnl_pct for holdings based on price_map."""
    for h in holdings:
        ts_code = h.get('ts_code')
        price = price_map.get(ts_code)
        if price is None:
            continue
        cost = float(h.get('cost_price') or 0)
        shares = int(h.get('shares') or 0)
        pnl = (price - cost) * shares
        pnl_pct = ((price - cost) / cost * 100) if cost > 0 else 0.0

        with conn.cursor() as cur:
            cur.execute("""
                UPDATE public.portfolio_holding
                SET current_price = %s, pnl = %s, pnl_pct = %s, update_time = now()
                WHERE ts_code = %s
                  AND COALESCE(status, 'active') = 'active'
                  AND COALESCE(shares, 0) > 0
            """, (price, pnl, pnl_pct, ts_code))
    conn.commit()


def _get_capital_events(conn: psycopg.Connection, event_type: str | None = None,
                        start_date: date | None = None, end_date: date | None = None) -> list[dict]:
    conditions = []
    params: list[Any] = []

    if event_type:
        conditions.append("account_name = %s")
        params.append(event_type)
    if start_date:
        conditions.append("DATE(event_time) >= %s")
        params.append(start_date)
    if end_date:
        conditions.append("DATE(event_time) <= %s")
        params.append(end_date)

    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"""
            SELECT event_time, account_name, note
            FROM public.portfolio_capital_events
            {where}
            ORDER BY event_time DESC
        """, params)
        rows = [dict(row) for row in cur.fetchall()]
    result: list[dict] = []
    for row in rows:
        event_time = row.get('event_time')
        result.append(
            {
                'event_time': event_time,
                'event_date': event_time.date() if event_time else None,
                'event_type': row.get('account_name'),
                'name': row.get('account_name'),
                'description': row.get('note'),
            }
        )
    return result


def get_capital_events(conn=None, event_type: str | None = None,
                       start_date: date | None = None, end_date: date | None = None) -> list[dict]:
    """Query capital events with optional filters."""
    if conn is not None:
        return _get_capital_events(conn, event_type, start_date, end_date)
    with psycopg.connect(get_db_url()) as db_conn:
        return _get_capital_events(db_conn, event_type, start_date, end_date)


def _get_realized_pnl_summary(conn: psycopg.Connection) -> dict:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                COALESCE(
                    SUM(
                        CASE
                            WHEN account_name = 'realized_profit'
                            THEN COALESCE(NULLIF(substring(note from 'amount=([+-]?\\d+(?:\\.\\d+)?)'), '')::numeric, 0)
                            ELSE 0
                        END
                    ),
                    0
                ) AS total_profit,
                COALESCE(
                    SUM(
                        CASE
                            WHEN account_name = 'realized_loss'
                            THEN COALESCE(NULLIF(substring(note from 'amount=([+-]?\\d+(?:\\.\\d+)?)'), '')::numeric, 0)
                            ELSE 0
                        END
                    ),
                    0
                ) AS total_loss
            FROM public.portfolio_capital_events
            WHERE account_name IN ('realized_profit', 'realized_loss')
              AND (note IS NULL OR note NOT LIKE '%%consumed=true%%')
        """)
        row = cur.fetchone()
    total_profit = float(row[0]) if row else 0.0
    total_loss = float(row[1]) if row else 0.0
    return {
        'total_profit': total_profit,
        'total_loss': total_loss,
        'net_realized': total_profit - total_loss,
    }


def get_realized_pnl_summary(conn=None) -> dict:
    """Sum of realized profits and losses from capital events."""
    if conn is not None:
        return _get_realized_pnl_summary(conn)
    with psycopg.connect(get_db_url()) as db_conn:
        return _get_realized_pnl_summary(db_conn)

def get_profit_extractions(conn=None) -> list[dict]:
    """Query profit extraction events."""
    return get_capital_events(conn, event_type='profit_extraction')
