#!/usr/bin/env python3
"""市场情绪回望评估 — 对比历史情绪信号与后续大盘走势"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

import psycopg
from psycopg.rows import dict_row
import pandas as pd
import numpy as np
from scipy.stats import spearmanr

from skills.SupremeFormless.core.settings import get_db_url

REPORT_DIR = WORKSPACE_ROOT / "reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)


def fetch_sentiment(conn, lookback_days: int) -> pd.DataFrame:
    """从 market_sentiment_daily 读取历史情绪数据。"""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""
            SELECT trade_date, sentiment_score, sentiment_label,
                   bullish_count, bearish_count, total_count
            FROM sf.market_sentiment_daily
            WHERE trade_date >= CURRENT_DATE - interval '{int(lookback_days)} days'
            ORDER BY trade_date
            """
        )
        rows = cur.fetchall()
    if not rows:
        return pd.DataFrame(columns=[
            "trade_date", "sentiment_score", "sentiment_label",
            "bullish_count", "bearish_count", "total_count",
        ])
    df = pd.DataFrame(rows)
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.strftime("%Y-%m-%d")
    df["sentiment_score"] = pd.to_numeric(df["sentiment_score"], errors="coerce")
    df["bullish_count"] = pd.to_numeric(df["bullish_count"], errors="coerce")
    df["bearish_count"] = pd.to_numeric(df["bearish_count"], errors="coerce")
    df["total_count"] = pd.to_numeric(df["total_count"], errors="coerce")
    return df


def fetch_index_prices(conn, lookback_days: int) -> pd.DataFrame | None:
    """从 stock_daily 读取上证指数日线数据，失败返回 None。"""
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""
                SELECT trade_date, close
                FROM stock_daily
                WHERE ts_code = '000001.SH'
                  AND trade_date >= CURRENT_DATE - interval '{int(lookback_days)} days'
                ORDER BY trade_date
                """
            )
            rows = cur.fetchall()
        if not rows:
            return None
        df = pd.DataFrame(rows)
        df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.strftime("%Y-%m-%d")
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
        return df
    except Exception:
        return None


def compute_direction_accuracy(
    sentiment_df: pd.DataFrame, index_df: pd.DataFrame
) -> dict[str, Any]:
    """计算情绪标签的方向准确率：看多→次日涨？看空→次日跌？"""
    prices = dict(zip(index_df["trade_date"], index_df["close"]))
    dates = sorted(prices.keys())

    # 标签映射：DB 中可能存中文或英文
    bullish_labels = {"bullish", "乐观"}
    bearish_labels = {"bearish", "悲观"}

    correct_bullish = 0
    total_bullish = 0
    correct_bearish = 0
    total_bearish = 0

    for _, row in sentiment_df.iterrows():
        label = str(row["sentiment_label"])
        if label in bullish_labels:
            is_bullish = True
        elif label in bearish_labels:
            is_bullish = False
        else:
            continue
        td = row["trade_date"]
        if td not in prices:
            continue
        # 找下一个交易日
        idx = dates.index(td) if td in dates else -1
        if idx < 0 or idx >= len(dates) - 1:
            continue
        next_date = dates[idx + 1]
        curr_price = prices[td]
        next_price = prices[next_date]
        if curr_price is None or next_price is None or curr_price == 0:
            continue
        change = (next_price - curr_price) / curr_price
        went_up = change > 0

        if is_bullish:
            total_bullish += 1
            if went_up:
                correct_bullish += 1
        else:
            total_bearish += 1
            if not went_up:
                correct_bearish += 1

    bullish_acc = correct_bullish / total_bullish if total_bullish > 0 else None
    bearish_acc = correct_bearish / total_bearish if total_bearish > 0 else None
    total = total_bullish + total_bearish
    overall_acc = (correct_bullish + correct_bearish) / total if total > 0 else None

    return {
        "bullish": {"correct": correct_bullish, "total": total_bullish, "accuracy": bullish_acc},
        "bearish": {"correct": correct_bearish, "total": total_bearish, "accuracy": bearish_acc},
        "overall": {"correct": correct_bullish + correct_bearish, "total": total, "accuracy": overall_acc},
    }


def compute_extreme_reversal(
    sentiment_df: pd.DataFrame, index_df: pd.DataFrame, horizon_days: int = 3
) -> dict[str, Any]:
    """极端信号反转概率：score>80 时 N 日反转概率，score<20 时 N 日反转概率。"""
    prices = dict(zip(index_df["trade_date"], index_df["close"]))
    dates = sorted(prices.keys())
    date_idx = {d: i for i, d in enumerate(dates)}

    def get_n_day_return(trade_date: str, n: int) -> float | None:
        i = date_idx.get(trade_date)
        if i is None or i + n >= len(dates):
            return None
        base = prices.get(dates[i])
        future = prices.get(dates[i + n])
        if base is None or future is None or base == 0:
            return None
        return (future - base) / base

    extreme_high = 0
    extreme_high_reversed = 0  # 后续下跌
    extreme_low = 0
    extreme_low_reversed = 0   # 后续上涨

    for _, row in sentiment_df.iterrows():
        td = row["trade_date"]
        score = row["sentiment_score"]
        if pd.isna(score):
            continue
        ret = get_n_day_return(td, horizon_days)
        if ret is None:
            continue
        if score > 80:
            extreme_high += 1
            if ret < 0:  # 过度看多后下跌 → 反转
                extreme_high_reversed += 1
        if score < 20:
            extreme_low += 1
            if ret > 0:  # 过度看空后上涨 → 反转
                extreme_low_reversed += 1

    return {
        "horizon_days": horizon_days,
        "extreme_high": {
            "total": extreme_high,
            "reversed": extreme_high_reversed,
            "reversal_pct": extreme_high_reversed / extreme_high if extreme_high > 0 else None,
        },
        "extreme_low": {
            "total": extreme_low,
            "reversed": extreme_low_reversed,
            "reversal_pct": extreme_low_reversed / extreme_low if extreme_low > 0 else None,
        },
    }


def compute_correlations(
    sentiment_df: pd.DataFrame, index_df: pd.DataFrame, periods: list[int]
) -> dict[int, dict[str, Any]]:
    """计算 sentiment_score 与后续 N 日收益的 Spearman 相关系数。"""
    prices = dict(zip(index_df["trade_date"], index_df["close"]))
    dates = sorted(prices.keys())
    date_idx = {d: i for i, d in enumerate(dates)}

    results = {}
    for p in periods:
        scores = []
        returns = []
        for _, row in sentiment_df.iterrows():
            td = row["trade_date"]
            score = row["sentiment_score"]
            if pd.isna(score):
                continue
            i = date_idx.get(td)
            if i is None or i + p >= len(dates):
                continue
            base = prices.get(dates[i])
            future = prices.get(dates[i + p])
            if base is None or future is None or base == 0:
                continue
            scores.append(score)
            returns.append((future - base) / base)

        if len(scores) < 5:
            results[p] = {"n": len(scores), "correlation": None, "p_value": None}
        else:
            corr, pval = spearmanr(scores, returns)
            results[p] = {
                "n": len(scores),
                "correlation": round(float(corr), 4),
                "p_value": round(float(pval), 4),
            }
    return results


def generate_report(
    report_date: str,
    lookback_days: int,
    sentiment_df: pd.DataFrame,
    has_index_data: bool,
    direction_accuracy: dict | None,
    extreme_reversal: dict | None,
    correlations: dict | None,
) -> str:
    lines = []
    lines.append(f"# 市场情绪回望评估报告")
    lines.append("")
    lines.append(f"**生成时间**: {report_date}")
    lines.append(f"**回望窗口**: 最近 {lookback_days} 天")
    lines.append(f"**情绪记录数**: {len(sentiment_df)}")
    lines.append("")

    # ---- 情绪数据概览 ----
    lines.append("## 1. 情绪数据概览")
    lines.append("")
    scores = sentiment_df["sentiment_score"].dropna()
    lines.append("| 指标 | 数值 |")
    lines.append("|------|------|")
    lines.append(f"| 记录数 | {len(sentiment_df)} |")
    lines.append(f"| 平均情绪分 | {scores.mean():.2f} |" if len(scores) > 0 else "| 平均情绪分 | N/A |")
    lines.append(f"| 最高情绪分 | {scores.max():.2f} |" if len(scores) > 0 else "| 最高情绪分 | N/A |")
    lines.append(f"| 最低情绪分 | {scores.min():.2f} |" if len(scores) > 0 else "| 最低情绪分 | N/A |")

    label_counts = sentiment_df["sentiment_label"].value_counts()
    bullish_cnt = label_counts.get("bullish", 0) + label_counts.get("乐观", 0)
    bearish_cnt = label_counts.get("bearish", 0) + label_counts.get("悲观", 0)
    neutral_cnt = label_counts.get("neutral", 0) + label_counts.get("中性", 0)
    lines.append(f"| 看多天数 | {bullish_cnt} |")
    lines.append(f"| 看空天数 | {bearish_cnt} |")
    lines.append(f"| 中性天数 | {neutral_cnt} |")
    lines.append(f"| 极度看多天数 (>80) | {int((scores > 80).sum())} |" if len(scores) > 0 else "| 极度看多天数 (>80) | 0 |")
    lines.append(f"| 极度看空天数 (<20) | {int((scores < 20).sum())} |" if len(scores) > 0 else "| 极度看空天数 (<20) | 0 |")
    lines.append("")

    # 情绪逐日明细
    lines.append("### 情绪逐日明细")
    lines.append("")
    lines.append("| 日期 | 情绪分 | 情绪标签 | 看多 | 看空 | 总数 |")
    lines.append("|------|-------|---------|------|------|------|")
    label_emoji = {
        "bullish": "🟢", "bearish": "🔴", "neutral": "⚪",
        "乐观": "🟢", "悲观": "🔴", "中性": "⚪",
    }
    label_display = {
        "bullish": "看多", "bearish": "看空", "neutral": "中性",
        "乐观": "看多", "悲观": "看空", "中性": "中性",
    }
    for _, row in sentiment_df.iterrows():
        lbl = row["sentiment_label"]
        emoji = label_emoji.get(lbl, "⚪")
        disp = label_display.get(lbl, lbl)
        lines.append(
            f"| {row['trade_date']} | {row['sentiment_score']:.2f} | "
            f"{emoji} {disp} | "
            f"{int(row.get('bullish_count', 0) or 0)} | "
            f"{int(row.get('bearish_count', 0) or 0)} | "
            f"{int(row.get('total_count', 0) or 0)} |"
        )
    lines.append("")

    # ---- 行情数据状态 ----
    lines.append("## 2. 方向准确率")
    lines.append("")

    if not has_index_data or direction_accuracy is None:
        lines.append("⚠️ **缺少大盘指数行情数据**：`stock_daily` 表中未找到 `000001.SH`（上证指数）的日线数据。")
        lines.append("")
        lines.append("以下为情绪数据自身统计摘要，不含情绪-行情方向验证。")
        lines.append("")

        # 情绪分布分析 — 统一用中文标签
        label_map = {
            "bullish": "看多", "bearish": "看空", "neutral": "中性",
            "乐观": "看多", "悲观": "看空", "中性": "中性",
        }
        label_emoji_map = {
            "bullish": "🟢", "bearish": "🔴", "neutral": "⚪",
            "乐观": "🟢", "悲观": "🔴", "中性": "⚪",
        }
        grouped = {"看多": [], "看空": [], "中性": []}
        for _, r in sentiment_df.iterrows():
            lbl = str(r.get("sentiment_label", ""))
            cn = label_map.get(lbl, "中性")
            grouped[cn].append(r["sentiment_score"])

        lines.append("### 情绪分布分析")
        lines.append("")
        lines.append("| 标签 | 天数 | 占比 | 平均分数 |")
        lines.append("|------|------|------|---------|")
        for cn_label, emoji in [("看多", "🟢"), ("看空", "🔴"), ("中性", "⚪")]:
            vals = grouped[cn_label]
            cnt = len(vals)
            pct = f"{cnt/len(sentiment_df)*100:.1f}%" if len(sentiment_df) > 0 else "0%"
            avg = f"{np.mean(vals):.2f}" if cnt > 0 else "N/A"
            lines.append(f"| {emoji} {cn_label} | {cnt} | {pct} | {avg} |")
        lines.append("")

        # 分数段分布
        lines.append("### 分数段分布")
        lines.append("")
        lines.append("| 分数段 | 天数 | 说明 |")
        lines.append("|--------|------|------|")
        segments = [
            (0, 20, "❄️ 极度看空"),
            (20, 40, "🔴 偏空"),
            (40, 60, "⚪ 中性"),
            (60, 80, "🟢 偏多"),
            (80, 101, "🔥 极度看多"),
        ]
        for lo, hi, desc in segments:
            cnt = int(((scores >= lo) & (scores < hi)).sum())
            lines.append(f"| {lo}-{hi-1 if hi > lo+1 else hi} | {cnt} | {desc} |")
        lines.append("")

        lines.append("### 建议")
        lines.append("")
        lines.append("1. **接入大盘行情数据**：建议将上证指数 (000001.SH) 的日线数据导入 `stock_daily` 表，即可启用完整的方向准确率和相关性评估")
        lines.append("2. **替代数据源**：也可通过 `akshare` 或 Tushare 等数据源在线获取指数行情进行回望")
        lines.append("3. **当前可用结论**：仅根据情绪分布，可观察市场情绪的极端程度和方向偏向，作为辅助参考")
    else:
        # 方向准确率表
        da = direction_accuracy
        lines.append("| 信号类型 | 正确 | 总数 | 准确率 |")
        lines.append("|---------|------|------|--------|")
        b = da["bullish"]
        lines.append(
            f"| 看多 (bullish) | {b['correct']} | {b['total']} | "
            f"{b['accuracy']:.1%} |" if b["accuracy"] is not None else
            f"| 看多 (bullish) | {b['correct']} | {b['total']} | N/A |"
        )
        br = da["bearish"]
        lines.append(
            f"| 看空 (bearish) | {br['correct']} | {br['total']} | "
            f"{br['accuracy']:.1%} |" if br["accuracy"] is not None else
            f"| 看空 (bearish) | {br['correct']} | {br['total']} | N/A |"
        )
        o = da["overall"]
        lines.append(
            f"| **总体** | **{o['correct']}** | **{o['total']}** | "
            f"**{o['accuracy']:.1%}** |" if o["accuracy"] is not None else
            f"| **总体** | **{o['correct']}** | **{o['total']}** | **N/A** |"
        )
        lines.append("")

        # ---- 极端信号反转概率 ----
        lines.append("## 3. 极端信号反转概率")
        lines.append("")
        if extreme_reversal:
            er = extreme_reversal
            hd = er.get("horizon_days", 3)
            lines.append(f"*定义：score>80 看 {hd} 日内是否下跌（反转），score<20 看 {hd} 日内是否上涨（反转）*")
            lines.append("")
            lines.append("| 极端类型 | 总次数 | 反转次数 | 反转概率 |")
            lines.append("|---------|-------|---------|---------|")
            eh = er["extreme_high"]
            rp_h = f"{eh['reversal_pct']:.1%}" if eh["reversal_pct"] is not None else "N/A"
            lines.append(f"| 🔥 极度看多 (score>80) | {eh['total']} | {eh['reversed']} | {rp_h} |")
            el = er["extreme_low"]
            rp_l = f"{el['reversal_pct']:.1%}" if el["reversal_pct"] is not None else "N/A"
            lines.append(f"| ❄️ 极度看空 (score<20) | {el['total']} | {el['reversed']} | {rp_l} |")
        lines.append("")

        # ---- 相关性 ----
        lines.append("## 4. 情绪-收益相关性 (Spearman)")
        lines.append("")
        if correlations:
            lines.append("| 周期 | 样本数 | Spearman ρ | p-value |")
            lines.append("|------|-------|-----------|---------|")
            for p in sorted(correlations.keys()):
                c = correlations[p]
                corr_str = f"{c['correlation']:.4f}" if c["correlation"] is not None else "N/A"
                pval_str = f"{c['p_value']:.4f}" if c["p_value"] is not None else "N/A"
                sig = ""
                if c["p_value"] is not None and c["p_value"] < 0.05:
                    sig = " *"
                elif c["p_value"] is not None and c["p_value"] < 0.01:
                    sig = " **"
                lines.append(f"| {p}日 | {c['n']} | {corr_str}{sig} | {pval_str} |")
            lines.append("")
            lines.append(r"*\* p<0.05, \*\* p<0.01*")
        lines.append("")

    lines.append("---")
    lines.append(f"*报告由 market_sentiment_retrospect.py 自动生成于 {report_date}*")
    return "\n".join(lines)


def fmt_pct(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{val:.1%}"


def fmt_corr(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{val:.4f}"


def run(lookback_days: int = 60) -> int:
    today = date.today()
    report_date = today.strftime("%Y-%m-%d")

    print(f"🪶 市场情绪回望评估")
    print(f"   回望窗口: 最近 {lookback_days} 天")
    print()

    with psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=10) as conn:
        # 1. 读取情绪数据
        print("📥 读取情绪数据...")
        sentiment_df = fetch_sentiment(conn, lookback_days)
        n_records = len(sentiment_df)
        n_dates = sentiment_df["trade_date"].nunique()
        print(f"   共 {n_records} 条情绪记录，{n_dates} 个交易日")

        if sentiment_df.empty:
            print("⚠️ 无情绪数据，退出")
            return 1

        # 2. 尝试读取指数行情
        print("📥 读取指数行情...")
        index_df = fetch_index_prices(conn, lookback_days)
        has_index = index_df is not None and len(index_df) > 0
        if has_index:
            print(f"   共 {len(index_df)} 条上证指数日线数据")
        else:
            print("   ⚠️ 缺少上证指数行情数据，仅输出情绪统计摘要")

        # 3. 计算指标
        direction_accuracy = None
        extreme_reversal = None
        correlations = None

        if has_index:
            print("📊 计算方向准确率...")
            direction_accuracy = compute_direction_accuracy(sentiment_df, index_df)

            print("📊 计算极端信号反转概率...")
            extreme_reversal = compute_extreme_reversal(sentiment_df, index_df, horizon_days=3)

            print("📊 计算情绪-收益相关性...")
            correlations = compute_correlations(sentiment_df, index_df, periods=[5, 10, 20])

        # 4. 生成报告
        print("📝 生成报告...")
        report = generate_report(
            report_date=report_date,
            lookback_days=lookback_days,
            sentiment_df=sentiment_df,
            has_index_data=has_index,
            direction_accuracy=direction_accuracy,
            extreme_reversal=extreme_reversal,
            correlations=correlations,
        )

        report_path = REPORT_DIR / f"market-sentiment-retrospect-{report_date}.md"
        report_path.write_text(report, encoding="utf-8")
        print(f"✅ 报告已保存: {report_path}")

        # 5. 执行摘要
        print()
        print("=" * 60)
        print("📋 执行摘要")
        print("=" * 60)
        print(f"   覆盖天数: {lookback_days}")
        print(f"   情绪条目数: {n_records}")
        print(f"   交易日数: {n_dates}")
        print(f"   行情数据: {'✅ 有' if has_index else '⚠️ 降级（无指数行情数据）'}")

        if direction_accuracy:
            oa = direction_accuracy["overall"]
            if oa["accuracy"] is not None:
                print(f"   方向准确率: {oa['accuracy']:.1%} ({oa['correct']}/{oa['total']})")

        if extreme_reversal:
            eh = extreme_reversal["extreme_high"]
            el = extreme_reversal["extreme_low"]
            print(f"   极端看多反转概率: {fmt_pct(eh['reversal_pct'])} ({eh['reversed']}/{eh['total']})")
            print(f"   极端看空反转概率: {fmt_pct(el['reversal_pct'])} ({el['reversed']}/{el['total']})")

        if correlations:
            for p in sorted(correlations.keys()):
                c = correlations[p]
                print(f"   {p}日 Spearman ρ: {fmt_corr(c['correlation'])} (n={c['n']}, p={c.get('p_value', 'N/A')})")

        print(f"\n   完整报告: {report_path}")
        print("=" * 60)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="🪶 市场情绪回望评估 — 对比历史情绪信号与后续大盘走势"
    )
    parser.add_argument(
        "--lookback_days",
        type=int,
        default=60,
        help="回望窗口（天），默认 60",
    )
    args = parser.parse_args()
    return run(lookback_days=args.lookback_days)


if __name__ == "__main__":
    raise SystemExit(main())
