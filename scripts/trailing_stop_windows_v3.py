#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
QMT 止盈止损自动化监控脚本 v3（Windows 常驻版）
- 非交易时段自动退出
- 纯监控：读取持仓 + 订阅实时 tick，每5秒检查触发条件
- 旧 Mac 侧 xtquant 实盘卖出桥接已下线，本脚本仅作历史参考
- 结果写入本地 JSON 日志，供 Mac 读取
"""
import json, os, sys, time
from datetime import datetime

# === xtquant 配置 ===
QMT_PATH = r"C:\国金证~1\userdata_mini"
SESSION_ID = 888888
ACCOUNT = "8886680330"

# === 策略参数 ===
TRAILING_DRAWDOWN = 0.06     # 动态回撒 6%（从 peak回落6%触发）
FIX_STOP_LOSS = 0.05         # 固定止损 5%（成本价）
POLL_INTERVAL = 5            # 轮询间隔（秒）
LOG_DIR = r"C:\Users\Administrator\qmt_logs"
STATE_FILE = os.path.join(LOG_DIR, "trailing_state.json")
TRADE_LOG = os.path.join(LOG_DIR, "trade_log.json")
PRICE_LOG = os.path.join(LOG_DIR, "price_snapshots.json")

os.makedirs(LOG_DIR, exist_ok=True)

# === 交易日历 ===
def is_trading_day():
    return datetime.now().weekday() < 5  # 0=周一 ... 4=周五

def in_trading_hours():
    now = datetime.now()
    h, m = now.hour, now.minute
    total_min = h * 60 + m
    # 9:20 - 11:30, 13:00 - 15:05
    if (9*60+20) <= total_min < (11*60+30):
        return True
    if (13*60) <= total_min <= (15*60+5):
        return True
    return False

# === xtquant 连接 ===
def connect_xtquant():
    from xtquant.xttrader import XtQuantTrader
    from xtquant.xttype import StockAccount
    from xtquant import xtconstant, xtdata

    trader = XtQuantTrader(QMT_PATH, SESSION_ID)
    trader.start()
    connected = trader.connect()
    if connected != 0:
        raise RuntimeError(f"xtquant connect 失败: {connected}")
    acc = StockAccount(ACCOUNT)
    sub = trader.subscribe(acc)
    if sub != 0:
        raise RuntimeError(f"xtquant subscribe 失败: {sub}")
    return trader, acc, xtconstant, xtdata

# === 读取持仓 ===
def load_positions(trader, acc):
    raw = trader.query_stock_positions(acc)
    positions = {}
    for p in raw:
        if p.volume > 0:
            positions[p.stock_code] = {
                "volume": p.volume,
                "cost": p.open_price,
                "peak": p.open_price,
                "trailing_stop": 0.0,
                "stop_triggered": False,
                "trailing_triggered": False,
            }
    return positions

# === 获取实时价格 ===
def get_prices(codes, xtdata):
    prices = {}
    tick_data = xtdata.get_full_tick(codes)
    for code, tick in tick_data.items():
        prices[code] = tick.get("lastPrice", 0.0)
    return prices

# === 写价格快照（供 Mac 读取）===
def write_price_snapshots(prices: dict, positions: dict):
    snapshots = {}
    now = datetime.now()
    for code, price in prices.items():
        if code not in positions:
            continue
        pos = positions[code]
        cost = pos["cost"]
        peak = pos["peak"]
        trailing_stop = pos.get("trailing_stop", 0.0)
        stop_loss = round(cost * (1 - FIX_STOP_LOSS), 3)

        snapshots[code] = {
            "time": now.isoformat(),
            "price": price,
            "cost": cost,
            "peak": peak,
            "trailing_stop": trailing_stop,
            "stop_loss": stop_loss,
            "volume": pos["volume"],
            # 触发信号（供 Mac Sell 执行器判断）
            "stop_triggered": price <= stop_loss,
            "trailing_triggered": price <= trailing_stop and price > stop_loss,
        }

    with open(PRICE_LOG, "w") as f:
        json.dump(snapshots, f, indent=2, ensure_ascii=False)

# === 主循环 ===
def run():
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now_str}] QMT 监控启动 v3（monitor-only，不执行Sell）")

    if not is_trading_day():
        print(f"[{now_str}] 今日非交易日，退出")
        sys.exit(0)

    if not in_trading_hours():
        print(f"[{now_str}] 当前非交易时段，退出")
        sys.exit(0)

    trader, acc, xtconstant, xtdata = connect_xtquant()
    print(f"[{now_str}] xtquant 连接成功")

    positions = load_positions(trader, acc)
    if not positions:
        print(f"[{now_str}] 无持仓，退出")
        sys.exit(0)

    print(f"[{now_str}] 持仓: {list(positions.keys())}")

    for code in positions:
        xtdata.subscribe_quote(code, period="tick", count=0)
    time.sleep(2)

    state = {
        "started": datetime.now().isoformat(),
        "version": "v3_monitor_only",
        "positions": positions,
    }
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

    trade_log = []
    if os.path.exists(TRADE_LOG):
        try:
            with open(TRICE_LOG) as f:
                trade_log = json.load(f)
        except Exception:
            trade_log = []

    print(f"[{now_str}] 开始监控 {len(positions)} 只持仓（Sell 由 Mac 执行）")

    while True:
        now = datetime.now()
        h, m = now.hour, now.minute
        total_min = h * 60 + m

        # 收盘退出
        if total_min > (15*60+5):
            print(f"[{now.strftime('%H:%M:%S')}] 收盘，退出")
            break

        # 午休跳过
        if (11*60+30) <= total_min < (13*60):
            time.sleep(60)
            continue

        if not is_trading_day():
            print(f"[{now.strftime('%H:%M:%S')}] 非交易日，退出")
            break

        try:
            prices = get_prices(list(positions.keys()), xtdata)
        except Exception as e:
            print(f"[{now.strftime('%H:%M:%S')}] get_prices 失败: {e}")
            time.sleep(POLL_INTERVAL)
            continue

        changed = False
        for code, price in prices.items():
            if price <= 0 or code not in positions:
                continue

            pos = positions[code]
            cost = pos["cost"]
            peak = pos["peak"]
            vol = pos["volume"]

            # 更新 peak
            if price > peak:
                pos["peak"] = price
                peak = price

            trailing_stop = round(peak * (1 - TRAILING_DRAWDOWN), 3)
            stop_loss = round(cost * (1 - FIX_STOP_LOSS), 3)
            pos["trailing_stop"] = trailing_stop

            # 检查触发（不执行 sell，只记录日志）
            reason = None
            if price <= stop_loss and not pos["stop_triggered"]:
                pos["stop_triggered"] = True
                reason = f"固定止损(价格{price}<=止损价{stop_loss})"
            elif price <= trailing_stop and not pos["trailing_triggered"] and not pos["stop_triggered"]:
                pos["trailing_triggered"] = True
                reason = f"动态回撒(价格{price}<=回撒触发{trailing_stop})"

            if reason:
                print(f"[{now.strftime('%H:%M:%S')}] {code} 触发: {reason}（等待 Mac 执行Sell）")
                # 记录到 trade_log（供 Mac 读取）
                trade_record = {
                    "time": now.isoformat(),
                    "code": code,
                    "trigger_price": price,
                    "peak": peak,
                    "cost": cost,
                    "trigger_reason": reason,
                    "volume": vol,
                    "status": "pending_mac_sell",  # Mac Sell 执行器负责落地
                }
                trade_log.append(trade_record)
                with open(TRADE_LOG, "w") as f:
                    json.dump(trade_log, f, indent=2, ensure_ascii=False)
                del positions[code]
                changed = True

        # 每轮写价格快照
        write_price_snapshots(prices, positions)

        if changed:
            state["positions"] = positions
            with open(STATE_FILE, "w") as f:
                json.dump(state, f, indent=2, ensure_ascii=False)

        time.sleep(POLL_INTERVAL)

    # 日结
    final_state = {
        "ended": datetime.now().isoformat(),
        "total_trades_triggered": len([t for t in trade_log if t.get("status") == "pending_mac_sell"]),
        "positions_remaining": len(positions),
    }
    with open(STATE_FILE, "w") as f:
        json.dump(final_state, f, indent=2, ensure_ascii=False)
    print(f"[{datetime.now().strftime('%H:%M:%S')}] 监控结束，日结完成")
    trader.stop()

if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        print(f"FATAL: {e}")
        import traceback; traceback.print_exc()
        sys.exit(1)
