#!/usr/bin/env python3
"""
交易时段守护脚本（每5分钟 cron）

功能：
1. 从 live_trading_pool 读取所有 holding/pending 的 ts_code
2. 调用 sf.realtime_price.get_realtime_price() 批量获取现价
3. 更新 DB 中 current_price（holding 还更新 peak_price）
4. 实盘 trailing-stop 监控已下线；本入口仅保留价格刷新与持仓快照

Cron: */5 9,10,11,13,14 * * 1-5
"""
import sys
from datetime import datetime
from pathlib import Path

WORKSPACE_ROOT = str(Path(__file__).resolve().parents[3])
if WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, WORKSPACE_ROOT)

from decimal import Decimal
import psycopg
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.core.realtime_quote import get_realtime_price


def now_str() -> str:
    return datetime.now().strftime("%H:%M:%S")


def is_trading_hours() -> bool:
    """检查当前是否在交易时段（9:15-11:30, 13:00-15:00），排除午间休市 11:30-13:00"""
    now = datetime.now()
    # 周末直接跳过
    if now.weekday() >= 5:
        return False
    t = now.time()
    # 上午盘 9:15-11:30
    from datetime import time as dtime
    morning_start = dtime(9, 15)
    morning_end = dtime(11, 30)
    afternoon_start = dtime(13, 0)
    afternoon_end = dtime(15, 0)
    if morning_start <= t <= morning_end:
        return True
    if afternoon_start <= t <= afternoon_end:
        return True
    return False


def fetch_and_update_prices(conn) -> dict:
    """获取实时价格并更新 DB，返回 {ts_code: price_info} 映射"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT ts_code FROM sf.live_trading_pool
            WHERE status IN ('holding', 'pending')
        """)
        rows = cur.fetchall()

    if not rows:
        print(f"[{now_str()}] 无 holding/pending 记录")
        return {}

    ts_codes = [r[0] for r in rows]
    result = get_realtime_price(ts_codes)

    if result.get('status') == 'non_trading_hours':
        print(f"[{now_str()}] 非交易时段: {result.get('time_msg', '')}")
        return {}

    if result.get('status') == 'error':
        print(f"[{now_str()}] 行情获取失败: {result.get('error', 'unknown')}")
        return {}

    data = result.get('data', {})
    if not data:
        print(f"[{now_str()}] 行情数据为空")
        return {}

    with conn.cursor() as cur:
        for ts_code, info in data.items():
            price = float(info.get('price', 0))
            name = info.get('name', ts_code)
            if price <= 0:
                continue
            # 更新 current_price
            cur.execute("""
                UPDATE sf.live_trading_pool
                SET current_price = %s, updated_at = NOW()
                WHERE ts_code = %s AND status IN ('holding', 'pending')
            """, (price, ts_code))
            # holding 额外更新 peak_price
            cur.execute("""
                UPDATE sf.live_trading_pool
                SET peak_price = GREATEST(COALESCE(peak_price, 0), %s),
                    updated_at = NOW()
                WHERE ts_code = %s AND status = 'holding'
            """, (price, ts_code))
            print(f"[{now_str()}] 价格更新: {ts_code} {name} {price}")

        conn.commit()

    return data


def run_guard(dry_run: bool = False) -> list:
    """主流程：更新价格；实盘止盈止损监控已废弃。"""
    if not is_trading_hours():
        print(f"[{now_str()}] 当前非交易时段，跳过")
        return []

    with psycopg.connect(get_db_url()) as conn:
        # 第一步：获取并更新价格
        price_data = fetch_and_update_prices(conn)

        if not price_data:
            return []

        # 第二步：实盘 trailing-stop 入口已删除，模拟盘不执行自动卖出。
        triggered = []
        mode_msg = "dry-run" if dry_run else "live"
        print(f"[{now_str()}] trailing-stop 监控已废弃，跳过自动卖出检查 ({mode_msg})")

        # 第三步：打印持仓快照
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
                if status == 'holding':
                    print(
                        f"[{now_str()}] 持有: {ts_code} "
                        f"现价={cur_p} 成本={cost} peak={peak} 触发价={trigger}"
                    )

    return triggered


if __name__ == "__main__":
    dry_run = "--dry-run" in sys.argv
    mode = "dry-run" if dry_run else "实盘模式"
    print(f"=== 交易时段守护 ({mode}) ===")
    try:
        triggered = run_guard(dry_run=dry_run)
        print(f"=== 守护完成 触发={len(triggered)} ===")
        sys.exit(0)
    except Exception as e:
        print(f"[{now_str()}] 异常: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
