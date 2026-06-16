#!/usr/bin/env python3
"""
Analyze newly closed position cycles from stock_trades.

Usage:
  python analyze_closed_positions.py [--date YYYYMMDD] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
import warnings
from datetime import date, timedelta
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.SupremeFormless.modules.operations.position_cycle_analyzer import (
    analyze_cycle,
    detect_closed_cycles,
    ensure_table,
    get_conn,
    normalize_trade_date,
    put_conn,
)


def resolve_trade_date(conn: psycopg.Connection, requested_date: str | None) -> str:
    if requested_date:
        trade_date = normalize_trade_date(requested_date)
        if len(trade_date) != 8:
            raise ValueError(f"invalid --date: {requested_date}")
        return trade_date

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT MAX(trade_date)::text
            FROM public.stock_daily
            WHERE trade_date < %s
            """,
            (date.today().strftime("%Y%m%d"),),
        )
        row = cur.fetchone()
        if row and row[0]:
            return normalize_trade_date(row[0])

    candidate = date.today() - timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate -= timedelta(days=1)
    return candidate.strftime("%Y%m%d")


def upsert_cycle(conn: psycopg.Connection, cycle: dict) -> None:
    """
    Upsert using (ts_code, open_date, close_date, lot_seq) as unique key.
    New fields: lot_seq, source_buy_id, source_sell_id, uncertain_match.
    """
    sector_heat = cycle.get("sector_heat")
    sector_heat_val = float(sector_heat) if sector_heat is not None else None

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.stock_position_cycles (
                ts_code,
                name,
                open_date,
                close_date,
                lot_seq,
                hold_days,
                buy_quantity,
                sell_quantity,
                buy_amount,
                sell_amount,
                pnl_pct,
                pnl_category,
                market_label,
                sector_heat,
                pattern,
                volume_profile,
                source_buy_id,
                source_sell_id,
                uncertain_match
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (ts_code, open_date, close_date, lot_seq)
            DO UPDATE SET
                name = EXCLUDED.name,
                hold_days = EXCLUDED.hold_days,
                buy_quantity = EXCLUDED.buy_quantity,
                sell_quantity = EXCLUDED.sell_quantity,
                buy_amount = EXCLUDED.buy_amount,
                sell_amount = EXCLUDED.sell_amount,
                pnl_pct = EXCLUDED.pnl_pct,
                pnl_category = EXCLUDED.pnl_category,
                market_label = EXCLUDED.market_label,
                sector_heat = EXCLUDED.sector_heat,
                pattern = EXCLUDED.pattern,
                volume_profile = EXCLUDED.volume_profile,
                source_buy_id = EXCLUDED.source_buy_id,
                source_sell_id = EXCLUDED.source_sell_id,
                uncertain_match = EXCLUDED.uncertain_match
            """,
            (
                cycle["ts_code"],
                cycle["name"],
                cycle["open_date"],
                cycle["close_date"],
                cycle["lot_seq"],
                cycle["hold_days"],
                cycle["buy_quantity"],
                cycle["sell_quantity"],
                cycle["buy_amount"],
                cycle["sell_amount"],
                cycle["pnl_pct"],
                cycle["pnl_category"],
                cycle["market_label"],
                sector_heat_val,
                cycle["pattern"],
                cycle["volume_profile"],
                cycle.get("source_buy_id", 0),
                cycle.get("source_sell_id", 0),
                cycle.get("uncertain_match", False),
            ),
        )
    conn.commit()


def _fmt_heat(val) -> str:
    """Format sector_heat for display, distinguishing None from 0.0."""
    if val is None:
        return "NULL(数据缺失)"
    return f"{float(val):.2f}"


def print_report(trade_date: str, cycles: list[dict], dry_run: bool) -> None:
    print(f"已了结持仓分析日期: {trade_date}")
    print(f"识别到 {len(cycles)} 个已了结批次")
    print(f"模式: dry-run（不写入数据库）" if dry_run else "模式: write（已写入数据库）")

    if not cycles:
        print("当日没有检测到新的已了结批次。")
        return

    total_buy = sum(float(item["buy_amount"]) for item in cycles)
    total_sell = sum(float(item["sell_amount"]) for item in cycles)
    total_pnl = total_sell - total_buy
    print(f"汇总买入金额: {total_buy:.2f}")
    print(f"汇总卖出金额: {total_sell:.2f}")
    print(f"汇总盈亏金额: {total_pnl:.2f}")
    print("")

    for idx, item in enumerate(cycles, start=1):
        uncertain_tag = " [uncertain_match]" if item.get("uncertain_match") else ""
        print(
            f"{idx}. {item['name']} {item['ts_code']} "
            f"{item['open_date']} -> {item['close_date']} "
            f"lot_seq={item['lot_seq']} "
            f"持有{item['hold_days']}天 "
            f"数量{item['buy_quantity']} "
            f"盈亏{float(item['pnl_pct']):.4f}% "
            f"[{item['pnl_category']}]{uncertain_tag}"
        )
        print(
            f"   市场={item['market_label']} "
            f"行业热度={_fmt_heat(item.get('sector_heat'))} "
            f"形态={item['pattern']} "
            f"量能={item['volume_profile']}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze closed position cycles")
    parser.add_argument("--date", default=None, help="Trade date in YYYYMMDD")
    parser.add_argument("--dry-run", action="store_true", help="Analyze but do not write to DB")
    args = parser.parse_args()

    conn = get_conn()
    try:
        trade_date = resolve_trade_date(conn, args.date)
        if not args.dry_run:
            ensure_table(conn)

        cycles = detect_closed_cycles(conn, trade_date)
        analyzed_cycles = [analyze_cycle(conn, cycle) for cycle in cycles]

        if not args.dry_run:
            for cycle in analyzed_cycles:
                upsert_cycle(conn, cycle)

        print_report(trade_date, analyzed_cycles, args.dry_run)
        return 0
    finally:
        put_conn(conn)


if __name__ == "__main__":
    raise SystemExit(main())
