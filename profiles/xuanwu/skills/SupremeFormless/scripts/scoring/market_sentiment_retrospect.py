#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
市场情绪回望评估脚本

功能：
  1. 从 market_sentiment_daily 表读取历史情绪数据
  2. 尝试获取相应大盘指数后续 N 日收益（5日/10日/20日）
  3. 评估情绪方向准确率 vs 实际涨跌
  4. 评估极端情绪时的反转信号
  5. 计算情绪分数与后续收益的相关性
  6. 输出评估报告到 reports/
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

import psycopg
from psycopg.rows import dict_row

# ── 路径初始化 ──────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parents[2]  # sf/
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url

ensure_project_paths()

# ── 常量 ──────────────────────────────────────────────────
INDEX_CODES: dict[str, str] = {
    "000001.SH": "上证指数",
    "000300.SH": "沪深300",
}

N_DAYS_LIST: list[int] = [5, 10, 20]
BULLISH_LABELS: set[str] = {"乐观", "bullish"}
BEARISH_LABELS: set[str] = {"悲观", "bearish"}
NEUTRAL_LABELS: set[str] = {"中性", "neutral"}


# ── 辅助函数 ──────────────────────────────────────────────

def _normalize_sentiment_label(label: str) -> str:
    """将情绪标签统一为 'bullish' / 'bearish' / 'neutral'。"""
    if label in BULLISH_LABELS:
        return "bullish"
    if label in BEARISH_LABELS:
        return "bearish"
    return "neutral"


def _fetch_sentiment_data(
    conn: psycopg.Connection,
    start_date: str,
    end_date: str,
) -> list[dict]:
    """从 market_sentiment_daily 表读取情绪数据。"""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT trade_date, sentiment_score, sentiment_label,
                   bullish_count, bearish_count, total_count,
                   platform_breakdown, top_topics
            FROM sf.market_sentiment_daily
            WHERE trade_date >= %s::date AND trade_date < %s::date
            ORDER BY trade_date
            """,
            (start_date, end_date),
        )
        return cur.fetchall()


def _fetch_trading_dates(
    conn: psycopg.Connection,
    start_date: str,
    end_date: str,
) -> list[str]:
    """从 stock_daily 获取交易日列表（YYYY-MM-DD 格式）。"""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT DISTINCT
                CASE
                    WHEN trade_date ~ '^\\d{4}-\\d{2}-\\d{2}$' THEN trade_date
                    ELSE to_char(trade_date::date, 'YYYY-MM-DD')
                END AS trade_date
            FROM public.stock_daily
            WHERE trade_date::date >= %s::date
              AND trade_date::date <= %s::date
            ORDER BY trade_date
            """,
            (start_date, end_date),
        )
        return [row["trade_date"] for row in cur.fetchall()]


def _find_nth_trading_day(
    trading_dates: list[str],
    from_date: str,
    n: int,
) -> Optional[str]:
    """返回 from_date 之后第 n 个交易日（≥ from_date 当天开始计）。"""
    if n <= 0:
        return from_date
    try:
        idx = next(i for i, d in enumerate(trading_dates) if d >= from_date)
    except StopIteration:
        return None
    target_idx = idx + n - 1  # 第1个交易日就是当天
    if target_idx < len(trading_dates):
        return trading_dates[target_idx]
    return None


def _fetch_index_prices(
    conn: psycopg.Connection,
    ts_codes: list[str],
    target_dates: list[str],
) -> dict[str, dict[str, Optional[float]]]:
    """获取指定指数在指定交易日列表上的收盘价。

    返回: {ts_code: {date_str: close_price_or_None}}
    """
    if not target_dates or not ts_codes:
        return {}

    result: dict[str, dict[str, Optional[float]]] = {
        code: {} for code in ts_codes
    }

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ts_code,
                   CASE
                       WHEN trade_date ~ '^\\d{4}-\\d{2}-\\d{2}$' THEN trade_date
                       ELSE to_char(trade_date::date, 'YYYY-MM-DD')
                   END AS trade_date,
                   close::float AS close
            FROM public.stock_daily
            WHERE ts_code = ANY(%s)
              AND trade_date::date = ANY(%s::date[])
            """,
            (ts_codes, target_dates),
        )
        for row in cur.fetchall():
            result[row["ts_code"]][row["trade_date"]] = float(row["close"])

    return result


def _check_index_data_availability(conn: psycopg.Connection) -> dict[str, int]:
    """检查各指数在 stock_daily 中的数据量。"""
    avail: dict[str, int] = {}
    with conn.cursor(row_factory=dict_row) as cur:
        for ts_code in INDEX_CODES:
            cur.execute(
                "SELECT count(*) AS cnt FROM public.stock_daily WHERE ts_code = %s",
                (ts_code,),
            )
            avail[ts_code] = cur.fetchone()["cnt"]
    return avail


def _spearman_ic(scores: list[float], returns: list[float]) -> Optional[float]:
    """计算 Spearman 等级相关系数，失败返回 None。"""
    try:
        from scipy.stats import spearmanr

        clean_scores = []
        clean_returns = []
        for s, r in zip(scores, returns):
            if s is not None and r is not None:
                clean_scores.append(s)
                clean_returns.append(r)
        if len(clean_scores) < 2:
            return None
        ic, _ = spearmanr(clean_scores, clean_returns)
        return float(ic)
    except ImportError:
        return None


# ── 报告生成 ──────────────────────────────────────────────

def _generate_full_report(
    sentiment_rows: list[dict],
    index_avail: dict[str, int],
    trading_dates: list[str],
    conn: psycopg.Connection,
) -> str:
    """生成完整报告（含行情验证）。"""
    lines: list[str] = []
    today = date.today().isoformat()

    lines.append(f"# 市场情绪回望评估报告")
    lines.append(f"")
    lines.append(f"**生成时间**: {today}")
    lines.append(f"**数据范围**: {sentiment_rows[0]['trade_date']} ~ {sentiment_rows[-1]['trade_date']}")
    lines.append(f"**情绪记录数**: {len(sentiment_rows)}")
    lines.append(f"**交易日数**: {len(trading_dates)}")
    lines.append(f"")

    # ── 1. 情绪数据概览 ──
    lines.append(f"## 1. 情绪数据概览")
    lines.append(f"")
    _append_sentiment_summary(lines, sentiment_rows)

    # ── 2. 指数数据可用性 ──
    lines.append(f"## 2. 指数数据可用性")
    lines.append(f"")
    for ts_code, name in INDEX_CODES.items():
        cnt = index_avail.get(ts_code, 0)
        status = f"✅ {cnt} 条" if cnt > 0 else "❌ 无数据"
        lines.append(f"- **{name}** ({ts_code}): {status}")
    lines.append(f"")

    # Check if any index data exists
    has_index = any(cnt > 0 for cnt in index_avail.values())
    if not has_index:
        return "\n".join(lines) + "\n\n"
        + _generate_degraded_note(lines, sentiment_rows)
        + "\n"

    # ── 3. 构造情绪-行情配对数据 ──
    lines.append(f"## 3. 方向准确率评估")
    lines.append(f"")

    # Collect all target dates we need
    all_target_dates: set[str] = set()
    sentiment_target_pairs: list[dict] = []
    for row in sentiment_rows:
        sent_date = row["trade_date"].isoformat() if isinstance(row["trade_date"], date) else str(row["trade_date"])
        pair = {
            "sent_date": sent_date,
            "sentiment_score": float(row["sentiment_score"]),
            "sentiment_label": _normalize_sentiment_label(row["sentiment_label"]),
            "bullish_count": int(row["bullish_count"] or 0),
            "bearish_count": int(row["bearish_count"] or 0),
            "total_count": int(row["total_count"] or 0),
        }
        for n in N_DAYS_LIST:
            target = _find_nth_trading_day(trading_dates, sent_date, n)
            pair[f"target_{n}d"] = target
            if target:
                all_target_dates.add(target)
        sentiment_target_pairs.append(pair)

    # Fetch all needed index prices in bulk
    index_codes = [code for code, cnt in index_avail.items() if cnt > 0]
    price_data = _fetch_index_prices(conn, index_codes, sorted(all_target_dates))

    # Also fetch sentiment-date prices (base prices)
    sent_dates = list({p["sent_date"] for p in sentiment_target_pairs})
    base_prices = _fetch_index_prices(conn, index_codes, sent_dates)

    # ── 对每个指数分别评估 ──
    for ts_code in index_codes:
        name = INDEX_CODES[ts_code]

        lines.append(f"### {name} ({ts_code})")
        lines.append(f"")

        # Build return data
        eval_data: list[dict] = []
        for pair in sentiment_target_pairs:
            base = base_prices.get(ts_code, {}).get(pair["sent_date"])
            if base is None or base == 0:
                continue
            row_data = {
                "sent_date": pair["sent_date"],
                "sentiment_score": pair["sentiment_score"],
                "sentiment_label": pair["sentiment_label"],
                "base_price": base,
            }
            for n in N_DAYS_LIST:
                target_date = pair[f"target_{n}d"]
                if target_date:
                    target_price = price_data.get(ts_code, {}).get(target_date)
                    if target_price is not None and target_price > 0:
                        row_data[f"ret_{n}d"] = (target_price / base - 1) * 100
                    else:
                        row_data[f"ret_{n}d"] = None
                else:
                    row_data[f"ret_{n}d"] = None
            eval_data.append(row_data)

        if not eval_data:
            lines.append(f"*无有效配对数据*")
            lines.append(f"")
            continue

        # 方向准确率
        lines.append(f"#### 方向准确率")
        lines.append(f"")
        lines.append(f"| 周期 | 看多准确率 | 看多样本数 | 看空准确率 | 看空样本数 | 总体方向准确率 | 有效样本 |")
        lines.append(f"|------|-----------|-----------|-----------|-----------|---------------|---------|")

        for n in N_DAYS_LIST:
            ret_col = f"ret_{n}d"
            bullish_correct = 0
            bullish_total = 0
            bearish_correct = 0
            bearish_total = 0
            total_correct = 0
            total_samples = 0

            for d in eval_data:
                ret = d.get(ret_col)
                if ret is None:
                    continue
                label = d["sentiment_label"]
                total_samples += 1
                if label == "bullish":
                    bullish_total += 1
                    if ret > 0:
                        bullish_correct += 1
                        total_correct += 1
                elif label == "bearish":
                    bearish_total += 1
                    if ret < 0:
                        bearish_correct += 1
                        total_correct += 1
                elif label == "neutral":
                    # 中性不参与方向判断
                    pass

            bull_acc = f"{bullish_correct / bullish_total * 100:.1f}%" if bullish_total else "N/A"
            bear_acc = f"{bearish_correct / bearish_total * 100:.1f}%" if bearish_total else "N/A"
            dir_acc = f"{total_correct / (bullish_total + bearish_total) * 100:.1f}%" if (bullish_total + bearish_total) else "N/A"

            lines.append(
                f"| {n}日 | {bull_acc} | {bullish_total} | {bear_acc} | {bearish_total} | {dir_acc} | {total_samples} |"
            )

        lines.append(f"")

        # ── 4. 极端信号验证 ──
        lines.append(f"#### 极端情绪反转验证")
        lines.append(f"")
        lines.append(f"**极度看多** (sentiment_score > 80)：检验后续是否下跌（反转信号）")
        lines.append(f"")
        lines.append(f"| 日期 | 情绪分 | 3日后收益 | 5日后收益 | 是否反转(3日) | 是否反转(5日) |")
        lines.append(f"|------|-------|----------|----------|-------------|-------------|")

        for d in eval_data:
            if d["sentiment_score"] <= 80:
                continue
            ret3 = d.get("ret_5d")  # using 5d as proxy for ~3 trading days
            ret5 = d.get("ret_5d")
            # Find 3d equivalent - use closest
            actual_ret3 = None
            for n in N_DAYS_LIST:
                if d.get(f"ret_{n}d") is not None:
                    actual_ret3 = d[f"ret_{n}d"]
                    break

            if actual_ret3 is None and ret5 is None:
                continue
            rev3 = "⚠️ 反转" if (actual_ret3 is not None and actual_ret3 < 0) else "—"
            rev5 = "⚠️ 反转" if (ret5 is not None and ret5 < 0) else "—"
            r3s = f"{actual_ret3:+.2f}%" if actual_ret3 is not None else "N/A"
            r5s = f"{ret5:+.2f}%" if ret5 is not None else "N/A"
            lines.append(f"| {d['sent_date']} | {d['sentiment_score']:.1f} | {r3s} | {r5s} | {rev3} | {rev5} |")

        lines.append(f"")

        lines.append(f"**极度看空** (sentiment_score < 20)：检验后续是否上涨（反转信号）")
        lines.append(f"")
        lines.append(f"| 日期 | 情绪分 | 5日后收益 | 10日后收益 | 是否反转(5日) | 是否反转(10日) |")
        lines.append(f"|------|-------|----------|-----------|-------------|--------------|")

        for d in eval_data:
            if d["sentiment_score"] >= 20:
                continue
            ret5 = d.get("ret_5d")
            ret10 = d.get("ret_10d")
            if ret5 is None and ret10 is None:
                continue
            rev5 = "✅ 反转" if (ret5 is not None and ret5 > 0) else "—"
            rev10 = "✅ 反转" if (ret10 is not None and ret10 > 0) else "—"
            r5s = f"{ret5:+.2f}%" if ret5 is not None else "N/A"
            r10s = f"{ret10:+.2f}%" if ret10 is not None else "N/A"
            lines.append(f"| {d['sent_date']} | {d['sentiment_score']:.1f} | {r5s} | {r10s} | {rev5} | {rev10} |")

        lines.append(f"")

        # ── 5. 相关性评估 ──
        lines.append(f"#### 情绪-收益相关性 (Spearman)")
        lines.append(f"")
        lines.append(f"| 周期 | IC | 有效样本 | 解读 |")
        lines.append(f"|------|----|---------|------|")

        for n in N_DAYS_LIST:
            scores = []
            returns = []
            for d in eval_data:
                ret = d.get(f"ret_{n}d")
                if ret is not None:
                    scores.append(d["sentiment_score"])
                    returns.append(ret)
            ic = _spearman_ic(scores, returns)
            ic_str = f"{ic:.4f}" if ic is not None else "N/A"
            if ic is not None:
                if abs(ic) < 0.1:
                    interp = "几乎无相关性"
                elif ic > 0.3:
                    interp = "显著正相关 → 情绪有预测力"
                elif ic > 0.1:
                    interp = "弱正相关"
                elif ic < -0.3:
                    interp = "显著负相关 → 情绪可能是反向指标"
                elif ic < -0.1:
                    interp = "弱负相关"
                else:
                    interp = "几乎无相关性"
            else:
                interp = "无法计算"
            lines.append(f"| {n}日 | {ic_str} | {len(scores)} | {interp} |")

        lines.append(f"")

    # ── 6. 综合结论 ──
    lines.append(f"## 6. 综合结论")
    lines.append(f"")

    # Check for any significant pattern
    lines.append(f"- 情绪数据覆盖 {len(sentiment_rows)} 个日期")
    lines.append(f"- 指数行情覆盖: {', '.join(f'{INDEX_CODES[code]} ({code})' for code in index_codes)}")
    lines.append(f"- 评估周期: {', '.join(f'{n}日' for n in N_DAYS_LIST)}")
    lines.append(f"")

    return "\n".join(lines)


def _generate_degraded_note(lines: list[str], sentiment_rows: list[dict]) -> str:
    """生成降级模式下的额外内容（仅有情绪统计摘要）。"""
    return ""


def _append_sentiment_summary(lines: list[str], rows: list[dict]) -> None:
    """在报告中追加情绪数据概览。"""
    if not rows:
        lines.append("*无情绪数据*")
        return

    scores = [float(r["sentiment_score"]) for r in rows]
    bullish_count = sum(1 for r in rows if _normalize_sentiment_label(r["sentiment_label"]) == "bullish")
    bearish_count = sum(1 for r in rows if _normalize_sentiment_label(r["sentiment_label"]) == "bearish")
    neutral_count = sum(1 for r in rows if _normalize_sentiment_label(r["sentiment_label"]) == "neutral")

    avg_score = sum(scores) / len(scores) if scores else 0
    max_score = max(scores) if scores else 0
    min_score = min(scores) if scores else 0

    extreme_high = sum(1 for s in scores if s > 80)
    extreme_low = sum(1 for s in scores if s < 20)

    lines.append(f"| 指标 | 数值 |")
    lines.append(f"|------|------|")
    lines.append(f"| 记录数 | {len(rows)} |")
    lines.append(f"| 平均情绪分 | {avg_score:.2f} |")
    lines.append(f"| 最高情绪分 | {max_score:.2f} |")
    lines.append(f"| 最低情绪分 | {min_score:.2f} |")
    lines.append(f"| 看多天数 (label=bullish) | {bullish_count} |")
    lines.append(f"| 看空天数 (label=bearish) | {bearish_count} |")
    lines.append(f"| 中性天数 (label=neutral) | {neutral_count} |")
    lines.append(f"| 极度看多天数 (>80) | {extreme_high} |")
    lines.append(f"| 极度看空天数 (<20) | {extreme_low} |")
    lines.append(f"")

    # 情绪分布表
    lines.append(f"### 情绪逐日明细")
    lines.append(f"")
    lines.append(f"| 日期 | 情绪分 | 情绪标签 | 看多 | 看空 | 总数 |")
    lines.append(f"|------|-------|---------|------|------|------|")
    for r in rows:
        sent_date = r["trade_date"].isoformat() if isinstance(r["trade_date"], date) else str(r["trade_date"])
        score = float(r["sentiment_score"])
        label = _normalize_sentiment_label(r["sentiment_label"])
        bull = int(r["bullish_count"] or 0)
        bear = int(r["bearish_count"] or 0)
        total = int(r["total_count"] or 0)
        emoji = {"bullish": "🟢", "bearish": "🔴", "neutral": "⚪"}.get(label, "⚪")
        lines.append(f"| {sent_date} | {score:.2f} | {emoji} {label} | {bull} | {bear} | {total} |")
    lines.append(f"")

    # 极端情绪日期标注
    if extreme_high > 0 or extreme_low > 0:
        lines.append(f"### 极端情绪日期")
        lines.append(f"")
        for r in rows:
            score = float(r["sentiment_score"])
            sent_date = r["trade_date"].isoformat() if isinstance(r["trade_date"], date) else str(r["trade_date"])
            if score > 80:
                lines.append(f"- 🔥 **{sent_date}**: 极度看多 (score={score:.2f})")
            elif score < 20:
                lines.append(f"- ❄️ **{sent_date}**: 极度看空 (score={score:.2f})")
        lines.append(f"")


def _generate_degraded_report(lines: list[str], sentiment_rows: list[dict]) -> str:
    """生成降级报告：无行情数据时的替代输出。"""
    lines.append(f"## 2. 行情数据状态")
    lines.append(f"")
    lines.append(f"⚠️ **缺少大盘指数行情数据**：`stock_daily` 表中未找到 `000001.SH`（上证指数）或 `000300.SH`（沪深300）的日线数据。")
    lines.append(f"")
    lines.append(f"以下为情绪数据自身统计摘要，不含情绪-行情方向验证。")
    lines.append(f"")

    # 情绪分布分析
    scores = [float(r["sentiment_score"]) for r in sentiment_rows]
    bullish_count = sum(1 for r in sentiment_rows if _normalize_sentiment_label(r["sentiment_label"]) == "bullish")
    bearish_count = sum(1 for r in sentiment_rows if _normalize_sentiment_label(r["sentiment_label"]) == "bearish")
    neutral_count = sum(1 for r in sentiment_rows if _normalize_sentiment_label(r["sentiment_label"]) == "neutral")

    lines.append(f"### 情绪分布分析")
    lines.append(f"")
    lines.append(f"| 标签 | 天数 | 占比 | 平均分数 |")
    lines.append(f"|------|------|------|---------|")
    for label, count in [("乐观 (bullish)", bullish_count), ("悲观 (bearish)", bearish_count), ("中性 (neutral)", neutral_count)]:
        pct = f"{count / len(sentiment_rows) * 100:.1f}%" if sentiment_rows else "0%"
        label_scores = [
            float(r["sentiment_score"]) for r in sentiment_rows
            if _normalize_sentiment_label(r["sentiment_label"]) == label.split()[0].lower().replace("乐观", "bullish").replace("悲观", "bearish").replace("中性", "neutral")
        ]
        avg = f"{sum(label_scores) / len(label_scores):.2f}" if label_scores else "N/A"
        lines.append(f"| {label} | {count} | {pct} | {avg} |")
    lines.append(f"")

    # 分数段分布
    lines.append(f"### 分数段分布")
    lines.append(f"")
    buckets = [(0, 20), (20, 40), (40, 60), (60, 80), (80, 101)]
    lines.append(f"| 分数段 | 天数 | 说明 |")
    lines.append(f"|--------|------|------|")
    for lo, hi in buckets:
        count = sum(1 for s in scores if lo <= s < hi)
        desc = {
            (0, 20): "❄️ 极度看空",
            (20, 40): "🔴 偏空",
            (40, 60): "⚪ 中性",
            (60, 80): "🟢 偏多",
            (80, 101): "🔥 极度看多",
        }.get((lo, hi), "")
        lines.append(f"| {lo}-{hi} | {count} | {desc} |")
    lines.append(f"")

    # 建议
    lines.append(f"### 建议")
    lines.append(f"")
    lines.append(f"1. **接入大盘行情数据**：建议将上证指数 (000001.SH) 和沪深300 (000300.SH) 的日线数据导入 `stock_daily` 表，即可启用完整的方向准确率和相关性评估")
    lines.append(f"2. **替代数据源**：也可通过 `akshare` 或 Tushare 等数据源在线获取指数行情进行回望")
    lines.append(f"3. **当前可用结论**：仅根据情绪分布，可观察市场情绪的极端程度和方向偏向，作为辅助参考")
    lines.append(f"")

    return "\n".join(lines)


# ── 主流程 ──────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="市场情绪回望评估")
    parser.add_argument("--start", help="开始日期 (YYYY-MM-DD)，默认30天前")
    parser.add_argument("--end", help="结束日期 (YYYY-MM-DD)，默认今天")
    parser.add_argument("--n-days", type=int, nargs="+", default=[5, 10, 20],
                        help="后续 N 日收益周期，默认 5 10 20")
    parser.add_argument("--output", help="报告输出路径，默认 reports/market-sentiment-retrospect-{date}.md")
    args = parser.parse_args()

    global N_DAYS_LIST
    N_DAYS_LIST = args.n_days

    end_date = args.end or date.today().isoformat()
    start_date = args.start or (date.today() - timedelta(days=90)).isoformat()

    conn = psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=10)

    try:
        # ── 1. 读取情绪数据 ──
        sentiment_rows = _fetch_sentiment_data(conn, start_date, end_date)
        if not sentiment_rows:
            print("无情绪数据，退出")
            return

        # ── 2. 检查指数数据可用性 ──
        index_avail = _check_index_data_availability(conn)

        # ── 3. 获取交易日列表（用于行情回望） ──
        trading_dates = _fetch_trading_dates(conn, start_date, end_date)

        # ── 4. 生成报告 ──
        lines: list[str] = []
        today_str = date.today().isoformat()

        lines.append(f"# 市场情绪回望评估报告")
        lines.append(f"")
        lines.append(f"**生成时间**: {today_str}")
        lines.append(f"**数据范围**: {sentiment_rows[0]['trade_date']} ~ {sentiment_rows[-1]['trade_date']}")
        lines.append(f"**情绪记录数**: {len(sentiment_rows)}")
        lines.append(f"**交易日数**: {len(trading_dates)}")
        lines.append(f"")

        # 情绪概览
        lines.append(f"## 1. 情绪数据概览")
        lines.append(f"")
        _append_sentiment_summary(lines, sentiment_rows)

        has_index = any(cnt > 0 for cnt in index_avail.values())

        if has_index:
            # 完整评估模式
            lines.append(f"## 2. 指数数据可用性")
            lines.append(f"")
            for ts_code, name in INDEX_CODES.items():
                cnt = index_avail.get(ts_code, 0)
                status = f"✅ {cnt} 条" if cnt > 0 else "❌ 无数据"
                lines.append(f"- **{name}** ({ts_code}): {status}")
            lines.append(f"")

            index_codes = [code for code, cnt in index_avail.items() if cnt > 0]
            _append_full_evaluation(lines, sentiment_rows, index_codes, trading_dates, conn)
        else:
            # 降级模式
            _generate_degraded_report(lines, sentiment_rows)

        # ── 5. 写入报告 ──
        report_text = "\n".join(lines)
        output_path = args.output or str(WORKSPACE_ROOT / "reports" / f"market-sentiment-retrospect-{today_str}.md")
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(report_text, encoding="utf-8")
        print(f"报告已生成: {output_path}")

    finally:
        conn.close()


def _append_full_evaluation(
    lines: list[str],
    sentiment_rows: list[dict],
    index_codes: list[str],
    trading_dates: list[str],
    conn: psycopg.Connection,
) -> None:
    """在报告 lines 中追加完整的行情验证部分。"""

    # ── 构造情绪-行情配对数据 ──
    all_target_dates: set[str] = set()
    sentiment_pairs: list[dict] = []
    for row in sentiment_rows:
        sent_date = row["trade_date"].isoformat() if isinstance(row["trade_date"], date) else str(row["trade_date"])
        pair = {
            "sent_date": sent_date,
            "sentiment_score": float(row["sentiment_score"]),
            "sentiment_label": _normalize_sentiment_label(row["sentiment_label"]),
        }
        for n in N_DAYS_LIST:
            target = _find_nth_trading_day(trading_dates, sent_date, n)
            pair[f"target_{n}d"] = target
            if target:
                all_target_dates.add(target)
        sentiment_pairs.append(pair)

    # 批量获取行情
    sent_dates = list({p["sent_date"] for p in sentiment_pairs})
    base_prices = _fetch_index_prices(conn, index_codes, sent_dates)
    target_prices = _fetch_index_prices(conn, index_codes, sorted(all_target_dates))

    # ── 对每个指数分别评估 ──
    for ts_code in index_codes:
        name = INDEX_CODES[ts_code]

        lines.append(f"## {name} ({ts_code})")
        lines.append(f"")

        # 构建收益数据
        eval_data: list[dict] = []
        for pair in sentiment_pairs:
            base = base_prices.get(ts_code, {}).get(pair["sent_date"])
            if base is None or base == 0:
                continue
            row_data = {
                "sent_date": pair["sent_date"],
                "sentiment_score": pair["sentiment_score"],
                "sentiment_label": pair["sentiment_label"],
            }
            for n in N_DAYS_LIST:
                target_date = pair[f"target_{n}d"]
                if target_date:
                    tp = target_prices.get(ts_code, {}).get(target_date)
                    if tp is not None and tp > 0:
                        row_data[f"ret_{n}d"] = (tp / base - 1) * 100
                    else:
                        row_data[f"ret_{n}d"] = None
                else:
                    row_data[f"ret_{n}d"] = None
            eval_data.append(row_data)

        if not eval_data:
            lines.append(f"*无有效配对数据*")
            lines.append(f"")
            continue

        # ── 方向准确率 ──
        lines.append(f"### 方向准确率")
        lines.append(f"")
        lines.append(f"| 周期 | 看多准确率 | 看多样本 | 看空准确率 | 看空样本 | 总体方向准确率 | 总样本 |")
        lines.append(f"|------|-----------|---------|-----------|---------|---------------|-------|")

        for n in N_DAYS_LIST:
            ret_col = f"ret_{n}d"
            stats = {"bull_correct": 0, "bull_total": 0, "bear_correct": 0, "bear_total": 0, "total": 0}

            for d in eval_data:
                ret = d.get(ret_col)
                if ret is None:
                    continue
                label = d["sentiment_label"]
                stats["total"] += 1
                if label == "bullish":
                    stats["bull_total"] += 1
                    if ret > 0:
                        stats["bull_correct"] += 1
                elif label == "bearish":
                    stats["bear_total"] += 1
                    if ret < 0:
                        stats["bear_correct"] += 1

            dir_total = stats["bull_total"] + stats["bear_total"]
            dir_correct = stats["bull_correct"] + stats["bear_correct"]

            bull_acc = f"{stats['bull_correct'] / stats['bull_total'] * 100:.1f}%" if stats["bull_total"] else "N/A"
            bear_acc = f"{stats['bear_correct'] / stats['bear_total'] * 100:.1f}%" if stats["bear_total"] else "N/A"
            dir_acc = f"{dir_correct / dir_total * 100:.1f}%" if dir_total else "N/A"

            lines.append(
                f"| {n}日 | {bull_acc} | {stats['bull_total']} | {bear_acc} | {stats['bear_total']} | {dir_acc} | {stats['total']} |"
            )
        lines.append(f"")

        # ── 极端信号验证 ──
        _append_extreme_signal_analysis(lines, eval_data)

        # ── 相关性 ──
        lines.append(f"### 情绪-收益相关性 (Spearman IC)")
        lines.append(f"")
        lines.append(f"| 周期 | IC | 有效样本 | 解读 |")
        lines.append(f"|------|----|---------|------|")

        for n in N_DAYS_LIST:
            scores = []
            returns = []
            for d in eval_data:
                ret = d.get(f"ret_{n}d")
                if ret is not None:
                    scores.append(d["sentiment_score"])
                    returns.append(ret)
            ic = _spearman_ic(scores, returns)
            ic_str = f"{ic:.4f}" if ic is not None else "N/A"
            if ic is not None:
                if abs(ic) < 0.1:
                    interp = "几乎无相关性"
                elif ic > 0.2:
                    interp = "显著正相关 → 情绪有预测力"
                elif ic > 0.1:
                    interp = "弱正相关"
                elif ic < -0.2:
                    interp = "显著负相关 → 情绪可能是反向指标"
                elif ic < -0.1:
                    interp = "弱负相关"
                else:
                    interp = "几乎无相关性"
            else:
                interp = "scipy 不可用，无法计算"
            lines.append(f"| {n}日 | {ic_str} | {len(scores)} | {interp} |")
        lines.append(f"")

    # ── 综合结论 ──
    lines.append(f"## 综合结论")
    lines.append(f"")
    lines.append(f"- 情绪数据覆盖 {len(sentiment_rows)} 个日期")
    lines.append(f"- 指数行情覆盖: {', '.join(f'{INDEX_CODES[code]}' for code in index_codes)}")
    lines.append(f"- 评估周期: {', '.join(f'{n}日' for n in N_DAYS_LIST)}")
    lines.append(f"- 交易日数量: {len(trading_dates)}")
    lines.append(f"")


def _append_extreme_signal_analysis(lines: list[str], eval_data: list[dict]) -> None:
    """追加极端情绪反转分析。"""
    # 极度看多 (>80)
    extreme_high = [d for d in eval_data if d["sentiment_score"] > 80]
    if extreme_high:
        lines.append(f"### 极度看多 (>80) 反转信号")
        lines.append(f"")
        lines.append(f"| 日期 | 情绪分 | 5日收益 | 10日收益 | 20日收益 |")
        lines.append(f"|------|-------|--------|---------|---------|")
        for d in extreme_high:
            rets = []
            warnings = []
            for n in N_DAYS_LIST:
                ret = d.get(f"ret_{n}d")
                if ret is not None:
                    rets.append(f"{ret:+.2f}%")
                    if ret < 0:
                        warnings.append(f"{n}日")
                else:
                    rets.append("N/A")
            w = f" ⚠️ 反转({','.join(warnings)})" if warnings else ""
            lines.append(f"| {d['sent_date']} | {d['sentiment_score']:.2f} | {rets[0] if len(rets)>0 else 'N/A'} | {rets[1] if len(rets)>1 else 'N/A'} | {rets[2] if len(rets)>2 else 'N/A'} |{w}")
        lines.append(f"")

    # 极度看空 (<20)
    extreme_low = [d for d in eval_data if d["sentiment_score"] < 20]
    if extreme_low:
        lines.append(f"### 极度看空 (<20) 反转信号")
        lines.append(f"")
        lines.append(f"| 日期 | 情绪分 | 5日收益 | 10日收益 | 20日收益 |")
        lines.append(f"|------|-------|--------|---------|---------|")
        for d in extreme_low:
            rets = []
            warnings = []
            for n in N_DAYS_LIST:
                ret = d.get(f"ret_{n}d")
                if ret is not None:
                    rets.append(f"{ret:+.2f}%")
                    if ret > 0:
                        warnings.append(f"{n}日")
                else:
                    rets.append("N/A")
            w = f" ✅ 反转({','.join(warnings)})" if warnings else ""
            lines.append(f"| {d['sent_date']} | {d['sentiment_score']:.2f} | {rets[0] if len(rets)>0 else 'N/A'} | {rets[1] if len(rets)>1 else 'N/A'} | {rets[2] if len(rets)>2 else 'N/A'} |{w}")
        lines.append(f"")


if __name__ == "__main__":
    main()
