#!/usr/bin/env python3
"""盈亏归因报告生成 - 被 run_pnl_attribution.sh 调用。"""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

WORKSPACE_ROOT = Path.home() / ".hermes" / "workspace"
sp = str(WORKSPACE_ROOT)
if sp not in sys.path:
    sys.path.insert(0, sp)

import psycopg
from psycopg.rows import dict_row
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.modules.pnl.realized_pnl import (
    ensure_schema,
    fetch_today_realized_rows,
    fetch_pending_carry_rows,
)


def get_conn():
    return psycopg.connect(get_db_url())


def main() -> int:
    # 解析参数
    print_report = False
    quiet_status = False
    target_date_str = None

    args = sys.argv[1:]
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--print-report":
            print_report = True
            i += 1
        elif arg == "--quiet-status":
            quiet_status = True
            i += 1
        elif arg == "--date":
            target_date_str = args[i + 1]
            i += 2
        else:
            # 第一个非选项参数视为日期
            target_date_str = arg
            i += 1

    if not target_date_str:
        target_date_str = datetime.now().strftime("%Y-%m-%d")

    try:
        target_date = date.fromisoformat(target_date_str)
    except ValueError:
        if not quiet_status:
            print(f"Error: Invalid date format '{target_date_str}'. Expected YYYY-MM-DD.", file=sys.stderr)
        return 1

    try:
        with get_conn() as conn:
            ensure_schema(conn, commit=False)
            conn.row_factory = dict_row
            realized_rows = fetch_today_realized_rows(conn, target_date)
            pending_carry_rows = fetch_pending_carry_rows(conn)
    except Exception as exc:
        if not quiet_status:
            print(f"=== 盈亏归因报告 {target_date_str} ===")
            print()
            print(f"（数据获取异常：{exc}，请检查 realized_pnl 模块与 DB schema 是否一致）")
        return 0

    # --- 输出已了结盈亏 ---
    if not quiet_status:
        print(f"=== 盈亏归因报告 {target_date_str} ===")
        print()
        print("### 今日已了结盈亏")
        print("| 股票 | 了结数量 | 了结价格 | 已了结盈亏 | 说明 |")
        print("|------|----------|----------|------------|------|")
    if realized_rows:
        for row in realized_rows:
            qty = f"{row['quantity']:,}" if row['quantity'] is not None else "—"
            price = f"{row['price']:.2f}" if row['price'] is not None else "—"
            desc = row.get('description') or ''
            if not quiet_status:
                print(f"| {row['name']} | {qty} | {price} | {row['amount']:,.2f} | {desc} |")
            elif print_report:
                print(f"| {row['name']} | {qty} | {price} | {row['amount']:,.2f} | {desc} |")
    else:
        if not quiet_status:
            print("| — | — | — | — | — |")

    # --- 输出待回补 carry ---
    if not quiet_status:
        print()
        print(f"### 当前待回补 carry（截至 {target_date_str}）")
        print("| 股票 | carry股数 | carry金额 | 起始时间 | 当前持仓 | 当前成本 |")
        print("|------|-----------|-----------|----------|----------|----------|")
    if pending_carry_rows:
        for row in pending_carry_rows:
            since = row["carry_since"].strftime("%Y-%m-%d %H:%M") if row["carry_since"] else "—"
            if not quiet_status:
                print(
                    f"| {row['name']} | {row['carry_shares']:,} | {row['carry_amount']:,.2f} | "
                    f"{since} | {row['holding_shares']:,} | {row['holding_cost_price']:.4f} |"
                )
            elif print_report:
                print(
                    f"| {row['name']} | {row['carry_shares']:,} | {row['carry_amount']:,.2f} | "
                    f"{since} | {row['holding_shares']:,} | {row['holding_cost_price']:.4f} |"
                )
    else:
        if not quiet_status:
            print("| — | — | — | — | — | — |")

    # --- 汇总 ---
    total_realized = sum(r["amount"] for r in realized_rows)
    total_carry = sum(r["carry_amount"] for r in pending_carry_rows)
    if not quiet_status:
        print()
        print("### 汇总")
        print(f"- 已了结盈亏合计：{total_realized:,.2f} 元")
        print(f"- 待回补 carry 合计：{total_carry:,.2f} 元（{len(pending_carry_rows)} 笔）")
        print(f"- 净敞口：{total_realized - total_carry:,.2f} 元")
    elif print_report:
        print()
        print("### 汇总")
        print(f"- 已了结盈亏合计：{total_realized:,.2f} 元")
        print(f"- 待回补 carry 合计：{total_carry:,.2f} 元（{len(pending_carry_rows)} 笔）")
        print(f"- 净敞口：{total_realized - total_carry:,.2f} 元")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
