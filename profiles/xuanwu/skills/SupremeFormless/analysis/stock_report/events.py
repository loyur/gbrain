# -*- coding: utf-8 -*-
"""公司事件驱动分析。

检测财报发布、大宗交易、机构调研、增减持等事件。
参考 vibe-trading corporate-events skill 思路。
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)

from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
from skills.SupremeFormless.analysis.stock_report.fetcher import (
    fetch_financials, fetch_ratings,
)
from skills.SupremeFormless.core.settings import get_db_url


def get_events(ts_code: str) -> dict:
    """获取近期公司事件。"""
    result = {
        "ts_code": ts_code,
        "financials": [],
        "block_trades": [],
        "institutional_visits": [],
        "shareholder_changes": [],
        "lockup_expiry": [],
    }

    # ── 财报事件 ──
    try:
        financials = fetch_financials(ts_code)
        if financials:
            for f in financials[:3]:
                end_date = str(f.get("end_date", ""))[:10]
                rev = float(f.get("revenue", 0) or 0)
                profit = float(f.get("n_income", 0) or 0)
                result["financials"].append({
                    "date": end_date[:7],
                    "revenue": f"{rev / 1e8:.2f}亿" if rev else "—",
                    "profit": f"{profit / 1e8:.2f}亿" if profit else "—",
                })
    except Exception as e:
        logger.debug(f"财报事件获取失败: {e}")

    # ── 大宗交易 ──
    try:
        import psycopg
        from psycopg.rows import dict_row
        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT trade_date, price, vol, amount, buyer, seller
                       FROM block_trade
                       WHERE ts_code = %s
                       ORDER BY trade_date DESC LIMIT 5""",
                    (ts_code,),
                )
                rows = cur.fetchall()
                for r in rows:
                    result["block_trades"].append({
                        "date": str(r["trade_date"])[:10],
                        "price": float(r["price"]) if r["price"] else 0,
                        "vol": float(r["vol"]) if r["vol"] else 0,
                        "amount": float(r["amount"]) if r["amount"] else 0,
                        "buyer": r.get("buyer", ""),
                        "seller": r.get("seller", ""),
                    })
    except Exception as e:
        logger.debug(f"大宗交易获取失败: {e}")

    return result


def format_events_section(events: dict) -> str:
    """将事件结构格式化为 Markdown。"""
    lines = []

    if events["financials"]:
        lines.append("### 📅 财报事件")
        for f in events["financials"]:
            lines.append(f"- {f['date']}：营收 {f['revenue']}，净利润 {f['profit']}")
        lines.append("")

    if events["block_trades"]:
        lines.append("### 🔄 大宗交易")
        lines.append("| 日期 | 价格 | 数量 | 金额 | 买方 | 卖方 |")
        lines.append("|---|---|---|---|---|---|")
        for bt in events["block_trades"][:5]:
            lines.append(
                f"| {bt['date']} | ¥{bt['price']:.2f} | {bt['vol']:.0f} | "
                f"{bt['amount'] / 1e4:.1f}万 | {bt['buyer'][:10] or '—'} | {bt['seller'][:10] or '—'} |"
            )
        lines.append("")

    if not lines:
        lines.append("- （暂无事件数据）")

    return "\n".join(lines)
