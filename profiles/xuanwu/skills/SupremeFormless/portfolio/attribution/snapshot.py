from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Mapping

import psycopg

from skills.SupremeFormless.core.settings import get_db_url


def write_holding_snapshot(holdings: Iterable[Mapping[str, Any]], snapshot_date: date | None = None) -> int:
    """写入日度持仓快照到 public.portfolio_snapshot_daily。

    Args:
        holdings: 持仓列表，元素至少包含 ts_code，支持字段：
            - ts_code / stock_code
            - name
            - quantity / shares
            - cost_price
            - current_price
        snapshot_date: 快照日期，默认当天。

    Returns:
        实际写入（upsert）的记录条数。
    """
    rows = list(holdings)
    if not rows:
        return 0

    target_date = snapshot_date or date.today()

    normalized: list[tuple[date, str, str | None, int, float, float, float, float]] = []
    total_market_value = 0.0

    for item in rows:
        ts_code = str(item.get("ts_code") or item.get("stock_code") or "").strip()
        if not ts_code:
            continue
        quantity = int(item.get("quantity") if item.get("quantity") is not None else item.get("shares", 0) or 0)
        cost_price = float(item.get("cost_price") or 0.0)
        current_price = float(item.get("current_price") or 0.0)
        market_value = float(quantity * current_price)
        total_market_value += market_value
        normalized.append(
            (
                target_date,
                ts_code,
                item.get("name"),
                quantity,
                cost_price,
                current_price,
                market_value,
                0.0,
            )
        )

    if not normalized:
        return 0

    weighted_rows = [
        (
            d,
            code,
            name,
            qty,
            cp,
            cur,
            mv,
            (mv / total_market_value) if total_market_value > 0 else 0.0,
        )
        for d, code, name, qty, cp, cur, mv, _ in normalized
    ]

    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO public.portfolio_snapshot_daily (
                    snapshot_date, ts_code, name, quantity, cost_price,
                    current_price, market_value, position_weight
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (snapshot_date, ts_code)
                DO UPDATE SET
                    name = EXCLUDED.name,
                    quantity = EXCLUDED.quantity,
                    cost_price = EXCLUDED.cost_price,
                    current_price = EXCLUDED.current_price,
                    market_value = EXCLUDED.market_value,
                    position_weight = EXCLUDED.position_weight,
                    updated_at = now()
                """,
                weighted_rows,
            )
        conn.commit()

    return len(weighted_rows)
