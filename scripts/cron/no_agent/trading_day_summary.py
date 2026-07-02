#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
No-agent trading day summary script.

Replaces the LLM-driven cron for trading-day-summary.
成功静默，出错报告模式：
- 成功：写入 /tmp/cron_logs/，stdout 为空
- 出错：print('【ERROR】...') 到 stdout
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ── Path setup ────────────────────────────────────────────────
_HERMES_HOME = os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes"))
for p in (_HERMES_HOME,):
    if p not in sys.path:
        sys.path.insert(0, p)

LOG_DIR = Path("/tmp/cron_logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
LOG_FILE = LOG_DIR / f"trading_day_summary_{stamp}.log"


def write_log(content: str) -> None:
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(content + "\n")


# ── DB connection ─────────────────────────────────────────────
def _get_db():
    from core.settings import get_db_config
    import psycopg
    return psycopg.connect(**get_db_config())


def _as_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val) if val is not None else default
    except (ValueError, TypeError):
        return default


def fetch_data(target_date: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    today_d = date.today()
    result["today"] = today_d
    result["target_date"] = target_date

    conn = _get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT MAX(trade_date) FROM public.stock_daily")
            max_td_raw = cur.fetchone()[0]
            max_td = str(max_td_raw).replace("-", "")[:8] if max_td_raw else ""
            today_str = today_d.strftime("%Y%m%d")
            yesterday = (today_d - timedelta(days=1)).strftime("%Y%m%d")
            weekday = today_d.weekday()

            if max_td == today_str:
                lag_status = "today"
                lag_message = "✅ 今日数据已入库，基于今日收盘生成。"
            elif max_td == yesterday or (max_td == target_date and target_date != today_str):
                lag_status = "yesterday"
                td_d = datetime.strptime(max_td, "%Y%m%d").date() if len(max_td) == 8 else yesterday
                lag_message = (
                    f"⚠️ 今日数据尚未入库（18:05 Tushare 更新），"
                    f"基于最近交易日 {td_d.strftime('%m-%d')} 收盘生成。"
                )
            else:
                lag_status = "stale"
                td_d = datetime.strptime(max_td, "%Y%m%d").date() if len(max_td) == 8 else yesterday
                lag_days = (today_d - td_d).days
                lag_message = (
                    f"⚠️ 数据停滞 {lag_days} 日，基于最近交易日 {td_d.strftime('%m-%d')}。"
                )
                if lag_days > 2 and weekday < 5:
                    write_log(f"DATA_STALE|max_trade_date={max_td}|today={today_str}|lag_days={lag_days}")
                    write_log("数据停滞超过2个交易日，建议人工核查 Tushare 任务。")
                    return result

            result["lag_status"] = lag_status
            result["lag_message"] = lag_message
            result["max_trade_date"] = max_td

            index_codes = ["000001.SH", "399001.SZ", "399006.SZ", "000688.SH"]
            index_names = {"000001.SH": "上证综指", "399001.SZ": "深证成指", "399006.SZ": "创业板指", "000688.SH": "科创50"}
            indices = []
            cur.execute(
                "SELECT ts_code, trade_date, close, pct_chg FROM public.stock_index_daily WHERE ts_code = ANY(%s) AND trade_date = %s ORDER BY ts_code",
                (index_codes, max_td),
            )
            for row in cur.fetchall():
                indices.append({"ts_code": row[0], "name": index_names.get(row[0], row[0]), "close": _as_float(row[2]), "pct_chg": _as_float(row[3])})
            result["indices"] = indices

            mf = None
            cur.execute(
                "SELECT trade_date, close_sh, pct_change_sh, close_sz, pct_change_sz, net_amount, net_amount_rate, buy_elg_amount, buy_elg_amount_rate, buy_lg_amount, buy_lg_amount_rate, buy_md_amount, buy_md_amount_rate, buy_sm_amount, buy_sm_amount_rate FROM public.moneyflow_mkt_dc WHERE trade_date = %s",
                (max_td,),
            )
            row = cur.fetchone()
            if row:
                mf = {"net_amount": _as_float(row[5]), "net_amount_rate": _as_float(row[6]), "buy_elg_amount": _as_float(row[7]), "buy_elg_amount_rate": _as_float(row[8]), "buy_lg_amount": _as_float(row[9]), "buy_lg_amount_rate": _as_float(row[10]), "buy_md_amount": _as_float(row[11]), "buy_md_amount_rate": _as_float(row[12]), "buy_sm_amount": _as_float(row[13]), "buy_sm_amount_rate": _as_float(row[14])}
            result["moneyflow"] = mf

            md = None
            cur.execute("SELECT trade_date, direction, probability, composite_score, breadth_score FROM public.market_direction_daily ORDER BY trade_date DESC LIMIT 1")
            row = cur.fetchone()
            if row:
                md = {"direction": row[1], "probability": _as_float(row[2]), "composite_score": _as_float(row[3]), "breadth_score": _as_float(row[4])}
            result["direction"] = md

            cur.execute("SELECT DISTINCT trade_date FROM public.stock_daily WHERE trade_date < %s ORDER BY trade_date DESC LIMIT 1", (max_td,))
            prev_row = cur.fetchone()
            advance_decline = None
            if prev_row:
                prev_date = str(prev_row[0]).replace("-", "")[:8]
                try:
                    cur.execute(
                        "SELECT count(*) FILTER (WHERE t.close > y.close AND y.close > 0), count(*) FILTER (WHERE t.close < y.close AND y.close > 0), count(*) FILTER (WHERE t.close = y.close OR y.close = 0 OR y.close IS NULL), count(*) FROM public.stock_daily t LEFT JOIN public.stock_daily y ON t.ts_code = y.ts_code AND y.trade_date = %s WHERE t.trade_date = %s",
                        (prev_date, max_td),
                    )
                    up, down, flat, total = cur.fetchone()
                    if total and total > 0:
                        advance_decline = {"up": up, "down": down, "flat": flat, "total": total}
                    if advance_decline:
                        cur.execute("SELECT count(*) FROM public.stock_daily t JOIN public.stock_daily y ON t.ts_code = y.ts_code AND y.trade_date = %s WHERE t.trade_date = %s AND y.close > 0 AND t.close/y.close >= 1.099", (prev_date, max_td))
                        advance_decline["limit_up"] = cur.fetchone()[0]
                        cur.execute("SELECT count(*) FROM public.stock_daily t JOIN public.stock_daily y ON t.ts_code = y.ts_code AND y.trade_date = %s WHERE t.trade_date = %s AND y.close > 0 AND t.close/y.close <= 0.901", (prev_date, max_td))
                        advance_decline["limit_down"] = cur.fetchone()[0]
                except Exception:
                    pass
            result["advance_decline"] = advance_decline

            total_amount_yi = None
            try:
                cur.execute("SELECT sum(amount) FILTER (WHERE ts_code = '000001.SH'), sum(amount) FILTER (WHERE ts_code = '399001.SZ') FROM public.stock_index_daily WHERE trade_date = %s AND ts_code IN ('000001.SH', '399001.SZ')", (max_td,))
                row = cur.fetchone()
                if row:
                    sh_amt = _as_float(row[0]) if row[0] else 0.0
                    sz_amt = _as_float(row[1]) if row[1] else 0.0
                    total_amount_yi = (sh_amt + sz_amt) * 0.0001
            except Exception:
                pass
            result["total_amount_yi"] = total_amount_yi
    finally:
        conn.close()
    return result


def render_markdown(data: Dict[str, Any]) -> str:
    lines: List[str] = []
    if not data.get("indices") and not data.get("moneyflow"):
        return "数据获取失败，请检查 DB 连接。"
    target_date = data.get("target_date", "")
    td_d = datetime.strptime(str(target_date), "%Y%m%d").date() if len(str(target_date)) == 8 else date.today()
    td_label = td_d.strftime("%Y-%m-%d")
    lines.append(f"📅 **交易摘要 — {td_label} (16:00 收盘后)**")
    lines.append("")
    lines.append(f"> {data.get('lag_message', '')}")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"📊 **大盘表现 ({td_label} 收盘)**")
    for idx in data.get("indices", []):
        lines.append(f"- {idx['name']}: {idx['close']:.2f} ({idx['pct_chg']:+.2f}%)")
    lines.append("")
    lines.append("📈 **结构特征**")
    ad = data.get("advance_decline")
    if ad:
        up = ad.get("up", 0); down = ad.get("down", 0); flat = ad.get("flat", 0); total = ad.get("total", 0)
        up_pct = up / total * 100 if total > 0 else 0
        down_pct = down / total * 100 if total > 0 else 0
        lines.append(f"- **涨跌家数**: 涨 {up} / 跌 {down} / 平 {flat}（涨比 {up_pct:.1f}%，跌比 {down_pct:.1f}%）")
        limit_up = ad.get("limit_up")
        limit_down = ad.get("limit_down")
        if limit_up is not None:
            lines.append(f"  - 涨停 {limit_up} 家 / 跌停 {limit_down} 家")
    else:
        lines.append("- **涨跌家数**: 不可得")
    lines.append("")
    total_amt = data.get("total_amount_yi")
    if total_amt is not None:
        lines.append(f"- **两市成交额**: {total_amt:,.0f}亿元")
    lines.append("")
    mf = data.get("moneyflow")
    if mf:
        lines.append("- **资金面背离**:")
        lines.append(f"  - 主力净流入 {mf['net_amount']/1e8:+.2f}亿元 ({mf['net_amount_rate']:+.2f}%)")
        lines.append(f"  - 特大单（机构）: {mf['buy_elg_amount']/1e8:+.2f}亿元 ({mf['buy_elg_amount_rate']:+.2f}%)")
        lines.append(f"  - 大单: {mf['buy_lg_amount']/1e8:+.2f}亿元 ({mf['buy_lg_amount_rate']:+.2f}%)")
        lines.append(f"  - 中单: {mf['buy_md_amount']/1e8:+.2f}亿元 ({mf['buy_md_amount_rate']:+.2f}%)")
        lines.append(f"  - 小单（散户）: {mf['buy_sm_amount']/1e8:+.2f}亿元 ({mf['buy_sm_amount_rate']:+.2f}%)")
    lines.append("")
    md = data.get("direction")
    if md:
        lines.append(f"- **方向预测**: {md['direction']} {md['probability']:.0f}%（综合分={md['composite_score']:.1f}，广度={md['breadth_score']:.1f}）")
    lines.append("")
    lines.append("📝 **简要点评**")
    comments: List[str] = []
    indices = data.get("indices", [])
    if indices:
        max_idx = max(indices, key=lambda x: x["pct_chg"])
        min_idx = min(indices, key=lambda x: x["pct_chg"])
        if max_idx["pct_chg"] > 0:
            comments.append(f"{max_idx['name']}表现最强（{max_idx['pct_chg']:+.2f}%），{min_idx['name']}相对偏弱（{min_idx['pct_chg']:+.2f}%），市场结构性分化显著。")
        else:
            comments.append(f"主要指数全线收跌，{min_idx['name']}跌幅最深（{min_idx['pct_chg']:+.2f}%），市场整体承压。")
    if mf:
        net_yi = mf["net_amount"] / 1e8
        sm_yi = mf["buy_sm_amount"] / 1e8
        if net_yi < -100 and sm_yi > 100:
            comments.append(f"资金面显示主力大幅净流出 {net_yi:+.0f}亿元，而散户（小单）净流入 {sm_yi:+.0f}亿元，呈现典型的\"机构出货、散户接盘\"格局，需警惕短期回调风险。")
        elif net_yi > 100:
            comments.append(f"主力资金净流入 {net_yi:+.0f}亿元，资金面偏积极。")
        elif net_yi < 0:
            comments.append(f"主力资金净流出 {net_yi:+.0f}亿元，资金面偏谨慎。")
    if md:
        dir_label = md.get("direction", "震荡")
        prob = md.get("probability", 0)
        comp = md.get("composite_score", 0)
        if dir_label == "看涨" and prob >= 60:
            comments.append(f"方向预测模型给出\"{dir_label}\"信号（概率{prob:.0f}%），综合评分{comp:.1f}，中期偏乐观。")
        elif dir_label == "看跌" and prob >= 60:
            comments.append(f"方向预测模型给出\"{dir_label}\"预警（概率{prob:.0f}%），综合评分{comp:.1f}，需注意风险控制。")
        else:
            comments.append(f"方向预测模型判断为\"{dir_label}\"（概率{prob:.0f}%），综合评分{comp:.1f}，市场方向尚不明朗。")
    if not comments:
        comments.append("基于现有数据，市场处于震荡格局，无明显方向性信号。")
    for c in comments:
        lines.append(f"- {c}")
    lines.append("")
    lines.append("---")
    lines.append(f"*数据来源：SupremeFormless DB | 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} CST*")
    return "\n".join(lines)


def main():
    try:
        target_date = date.today().strftime("%Y%m%d")
        data = fetch_data(target_date)
    except Exception as exc:
        print(f"【ERROR】trading_day_summary: DB 查询失败: {exc}")
        sys.exit(1)

    if not data.get("indices") and not data.get("moneyflow"):
        if data.get("lag_status") == "stale":
            write_log("数据停滞超过阈值，本次 SILENT。")
            sys.exit(0)

    try:
        md = render_markdown(data)
        # 写入本地日志，不输出到 stdout（成功静默）
        write_log("=== Hermes 交易摘要 ===")
        write_log(md)
    except Exception as exc:
        print(f"【ERROR】trading_day_summary: 渲染失败: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
