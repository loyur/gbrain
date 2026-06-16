#!/usr/bin/env python3
"""QMT 模拟盘持仓报送脚本。

支持 --dry-run（打印到 stdout）和 --time morning/afternoon 参数。
独立运行，exit 0 表示成功。

数据边界：
  - 只读 sf.live_trading_pool + sf.trade_records
  - 不碰 public schema
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes
from skills.SupremeFormless.core.settings import get_db_url

logger = logging.getLogger(__name__)

ORDINARY_LOT = 100


def _normalize_code(code: str) -> str:
    """Unify ts_code to the short form for quote lookup."""
    upper = code.strip().upper()
    if upper.endswith(".SH") or upper.endswith(".SZ"):
        return upper[:-3]
    if upper.startswith("SH") or upper.startswith("SZ"):
        return upper[2:]
    return upper


def _fetch_cash_from_records(conn: Any, initial_cash: float) -> float:
    """Calculate cash balance from sf.trade_records."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('sf.trade_records') AS table_name")
        table_row = cur.fetchone()
        if not table_row or table_row["table_name"] is None:
            return initial_cash

        cur.execute(
            """
            SELECT COALESCE(SUM(
                CASE
                    WHEN lower(trade_type) IN ('buy', 'b') OR trade_type = '买入'
                        THEN -1 * COALESCE(quantity, 0) * COALESCE(price, 0)
                    WHEN lower(trade_type) IN ('sell', 's') OR trade_type = '卖出'
                        THEN COALESCE(quantity, 0) * COALESCE(price, 0)
                    ELSE 0
                END
            ), 0) AS cash_delta
            FROM sf.trade_records
            """
        )
        row = cur.fetchone()
        return initial_cash + (float(row["cash_delta"]) if row and row["cash_delta"] is not None else 0.0)


def _get_sim_initial_cash() -> float:
    """Read initial cash for simulated trading."""
    try:
        from os import getenv

        return float(getenv("SF_SIM_INITIAL_CASH", "1000000"))
    except (TypeError, ValueError):
        return 1_000_000.0


def fetch_report_data() -> dict[str, Any]:
    """Query positions + trades, enrich with realtime quotes."""
    import psycopg
    from psycopg.rows import dict_row

    db_url = get_db_url()
    conn = psycopg.connect(db_url, row_factory=dict_row)

    # --- 持仓 ---
    positions: list[dict[str, Any]] = []
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('sf.live_trading_pool') AS table_name")
            row = cur.fetchone()
            if row and row["table_name"]:
                cur.execute(
                    """
                    SELECT ts_code, name,
                           COALESCE(filled_shares, 0)::int AS shares,
                           COALESCE(cost_price, 0)::float AS cost_price,
                           COALESCE(current_price, cost_price, 0)::float AS current_price
                    FROM sf.live_trading_pool
                    WHERE COALESCE(status, 'holding') = 'holding'
                      AND COALESCE(filled_shares, 0) > 0
                    ORDER BY ts_code
                    """
                )
                positions = [dict(r) for r in cur.fetchall()]
    except Exception as exc:
        logger.warning("读取持仓失败: %s", exc)

    # --- 当日交易 ---
    today_str = datetime.now().strftime("%Y-%m-%d")
    today_trades: list[dict[str, Any]] = []
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('sf.trade_records') AS table_name")
            row = cur.fetchone()
            if row and row["table_name"]:
                cur.execute(
                    """
                    SELECT ts_code, name, trade_type, quantity, price, trade_date
                    FROM sf.trade_records
                    WHERE trade_date::date = %s
                    ORDER BY trade_date ASC
                    """,
                    (today_str,),
                )
                today_trades = [dict(r) for r in cur.fetchall()]
    except Exception as exc:
        logger.warning("读取当日交易记录失败: %s", exc)

    # --- 资金 ---
    initial_cash = _get_sim_initial_cash()
    cash = _fetch_cash_from_records(conn, initial_cash)

    conn.close()

    # --- 实时行情 ---
    codes = [str(p["ts_code"]) for p in positions if p.get("ts_code")]
    quote_map: dict[str, dict[str, Any]] = {}
    if codes:
        try:
            quotes = get_realtime_quotes(codes)
            for q in quotes:
                key = _normalize_code(str(q.get("code", "")))
                quote_map[key] = q
        except Exception as exc:
            logger.warning("实时行情获取失败，使用持仓现价: %s", exc)

    # 用实时价更新现价
    for pos in positions:
        qk = _normalize_code(str(pos.get("ts_code", "")))
        qq = quote_map.get(qk)
        if qq:
            rp = float(qq.get("price") or 0)
            if rp > 0:
                pos["current_price"] = rp
            name = qq.get("name") or ""
            if name:
                pos["name"] = name

    return {
        "positions": positions,
        "cash": cash,
        "initial_cash": initial_cash,
        "today_trades": today_trades,
    }


def format_report(data: dict[str, Any], time_label: str = "收盘") -> str:
    """Build the Chinese markdown report."""
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M:%S")

    positions = data["positions"]
    cash = float(data["cash"])
    today_trades = data["today_trades"]

    # 计算汇总
    market_value = 0.0
    total_cost = 0.0
    day_pnl = 0.0
    day_cost_total = 0.0

    for pos in positions:
        qty = int(pos.get("shares", 0) or 0)
        curr = float(pos.get("current_price", 0) or 0)
        cost = float(pos.get("cost_price", 0) or 0)
        market_value += qty * curr
        total_cost += qty * cost

    total_asset = cash + market_value
    total_pnl = market_value - total_cost
    total_pnl_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0.0

    lines: list[str] = []
    lines.append(f"📊 QMT模拟盘持仓报送 | {date_str} {time_str}")
    lines.append("")

    # ── 持仓概览 ──
    lines.append("【持仓概览】")
    lines.append(
        f"总资产: ¥{total_asset:,.2f} | "
        f"持仓市值: ¥{market_value:,.2f} | "
        f"可用资金: ¥{cash:,.2f}"
    )
    lines.append(
        f"持仓数: {len(positions)} 只 | "
        f"累计盈亏: ¥{total_pnl:+,.2f} ({total_pnl_pct:+.2f}%)"
    )
    lines.append("")

    # ── 持仓明细 ──
    lines.append("【持仓明细】")
    header = f"| {'代码':<10} | {'名称':<8} | {'持仓量':<6} | {'成本价':<10} | {'现价':<10} | {'盈亏':<12} | {'盈亏%':<8}"
    lines.append(header)
    lines.append("|" + "-" * (len(header) - 2) + "|")

    for pos in positions:
        qty = int(pos.get("shares", 0) or 0)
        cost = float(pos.get("cost_price", 0) or 0)
        curr = float(pos.get("current_price", 0) or 0)
        pnl = (curr - cost) * qty
        pnl_pct = (curr - cost) / cost * 100 if cost > 0 else 0.0
        name = (pos.get("name") or "")[:8]
        lines.append(
            f"| {pos['ts_code']:<10} | {name:<8} | {qty:<6} | "
            f"{cost:<10.3f} | {curr:<10.3f} | "
            f"{pnl:<+12.2f} | {pnl_pct:<+8.2f}%"
        )
    lines.append("")

    # ── 当日交易记录 ──
    lines.append("【当日交易记录】")
    if today_trades:
        t_header = f"| {'时间':<10} | {'代码':<10} | {'名称':<8} | {'方向':<4} | {'数量':<6} | {'价格':<10}"
        lines.append(t_header)
        lines.append("|" + "-" * (len(t_header) - 2) + "|")
        for trade in today_trades:
            trade_time = trade.get("trade_date", "")
            if hasattr(trade_time, "strftime"):
                trade_time = trade_time.strftime("%H:%M:%S")
            elif isinstance(trade_time, str) and len(trade_time) >= 19:
                trade_time = trade_time[11:19]
            else:
                trade_time = str(trade_time)
            trade_type = str(trade.get("trade_type", "")).lower()
            direction = "买入" if trade_type in ("buy", "b", "买入") else "卖出"
            t_name = (trade.get("name") or "")[:8]
            lines.append(
                f"| {trade_time:<10} | {trade['ts_code']:<10} | {t_name:<8} | "
                f"{direction:<4} | {trade['quantity']:<6} | {float(trade['price']):<10.3f}"
            )
    else:
        lines.append("今日无交易")

    lines.append("")
    lines.append(f"---\n报送时间: {date_str} {time_str}（{time_label}）")
    return "\n".join(lines)


def _read_keychain_secret(account: str, service: str = "sf") -> str:
    """Read a secret from macOS keychain."""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return ""


def _get_feishu_webhook() -> str:
    """Get Feishu webhook URL from env or keychain."""
    return (
        os.environ.get("FEISHU_WEBHOOK", "").strip()
        or os.environ.get("FEISHU_WEBHOOK_URL", "").strip()
        or _read_keychain_secret("FEISHU_WEBHOOK")
        or _read_keychain_secret("FEISHU_WEBHOOK_URL")
    )


def _send_feishu(report: str, webhook: str) -> tuple[bool, str]:
    """Send markdown report via Feishu custom bot webhook."""
    import urllib.request
    from urllib.error import HTTPError, URLError

    max_chunk = 15000
    if len(report) <= max_chunk:
        payload = json.dumps({
            "msg_type": "text",
            "content": {"text": report},
        }).encode("utf-8")
        try:
            req = urllib.request.Request(
                webhook,
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode("utf-8")
                data = json.loads(body)
                if data.get("StatusCode") == 0 or data.get("code") == 0:
                    return True, "飞书推送成功"
                return False, f"飞书推送失败: {data}"
        except (HTTPError, URLError, json.JSONDecodeError, OSError) as exc:
            return False, f"飞书推送失败: {exc}"

    # 超长文本分 chunk 发送
    chunks = [report[i: i + max_chunk] for i in range(0, len(report), max_chunk)]
    for idx, chunk in enumerate(chunks):
        payload = json.dumps({
            "msg_type": "text",
            "content": {"text": f"（第 {idx + 1}/{len(chunks)} 段）\n\n{chunk}"},
        }).encode("utf-8")
        try:
            req = urllib.request.Request(
                webhook,
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode("utf-8")
                data = json.loads(body)
                if not (data.get("StatusCode") == 0 or data.get("code") == 0):
                    return False, f"飞书推送失败 (chunk {idx + 1}/{len(chunks)}): {data}"
        except (HTTPError, URLError, json.JSONDecodeError, OSError) as exc:
            return False, f"飞书推送失败 (chunk {idx + 1}/{len(chunks)}): {exc}"
    return True, f"飞书推送成功（{len(chunks)} 段）"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QMT 模拟盘持仓报送")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅打印到 stdout，不推送飞书",
    )
    parser.add_argument(
        "--time",
        default="收盘",
        choices=["morning", "afternoon", "收盘"],
        help="报送时段（默认 closing）",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    time_label = {"morning": "午间", "afternoon": "收盘"}.get(args.time, args.time)
    data = fetch_report_data()
    report = format_report(data, time_label=time_label)

    # 始终输出到 stdout
    print(report)

    if args.dry_run:
        logger.info("dry-run 模式，不推送飞书")
        return 0

    # 非 dry-run：尝试飞书推送
    webhook = _get_feishu_webhook()
    if not webhook:
        logger.info("Feishu webhook 未配置，仅输出到 stdout")
        return 0

    ok, msg = _send_feishu(report, webhook)
    if ok:
        logger.info("飞书推送成功")
    else:
        logger.warning("飞书推送失败: %s", msg)
        # 推送失败时仍以 exit 0 返回（报告已输出到 stdout，可被 cron 捕获）
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
