#!/usr/bin/env python3
"""
盘中行情刷新守护脚本（crontab 调度，*/3 分钟）。

功能：
1. 从 sf.live_trading_pool 读取所有 holding/pending 的股票代码
2. 调用 get_realtime_quotes() 批量获取实时行情
3. 更新 DB 中 current_price（holding 额外更新 peak_price）
4. 模拟盘不执行自动卖出，仅刷新价格

Crontab: */3 9,10,11,13,14 * * 1-5
"""
from __future__ import annotations

import sys
from datetime import datetime, time as dtime
from pathlib import Path

WORKSPACE_ROOT = str(Path.home() / ".hermes")
if WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, WORKSPACE_ROOT)

import psycopg
from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes
from skills.SupremeFormless.core.settings import get_db_url


def now_str() -> str:
    return datetime.now().strftime("%H:%M:%S")


def is_trading_hours() -> bool:
    """9:15-11:30, 13:00-15:00"""
    now = datetime.now()
    if now.weekday() >= 5:
        return False
    t = now.time()
    if dtime(9, 15) <= t <= dtime(11, 30):
        return True
    if dtime(13, 0) <= t <= dtime(15, 0):
        return True
    return False


def _ts_to_code(ts_code: str) -> str:
    """600519.SH -> 600519"""
    return ts_code.split(".")[0]


def main() -> int:
    if not is_trading_hours():
        print(f"[{now_str()}] 非交易时段，跳过")
        return 0

    print(f"[{now_str()}] === 盘中行情刷新开始 ===")

    with psycopg.connect(get_db_url()) as conn:
        # 1. 读取持仓
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ts_code FROM sf.live_trading_pool
                WHERE status IN ('holding', 'pending')
            """)
            rows = cur.fetchall()

        if not rows:
            print(f"[{now_str()}] 无 holding/pending 记录")
            return 0

        ts_codes = [r[0] for r in rows]
        codes = [_ts_to_code(tc) for tc in ts_codes]
        ts_to_code = dict(zip(codes, ts_codes))

        # 2. 获取实时行情
        quotes = get_realtime_quotes(codes)
        if not quotes:
            print(f"[{now_str()}] 行情数据为空")
            return 0

        # 3. 更新 DB
        updated = 0
        for q in quotes:
            code = q.get("code", "")
            ts_code = ts_to_code.get(code, "")
            if not ts_code:
                continue
            price = float(q.get("price", 0))
            name = q.get("name", "")
            if price <= 0:
                continue

            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE sf.live_trading_pool
                    SET current_price = %s, updated_at = NOW()
                    WHERE ts_code = %s AND status IN ('holding', 'pending')
                """, (price, ts_code))
                cur.execute("""
                    UPDATE sf.live_trading_pool
                    SET peak_price = GREATEST(COALESCE(peak_price, 0), %s),
                        updated_at = NOW()
                    WHERE ts_code = %s AND status = 'holding'
                """, (price, ts_code))
            updated += 1

        conn.commit()
        print(f"[{now_str()}] 更新 {updated}/{len(ts_codes)} 只股票行情")

        # 4. 打印持仓快照
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ts_code, name, current_price, cost_price, peak_price,
                       trailing_stop_price, status
                FROM sf.live_trading_pool
                WHERE status IN ('holding', 'pending')
                ORDER BY id
            """)
            for row in cur.fetchall():
                ts_code, name, cur_p, cost, peak, trigger, status = row
                if status == "holding":
                    pnl_pct = ((cur_p or 0) - (cost or 0)) / (cost or 1) * 100 if cost else 0
                    print(
                        f"  {ts_code} {name} 现价={cur_p} 成本={cost} "
                        f"peak={peak} 盈亏={pnl_pct:+.1f}%"
                    )

    print(f"[{now_str()}] === 盘中行情刷新完成 ===")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"[{now_str()}] 异常: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
