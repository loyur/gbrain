#!/usr/bin/env python3
"""
发送每日交易计划预览到飞书（9:15 cron）
两部分：
  1. 实盘账户（张良全权负责）→ 买入/卖出信号
  2. 主公持仓账户（分析+建议）→ 持仓概况+风险提示
"""
import subprocess
import json
import sys
from datetime import date
from pathlib import Path

DXWX_ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = DXWX_ROOT


def get_feishu_webhook() -> str:
    import os
    webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
    if not webhook:
        # Fallback: load from .env in skill root
        try:
            from dotenv import load_dotenv
            env_path = SKILL_ROOT / ".env"
            if env_path.exists():
                load_dotenv(env_path)
                webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
        except ImportError:
            pass
    return webhook


def send_feishu(msg: str) -> bool:
    webhook = get_feishu_webhook()
    if not webhook:
        print("[send_trading_plan_preview] FEISHU_WEBHOOK not set, skip", file=sys.stderr)
        return False
    import urllib.request
    payload = json.dumps({"msg_type": "text", "content": {"text": msg}}).encode()
    req = urllib.request.Request(webhook, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15):
            return True
    except Exception as e:
        print(f"[send_trading_plan_preview] Feishu send failed: {e}", file=sys.stderr)
        return False


def run_trending_dryrun(trade_date: str) -> dict:
    cmd = [
        str(DXWX_ROOT / ".venv/bin/python"),
        str(SKILL_ROOT / "scripts/run_trending_strategy.py"),
        "--dry-run",
        "--as-of-date", trade_date,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        stderr_text = (result.stderr or "")[:500]
        print(
            f"[send_trading_plan_preview] run_trending_strategy.py --dry-run 失败: {stderr_text}",
            file=sys.stderr,
        )
        return {"_error": "dry_run_failed", "_stderr": stderr_text, "_returncode": result.returncode}
    stderr_text = result.stderr[:2000]
    try:
        summary = json.loads(result.stdout.strip())
    except Exception:
        print("[send_trading_plan_preview] dry-run 输出解析失败", file=sys.stderr)
        return {"_error": "dry_run_parse_failed", "raw": result.stdout[:2000], "_stderr": stderr_text}
    if stderr_text:
        summary["_stderr"] = stderr_text
    return summary


def get_holdings_for_user(conn) -> list:
    """读取主公持仓股票池（portfolio_holding）"""
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT ts_code, name, shares, cost_price,
                   COALESCE(current_price, cost_price) as current_price,
                   ROUND(shares * (COALESCE(current_price, cost_price) - cost_price), 2) as pnl,
                   ROUND((COALESCE(current_price, cost_price) / NULLIF(cost_price, 0) - 1) * 100, 2) as pnl_pct
            FROM portfolio_holding
            WHERE COALESCE(status, 'active') = 'active'
              AND shares > 0
            ORDER BY (shares * COALESCE(current_price, cost_price)) DESC, buy_date DESC NULLS LAST, id DESC
        """)
        rows = cur.fetchall()
        cur.close()
        return rows
    except Exception as e:
        print(f"[send_trading_plan_preview] portfolio_holding query failed: {e}", file=sys.stderr)
        return []


def format_real_account_section(summary: dict, trade_date: str) -> str:
    """第一部分：实盘账户（张良全权负责）"""
    lines = ["━━━ 实盘账户（张良全权负责）━━━", ""]

    # 市场环境
    regime = summary.get("market_regime", {})
    if regime:
        allowed = regime.get("allowed", True)
        reg = regime.get("regime", "unknown")
        action = regime.get("action", "unknown")
        reason = regime.get("reason", "")
        icon = "✅" if allowed else "🚫"
        lines.append(f"【市场环境】{icon} {reg} / {action}")
        if reason:
            lines.append(f"  {reason}")
        lines.append("")

    # 买入候选
    candidates = summary.get("buy_candidates", [])
    if candidates:
        lines.append(f"【买入候选】（共 {len(candidates)} 只）")
        for i, c in enumerate(candidates[:3], 1):
            score = c.get("trend_score")
            score_str = f"{score:.1f}" if score is not None else "N/A"
            name = c.get("name", c.get("ts_code", ""))
            code = c.get("ts_code", "")
            lines.append(f"  {i}. {name}  趋势分={score_str}")
        lines.append("")
    else:
        lines.append("【买入候选】无")
        lines.append("")

    # 卖出信号
    sell_candidates = summary.get("sell_candidates", [])
    if sell_candidates:
        lines.append(f"【卖出信号】（共 {len(sell_candidates)} 只）")
        for s in sell_candidates[:5]:
            name = s.get("name", s.get("ts_code", ""))
            code = s.get("ts_code", "")
            remark = s.get("remark", "")
            detail = s.get("detail", {})
            action = detail.get("risk_decision", {}).get("action", "") if isinstance(detail, dict) else ""
            lines.append(f"  • {name}  触发{remark}  数量 {s.get('holding_shares',0)} 股")
        lines.append("")

    # 已入待买池
    enqueued = summary.get("buy_enqueued", [])
    if enqueued:
        lines.append(f"【已入待买池】")
        for e in enqueued:
            name = e.get("name", e.get("ts_code", ""))
            code = e.get("ts_code", "")
            shares = e.get("intent_shares", 0)
            price = e.get("intent_price", 0)
            lines.append(f"  • {name}  排队买入 {shares} 股 @ {price:.2f}")
        lines.append("")

    # 已跳过
    skipped = summary.get("buy_skipped", [])
    if skipped:
        lines.append(f"【已跳过】（{len(skipped)} 只）")
        for s in skipped[:5]:
            name = s.get("name", s.get("ts_code", ""))
            code = s.get("ts_code", "")
            reason = s.get("reason", "")
            lines.append(f"  ✗ {name}  {reason}")
        if len(skipped) > 5:
            lines.append(f"  ... 还有 {len(skipped)-5} 只")
        lines.append("")

    return "\n".join(lines)


def format_user_holdings_section(conn, trade_date: str) -> str:
    """第二部分：主公持仓账户（分析+建议）"""
    lines = ["", "━━━ 主公持仓账户（主公自己操作）━━━", ""]

    holdings = get_holdings_for_user(conn)
    if not holdings:
        lines.append("【持仓概况】暂无数据")
        return "\n".join(lines)

    # 表头
    header = f"{'名称':<8} {'股数':>6} {'成本':>8} {'现价':>8} {'市值':>12} {'浮盈':>12} {'仓位':>8}"
    lines.append("【持仓概况】")
    lines.append(header)
    lines.append("-" * 80)

    total_market_value = 0.0
    total_cost = 0.0
    for row in holdings:
        name = row["name"]
        shares = row["shares"]
        cost_price = row["cost_price"]
        current_price = row["current_price"]
        pnl = row["pnl"]
        pnl_pct = row["pnl_pct"]
        market_value = float(shares) * float(current_price)
        cost_value = float(shares) * float(cost_price)
        total_market_value += market_value
        total_cost += cost_value
        pnl_str = f"+{pnl:.0f}" if pnl is not None and float(pnl) >= 0 else (f"{pnl:.0f}" if pnl is not None else "N/A")
        if pnl_pct is not None:
            pos_str = f"+{float(pnl_pct):.2f}%" if float(pnl_pct) >= 0 else f"{float(pnl_pct):.2f}%"
        else:
            pos_str = "N/A"
        if len(name) > 6:
            name = name[:6]
        lines.append(
            f"{name:<8} {shares:>6,} {cost_price:>8.2f} {current_price:>8.2f} "
            f"{market_value:>12,.0f} {pnl_str:>12} {pos_str:>8}"
        )

    total_assets = total_market_value  # 简化：不含现金
    lines.append("-" * 80)

    # 风险提示（简化：检查止损和乖离率）
    lines.append("")
    lines.append("【风险提示】")
    has_warning = False
    for row in holdings:
        name = row["name"]
        shares = row["shares"]
        cost_price = row["cost_price"]
        current_price = row["current_price"]
        if shares == 0:
            continue
        if cost_price == 0 or float(cost_price) == 0:
            continue  # 成本价为0，跳过盈亏计算
        loss_pct = (float(current_price) - float(cost_price)) / float(cost_price) * 100
        if loss_pct <= -7:
            lines.append(f"  ⚠️ {name} 触发止损线（-{abs(loss_pct):.1f}%）")
            has_warning = True
        elif loss_pct <= -5:
            lines.append(f"  ⚠️ {name} 接近止损（-{abs(loss_pct):.1f}%）")
            has_warning = True
    if not has_warning:
        lines.append("  无触发止损的持仓")

    lines.append("")
    lines.append("【操作建议】")
    lines.append("  💡 如有调仓需求，请参考实盘账户的策略信号")

    return "\n".join(lines)


def get_db_conn():
    import psycopg
    from skills.SupremeFormless.core.settings import get_db_url
    return psycopg.connect(get_db_url(), row_factory=psycopg.rows.dict_row)


def main():
    today = date.today()
    trade_date = sys.argv[1] if len(sys.argv) > 1 else today.strftime("%Y-%m-%d")

    # 第一部分：实盘信号
    summary = run_trending_dryrun(trade_date)
    if summary.get("_error"):
        return 1
    part1 = format_real_account_section(summary, trade_date)

    # 第二部分：主公持仓
    try:
        conn = get_db_conn()
        part2 = format_user_holdings_section(conn, trade_date)
        conn.close()
    except Exception as e:
        part2 = f"\n[send_trading_plan_preview] 主公持仓读取失败: {e}"

    # 组装完整消息
    header = f"📋 交易计划预览 {trade_date}\n"
    footer = "\n—— SupremeFormless 每日交易计划"
    full_msg = header + part1 + part2 + footer

    print(full_msg)

    ok = send_feishu(full_msg)
    print(f"\n[send_trading_plan_preview] Feishu: {'OK' if ok else 'FAIL'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
