"""Persistence helpers for trade_wisdom records."""

from __future__ import annotations

import json
from typing import Any

UPSERT_SQL = """
INSERT INTO public.trade_wisdom (
    ts_code,
    name,
    source,
    source_file,
    buy_date,
    sell_date,
    buy_price,
    sell_price,
    quantity,
    pnl_pct,
    pnl_category,
    trend_score,
    crowding_penalty,
    market_penalty,
    quality_bonus,
    sector_heat,
    pattern,
    volume_profile,
    feature_vector
) VALUES (
    %(ts_code)s,
    %(name)s,
    %(source)s,
    %(source_file)s,
    %(buy_date)s,
    %(sell_date)s,
    %(buy_price)s,
    %(sell_price)s,
    %(quantity)s,
    %(pnl_pct)s,
    %(pnl_category)s,
    %(trend_score)s,
    %(crowding_penalty)s,
    %(market_penalty)s,
    %(quality_bonus)s,
    %(sector_heat)s,
    %(pattern)s,
    %(volume_profile)s,
    %(feature_vector)s::jsonb
)
ON CONFLICT (ts_code, buy_date, sell_date, source_file) DO NOTHING
"""


def write_wisdom(conn: Any, records: list[dict[str, Any]]) -> int:
    """Write records to public.trade_wisdom and return inserted row count."""
    if not records:
        return 0

    inserted = 0
    with conn.cursor() as cur:
        for record in records:
            payload = dict(record)
            payload["feature_vector"] = json.dumps(
                payload.get("feature_vector") or {}, ensure_ascii=False
            )
            cur.execute(UPSERT_SQL, payload)
            inserted += int(cur.rowcount or 0)
    conn.commit()
    return inserted
