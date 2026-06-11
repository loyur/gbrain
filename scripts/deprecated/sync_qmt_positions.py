#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
import sys

sys.exit("此脚本已废弃，请使用 skills/SupremeFormless/scripts/qmt_snapshot_sync_job.py")

"""
QMT 持仓同步脚本
SSH 获取 xtquant 持仓 → 清理旧 qmt_live 记录 → 重新插入 sf.live_trading_pool
"""
import json, os, subprocess, sys
from datetime import datetime
from pathlib import Path

SSH_HOST = "8.163.59.187"
SSH_USER = "Administrator"
SSH_PASSWORD = os.environ.get("QMT_SSH_PASSWORD") or os.environ.get("SSH_PASSWORD")
if not SSH_PASSWORD:
    raise RuntimeError("QMT_SSH_PASSWORD 环境变量未设置")
REMOTE_SCRIPT = r"C:\Users\Administrator\Documents\qmt_positions.py"

def ssh_qmt_positions():
    try:
        r = subprocess.run(
            ["sshpass", "-p", SSH_PASSWORD,
             "ssh", "-o", "StrictHostKeyChecking=no",
             f"{SSH_USER}@{SSH_HOST}",
             f"python {REMOTE_SCRIPT}"],
            capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise RuntimeError("SSH 超时")
    except FileNotFoundError:
        raise RuntimeError("sshpass 未安装")
    if r.returncode != 0:
        raise RuntimeError(f"SSH 错误: {r.returncode}")
    data = json.loads(r.stdout.strip())
    if not data.get("ok"):
        raise RuntimeError(f"QMT 查询失败: {data.get('error')}")
    return data.get("positions", [])

def normalize_code(code):
    if not code or "." in code:
        return code
    return f"{code}.SH" if code.startswith("6") else f"{code}.SZ"

def main():
    workspace = Path("/Users/loyuruan/.hermes")
    sys.path.insert(0, str(workspace))
    import psycopg

    positions = ssh_qmt_positions()
    print(f"QMT 返回 {len(positions)} 条持仓")

    conn = psycopg.connect("postgresql://loyuruan@127.0.0.1:5432/supremeformless", row_factory=psycopg.rows.dict_row)
    cur = conn.cursor()
    now = datetime.now()

    cur.execute("DELETE FROM sf.live_trading_pool WHERE signal_source = 'qmt_live'")
    print(f"已清理 {cur.rowcount} 条旧 qmt_live 记录")

    for pos in positions:
        vol = int(pos.get("volume", 0) or 0)
        if vol <= 0:
            continue
        ts_code = normalize_code(pos.get("stock_code", ""))
        if not ts_code:
            continue
        cost = float(pos.get("open_price", 0) or 0)
        cur.execute("""
            INSERT INTO sf.live_trading_pool
                (ts_code, name, cost_price, current_price, filled_shares,
                 intent_price, intent_shares, signal_source, status,
                 check_passed, peak_price, trailing_stop_price, selling_lock,
                 manual_sell_pending, updated_at)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, 'qmt_live', 'holding',
                 true, %s, 0.0, false, false, %s)
        """, (ts_code, ts_code, cost, cost, vol, cost, vol, cost, now))
        print(f"  INSERT: {ts_code} {vol}股 成本{cost:.2f}")

    conn.commit()
    cur.execute("SELECT COUNT(*) FROM sf.live_trading_pool WHERE signal_source='qmt_live'")
    count = list(cur.fetchone().values())[0]
    print(f"同步完成: {count} 条 qmt_live 持仓")
    cur.close()
    conn.close()

if __name__ == "__main__":
    main()
