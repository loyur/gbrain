#!/usr/bin/env python3
"""
全持仓 cost_price 完整性校验
通过重放 stock_trades 记录推算理论持仓成本，与实际 portfolio_holding 比对。
"""
from __future__ import annotations
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from collections import defaultdict

WORKSPACE_ROOT = Path.home() / '.hermes' / 'workspace'
sys.path.insert(0, str(WORKSPACE_ROOT))

import psycopg
from psycopg.rows import dict_row
from skills.SupremeFormless.core.settings import get_db_url

Q4 = Decimal('0.0001')

def _calculate_buy_cost(old_shares, old_cost, buy_shares, buy_price):
    total_shares = old_shares + buy_shares
    if total_shares <= 0:
        return Decimal('0')
    total_cost = Decimal(str(old_shares)) * old_cost + Decimal(str(buy_shares)) * buy_price
    return (total_cost / Decimal(str(total_shares))).quantize(Q4, rounding=ROUND_HALF_UP)

def _calculate_sell_cost(old_shares, old_cost, sell_shares, sell_price):
    remain = old_shares - sell_shares
    if remain <= 0:
        return Decimal('0')
    remaining_cost = Decimal(str(old_shares)) * old_cost - Decimal(str(sell_shares)) * sell_price
    return (remaining_cost / Decimal(str(remain))).quantize(Q4, rounding=ROUND_HALF_UP)

def verify_all(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT ts_code, trade_type, quantity, price, trade_date FROM public.stock_trades ORDER BY ts_code, trade_date ASC, id ASC")
        trades = [dict(r) for r in cur.fetchall()]
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ts_code, name, shares, cost_price
            FROM public.portfolio_holding
            WHERE COALESCE(status, 'active') = 'active'
            """
        )
        holdings = {str(r['ts_code']): dict(r) for r in cur.fetchall()}
    anomalies = []
    positions = defaultdict(lambda: {'shares': 0, 'cost': Decimal('0')})
    for t in trades:
        ts = str(t['ts_code'])
        pos = positions[ts]
        qty = int(t['quantity'])
        price = Decimal(str(t['price']))
        if t['trade_type'] == '买入':
            pos['cost'] = _calculate_buy_cost(int(pos['shares']), pos['cost'], qty, price)
            pos['shares'] += qty
        elif t['trade_type'] == '卖出':
            pos['cost'] = _calculate_sell_cost(int(pos['shares']), pos['cost'], qty, price)
            pos['shares'] -= qty
    for ts_code, pos in positions.items():
        holding = holdings.get(ts_code)
        actual_shares = int(holding['shares']) if holding else 0
        actual_cost = Decimal(str(holding['cost_price'])) if holding else Decimal('0')
        if pos['shares'] != actual_shares:
            anomalies.append({'ts_code': ts_code, 'field': 'shares', 'expected': pos['shares'], 'actual': actual_shares})
        elif pos['shares'] > 0 and abs(pos['cost'] - actual_cost) > Decimal('0.0002'):
            anomalies.append({'ts_code': ts_code, 'field': 'cost_price', 'expected': float(pos['cost']), 'actual': float(actual_cost)})
    return {'total_positions': len(positions), 'anomalies': anomalies}

def main():
    with psycopg.connect(get_db_url()) as conn:
        result = verify_all(conn)
    print(f"校验完成：总持仓 {result['total_positions']}，异常 {len(result['anomalies'])}")
    if result['anomalies']:
        print("\n异常详情：")
        for a in result['anomalies']:
            print(f"  {a['ts_code']}: {a['field']} expected={a['expected']} actual={a['actual']}")
    return 0 if not result['anomalies'] else 1

if __name__ == '__main__':
    raise SystemExit(main())
