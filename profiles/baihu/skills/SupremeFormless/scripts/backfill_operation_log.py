#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

WORKSPACE_ROOT = Path.home() / '.hermes' / 'workspace'
for _path in (WORKSPACE_ROOT, WORKSPACE_ROOT / 'skills'):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.modules.pnl.realized_pnl import ensure_schema
from skills.SupremeFormless.modules.pnl.trade_costs import calc_sell_cost, calc_trade_fee

Q4 = Decimal('0.0001')
Q2 = Decimal('0.01')


@dataclass
class PositionState:
    shares: int = 0
    cost_price: Decimal = Decimal('0')


def _to_decimal(value: Any, default: Decimal | str = Decimal('0')) -> Decimal:
    if value is None:
        return default if isinstance(default, Decimal) else Decimal(str(default))
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _q4(value: Decimal) -> Decimal:
    return value.quantize(Q4, rounding=ROUND_HALF_UP)


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Q2, rounding=ROUND_HALF_UP)


def _calc_fee(shares: int, price_d: Decimal) -> Decimal:
    return calc_trade_fee(shares, price_d)


def _calc_sell_fee(shares: int, price_d: Decimal) -> Decimal:
    return calc_sell_cost(shares, price_d)


def _calc_buy_cost_after(old_shares: int, old_cost: Decimal, buy_shares: int, price_d: Decimal) -> Decimal:
    total_shares = old_shares + buy_shares
    if total_shares <= 0:
        return Decimal('0')
    total_cost = Decimal(str(old_shares)) * old_cost + Decimal(str(buy_shares)) * price_d
    return _q4(total_cost / Decimal(str(total_shares)))


def _calc_sell_cost_after(old_shares: int, old_cost: Decimal, sell_shares: int, price_d: Decimal) -> Decimal:
    remain = old_shares - sell_shares
    if remain <= 0:
        return Decimal('0')
    old_total_cost = Decimal(str(old_shares)) * old_cost
    remaining_cost = old_total_cost - Decimal(str(sell_shares)) * price_d
    return _q4(remaining_cost / Decimal(str(remain)))


def _value_for_compare(column: str, value: Any) -> Any:
    if value is None:
        return None
    if column in {'shares_before', 'shares_after'}:
        return int(value)
    if column in {'cost_before', 'cost_after'}:
        return float(_q4(_to_decimal(value)))
    if column in {'net_proceeds', 'trade_fee', 'realized_pnl'}:
        return float(_q2(_to_decimal(value)))
    if column == 'is_intraday_t':
        return bool(value)
    if column == 'source_trade_id':
        return str(value)
    return value


def get_conn() -> psycopg.Connection:
    return psycopg.connect(get_db_url(), row_factory=dict_row)


def backfill_source_trade_id(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE public.stock_operation_log o
            SET source_trade_id = t.idempotency_key
            FROM (
                SELECT st.idempotency_key, st.ts_code, st.trade_type, st.trade_date
                FROM public.stock_trades st
            ) t
            WHERE t.ts_code = o.ts_code
              AND t.trade_type = CASE o.operation_type WHEN 'buy' THEN '买入' WHEN 'sell' THEN '卖出' ELSE o.operation_type END
              AND t.trade_date = o.trade_time
              AND o.source_trade_id IS NULL;
            """
        )


def fetch_operation_rows(conn: psycopg.Connection) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                id,
                ts_code,
                name,
                operation_type,
                shares,
                price,
                trade_time,
                notes,
                shares_before,
                shares_after,
                cost_before,
                cost_after,
                net_proceeds,
                trade_fee,
                realized_pnl,
                is_intraday_t,
                source_trade_id
            FROM public.stock_operation_log
            ORDER BY trade_time ASC, id ASC
            """
        )
        return [dict(row) for row in cur.fetchall()]


def fetch_trade_rows(conn: psycopg.Connection) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ts_code, trade_type, trade_date, idempotency_key
            FROM public.stock_trades
            WHERE idempotency_key IS NOT NULL
            ORDER BY trade_date ASC, idempotency_key ASC
            """
        )
        return [dict(row) for row in cur.fetchall()]


def fetch_current_holdings(conn: psycopg.Connection) -> dict[str, dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ts_code, shares, cost_price
            FROM public.portfolio_holding
            WHERE COALESCE(status, 'active') = 'active'
              AND COALESCE(shares, 0) > 0
            """
        )
        return {str(row['ts_code']): dict(row) for row in cur.fetchall()}


def build_trade_lookup(trade_rows: list[dict[str, Any]]) -> tuple[dict[tuple[str, str, datetime], list[str]], dict[tuple[str, date], list[datetime]]]:
    exact_lookup: dict[tuple[str, str, datetime], list[str]] = defaultdict(list)
    buy_times: dict[tuple[str, date], list[datetime]] = defaultdict(list)
    for row in trade_rows:
        ts_code = str(row['ts_code'])
        trade_type = str(row['trade_type'])
        trade_time = row['trade_date']
        if isinstance(trade_time, datetime):
            trade_dt = trade_time
        else:
            trade_dt = datetime.combine(trade_time, datetime.min.time())
        exact_lookup[(ts_code, trade_type, trade_dt)].append(str(row['idempotency_key']))
        if trade_type == '买入':
            buy_times[(ts_code, trade_dt.date())].append(trade_dt)
    for key in buy_times:
        buy_times[key].sort()
    return exact_lookup, buy_times


def build_initial_states(
    operation_rows: list[dict[str, Any]],
    current_holdings: dict[str, dict[str, Any]],
) -> dict[str, PositionState]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in operation_rows:
        grouped[str(row['ts_code'])].append(row)

    states: dict[str, PositionState] = {}
    for ts_code, rows in grouped.items():
        final_row = current_holdings.get(ts_code) or {}
        final_shares = int(final_row.get('shares') or 0)
        total_buys = sum(int(r.get('shares') or 0) for r in rows if r.get('operation_type') == 'buy')
        total_sells = sum(int(r.get('shares') or 0) for r in rows if r.get('operation_type') == 'sell')
        initial_shares = max(final_shares - total_buys + total_sells, 0)

        baseline_cost = Decimal('0')
        if initial_shares > 0:
            baseline_cost = _to_decimal(final_row.get('cost_price'), Decimal('0'))
            if baseline_cost == 0:
                first_cost_before = next((r.get('cost_before') for r in rows if r.get('cost_before') is not None), None)
                if first_cost_before is not None:
                    baseline_cost = _to_decimal(first_cost_before)
                else:
                    baseline_cost = _to_decimal(rows[0].get('price'), Decimal('0'))
        states[ts_code] = PositionState(shares=initial_shares, cost_price=_q4(baseline_cost) if initial_shares > 0 else Decimal('0'))

    for ts_code, row in current_holdings.items():
        current_shares = int(row.get('shares') or 0)
        current_cost = _q4(_to_decimal(row.get('cost_price'), Decimal('0'))) if current_shares > 0 else Decimal('0')
        states.setdefault(ts_code, PositionState(shares=current_shares, cost_price=current_cost))
    return states


def resolve_source_trade_id(
    row: dict[str, Any],
    trade_lookup: dict[tuple[str, str, datetime], list[str]],
    usage: dict[tuple[str, str, datetime], int],
) -> str | None:
    existing = row.get('source_trade_id')
    if existing:
        return str(existing)
    trade_time = row['trade_time']
    key = (str(row['ts_code']), '买入' if str(row['operation_type']) == 'buy' else '卖出' if str(row['operation_type']) == 'sell' else str(row['operation_type']), trade_time)
    candidates = trade_lookup.get(key) or []
    index = usage[key]
    if index >= len(candidates):
        return None
    usage[key] += 1
    return candidates[index]


def has_later_buy(buy_times: dict[tuple[str, date], list[datetime]], ts_code: str, trade_time: datetime) -> bool:
    times = buy_times.get((ts_code, trade_time.date())) or []
    idx = bisect_right(times, trade_time)
    return idx < len(times)


def compare_final_states(states: dict[str, PositionState], current_holdings: dict[str, dict[str, Any]]) -> list[str]:
    warnings: list[str] = []
    all_codes = sorted(set(states) | set(current_holdings))
    for ts_code in all_codes:
        simulated = states.get(ts_code, PositionState())
        current = current_holdings.get(ts_code) or {}
        current_shares = int(current.get('shares') or 0)
        current_cost = _q4(_to_decimal(current.get('cost_price'), Decimal('0'))) if current_shares > 0 else Decimal('0')
        if simulated.shares != current_shares:
            warnings.append(
                f"{ts_code}: final shares mismatch simulated={simulated.shares} current={current_shares}"
            )
            continue
        if simulated.shares > 0 and abs(simulated.cost_price - current_cost) > Decimal('0.0001'):
            warnings.append(
                f"{ts_code}: final cost mismatch simulated={simulated.cost_price} current={current_cost}"
            )
    return warnings


def run_backfill(conn: psycopg.Connection, dry_run: bool = False) -> tuple[int, int, list[str]]:
    ensure_schema(conn, commit=False)
    backfill_source_trade_id(conn)

    operation_rows = fetch_operation_rows(conn)
    trade_rows = fetch_trade_rows(conn)
    current_holdings = fetch_current_holdings(conn)
    trade_lookup, buy_times = build_trade_lookup(trade_rows)
    trade_usage: dict[tuple[str, str, datetime], int] = defaultdict(int)
    states = build_initial_states(operation_rows, current_holdings)

    updated_rows = 0
    warnings: list[str] = []

    with conn.cursor() as cur:
        for row in operation_rows:
            ts_code = str(row['ts_code'])
            operation_type = str(row['operation_type'])
            trade_time = row['trade_time']
            shares = int(row.get('shares') or 0)
            price_d = _q4(_to_decimal(row.get('price'), Decimal('0')))
            state = states.setdefault(ts_code, PositionState())
            source_trade_id = resolve_source_trade_id(row, trade_lookup, trade_usage)

            if operation_type not in {'buy', 'sell'}:
                warnings.append(f"skip unsupported operation_type={operation_type} id={row['id']}")
                continue

            if operation_type == 'buy':
                shares_before = int(row['shares_before']) if row.get('shares_before') is not None else state.shares
                cost_before = _q4(
                    _to_decimal(row.get('cost_before'), state.cost_price if shares_before > 0 else Decimal('0'))
                )
                shares_after = int(row['shares_after']) if row.get('shares_after') is not None else shares_before + shares
                cost_after_calc = _calc_buy_cost_after(shares_before, cost_before, shares, price_d)
                cost_after = _q4(_to_decimal(row.get('cost_after'), cost_after_calc))
                trade_fee = _q2(_to_decimal(row.get('trade_fee'), _calc_fee(shares, price_d)))
                net_proceeds = _q2(
                    _to_decimal(row.get('net_proceeds'), -(Decimal(str(shares)) * price_d + trade_fee))
                )
                realized_pnl = None
                is_intraday_t = False
            else:
                shares_before = int(row['shares_before']) if row.get('shares_before') is not None else state.shares
                if shares_before < shares and row.get('shares_before') is None:
                    warnings.append(
                        f"{ts_code} sell id={row['id']} inferred shares_before={shares_before} < shares={shares}; fallback to fully-cleared baseline"
                    )
                    shares_before = shares
                cost_before = _q4(
                    _to_decimal(
                        row.get('cost_before'),
                        state.cost_price if shares_before > 0 else price_d,
                    )
                )
                shares_after_calc = max(shares_before - shares, 0)
                shares_after = int(row['shares_after']) if row.get('shares_after') is not None else shares_after_calc
                trade_fee = _q2(_to_decimal(row.get('trade_fee'), _calc_sell_fee(shares, price_d)))
                net_proceeds = _q2(
                    _to_decimal(row.get('net_proceeds'), Decimal(str(shares)) * price_d - trade_fee)
                )
                is_intraday_calc = has_later_buy(buy_times, ts_code, trade_time)
                is_intraday_t = is_intraday_calc
                cost_after_calc = _calc_sell_cost_after(shares_before, cost_before, shares, price_d)
                cost_after = _q4(_to_decimal(row.get('cost_after'), cost_after_calc)) if shares_after > 0 else Decimal('0')
                if shares_after == 0 and not is_intraday_t:
                    old_total_cost = Decimal(str(shares_before)) * cost_before
                    realized_pnl = float(_q2(net_proceeds - old_total_cost))
                else:
                    realized_pnl = None

            resolved = {
                'shares_before': shares_before,
                'shares_after': shares_after,
                'cost_before': float(cost_before),
                'cost_after': float(cost_after) if shares_after > 0 else 0.0,
                'net_proceeds': float(net_proceeds),
                'trade_fee': float(trade_fee),
                'realized_pnl': realized_pnl,
                'is_intraday_t': is_intraday_t,
                'source_trade_id': source_trade_id,
            }

            needs_update = any(
                _value_for_compare(column, row.get(column)) != _value_for_compare(column, resolved[column])
                for column in resolved
            )
            if needs_update:
                cur.execute(
                    """
                    UPDATE public.stock_operation_log
                    SET shares_before = %s,
                        shares_after = %s,
                        cost_before = %s,
                        cost_after = %s,
                        net_proceeds = %s,
                        trade_fee = %s,
                        realized_pnl = %s,
                        is_intraday_t = %s,
                        source_trade_id = %s
                    WHERE id = %s
                    """,
                    (
                        resolved['shares_before'],
                        resolved['shares_after'],
                        resolved['cost_before'],
                        resolved['cost_after'],
                        resolved['net_proceeds'],
                        resolved['trade_fee'],
                        resolved['realized_pnl'],
                        resolved['is_intraday_t'],
                        resolved['source_trade_id'],
                        row['id'],
                    ),
                )
                updated_rows += 1

            state.shares = shares_after
            state.cost_price = cost_after if shares_after > 0 else Decimal('0')

    warnings.extend(compare_final_states(states, current_holdings))

    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    return len(operation_rows), updated_rows, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description='回填 stock_operation_log 扩展字段（幂等）')
    parser.add_argument('--dry-run', action='store_true', help='仅演练，不提交更新')
    args = parser.parse_args()

    with get_conn() as conn:
        total_rows, updated_rows, warnings = run_backfill(conn, dry_run=args.dry_run)

    mode = 'dry-run' if args.dry_run else 'commit'
    print(f'backfill_operation_log: mode={mode} total_rows={total_rows} updated_rows={updated_rows}')
    if warnings:
        print(f'warnings={len(warnings)}', file=sys.stderr)
        for item in warnings[:20]:
            print(f'  - {item}', file=sys.stderr)
        if len(warnings) > 20:
            print(f'  - ... {len(warnings) - 20} more', file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
