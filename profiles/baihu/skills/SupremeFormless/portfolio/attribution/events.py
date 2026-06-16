from __future__ import annotations

from decimal import Decimal

import psycopg

from skills.SupremeFormless.core.settings import get_db_url


def log_capital_event(event_type: str, amount: float, note: str = "") -> int:
    """记录资金事件到 public.portfolio_capital_events。

    Returns:
        新增记录的 id。
    """
    etype = str(event_type or "").strip()
    if not etype:
        raise ValueError("event_type 不能为空")

    amt = Decimal(str(amount))
    affects_available_cash = etype not in {"realized_profit", "realized_loss"}

    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.portfolio_capital_events (
                    event_type, amount, account_name, affects_available_cash, note
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (etype, amt, etype, affects_available_cash, note),
            )
            row = cur.fetchone()
        conn.commit()
    return int(row[0])
