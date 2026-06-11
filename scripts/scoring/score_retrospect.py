#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
评分回望评估脚本

从 stock_score 表读取历史评分，计算评分与实际收益的 IC 和分档胜率，
输出评估报告到 reports/ 目录。

用法:
    python3 scripts/scoring/score_retrospect.py --lookback_days 30
    python3 scripts/scoring/score_retrospect.py --lookback_days 30 --periods 5,10,20
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

# ---- Path setup ----
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

import psycopg
from psycopg.rows import dict_row
import pandas as pd
import numpy as np

# Python <3.10 compatibility: zip() doesn't support strict= keyword argument
import builtins as _builtins

_builtins_zip = _builtins.zip


def _compat_zip(*args, **kwargs):
    kwargs.pop("strict", None)  # ignore strict for Python <3.10
    return _builtins_zip(*args)


_builtins.zip = _compat_zip

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.backtest.core.data_fetcher import fetch_trading_dates
from skills.SupremeFormless.backtest.strategies.score_validate import calculate_ic, calculate_quantile_win_rate

# ---- Constants ----
REPORT_DIR = WORKSPACE_ROOT / "reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_PERIODS = [5, 10, 20]
SCORE_BINS = [60, 70, 80, 90, 100]
SCORE_COLUMNS = ["total_score", "tech_score", "news_score", "data_score", "fund_score"]


# ---- Helpers ----
def _compact_date(d: Any) -> str:
    """将日期转为 YYYYMMDD 格式字符串（用于 DB 查询）。"""
    if isinstance(d, str):
        return d.replace("-", "")
    if hasattr(d, "strftime"):
        return d.strftime("%Y%m%d")
    return str(d).replace("-", "")


# ---- Data fetching ----
def fetch_scores(conn: psycopg.Connection, start_date: str, end_date: str) -> pd.DataFrame:
    """从 stock_score 读取指定日期范围内的评分数据。"""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ts_code, trade_date, total_score, tech_score, news_score,
                   data_score, fund_score, market_sentiment, rank_score
            FROM stock_score
            WHERE trade_date >= %s::date AND trade_date < %s::date
              AND total_score IS NOT NULL
            ORDER BY trade_date, ts_code
            """,
            (start_date, end_date),
        )
        rows = cur.fetchall()

    if not rows:
        return pd.DataFrame(
            columns=[
                "ts_code", "trade_date", "total_score", "tech_score", "news_score",
                "data_score", "fund_score", "market_sentiment", "rank_score",
            ]
        )

    df = pd.DataFrame(rows)
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.strftime("%Y-%m-%d")
    for col in ["total_score", "tech_score", "news_score", "data_score", "fund_score", "market_sentiment"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def batch_fetch_prices(
    conn: psycopg.Connection,
    ts_codes: list[str],
    trade_dates: list[str],
) -> dict[tuple[str, str], float | None]:
    """
    批量获取多只股票在多个日期的前复权收盘价。

    返回 dict: (ts_code, compact_date) -> adj_close 或 None
    实现上与 data_fetcher._fetch_adjusted_close 逻辑一致，但批量执行以提高性能。
    """
    if not ts_codes or not trade_dates:
        return {}

    compact_dates = [_compact_date(d) for d in trade_dates]

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                d.ts_code,
                REPLACE(d.trade_date::text, '-', '') AS trade_date,
                CASE
                    WHEN d.close IS NULL THEN NULL
                    ELSE d.close::float * COALESCE(a.adj_factor::float, 1.0)
                END AS adj_close
            FROM public.stock_daily d
            LEFT JOIN public.stock_adj_factor a
                ON a.ts_code = d.ts_code
               AND REPLACE(a.trade_date::text, '-', '') = REPLACE(d.trade_date::text, '-', '')
            WHERE d.ts_code = ANY(%s)
              AND REPLACE(d.trade_date::text, '-', '') = ANY(%s)
            """,
            (sorted(ts_codes), sorted(compact_dates)),
        )
        rows = cur.fetchall()

    result: dict[tuple[str, str], float | None] = {}
    for row in rows:
        key = (row["ts_code"], row["trade_date"])
        val = row["adj_close"]
        result[key] = float(val) if val is not None else None

    return result


# ---- Return computation ----
def compute_returns(
    conn: psycopg.Connection,
    df_scores: pd.DataFrame,
    periods: list[int],
) -> pd.DataFrame:
    """
    为每条评分记录计算后续各周期的收益率。

    对每个评分日，找到未来第 N 个交易日，获取前后复权收盘价，
    收益率 = (未来收盘价 / 评分日收盘价 - 1) × 100%
    """
    if df_scores.empty:
        return df_scores.assign(**{f"ret_{p}d": pd.Series(dtype=float) for p in periods})

    unique_dates = sorted(df_scores["trade_date"].unique())
    unique_codes = sorted(df_scores["ts_code"].unique())

    # 预计算未来交易日映射
    future_date_map: dict[str, dict[int, str | None]] = {}
    all_date_pairs: set[tuple[str, str]] = set()

    for score_date in unique_dates:
        future_date_map[score_date] = {}
        for p in periods:
            target = fetch_trading_dates(conn, score_date, p)
            future_date_map[score_date][p] = target
            if target:
                all_date_pairs.update((code, target) for code in unique_codes)
        # 评分日价格也需要
        all_date_pairs.update((code, score_date) for code in unique_codes)

    # 批量获取所有需要的价格
    all_dates = sorted({d for _, d in all_date_pairs})
    prices = batch_fetch_prices(conn, unique_codes, all_dates)

    # 计算各周期的收益率
    df = df_scores.copy()
    for p in periods:
        col = f"ret_{p}d"
        returns: list[float | None] = []
        for _, row in df.iterrows():
            ts_code = str(row["ts_code"])
            score_date = str(row["trade_date"])
            target_date = future_date_map.get(score_date, {}).get(p)

            if target_date is None:
                returns.append(None)
                continue

            base_price = prices.get((ts_code, _compact_date(score_date)))
            future_price = prices.get((ts_code, _compact_date(target_date)))

            if base_price and future_price and base_price > 0:
                returns.append(round((future_price / base_price - 1.0) * 100.0, 4))
            else:
                returns.append(None)

        df[col] = returns

    return df


# ---- Analysis ----
def compute_daily_ic(
    df_returns: pd.DataFrame,
    score_col: str,
    return_col: str,
) -> pd.DataFrame:
    """
    按评分日分组，计算每日 IC（Spearman 相关系数）。
    返回 DataFrame: trade_date, n_stocks, ic
    """
    if df_returns.empty:
        return pd.DataFrame(columns=["trade_date", "n_stocks", "ic"])

    records: list[dict[str, Any]] = []
    for trade_date, group in df_returns.groupby("trade_date"):
        clean = group[[score_col, return_col]].dropna()
        n_stocks = len(clean)
        if n_stocks < 5:
            records.append({"trade_date": trade_date, "n_stocks": n_stocks, "ic": float("nan")})
        else:
            ic_val = calculate_ic(clean, score_col, return_col)
            records.append({"trade_date": trade_date, "n_stocks": n_stocks, "ic": ic_val})

    return pd.DataFrame(records)


def ic_summary(daily_ic: pd.DataFrame) -> dict[str, Any]:
    """汇总 IC 统计。"""
    valid = daily_ic["ic"].dropna()
    if valid.empty:
        return {
            "mean_ic": float("nan"),
            "median_ic": float("nan"),
            "std_ic": float("nan"),
            "ic_ir": float("nan"),
            "ic_gt_zero_pct": float("nan"),
            "n_dates": 0,
        }

    mean_ic = float(valid.mean())
    median_ic = float(valid.median())
    std_ic = float(valid.std())
    ic_ir = mean_ic / std_ic if std_ic and std_ic > 0 else float("nan")
    ic_gt_zero = float((valid > 0).mean() * 100)
    return {
        "mean_ic": round(mean_ic, 4),
        "median_ic": round(median_ic, 4),
        "std_ic": round(std_ic, 4),
        "ic_ir": round(ic_ir, 4) if not np.isnan(ic_ir) else float("nan"),
        "ic_gt_zero_pct": round(ic_gt_zero, 1),
        "n_dates": len(valid),
    }


# ---- Report generation ----
def _format_ic_row(period: int, summary: dict[str, Any]) -> str:
    return (
        f"| {period}日 | {summary['n_dates']} | "
        f"{summary['mean_ic']:.4f} | {summary['median_ic']:.4f} | "
        f"{summary['std_ic']:.4f} | "
        f"{summary['ic_ir']:.4f}" if not np.isnan(summary["ic_ir"]) else f"{summary['ic_ir']}"
        f" | {summary['ic_gt_zero_pct']:.1f}% |"
    )


def _format_quantile_row(bin_label: str, row: pd.Series) -> str:
    return (
        f"| {bin_label} | {int(row['count'])} | "
        f"{row['win_rate']:.1%} | {row['avg_return']:+.2f}% |"
    )


def _ic_row_plain(period: int, summary: dict[str, Any]) -> str:
    ir_str = f"{summary['ic_ir']:.4f}" if not np.isnan(summary["ic_ir"]) else "N/A"
    return (
        f"| {period}日 | {summary['n_dates']} | "
        f"{summary['mean_ic']:.4f} | {summary['median_ic']:.4f} | "
        f"{summary['std_ic']:.4f} | {ir_str} | "
        f"{summary['ic_gt_zero_pct']:.1f}% |"
    )


def generate_report(
    report_date: str,
    lookback_days: int,
    periods: list[int],
    score_columns: list[str],
    n_scores: int,
    n_dates: int,
    date_range: tuple[str, str],
    ic_results: dict[tuple[str, int], pd.DataFrame],  # (score_col, period) -> daily_ic
    quantile_results: dict[tuple[str, int], pd.DataFrame],  # (score_col, period) -> quantile_df
) -> str:
    """生成 Markdown 格式的评估报告。"""
    lines: list[str] = []

    lines.append(f"# 评分回望评估报告")
    lines.append(f"")
    lines.append(f"**报告日期**：{report_date}  ")
    lines.append(f"**回望窗口**：最近 {lookback_days} 天（{date_range[0]} ~ {date_range[1]}）  ")
    lines.append(f"**评分记录数**：{n_scores} 条  ")
    lines.append(f"**评分日数**：{n_dates} 天  ")
    lines.append(f"**评估周期**：{', '.join(f'{p}日' for p in periods)}  ")
    lines.append(f"")

    # ---- 总体 IC 汇总 ----
    lines.append("## 一、IC 分析（Spearman 相关系数）")
    lines.append("")
    lines.append(
        "| 评分维度 | 周期 | 有效日期 | 均值 IC | 中位数 IC | 标准差 | IC_IR | IC>0 占比 |"
    )
    lines.append(
        "|---------|------|---------|---------|----------|-------|-------|----------|"
    )

    warnings: list[str] = []

    for score_col in score_columns:
        first = True
        for p in periods:
            key = (score_col, p)
            summary = ic_summary(ic_results.get(key, pd.DataFrame()))
            label = score_col if first else ""
            ir_str = f"{summary['ic_ir']:.4f}" if not np.isnan(summary["ic_ir"]) else "N/A"
            ic_pct = f"{summary['ic_gt_zero_pct']:.1f}%" if not np.isnan(summary["ic_gt_zero_pct"]) else "N/A"
            mean_str = f"{summary['mean_ic']:.4f}" if not np.isnan(summary["mean_ic"]) else "N/A"
            med_str = f"{summary['median_ic']:.4f}" if not np.isnan(summary["median_ic"]) else "N/A"
            std_str = f"{summary['std_ic']:.4f}" if not np.isnan(summary["std_ic"]) else "N/A"
            lines.append(
                f"| {label} | {p}日 | {summary['n_dates']} | "
                f"{mean_str} | {med_str} | "
                f"{std_str} | {ir_str} | "
                f"{ic_pct} |"
            )
            first = False

            # 检查是否需要警告
            if not np.isnan(summary["mean_ic"]) and summary["mean_ic"] < 0.1:
                warnings.append(
                    f"⚠️ **{score_col}** {p}日 IC 均值 {summary['mean_ic']:.4f} < 0.1，预测力偏弱"
                )

    lines.append("")

    # ---- 每日 IC 明细 ----
    lines.append("### 每日 IC 明细（total_score）")
    lines.append("")
    lines.append("| 日期 | 股票数 | " + " | ".join(f"{p}日 IC" for p in periods) + " |")
    lines.append("|---|" + "|".join(["---"] * (len(periods) + 1)) + "|")

    total_ic = ic_results.get(("total_score", periods[0]), pd.DataFrame())
    if not total_ic.empty:
        # Filter to rows with valid stock counts
        total_ic = total_ic[total_ic["n_stocks"] > 0].copy()
        for p in periods[1:]:
            other = ic_results.get(("total_score", p), pd.DataFrame())
            if not other.empty:
                total_ic = total_ic.merge(
                    other[["trade_date", "ic"]].rename(columns={"ic": f"ic_{p}d"}),
                    on="trade_date",
                    how="left",
                )
        if total_ic.empty:
            lines.append("| — | — | — |")
        else:
            for _, row in total_ic.iterrows():
                values = []
                for p in periods:
                    if p == periods[0]:
                        val = row.get("ic", float("nan"))
                    else:
                        val = row.get(f"ic_{p}d", float("nan"))
                    if isinstance(val, float) and np.isnan(val):
                        values.append("N/A")
                    else:
                        values.append(f"{val:.4f}")
                ic_cols = " | ".join(values)
                lines.append(f"| {row['trade_date']} | {int(row['n_stocks'])} | {ic_cols} |")
    else:
        lines.append("| — | — | — |")

    lines.append("")

    # ---- 分档胜率 ----
    lines.append("## 二、分档胜率分析（total_score）")
    lines.append("")

    for p in periods:
        lines.append(f"### {p}日后收益分档")
        lines.append("")
        lines.append("| 评分档位 | 样本数 | 胜率 | 平均收益 |")
        lines.append("|---------|-------|------|---------|")

        key = ("total_score", p)
        qdf = quantile_results.get(key)
        if qdf is not None and not qdf.empty:
            for _, qrow in qdf.iterrows():
                wr = f"{qrow['win_rate']:.1%}" if not np.isnan(qrow['win_rate']) else "N/A"
                ar = f"{qrow['avg_return']:+.2f}%" if not np.isnan(qrow['avg_return']) else "N/A"
                lines.append(
                    f"| {qrow['bin']} | {int(qrow['count'])} | {wr} | {ar} |"
                )

            # 检查分档胜率是否倒挂
            win_rates = qdf["win_rate"].tolist()
            is_monotonic = all(
                win_rates[i] <= win_rates[i + 1]
                for i in range(len(win_rates) - 1)
            )
            if not is_monotonic:
                warnings.append(
                    f"⚠️ **total_score** {p}日分档胜率非单调递增，存在倒挂"
                )
        else:
            lines.append("| — | 0 | — | — |")

        lines.append("")

    # ---- 警告汇总 ----
    if warnings:
        lines.append("## 三、⚠️ 风险提示")
        lines.append("")
        for w in warnings:
            lines.append(f"- {w}")
        lines.append("")

    # ---- 优化建议 ----
    if warnings:
        lines.append("## 四、优化建议")
        lines.append("")
        lines.append("趋势评分可能需要调优的方向：")
        lines.append("")
        if any("IC 均值" in w and "< 0.1" in w for w in warnings):
            lines.append(
                "- IC 持续低于 0.1，建议检查评分因子有效性，考虑调整权重或引入新因子"
            )
        if any("倒挂" in w for w in warnings):
            lines.append(
                "- 分档胜率倒挂，说明高分档并未带来更高胜率，建议校准评分映射函数"
            )
        lines.append("")

    lines.append("---")
    lines.append(f"*报告由 score_retrospect.py 自动生成于 {report_date}*")

    return "\n".join(lines)


# ---- Main ----
def run(lookback_days: int = 30, periods: list[int] | None = None) -> int:
    if periods is None:
        periods = DEFAULT_PERIODS
    periods = sorted(set(p for p in periods if p > 0))

    today = date.today()
    end_date = today.strftime("%Y-%m-%d")
    start_date = (today - pd.Timedelta(days=lookback_days)).strftime("%Y-%m-%d")

    print(f"🪶 评分回望评估")
    print(f"   回望窗口: {start_date} ~ {end_date}")
    print(f"   评估周期: {', '.join(f'{p}日' for p in periods)}")

    with psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=10) as conn:
        # 1. 读取评分数据
        print("📥 读取评分数据...")
        df_scores = fetch_scores(conn, start_date, end_date)
        if df_scores.empty:
            print("⚠️ 无评分数据，退出")
            return 1

        n_scores = len(df_scores)
        n_dates = df_scores["trade_date"].nunique()
        actual_start = str(df_scores["trade_date"].min())
        actual_end = str(df_scores["trade_date"].max())
        print(f"   共 {n_scores} 条评分记录，{n_dates} 个评分日")

        # 2. 计算收益率
        print("📈 计算后续收益率...")
        df_returns = compute_returns(conn, df_scores, periods)
        valid_returns = sum(
            1 for p in periods if df_returns[f"ret_{p}d"].notna().sum() > 0
        )
        print(f"   收益率计算完成，{valid_returns}/{len(periods)} 个周期有有效数据")

        # 3. IC 分析
        print("📊 计算 IC...")
        ic_results: dict[tuple[str, int], pd.DataFrame] = {}
        for score_col in SCORE_COLUMNS:
            for p in periods:
                return_col = f"ret_{p}d"
                daily_ic = compute_daily_ic(df_returns, score_col, return_col)
                ic_results[(score_col, p)] = daily_ic

        # 4. 分档胜率分析
        print("🎯 计算分档胜率...")
        quantile_results: dict[tuple[str, int], pd.DataFrame] = {}
        for p in periods:
            return_col = f"ret_{p}d"
            clean = df_returns[["total_score", return_col]].dropna()
            if not clean.empty:
                qdf = calculate_quantile_win_rate(clean, "total_score", return_col, bins=SCORE_BINS)
                quantile_results[("total_score", p)] = qdf

        # 5. 生成报告
        print("📝 生成报告...")
        report_date = today.strftime("%Y-%m-%d")
        report = generate_report(
            report_date=report_date,
            lookback_days=lookback_days,
            periods=periods,
            score_columns=SCORE_COLUMNS,
            n_scores=n_scores,
            n_dates=n_dates,
            date_range=(actual_start, actual_end),
            ic_results=ic_results,
            quantile_results=quantile_results,
        )

        report_path = REPORT_DIR / f"score-retrospect-{report_date}.md"
        report_path.write_text(report, encoding="utf-8")
        print(f"✅ 报告已保存: {report_path}")

        # 6. 打印执行摘要
        print()
        print("=" * 60)
        print("📋 执行摘要")
        print("=" * 60)

        # IC 摘要
        total_ic_summary = ic_summary(ic_results.get(("total_score", periods[0]), pd.DataFrame()))
        print(f"\n  total_score IC 统计:")
        for p in periods:
            s = ic_summary(ic_results.get(("total_score", p), pd.DataFrame()))
            if not np.isnan(s["mean_ic"]):
                warn = " ⚠️" if s["mean_ic"] < 0.1 else ""
                print(f"    {p}日: 均值 IC={s['mean_ic']:.4f}, IC>0={s['ic_gt_zero_pct']:.1f}%, "
                      f"IC_IR={s['ic_ir']:.4f}{warn}")

        # 分档胜率摘要
        for p in periods:
            qdf = quantile_results.get(("total_score", p))
            if qdf is not None and not qdf.empty:
                best_bin = qdf.loc[qdf["win_rate"].idxmax()]
                print(f"\n  total_score {p}日分档胜率:")
                print(f"    最佳档: {best_bin['bin']} (胜率 {best_bin['win_rate']:.1%}, "
                      f"平均收益 {best_bin['avg_return']:+.2f}%)")

        print(f"\n  完整报告: {report_path}")
        print("=" * 60)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="🪶 评分回望评估 — 从 stock_score 读历史评分，计算 IC 和分档胜率"
    )
    parser.add_argument(
        "--lookback_days",
        type=int,
        default=30,
        help="回望窗口（天），默认 30",
    )
    parser.add_argument(
        "--periods",
        type=str,
        default="5,10,20",
        help="评估周期（逗号分隔），默认 5,10,20",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="评估截止日期 YYYY-MM-DD，默认今天",
    )
    args = parser.parse_args()

    periods = [int(p.strip()) for p in args.periods.split(",") if p.strip().isdigit()]
    if not periods:
        print("❌ 未提供有效评估周期")
        return 1

    return run(lookback_days=args.lookback_days, periods=periods)


if __name__ == "__main__":
    raise SystemExit(main())
