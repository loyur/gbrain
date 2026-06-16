#!/usr/bin/env python3
"""
record_capital_event.py — 记录资金事件（盈利提取/追加资金等）

用法：
  python3 skills/SupremeFormless/scripts/record_capital_event.py profit_withdraw -200000 "转出至股票池账户"
  python3 skills/SupremeFormless/scripts/record_capital_event.py capital_deposit 500000 "追加资金"

资金事件同时更新：
  1. portfolio_cash_balance (cash_amount, net_assets, withdrawn_profit)
  2. portfolio_capital_events (审计日志)
"""
from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

import psycopg

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
for _path in (WORKSPACE_ROOT, WORKSPACE_ROOT / 'skills' / 'SupremeFormless', WORKSPACE_ROOT / 'skills'):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.portfolio.cash_balance import read_cash_breakdown, write_cash_breakdown

# 事件类型配置：(affects_own_cash, affects_withdrawn_profit)
EVENT_TYPES = {
    'profit_withdraw': {
        'description': '盈利提取（减少自有资金，增加已提取累计）',
        'cash_delta': True,       # 从 own_cash 扣减
        'withdrawn_delta': True,  # 增加 withdrawn_profit
    },
    'capital_deposit': {
        'description': '追加资金（增加自有资金）',
        'cash_delta': True,
        'withdrawn_delta': False,
    },
    'other': {
        'description': '其他资金变动',
        'cash_delta': True,
        'withdrawn_delta': False,
    },
}


def get_conn() -> psycopg.Connection:
    return psycopg.connect(get_db_url())


def main() -> int:
    parser = argparse.ArgumentParser(description='SupremeFormless - 资金事件记录')
    parser.add_argument(
        'event_type',
        choices=list(EVENT_TYPES.keys()),
        help='事件类型',
    )
    parser.add_argument('amount', type=float, help='金额（负数=流出，正数=流入）')
    parser.add_argument('note', nargs='*', default=[], help='备注')
    args = parser.parse_args()

    event_type = args.event_type
    amount = Decimal(str(args.amount))
    note_text = ' '.join(args.note) if args.note else ''
    config = EVENT_TYPES[event_type]

    # Amount 正负校验
    if event_type == 'profit_withdraw' and amount >= 0:
        print(f"❌ profit_withdraw 要求金额为负数（流出），传入 {float(amount):,.2f}")
        return 1
    if event_type == 'capital_deposit' and amount <= 0:
        print(f"❌ capital_deposit 要求金额为正数（流入），传入 {float(amount):,.2f}")
        return 1

    conn = get_conn()
    try:
        # 读取当前余额
        breakdown_before = read_cash_breakdown(conn, for_update=True, ensure_rows=True)
        own_cash_before = breakdown_before.own_cash
        margin_debt_before = breakdown_before.margin_debt
        net_assets_before = breakdown_before.net_assets

        # withdrawn_profit: 盈利提取时增加（amount 为负，但 withdrawn_profit 增加）
        withdrawn_profit_delta = Decimal('0')
        if config['withdrawn_delta'] and event_type == 'profit_withdraw':
            withdrawn_profit_delta = abs(amount)

        # 直接更新 portfolio_cash_balance
        # write_cash_balance 不允许负 own_cash，盈利提取需要直接操作
        with conn.cursor() as cur:
            # 读取当前 withdrawn_profit
            cur.execute(
                "SELECT COALESCE(withdrawn_profit, 0) FROM public.portfolio_cash_balance WHERE ts_code = 'FUND_CASH'"
            )
            row = cur.fetchone()
            old_withdrawn = Decimal(str(row[0])) if row else Decimal('0')
            new_withdrawn = old_withdrawn + withdrawn_profit_delta

            # 直接更新: cash_amount + amount, net_assets + amount, withdrawn_profit
            cur.execute("""
                UPDATE public.portfolio_cash_balance
                SET cash_amount = cash_amount + %s,
                    net_assets = net_assets + %s,
                    withdrawn_profit = %s,
                    update_time = now()
                WHERE ts_code = 'FUND_CASH'
            """, (amount, amount, new_withdrawn))

        # 重新读取验证
        breakdown_after = read_cash_breakdown(conn, for_update=False)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT cash_amount, net_assets, withdrawn_profit FROM public.portfolio_cash_balance WHERE ts_code = 'FUND_CASH'"
            )
            verify = cur.fetchone()
        own_cash_after = Decimal(str(verify[0]))
        net_assets_after = Decimal(str(verify[1]))

        # 写审计日志
        full_note = (
            f"cash_before={float(own_cash_before):.2f};"
            f"cash_after={float(own_cash_after):.2f};"
            f"net_assets_before={float(net_assets_before):.2f};"
            f"net_assets_after={float(breakdown_after.net_assets):.2f};"
            f"withdrawn_total={float(new_withdrawn):.2f}"
        )
        if note_text:
            full_note = f"{note_text};{full_note}"

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.portfolio_capital_events (
                    event_type, amount, account_name, affects_available_cash, note
                ) VALUES (%s, %s, %s, true, %s)
                """,
                (event_type, amount, event_type, full_note),
            )

        conn.commit()

        # 输出摘要
        desc = config['description']
        print(f"✅ {desc}")
        print(f"   金额: {float(amount):,.2f}")
        print(f"   自有资金: {float(own_cash_before):,.2f} → {float(own_cash_after):,.2f}")
        print(f"   净资产: {float(net_assets_before):,.2f} → {float(net_assets_after):,.2f}")
        print(f"   已提取累计: {float(old_withdrawn):,.2f} → {float(new_withdrawn):,.2f}")
        if note_text:
            print(f"   备注: {note_text}")

        return 0
    except Exception as e:
        conn.rollback()
        print(f"❌ 资金事件记录失败: {e}")
        return 1
    finally:
        conn.close()


if __name__ == '__main__':
    sys.exit(main())
