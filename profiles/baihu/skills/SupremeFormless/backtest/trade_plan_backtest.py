from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url


def ensure_schema(conn, commit: bool = True) -> None:
    """Create ``public.trade_plan_backtest`` if missing.

    The column order and types intentionally mirror
    ``trade_plan_backtest.sql``. Keep both definitions in sync.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.trade_plan_backtest (
                id SERIAL PRIMARY KEY,
                recommendation_snapshot_id TEXT,
                ts_code TEXT,
                plan_date DATE,
                planned_entry NUMERIC,
                stop_loss_price NUMERIC,
                take_profit_price NUMERIC,
                planned_holding_days INTEGER,
                executed_entry NUMERIC,
                executed_exit NUMERIC,
                executed_buy_time TIMESTAMP,
                executed_sell_time TIMESTAMP,
                mae NUMERIC,
                mfe NUMERIC,
                direction_correct BOOLEAN,
                stop_loss_hit BOOLEAN,
                take_profit_hit BOOLEAN,
                expired_without_hit BOOLEAN,
                result_status TEXT,
                result_note TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_trade_plan_backtest_snapshot_id
            ON public.trade_plan_backtest(recommendation_snapshot_id)
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_trade_plan_backtest_ts_code_plan_date
            ON public.trade_plan_backtest(ts_code, plan_date DESC)
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_trade_plan_backtest_created_at
            ON public.trade_plan_backtest(created_at DESC)
            """
        )
    if commit:
        conn.commit()


def _to_float(value: Any) -> float | None:
    if value is None or value == '':
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _find_trade_plan(snapshot: dict[str, Any]) -> dict[str, Any]:
    details = snapshot.get('details')
    if isinstance(details, dict):
        if isinstance(details.get('trade_plan'), dict):
            return details.get('trade_plan') or {}
        tech = details.get('tech') if isinstance(details.get('tech'), dict) else {}
        if isinstance(tech.get('trade_plan'), dict):
            return tech.get('trade_plan') or {}

    meta = snapshot.get('metadata')
    if isinstance(meta, dict) and isinstance(meta.get('trade_plan'), dict):
        return meta.get('trade_plan') or {}

    return {}


def _extract_prices_from_trade_plan(trade_plan: dict[str, Any]) -> tuple[float | None, float | None, float | None]:
    entry = _to_float(
        trade_plan.get('planned_entry')
        or trade_plan.get('entry_price')
        or trade_plan.get('buy_price')
        or trade_plan.get('plan_buy_price')
    )
    take_profit = _to_float(
        trade_plan.get('take_profit')
        or trade_plan.get('target_price')
        or trade_plan.get('plan_target_price')
    )
    stop_loss = _to_float(
        trade_plan.get('stop_loss')
        or trade_plan.get('stop_loss_price')
        or trade_plan.get('plan_stop_loss')
    )
    return entry, take_profit, stop_loss


def _first_row_value(row: Any) -> Any:
    if not row:
        return None
    if isinstance(row, dict):
        return next(iter(row.values()), None)
    return row[0]


def _fetch_snapshot(cur, snapshot_id: int | str) -> dict[str, Any] | None:
    cur.execute("SELECT to_regclass('public.recommendation_snapshot')")
    if not _first_row_value(cur.fetchone()):
        return None

    cur.execute(
        """
        SELECT id, ts_code, name, trade_date, created_at, details, metadata
        FROM public.recommendation_snapshot
        WHERE id::text = %s
        LIMIT 1
        """,
        (str(snapshot_id),),
    )
    row = cur.fetchone()
    if not row:
        return None

    payload = dict(row) if isinstance(row, dict) else {
        'id': row[0],
        'ts_code': row[1],
        'name': row[2],
        'trade_date': row[3],
        'created_at': row[4],
        'details': row[5],
        'metadata': row[6],
    }
    trade_date = payload.get('trade_date')
    created_at = payload.get('created_at')
    if trade_date is None and created_at is not None:
        trade_date = created_at.date()

    return {
        'id': payload.get('id'),
        'ts_code': payload.get('ts_code'),
        'name': payload.get('name'),
        'trade_date': trade_date,
        'created_at': created_at,
        'details': payload.get('details') if isinstance(payload.get('details'), dict) else {},
        'metadata': payload.get('metadata') if isinstance(payload.get('metadata'), dict) else {},
    }


def _as_timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    return None


def _fetch_price_window(cur, ts_code: str, start_date: date, days: int = 20) -> list[dict[str, Any]]:
    cur.execute("SELECT to_regclass('public.stock_daily')")
    if not _first_row_value(cur.fetchone()):
        return []

    cur.execute(
        """
        SELECT trade_date, open, high, low, close
        FROM public.stock_daily
        WHERE ts_code = %s
          AND trade_date >= %s
        ORDER BY trade_date ASC
        LIMIT %s
        """,
        (ts_code, start_date, days),
    )
    rows = []
    for row in cur.fetchall():
        if isinstance(row, dict):
            rd = row
        else:
            rd = {
                'trade_date': row[0],
                'open': row[1],
                'high': row[2],
                'low': row[3],
                'close': row[4],
            }
        rows.append(
            {
                'trade_date': rd.get('trade_date'),
                'open': _to_float(rd.get('open')),
                'high': _to_float(rd.get('high')),
                'low': _to_float(rd.get('low')),
                'close': _to_float(rd.get('close')),
            }
        )
    return rows


def evaluate_trade_plan(snapshot_id: int, stock_info: dict, conn=None, persist: bool = True) -> dict:
    """Evaluate a trade plan against realized price movement."""
    own_conn = conn is None
    db_conn = conn or psycopg.connect(get_db_url())
    try:
        if persist:
            ensure_schema(db_conn, commit=False)
        with db_conn.cursor(row_factory=dict_row) as cur:
            snapshot = _fetch_snapshot(cur, snapshot_id)
            ts_code = (stock_info or {}).get('ts_code') or (snapshot or {}).get('ts_code')
            if not ts_code:
                return {
                    'recommendation_snapshot_id': snapshot_id,
                    'ts_code': None,
                    'verdict': 'fail',
                    'passed': False,
                    'reasons': ['缺少 ts_code，无法回测。'],
                    'summary': '缺少 ts_code，无法回测。',
                    'trade_plan': {},
                    'backtest_result': None,
                }

            plan_date = (snapshot or {}).get('trade_date') or date.today()
            trade_plan = _find_trade_plan(snapshot or {})
            entry, take_profit, stop_loss = _extract_prices_from_trade_plan(trade_plan)

            price_rows = _fetch_price_window(cur, ts_code, plan_date, days=20)
            if not price_rows:
                return {
                    'recommendation_snapshot_id': snapshot_id,
                    'ts_code': ts_code,
                    'verdict': 'fail',
                    'passed': False,
                    'reasons': ['未找到后续行情数据。'],
                    'summary': '未找到后续行情数据。',
                    'trade_plan': trade_plan,
                    'backtest_result': None,
                }

            actual_buy_price = entry if entry is not None else (price_rows[0].get('open') or price_rows[0].get('close'))
            max_price = max((row.get('high') or 0.0) for row in price_rows)
            min_price = min((row.get('low') or 0.0) for row in price_rows)
            last_close = price_rows[-1].get('close')

            outcome = 'timeout'
            exit_price = last_close if last_close is not None else actual_buy_price
            reasons: list[str] = []

            if take_profit is not None and max_price >= take_profit:
                outcome = 'hit_target'
                exit_price = take_profit
                reasons.append('期间最高价触发止盈。')
            elif stop_loss is not None and min_price <= stop_loss:
                outcome = 'hit_stop'
                exit_price = stop_loss
                reasons.append('期间最低价触发止损。')
            else:
                reasons.append('样本期内未触发止盈止损，按期末收盘评估。')

            pnl_pct = None
            if actual_buy_price and exit_price:
                pnl_pct = round((float(exit_price) / float(actual_buy_price) - 1.0) * 100.0, 2)

            verdict = 'pass' if (pnl_pct is not None and pnl_pct >= 0) else 'fail'
            passed = verdict == 'pass'
            summary = f'回测结果 {outcome}，收益 {pnl_pct:.2f}%' if pnl_pct is not None else f'回测结果 {outcome}'

            if persist:
                stop_loss_hit = outcome == 'hit_stop'
                take_profit_hit = outcome == 'hit_target'
                expired_without_hit = outcome == 'timeout'
                direction_correct = pnl_pct is not None and pnl_pct >= 0
                mae = None
                mfe = None
                if actual_buy_price:
                    mae = round((float(min_price) / float(actual_buy_price) - 1.0) * 100.0, 2)
                    mfe = round((float(max_price) / float(actual_buy_price) - 1.0) * 100.0, 2)

                cur.execute(
                    """
                    INSERT INTO public.trade_plan_backtest (
                        recommendation_snapshot_id,
                        ts_code,
                        plan_date,
                        planned_entry,
                        stop_loss_price,
                        take_profit_price,
                        planned_holding_days,
                        executed_entry,
                        executed_exit,
                        executed_buy_time,
                        executed_sell_time,
                        mae,
                        mfe,
                        direction_correct,
                        stop_loss_hit,
                        take_profit_hit,
                        expired_without_hit,
                        result_status,
                        result_note
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        str(snapshot_id),
                        ts_code,
                        plan_date,
                        entry,
                        stop_loss,
                        take_profit,
                        len(price_rows),
                        actual_buy_price,
                        exit_price,
                        _as_timestamp(price_rows[0].get('trade_date')),
                        _as_timestamp(price_rows[-1].get('trade_date')),
                        mae,
                        mfe,
                        direction_correct,
                        stop_loss_hit,
                        take_profit_hit,
                        expired_without_hit,
                        outcome,
                        '; '.join(reasons),
                    ),
                )

            backtest_result = {
                'result_status': outcome,
                'planned_entry': entry,
                'stop_loss_price': stop_loss,
                'take_profit_price': take_profit,
                'holding_return_pct': pnl_pct,
                'executed_entry': actual_buy_price,
                'executed_exit': exit_price,
            }

            result = {
                'recommendation_snapshot_id': snapshot_id,
                'ts_code': ts_code,
                'verdict': verdict,
                'passed': passed,
                'reasons': reasons,
                'summary': summary,
                'trade_plan': trade_plan,
                'backtest_result': backtest_result,
                'outcome': outcome,
                'pnl_pct': pnl_pct,
                'notes': '; '.join(reasons),
            }

            if persist:
                db_conn.commit()
            return result
    finally:
        if own_conn:
            db_conn.close()


def fetch_trade_plan_backtest_summary(conn, limit: int = 20) -> dict:
    """Fetch summary stats of recent trade-plan backtests."""
    ensure_schema(conn, commit=False)

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                *,
                CASE
                    WHEN executed_entry IS NULL OR executed_entry = 0 OR executed_exit IS NULL THEN NULL
                    ELSE ROUND((executed_exit / executed_entry - 1.0) * 100.0, 2)
                END AS holding_return_pct
            FROM public.trade_plan_backtest
            ORDER BY created_at DESC, id DESC
            LIMIT %s
            """,
            (limit,),
        )
        rows = [dict(row) for row in cur.fetchall()]

    sample_count = len(rows)
    if sample_count == 0:
        return {
            'sample_count': 0,
            'total_count': 0,
            'hit_target_count': 0,
            'hit_stop_count': 0,
            'avg_pnl_pct': None,
            'direction_win_rate': None,
            'take_profit_hit_rate': None,
            'stop_loss_hit_rate': None,
            'average_holding_return_pct': None,
            'recent_items': [],
        }

    hit_target_count = sum(1 for row in rows if row.get('take_profit_hit'))
    hit_stop_count = sum(1 for row in rows if row.get('stop_loss_hit'))
    pnl_values = [float(row['holding_return_pct']) for row in rows if row.get('holding_return_pct') is not None]
    win_count = sum(1 for pnl in pnl_values if pnl >= 0)

    recent_items: list[dict[str, Any]] = []
    for row in rows[: min(20, len(rows))]:
        result_status = row.get('result_status')

        recent_items.append(
            {
                'ts_code': row.get('ts_code'),
                'name': row.get('ts_code'),
                'plan_date': str(row.get('plan_date')) if row.get('plan_date') is not None else None,
                'result_status': result_status,
                'holding_return_pct': _to_float(row.get('holding_return_pct')),
                'executed_entry': _to_float(row.get('executed_entry')),
                'executed_exit': _to_float(row.get('executed_exit')),
            }
        )

    avg_pnl = round(sum(pnl_values) / len(pnl_values), 2) if pnl_values else None

    return {
        'sample_count': sample_count,
        'total_count': sample_count,
        'hit_target_count': hit_target_count,
        'hit_stop_count': hit_stop_count,
        'avg_pnl_pct': avg_pnl,
        'direction_win_rate': round(win_count / len(pnl_values) * 100.0, 2) if pnl_values else None,
        'take_profit_hit_rate': round(hit_target_count / sample_count * 100.0, 2),
        'stop_loss_hit_rate': round(hit_stop_count / sample_count * 100.0, 2),
        'average_holding_return_pct': avg_pnl,
        'recent_items': recent_items,
    }


def sync_recent_trade_plan_backtests(conn, limit: int = 20) -> int:
    """Sync recent recommendation snapshots into backtest table."""
    ensure_schema(conn, commit=False)

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT to_regclass('public.recommendation_snapshot')")
        row = cur.fetchone()
        if not _first_row_value(row):
            return 0

        cur.execute(
            """
            SELECT id, ts_code
            FROM public.recommendation_snapshot
            ORDER BY created_at DESC, id DESC
            LIMIT %s
            """,
            (limit,),
        )
        snapshot_rows = [dict(row) for row in cur.fetchall()]

    updated = 0
    for snapshot in snapshot_rows:
        snapshot_id = int(snapshot['id'])
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT 1
                FROM public.trade_plan_backtest
                WHERE recommendation_snapshot_id = %s
                LIMIT 1
                """,
                (str(snapshot_id),),
            )
            exists = cur.fetchone() is not None
        if exists:
            continue

        result = evaluate_trade_plan(snapshot_id, {'ts_code': snapshot.get('ts_code')}, conn=conn, persist=True)
        if result.get('backtest_result') is not None:
            updated += 1

    conn.commit()
    return updated
