"""
持仓股票池数据库操作
"""
import psycopg
from decimal import Decimal
from datetime import datetime, date
from typing import Optional

from skills.SupremeFormless.core.settings import get_db_url

FEE_RATE = Decimal("0.000135")  # 单向费率 ≈0.0135%，与 realized_pnl.py TRADE_FEE_RATE 保持一致
STAMP_TAX_RATE = Decimal("0.0005")  # 卖出印花税率 0.05%，仅卖出时计入成本


def get_conn():
    return psycopg.connect(get_db_url(), row_factory=psycopg.rows.dict_row)


def record_trade(ts_code: str, name: str, trade_type: str, quantity: int,
                  price: Decimal, trade_date: date, notes: str = '',
                  idempotency_key: str = '') -> dict:
    """写入单笔交易"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO public.stock_trades 
        (ts_code, code, name, trade_type, quantity, price, trade_date, notes, idempotency_key, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (idempotency_key) DO NOTHING
        RETURNING id
    """, (ts_code, ts_code[:6], name, trade_type, quantity, Decimal(str(price)),
          datetime.combine(trade_date, datetime.min.time()), notes, idempotency_key,
          datetime.now(), datetime.now()))
    row = cur.fetchone()
    conn.commit()
    conn.close()
    return {'id': row['id'] if row else None, 'ts_code': ts_code, 'trade_type': trade_type}


def update_holding_after_trade(ts_code: str, trade_type: str, quantity: int, new_cost: Optional[Decimal] = None):
    """
    交易完成后更新持仓结构
    - buy: 增加 shares（或新增记录）
    - sell: 减少 shares（了结时了结，暂不下线）
    - new_cost: 可选，用于更新买入成本
    """
    conn = get_conn()
    cur = conn.cursor()
    now = datetime.now()

    # portfolio_holding 只能从 stock_trades 推算，禁止从 QMT 直接写入
    # 原有 buy/sell 直接更新逻辑已禁用
    pass

    conn.commit()
    conn.close()


def update_cash_balance(net_change: Decimal):
    """更新可用资金"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        UPDATE public.portfolio_cash_balance
        SET cash_amount = cash_amount + %s, update_time = %s
        WHERE ts_code = 'FUND_CASH'
    """, (Decimal(str(net_change)), datetime.now()))
    conn.commit()
    conn.close()


def get_cash_balance() -> Decimal:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT cash_amount FROM public.portfolio_cash_balance WHERE ts_code = 'FUND_CASH'")
    row = cur.fetchone()
    conn.close()
    return Decimal(str(row['cash_amount'])) if row else Decimal('0')


def get_holdings():
    """获取当前 active 持仓（shares > 0）"""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ts_code, name, shares, cost_price
        FROM public.portfolio_holding
        WHERE COALESCE(status, 'active') = 'active'
          AND shares > 0
        ORDER BY ts_code, buy_date DESC NULLS LAST, id DESC
        """
    )
    rows = cur.fetchall()
    conn.close()
    return rows
