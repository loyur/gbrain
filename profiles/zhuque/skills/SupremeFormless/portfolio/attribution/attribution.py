from __future__ import annotations

from datetime import date

import psycopg

from skills.SupremeFormless.core.settings import get_db_url


def write_pnl_attribution(
    stock_code: str,
    pnl: float,
    attribution_factor: str,
    as_of_date: date | None = None,
) -> int:
    """写入持仓盈亏归因到 public.position_pnl_attribution。

    采用 (ts_code, as_of_date) 幂等 upsert。
    """
    ts_code = str(stock_code or "").strip()
    if not ts_code:
        raise ValueError("stock_code 不能为空")

    target_date = as_of_date or date.today()
    holding_pnl = float(pnl)
    factor = str(attribution_factor or "").strip() or "unknown"

    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.position_pnl_attribution (
                    ts_code,
                    as_of_date,
                    holding_pnl,
                    dominant_driver,
                    commentary
                )
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (ts_code, as_of_date)
                DO UPDATE SET
                    holding_pnl = EXCLUDED.holding_pnl,
                    dominant_driver = EXCLUDED.dominant_driver,
                    commentary = EXCLUDED.commentary,
                    updated_at = now()
                RETURNING id
                """,
                (
                    ts_code,
                    target_date,
                    holding_pnl,
                    factor,
                    f"factor={factor}",
                ),
            )
            row = cur.fetchone()
        conn.commit()

    return int(row[0])
