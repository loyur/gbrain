# -*- coding: utf-8 -*-
"""交易回合清洗 — FIFO 配对。

从 stock_trades 表按标的聚合买卖记录，FIFO 配对为完整交易回合。
"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from datetime import datetime, timedelta
from pathlib import Path
import sys

from collections import defaultdict, deque

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)

from skills.SupremeFormless.core.settings import get_db_url


def build_roundtrips(limit: int = 5000) -> list[dict]:
    """从 stock_trades 构建 FIFO 交易回合。"""
    trades = _fetch_trades(limit)
    if not trades:
        return []

    # 按标的分组，按交易日期排序
    by_code: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        code = t.get("ts_code", "")
        if code:
            by_code[code].append(t)

    roundtrips = []
    for code, cts in by_code.items():
        cts.sort(key=lambda x: x.get("trade_date", ""))
        rts = _pair_fifo(cts)
        roundtrips.extend(rts)

    roundtrips.sort(key=lambda x: x["exit_date"], reverse=True)
    return roundtrips


def _pair_fifo(trades: list[dict]) -> list[dict]:
    """FIFO 配对单一标的的买卖记录。"""
    buy_queue: deque[dict] = deque()
    roundtrips = []

    for t in trades:
        trade_type = str(t.get("trade_type", "")).lower()
        qty = abs(float(t.get("quantity", 0) or 0))
        price = float(t.get("price", 0) or 0)
        date = str(t.get("trade_date", ""))[:10]
        name = t.get("name", t.get("ts_code", ""))

        if qty <= 0 or price <= 0:
            continue

        if "买" in trade_type or "buy" in trade_type:
            # 加权入库
            buy_queue.append({"qty": qty, "price": price, "date": date})
        elif "卖" in trade_type or "sell" in trade_type:
            remaining = qty
            while remaining > 0 and buy_queue:
                batch = buy_queue[0]
                take = min(remaining, batch["qty"])
                pnl = take * (price - batch["price"])
                pnl_pct = (price / batch["price"] - 1) * 100
                hold_days = _date_diff(batch["date"], date)

                roundtrips.append({
                    "ts_code": t.get("ts_code", ""),
                    "name": name,
                    "direction": "long",
                    "entry_date": batch["date"],
                    "exit_date": date,
                    "hold_days": hold_days,
                    "quantity": int(take),
                    "entry_price": round(batch["price"], 2),
                    "exit_price": round(price, 2),
                    "pnl": round(pnl, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "status": _classify(pnl_pct),
                })

                batch["qty"] -= take
                remaining -= take
                if batch["qty"] <= 0:
                    buy_queue.popleft()

    return roundtrips


def _date_diff(d1: str, d2: str) -> int:
    try:
        a = datetime.strptime(d1[:10], "%Y-%m-%d")
        b = datetime.strptime(d2[:10], "%Y-%m-%d")
        return max((b - a).days, 0)
    except (ValueError, TypeError):
        return 0


def _classify(pnl_pct: float) -> str:
    if pnl_pct >= 5:
        return "win"
    elif pnl_pct <= -5:
        return "loss"
    return "flat"


def _fetch_trades(limit: int = 5000) -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT ts_code, name, trade_type, quantity, price, trade_date
                   FROM stock_trades ORDER BY trade_date ASC LIMIT %s""",
                (limit,),
            )
            return cur.fetchall()


def print_roundtrip_summary(roundtrips: list[dict]) -> str:
    """输出回合统计摘要。"""
    if not roundtrips:
        return "暂无交易回合数据。"
    total = len(roundtrips)
    wins = sum(1 for r in roundtrips if r["status"] == "win")
    losses = sum(1 for r in roundtrips if r["status"] == "loss")
    flats = total - wins - losses
    win_rate = wins / max(total, 1) * 100
    avg_hold = sum(r["hold_days"] for r in roundtrips) / max(total, 1)
    total_pnl = sum(r["pnl"] for r in roundtrips)

    lines = [
        f"## 交易回合统计 ({total} 回合)",
        "",
        f"- **胜率**: {win_rate:.1f}% ({wins}W / {losses}L / {flats}F)",
        f"- **平均持仓天数**: {avg_hold:.0f}d",
        f"- **总盈亏**: ¥{total_pnl:+,.0f}",
        "",
        "### 最近 10 回合",
        "| 标的 | 方向 | 开仓 | 平仓 | 持有 | 盈亏 | 盈亏% |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in roundtrips[:10]:
        icon = "🟢" if r["status"] == "win" else "🔴" if r["status"] == "loss" else "⚪"
        lines.append(
            f"| {r['name']}({r['ts_code'][:6]}) | {r['direction']} | {r['entry_date']} | "
            f"{r['exit_date']} | {r['hold_days']}d | ¥{r['pnl']:+,.0f} | {r['pnl_pct']:+.1f}% {icon} |"
        )
    return "\n".join(lines)
