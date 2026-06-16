#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path
import sys

import psycopg
from psycopg.rows import dict_row

CURRENT_FILE = Path(__file__).resolve()
DAYIN_ROOT = CURRENT_FILE.parents[1]
WORKSPACE_ROOT = DAYIN_ROOT.parents[1]
DXWX_ROOT = DAYIN_ROOT
for _path in (WORKSPACE_ROOT, DAYIN_ROOT, DXWX_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.qmt.qmt_position_source import fetch_qmt_positions


def _pick_first_float(*values):
    for value in values:
        if value is None or value == '':
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def sync_live_trading_pool(conn: psycopg.Connection, positions: list[dict]) -> None:
    codes = [pos['ts_code'] for pos in positions]
    with conn.cursor(row_factory=dict_row) as cur:
        for pos in positions:
            cur.execute(
                """
                SELECT id, peak_price, trailing_stop_price, selling_lock, manual_sell_pending
                FROM sf.live_trading_pool
                WHERE ts_code = %s
                ORDER BY updated_at DESC NULLS LAST, id DESC
                LIMIT 1
                FOR UPDATE
                """,
                (pos['ts_code'],),
            )
            existing = cur.fetchone()
            if existing:
                cur.execute(
                    """
                    UPDATE sf.live_trading_pool
                    SET name = %s,
                        filled_shares = %s,
                        cost_price = %s,
                        current_price = %s,
                        status = 'holding',
                        signal_source = 'qmt_live',
                        updated_at = NOW(),
                        peak_price = CASE
                            WHEN COALESCE(peak_price, 0) > 0 THEN GREATEST(peak_price, COALESCE(%s, 0))
                            ELSE %s
                        END
                    WHERE id = %s
                    """,
                    (
                        pos['name'],
                        pos['shares'],
                        pos['cost_price'],
                        pos['current_price'],
                        pos['current_price'],
                        pos['current_price'],
                        existing['id'],
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO sf.live_trading_pool
                        (ts_code, name, filled_shares, cost_price, current_price,
                         status, signal_source, peak_price, trailing_stop_price,
                         selling_lock, manual_sell_pending, updated_at, created_at)
                    VALUES
                        (%s, %s, %s, %s, %s,
                         'holding', 'qmt_live', %s, 0,
                         FALSE, FALSE, NOW(), NOW())
                    """,
                    (
                        pos['ts_code'],
                        pos['name'],
                        pos['shares'],
                        pos['cost_price'],
                        pos['current_price'],
                        pos['current_price'],
                    ),
                )

        if codes:
            cur.execute(
                """
                UPDATE sf.live_trading_pool
                SET status = 'closed',
                    filled_shares = 0,
                    updated_at = NOW()
                WHERE status = 'holding'
                  AND ts_code <> ALL(%s)
                """,
                (codes,),
            )
        else:
            cur.execute(
                """
                UPDATE sf.live_trading_pool
                SET status = 'closed',
                    filled_shares = 0,
                    updated_at = NOW()
                WHERE status = 'holding'
                """
            )


def sync_public_portfolio(conn: psycopg.Connection, positions: list[dict]) -> None:
    """
    [DISABLED] portfolio_holding 只能从 stock_trades 推算，禁止从 QMT 直接写入。
    原有逻辑直接 INSERT/UPDATE public.portfolio_holding，违反主公规定，已于 2026-04-16 移除。
    保留函数签名以避免调用方报错，但函数体为空操作。
    """
    pass


def main() -> int:
    positions = fetch_qmt_positions()

    with psycopg.connect(get_db_url()) as conn:
        sync_live_trading_pool(conn, positions)
        sync_public_portfolio(conn, positions)
        conn.commit()

    print(f'持仓刷新完成：positions={len(positions)}')
    for pos in positions:
        current_price = _pick_first_float(pos.get('current_price'))
        cost_price = _pick_first_float(pos.get('cost_price'))
        pnl_value = (current_price - cost_price) * int(float(pos.get('shares') or 0) or 0) if (current_price is not None and cost_price is not None) else None
        pnl_text = f'{pnl_value:.2f}' if pnl_value is not None else '—'
        print(f"{pos['ts_code']} {pos['name']}: current_price={current_price} pnl={pnl_text}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
