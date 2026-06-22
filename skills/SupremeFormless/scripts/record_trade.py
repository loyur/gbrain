#!/usr/bin/env python3
"""
SupremeFormless - 交易写入铁律入口

统一真源：所有账务写入统一调用 skills.SupremeFormless.modules.pnl.realized_pnl.record_trade。
"""
from __future__ import annotations

import sys
MIN_VER = (3, 10)
if sys.version_info < MIN_VER:
    raise SystemExit(f"请使用 Python {'.'.join(map(str, MIN_VER))}+ 运行，当前 {sys.version_info}")

import argparse
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
for _path in (WORKSPACE_ROOT, WORKSPACE_ROOT / 'skills' / 'SupremeFormless', WORKSPACE_ROOT / 'skills'):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.modules.pnl.realized_pnl import record_trade as core_record_trade


def get_conn() -> psycopg.Connection:
    return psycopg.connect(get_db_url())


def _get_holding(conn: psycopg.Connection, ts_code: str) -> dict | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ts_code, name, shares, cost_price, peak_price
            FROM public.portfolio_holding
            WHERE ts_code = %s
              AND COALESCE(status, 'active') = 'active'
              AND COALESCE(shares, 0) > 0
            ORDER BY buy_date DESC NULLS LAST, id DESC
            LIMIT 1
            """,
            (ts_code,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def _print_trade_summary(result: dict, action: str, name: str, price: Decimal) -> None:
    cash_before = float(result.get('cash_before') or 0.0)
    cash_after = float(result.get('cash_after') or 0.0)
    own_cash_after = float(result.get('own_cash_after') or 0.0)
    margin_debt_after = float(result.get('margin_debt_after', result.get('margin_used_after')) or 0.0)
    margin_delta = float(result.get('margin_delta') or 0.0)
    margin_repaid = float(result.get('margin_repaid') or 0.0)
    shares = int(result.get('shares') or 0)

    if result.get('error') == 'duplicate_operation_log':
        message = result.get('message') or '操作日志已存在，持仓变更已中止以避免数据不一致'
        print(f"❌ 交易未执行: {message} (ts_code={result.get('ts_code')}, action={result.get('action')})")
        return

    if action == 'buy':
        print(
            f"买入: {name} {shares}股 @ {price}, 净现金 {cash_before:,.2f} → {cash_after:,.2f}, "
            f"自有资金 {own_cash_after:,.2f}, 融资负债 {margin_debt_after:,.2f}, "
            f"本次融资 {margin_delta:,.2f}, realized_pnl: None"
        )
        if result.get('carry_consumed'):
            print("  ↳ 消耗待回补 carry")
        return

    if result.get('error') == 'no_holding':
        print(f"❌ 未找到 {result.get('ts_code')} 的持仓记录")
        return

    if result.get('fully_cleared'):
        realized = result.get('realized_pnl')
        if result.get('pending_close'):
            pnl_display = "None (pending_close, 15:00 后未买回再确认)"
        else:
            pnl_display = f"{float(realized):,.2f}" if realized is not None else "None (日内T)"
        action_label = '融资平仓' if margin_repaid > 0 else '卖出'
        print(
            f"{action_label}: {name} {shares}股 @ {price}, realized_pnl: {pnl_display}, "
            f"fully_cleared: True, 净现金 {cash_before:,.2f} → {cash_after:,.2f}, "
            f"自有资金 {own_cash_after:,.2f}, 融资负债 {margin_debt_after:,.2f}, "
            f"本次还款 {margin_repaid:,.2f}"
        )
    else:
        carry = float(result.get('carry_amount') or 0.0)
        action_label = '融资平仓' if margin_repaid > 0 else '卖出'
        print(
            f"{action_label}: {name} {shares}股 @ {price}, realized_pnl: None "
            f"(部分卖出, carry={carry:,.2f}), 净现金 {cash_before:,.2f} → {cash_after:,.2f}, "
            f"自有资金 {own_cash_after:,.2f}, 融资负债 {margin_debt_after:,.2f}, "
            f"本次还款 {margin_repaid:,.2f}"
        )


def _build_note_suffix(prediction_id: str | None, signal_source: str | None) -> str:
    parts: list[str] = []
    if prediction_id:
        parts.append(f"prediction_id={prediction_id}")
    if signal_source:
        parts.append(f"signal_source={signal_source}")
    return "; ".join(parts)



def main() -> int:
    parser = argparse.ArgumentParser(description='SupremeFormless - 交易写入铁律入口')
    parser.add_argument('--ts-code', required=True, help='股票代码 (XXXXXX.SH/SZ)')
    parser.add_argument('--name', required=True, help='股票名称')
    parser.add_argument(
        '--action',
        required=True,
        choices=['buy', 'sell', 'margin-buy', 'margin-sell', '融资买入', '融资平仓'],
        help='buy、sell 或 margin-buy/融资买入 或 margin-sell/融资平仓',
    )
    parser.add_argument(
        '--trade-type',
        choices=['买入', '卖出', '融资买入', '融资平仓'],
        default=None,
        help='兼容旧流程的交易类型别名；融资买入等同 --action margin-buy，融资平仓等同 --action margin-sell',
    )
    parser.add_argument('--shares', required=True, type=int, help='股数')
    parser.add_argument('--price', required=True, type=float, help='成交价格')
    parser.add_argument('--trade-time', default=None, help='交易时间 YYYY-MM-DD HH:MM:SS')
    parser.add_argument('--force-clear', action='store_true', help='强制清仓 (仅 sell)')
    parser.add_argument('--trailing-stop', action='store_true', help='启用追踪止损提示')
    parser.add_argument('--peak-price', type=float, default=None, help='峰值价')
    parser.add_argument('--trailing-stop-price', type=float, default=None, help='追踪止损线（兼容保留）')
    parser.add_argument('--no-chase-clear', action='store_true', help='触发 no_chase commit')
    parser.add_argument('--no-chase-threshold', type=float, default=5.0, help='no_chase 阈值')
    parser.add_argument('--attribution-price-move', type=float, default=0.5)
    parser.add_argument('--attribution-news-sentiment', type=float, default=0.3)
    parser.add_argument('--attribution-fund-flow', type=float, default=0.2)
    parser.add_argument('--prediction-id', default=None, help='关联预测 ID')
    parser.add_argument('--signal-source', default=None, help='信号来源')
    parser.add_argument(
        '--fund-source',
        default='auto',
        choices=['auto', 'self', 'margin'],
        help='资金来源：auto=优先自有、不足转融资；self=自有资金；margin=融资买入/卖出优先还款',
    )
    args = parser.parse_args()

    ts_code = normalize_ts_code(args.ts_code)
    name = args.name
    action = args.action
    if args.trade_type:
        action = {'买入': 'buy', '卖出': 'sell', '融资买入': 'margin-buy', '融资平仓': 'margin-sell'}[args.trade_type]
    if action == '融资买入':
        action = 'margin-buy'
    if action == '融资平仓':
        action = 'margin-sell'
    shares = args.shares
    price = Decimal(str(args.price))
    trade_time = datetime.strptime(args.trade_time, '%Y-%m-%d %H:%M:%S') if args.trade_time else datetime.now()
    fund_source = args.fund_source
    core_action = action
    if action == 'margin-buy':
        core_action = 'buy'
        fund_source = 'margin'
    if action == 'margin-sell':
        core_action = 'sell'
        fund_source = 'margin'

    if core_action == 'sell' and args.trailing_stop:
        conn = get_conn()
        try:
            holding = _get_holding(conn, ts_code)
        except Exception:
            holding = None
        finally:
            conn.close()

        if holding:
            peak = Decimal(str(args.peak_price)) if args.peak_price is not None else Decimal(str(holding.get('peak_price') or 0))
            cost = Decimal(str(holding.get('cost_price') or 0))
            if peak > 0:
                stop_line = max(peak * Decimal('0.98'), cost)
                print(f"  追踪止损: 峰值={float(peak):.2f}, 止损线={float(stop_line):.2f}, 当前={float(price):.2f}")
                if price <= stop_line:
                    print("  ⚠️ 已触发追踪止损！建议立即卖出")

    conn = get_conn()
    source_trade_id = str(uuid.uuid4())
    try:
        result = core_record_trade(
            conn=conn,
            ts_code=ts_code,
            name=name,
            action=core_action,
            shares=shares,
            price=float(price),
            trade_time=trade_time,
            force_clear=args.force_clear,
            source_trade_id=source_trade_id,
            fund_source=fund_source,
        )

        if result.get('error') == 'duplicate_operation_log':
            _print_trade_summary(result, core_action, name, price)
            return 1

        note_suffix = _build_note_suffix(args.prediction_id, args.signal_source)
        if note_suffix:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.stock_trades
                    SET notes = CASE
                        WHEN notes IS NULL OR btrim(notes) = '' THEN %s
                        ELSE notes || ' | ' || %s
                    END
                    WHERE idempotency_key = %s
                    """,
                    (note_suffix, note_suffix, source_trade_id),
                )
            conn.commit()

        _print_trade_summary(result, core_action, name, price)

        if core_action == 'sell' and result.get('fully_cleared') and args.no_chase_clear:
            try:
                from skills.SupremeFormless.modules.operations.no_chase_commits import create_commit

                realized = result.get('realized_pnl') or 0
                holding_days = 1
                create_commit(
                    ts_code=ts_code,
                    name=name,
                    bias_pct=args.no_chase_threshold,
                    threshold=args.no_chase_threshold,
                    realized_pnl=realized,
                    holding_days=holding_days,
                    attribution={
                        'price_move': args.attribution_price_move,
                        'news_sentiment': args.attribution_news_sentiment,
                        'fund_flow': args.attribution_fund_flow,
                    },
                    note=f"no_chase清仓, realized_pnl={realized:,.2f}",
                )
                print("  ↳ no_chase commit 已写入")
            except ImportError:
                print("  ⚠️ no_chase_commits 模块未安装，跳过 commit 写入")
            except Exception as e:
                print(f"  ⚠️ no_chase commit 写入失败: {e}")

    except Exception as e:
        conn.rollback()
        print(f"❌ 交易执行失败: {e}")
        raise
    finally:
        conn.close()

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
