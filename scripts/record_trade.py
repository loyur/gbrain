#!/usr/bin/env python3
"""
record_trade.py — 记录持仓交易，自动计算 T+0 成本。

用法：
  python3 scripts/record_trade.py buy   002600 领益智造  50000 15.44 "接回"
  python3 scripts/record_trade.py sell  000422 湖北宜化    100 13.97 "全部卖出"

T+0 同一天同只股票先卖后买/先买后卖：
  新成本单价 = (旧总成本 + 当日净投入) / 新股数
  当日净投入 = Σ买入金额 - Σ卖出金额
"""

import sys
import psycopg
from datetime import date

DB = dict(host='127.0.0.1', port=5432, dbname='supremeformless', user='loyuruan')

def today_str():
    return date.today().isoformat()

def get_active_holding(cur, ts_code):
    cur.execute(
        "SELECT id, shares, cost_price FROM public.portfolio_holding "
        "WHERE ts_code=%s AND status='active' LIMIT 1",
        (ts_code,))
    row = cur.fetchone()
    return row

def get_today_sells(cur, ts_code, d):
    cur.execute(
        "SELECT COALESCE(SUM(quantity), 0)::int, COALESCE(SUM(quantity*price), 0) "
        "FROM public.stock_trades "
        "WHERE ts_code=%s AND trade_type='sell' AND trade_date::date=%s",
        (ts_code, d))
    qty, amount = cur.fetchone()
    return int(qty), float(amount)

def get_today_buys(cur, ts_code, d):
    cur.execute(
        "SELECT COALESCE(SUM(quantity), 0)::int, COALESCE(SUM(quantity*price), 0) "
        "FROM public.stock_trades "
        "WHERE ts_code=%s AND trade_type='buy' AND trade_date::date=%s",
        (ts_code, d))
    qty, amount = cur.fetchone()
    return int(qty), float(amount)

def record_trade(ts_code, code, name, trade_type, quantity, price, notes=""):
    with psycopg.connect(**DB) as conn:
        with conn.cursor() as cur:
            d = today_str()
            
            # 记录交易
            cur.execute(
                "INSERT INTO public.stock_trades "
                "(ts_code, code, name, trade_type, quantity, price, trade_date, notes) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (ts_code, code, name, trade_type, quantity, price, d, notes))
            print(f"  ✅ {trade_type.upper():4s} {name:8s} {quantity:>6}股 @ {price:.4f}")

            # 查当前活跃持仓
            holding = get_active_holding(cur, ts_code)
            
            if trade_type == 'sell':
                if holding:
                    new_shares = holding[1] - quantity
                    if new_shares <= 0:
                        # 清仓
                        cur.execute(
                            "UPDATE public.portfolio_holding SET status='closed', "
                            "sell_date=%s WHERE id=%s",
                            (d, holding[0]))
                        print(f"  ℹ️  {name} 已清仓（status=closed）")
                    else:
                        cur.execute(
                            "UPDATE public.portfolio_holding SET shares=%s WHERE id=%s",
                            (new_shares, holding[0]))
                        print(f"  ℹ️  {name} 剩余 {new_shares} 股")
                else:
                    print(f"  ⚠️  无可卖持仓，仅记录交易")
                    
            elif trade_type == 'buy':
                # 查今天已有买卖记录
                sold_qty, sold_amount = get_today_sells(cur, ts_code, d)
                bought_qty, bought_amount = get_today_buys(cur, ts_code, d)
                
                # T+0 场景：当天有卖出记录 → 一次性算总账
                if sold_qty > 0:
                    # 从已 closed 的持仓取卖出前的旧成本
                    cur.execute(
                        "SELECT shares, cost_price FROM public.portfolio_holding "
                        "WHERE ts_code=%s AND status='closed' AND sell_date=%s "
                        "ORDER BY id DESC LIMIT 1",
                        (ts_code, d))
                    old = cur.fetchone()
                    if old:
                        old_shares, old_cost = old
                        old_total_cost = old_shares * float(old_cost)
                        total_shares = bought_qty
                        net_flow = bought_amount - sold_amount
                        new_total_cost = old_total_cost + net_flow
                        new_cost_price = round(new_total_cost / total_shares, 4) if total_shares > 0 else 0
                        
                        if holding:
                            # 已有持仓（今天曾创建），更新
                            cur.execute(
                                "UPDATE public.portfolio_holding SET shares=%s, cost_price=%s WHERE id=%s",
                                (total_shares, new_cost_price, holding[0]))
                            print(f"  ✅ 更新持仓 {total_shares}股 @ {new_cost_price} (T+0 重算)")
                        else:
                            cur.execute(
                                "INSERT INTO public.portfolio_holding "
                                "(ts_code, name, shares, cost_price, status, buy_date) "
                                "VALUES (%s,%s,%s,%s,'active',%s)",
                                (ts_code, name, total_shares, new_cost_price, d))
                            print(f"  ✅ 新建持仓 {total_shares}股 @ {new_cost_price} (T+0 继承旧成本)")
                    else:
                        # 找不到旧持仓，按买入均价
                        avg_price = round(bought_amount / bought_qty, 4) if bought_qty > 0 else 0
                        if holding:
                            cur.execute(
                                "UPDATE public.portfolio_holding SET shares=%s, cost_price=%s WHERE id=%s",
                                (bought_qty, avg_price, holding[0]))
                        else:
                            cur.execute(
                                "INSERT INTO public.portfolio_holding "
                                "(ts_code, name, shares, cost_price, status, buy_date) "
                                "VALUES (%s,%s,%s,%s,'active',%s)",
                                (ts_code, name, bought_qty, avg_price, d))
                        print(f"  ✅ 新建持仓 {bought_qty}股 @ {avg_price} (无旧持仓，简单均价)")
                        
                elif holding:
                    # 已有活跃持仓，直接加仓（非T+0）
                    old_shares = holding[1]
                    old_cost = float(holding[2])
                    new_shares = old_shares + quantity
                    total_cost = old_cost * old_shares + price * quantity
                    new_cost = round(total_cost / new_shares, 4)
                    cur.execute(
                        "UPDATE public.portfolio_holding SET shares=%s, cost_price=%s WHERE id=%s",
                        (new_shares, new_cost, holding[0]))
                    print(f"  ✅ 加仓 {quantity}股 → 总 {new_shares}股 @ {new_cost}")
                    
                else:
                    # 全新买入
                    cur.execute(
                        "INSERT INTO public.portfolio_holding "
                        "(ts_code, name, shares, cost_price, status, buy_date) "
                        "VALUES (%s,%s,%s,%s,'active',%s)",
                        (ts_code, name, quantity, price, d))
                    print(f"  ✅ 新建持仓 {quantity}股 @ {price}")


if __name__ == '__main__':
    if len(sys.argv) < 5:
        print(__doc__)
        sys.exit(1)
    
    trade_type = sys.argv[1].lower()
    if trade_type not in ('buy', 'sell'):
        print("类型必须是 buy 或 sell")
        sys.exit(1)
    
    code = sys.argv[2]
    name = sys.argv[3]
    quantity = int(sys.argv[4])
    price = float(sys.argv[5])
    notes = sys.argv[6] if len(sys.argv) > 6 else ""
    
    ts_code = f"{code}.SZ" if code.startswith('00') or code.startswith('30') else f"{code}.SH"
    record_trade(ts_code, code, name, trade_type, quantity, price, notes)
