#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""
Backtest — 滚动回测 + 校准 + 基线对比

用法：
    python analysis/technical_forecast/backtest.py 002600.SZ --period 200
    python analysis/technical_forecast/backtest.py 002600.SZ --period 200 --output outputs/backtest_002600.md
    python analysis/technical_forecast/backtest.py 002600.SZ --period 200 --no-plot
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
import sys as _sys
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in _sys.path:
        _sys.path.insert(0, str(_p))

from skills.SupremeFormless.analysis.technical_forecast.fetcher import fetch_history
from skills.SupremeFormless.analysis.technical_forecast.similarity import (
    build_recent_window, build_candidate_windows, calc_similarities,
)
from skills.SupremeFormless.analysis.technical_forecast.forecaster import estimate

logger = logging.getLogger(__name__)


def run_backtest(ts_code: str, period: int = 200,
                 lookback_years: int = 3,
                 window: int = 20, top_k: int = 10,
                 threshold: float = 2.0,
                 temperature: float = 0.10,
                 similarity_method: str = "pearson_volume_hamming") -> dict:
    """执行滚动回测。

    对每个测试日 t（从最近 period 个交易日中选）：
      1. 使用 t 之前的数据构建候选窗口（lookahead 防护）
      2. 预测 t+1 / t+5 / t+10
      3. 对比预测 vs 实际

    Args:
        ts_code: A 股代码
        period: 测试天数
        lookback_years: 历史数据年数
        window: 近期窗口长度
        top_k: K 值
        threshold: 涨跌分类阈值
        temperature: softmax 温度

    Returns:
        dict: 包含各周期准确率、校准数据、基线对比
    """
    from datetime import timedelta

    end_date = datetime.now().strftime("%Y%m%d")
    start_date = (datetime.now() - timedelta(days=365 * lookback_years + period * 2)).strftime("%Y%m%d")

    df = fetch_history(ts_code, start_date=start_date, end_date=end_date)
    if df.empty:
        return {"error": f"无法获取 {ts_code} 的行情数据"}

    df = df.sort_values("trade_date").reset_index(drop=True)

    if "pct_chg" not in df.columns:
        df["pct_chg"] = df["close"].pct_change() * 100

    # 测试日索引：从倒数 period 个交易日开始
    test_end = len(df) - window - 10  # 留 margin 给后续周期
    test_start = test_end - period
    if test_start < window + 40:
        return {"error": f"数据不足，需要至少 {window + 40 + period} 行，实际 {len(df)} 行"}

    logger.info(f"回测范围: {df.iloc[test_start]['trade_date']} ~ {df.iloc[test_end]['trade_date']}, "
                f"共 {test_end - test_start} 个测试日")
    logger.info(f"相似度方法: {similarity_method}, 温度: {temperature}")

    horizons = [1, 5, 10]
    results: dict = {h: {"pred_dirs": [], "actual_dirs": [], "probs": [],
                          "expected_returns": [], "actual_returns": []}
                     for h in horizons}

    df_pct = df["pct_chg"].values.astype(float)
    df_dates = df["trade_date"].values

    for t_idx in range(test_start, test_end):
        # 只用 t_idx 之前的数据
        df_train = df.iloc[:t_idx + 1].copy()

        recent = build_recent_window(df_train, window)
        if recent is None:
            continue

        candidates = build_candidate_windows(df_train, window, exclude_margin=window * 2)
        if not candidates:
            continue

        similar = calc_similarities(recent, candidates, top_k=top_k,
                                     method=similarity_method)
        if not similar:
            continue

        est = estimate(recent, df_train, similar, k=top_k, threshold=threshold,
                       temperature=temperature)

        if est["status"] != "ok":
            continue

        for h in horizons:
            hd = est.get("horizons", {}).get(h, {})
            if not hd:
                continue

            # 实际涨跌幅
            fut_end = t_idx + h
            if fut_end >= len(df_pct):
                continue

            # 注意：t_idx 是当前窗口的最后一日
            # recent 取了最后 window 个交易日，它的最后一日是 t_idx
            fut_start = t_idx + 1
            fut_end_actual = fut_start + h - 1
            if fut_end_actual >= len(df_pct):
                continue

            actual_ret = float(np.prod(1 + df_pct[fut_start:fut_end_actual + 1] / 100) - 1) * 100

            # 预测方向
            up_prob = hd.get("up_prob", 0)
            down_prob = hd.get("down_prob", 0)
            flat_prob = hd.get("flat_prob", 0)

            if up_prob > down_prob and up_prob > flat_prob:
                pred_dir = 1  # 看涨
            elif down_prob > up_prob and down_prob > flat_prob:
                pred_dir = -1  # 看跌
            else:
                pred_dir = 0  # 看横盘

            if actual_ret > threshold:
                actual_dir = 1
            elif actual_ret < -threshold:
                actual_dir = -1
            else:
                actual_dir = 0

            results[h]["pred_dirs"].append(pred_dir)
            results[h]["actual_dirs"].append(actual_dir)
            results[h]["probs"].append(max(up_prob, down_prob, flat_prob))
            results[h]["expected_returns"].append(hd.get("expected_return", 0))
            results[h]["actual_returns"].append(actual_ret)

    # 计算指标
    metrics = {}
    for h in horizons:
        hd = results[h]
        n = len(hd["pred_dirs"])
        if n == 0:
            metrics[h] = {"error": "无有效预测", "n": 0}
            continue

        correct = sum(1 for p, a in zip(hd["pred_dirs"], hd["actual_dirs"]) if p == a)
        accuracy = correct / n * 100

        # 方向准确率
        up_preds = [(p, a) for p, a in zip(hd["pred_dirs"], hd["actual_dirs"]) if p == 1]
        up_correct = sum(1 for _, a in up_preds if a == 1)
        up_acc = up_correct / len(up_preds) * 100 if up_preds else 0

        down_preds = [(p, a) for p, a in zip(hd["pred_dirs"], hd["actual_dirs"]) if p == -1]
        down_correct = sum(1 for _, a in down_preds if a == -1)
        down_acc = down_correct / len(down_preds) * 100 if down_preds else 0

        flat_preds = [(p, a) for p, a in zip(hd["pred_dirs"], hd["actual_dirs"]) if p == 0]
        flat_correct = sum(1 for _, a in flat_preds if a == 0)
        flat_acc = flat_correct / len(flat_preds) * 100 if flat_preds else 0

        # 盈亏比（模拟交易）
        profit = 0.0
        for p, actual_ret in zip(hd["pred_dirs"], hd["actual_returns"]):
            if p == 1:  # 看涨做多
                profit += actual_ret
            elif p == -1:  # 看跌做空
                profit += -actual_ret
            # 横盘不交易

        # 夏普（简化）
        ret_series = []
        for p, actual_ret in zip(hd["pred_dirs"], hd["actual_returns"]):
            if p == 1:
                ret_series.append(actual_ret)
            elif p == -1:
                ret_series.append(-actual_ret)
            else:
                ret_series.append(0.0)
        sharpe = float(np.mean(ret_series) / np.std(ret_series)) if np.std(ret_series) > 1e-10 else 0.0

        metrics[h] = {
            "n": n,
            "accuracy": round(accuracy, 2),
            "up_accuracy": round(up_acc, 2) if up_preds else None,
            "down_accuracy": round(down_acc, 2) if down_preds else None,
            "flat_accuracy": round(flat_acc, 2) if flat_preds else None,
            "up_count": len(up_preds),
            "down_count": len(down_preds),
            "flat_count": len(flat_preds),
            "profit": round(profit, 2),
            "sharpe": round(sharpe, 3),
        }

    # 基线对比
    baselines = compute_baselines(df, test_start, test_end, horizons, threshold)

    return {
        "ts_code": ts_code,
        "period": period,
        "test_start": str(df.iloc[test_start]["trade_date"]),
        "test_end": str(df.iloc[test_end]["trade_date"]),
        "data_rows": len(df),
        "metrics": metrics,
        "baselines": baselines,
        "similarity_method": similarity_method,
        "temperature": temperature,
    }


def compute_baselines(df, test_start, test_end, horizons, threshold):
    """计算三个基线在回测区间上的表现。"""
    df_pct = df["pct_chg"].values.astype(float)
    df_close = df["close"].values.astype(float)

    baselines = {}

    for h in horizons:
        # 基线 1: 随机 50/50
        n = test_end - test_start
        rng = np.random.RandomState(42)
        rand_dirs = rng.choice([1, -1], size=n)

        # 基线 2: MA5 > MA10 → 看涨，否则看跌
        ma5_arr = pd.Series(df_close).rolling(5).mean().values
        ma10_arr = pd.Series(df_close).rolling(10).mean().values

        # 基线 3: 昨日涨→今日涨
        prev_dirs = np.sign(df_pct)

        results = {"random_50_50": {}, "ma_crossover": {}, "prev_day": {}}

        for label, dir_fn in [
            ("random_50_50", lambda idx: rand_dirs[idx - test_start] if idx - test_start < len(rand_dirs) else 0),
            ("prev_day", lambda idx: 1 if prev_dirs[idx] >= 0 else -1),
        ]:
            correct = 0
            total = 0
            for t_idx in range(test_start, test_end):
                fut_end = t_idx + h
                if fut_end >= len(df_pct):
                    continue
                fut_start = t_idx + 1
                fut_end_actual = fut_start + h - 1
                if fut_end_actual >= len(df_pct):
                    continue
                actual_ret = float(np.prod(1 + df_pct[fut_start:fut_end_actual + 1] / 100) - 1) * 100

                pred_dir = dir_fn(t_idx)
                actual_dir = 1 if actual_ret > threshold else (-1 if actual_ret < -threshold else 0)

                if label == "random_50_50":
                    # 随机只猜涨/跌，不猜横盘
                    if pred_dir == actual_dir or actual_dir == 0:
                        correct += 0.5  # 猜对方向或实际横盘: 算一半
                    else:
                        pass
                else:
                    if pred_dir == actual_dir:
                        correct += 1
                total += 1

            results[label] = round(correct / total * 100, 2) if total > 0 else 0
            total = 0
            correct = 0

        # MA crossover 基线：需要单独的 rolling 窗口
        correct_ma = 0
        total_ma = 0
        for t_idx in range(test_start + 10, test_end):
            fut_end = t_idx + h
            if fut_end >= len(df_pct):
                continue
            fut_start = t_idx + 1
            fut_end_actual = fut_start + h - 1
            if fut_end_actual >= len(df_pct):
                continue
            actual_ret = float(np.prod(1 + df_pct[fut_start:fut_end_actual + 1] / 100) - 1) * 100

            pred_dir = 1 if ma5_arr[t_idx] > ma10_arr[t_idx] else -1
            actual_dir = 1 if actual_ret > threshold else (-1 if actual_ret < -threshold else 0)

            if pred_dir == actual_dir:
                correct_ma += 1
            total_ma += 1

        results["ma_crossover"] = round(correct_ma / total_ma * 100, 2) if total_ma > 0 else 0

        baselines[h] = results

    return baselines


def render_backtest_markdown(result: dict) -> str:
    """渲染回测报告 Markdown。"""
    lines = []
    lines.append(f"# 技术预判回测报告 — {result.get('ts_code', '?')}")
    lines.append("")
    lines.append(f"- 测试区间：{result.get('test_start', '?')} ~ {result.get('test_end', '?')}")
    lines.append(f"- 测试天数：{result.get('period', 0)}")
    lines.append(f"- 数据总行数：{result.get('data_rows', 0)}")
    lines.append(f"- 窗口：20 交易日 | K=10 | 涨跌阈值 ±2%")
    lines.append("")

    if "error" in result:
        lines.append(f"**错误：{result['error']}**")
        return "\n".join(lines)

    metrics = result.get("metrics", {})
    baselines = result.get("baselines", {})

    for h in [1, 5, 10]:
        m = metrics.get(h, {})
        if not m or "error" in m:
            continue

        lines.append(f"## {h}d 周期")
        lines.append("")
        lines.append(f"| 指标 | 值 |")
        lines.append(f"|------|-----|")
        lines.append(f"| 总预测数 | {m.get('n', 0)} |")
        lines.append(f"| 整体准确率 | {m.get('accuracy', 0):.2f}% |")
        lines.append(f"| 上涨预测准确率 | {m.get('up_accuracy', 'N/A')}% ({m.get('up_count', 0)} 次预测) |")
        lines.append(f"| 下跌预测准确率 | {m.get('down_accuracy', 'N/A')}% ({m.get('down_count', 0)} 次预测) |")
        lines.append(f"| 横盘预测准确率 | {m.get('flat_accuracy', 'N/A')}% ({m.get('flat_count', 0)} 次预测) |")
        lines.append(f"| 模拟收益 | {m.get('profit', 0):+.2f}% |")
        lines.append(f"| 简化夏普比 | {m.get('sharpe', 0):.3f} |")
        lines.append("")

    # 基线对比
    lines.append("## 基线对比")
    lines.append("")
    lines.append("| 基线 | 1d | 5d | 10d |")
    lines.append("|------|----|----|-----|")
    for bl_name, bl_label in [("random_50_50", "随机 50/50"),
                               ("prev_day", "昨日涨→今日涨"),
                               ("ma_crossover", "MA5>MA10 看涨")]:
        row = f"| {bl_label} |"
        for h in [1, 5, 10]:
            val = baselines.get(h, {}).get(bl_name, "N/A")
            row += f" {val}% |"
        lines.append(row)
    lines.append("")

    # 我们的模型 vs 基线
    lines.append("| 本模型 | 1d | 5d | 10d |")
    lines.append("|--------|----|----|-----|")
    row = "| 准确率 |"
    for h in [1, 5, 10]:
        m = metrics.get(h, {})
        row += f" {m.get('accuracy', 'N/A')}% |" if m else " N/A |"
    lines.append(row)

    lines.append("")
    lines.append("## 结论")
    lines.append("")
    for h in [1, 5, 10]:
        m = metrics.get(h, {})
        if not m or "accuracy" not in m:
            continue
        acc = m["accuracy"]
        bl_best = max([baselines.get(h, {}).get(bl, 0) for bl in ["random_50_50", "prev_day", "ma_crossover"]])
        if acc > bl_best + 5:
            lines.append(f"- **{h}d: 显著优于基线**（{acc:.1f}% vs 最佳基线 {bl_best:.1f}%）")
        elif acc > bl_best:
            lines.append(f"- {h}d: 略优于基线（{acc:.1f}% vs 最佳基线 {bl_best:.1f}%）")
        elif acc > 50:
            lines.append(f"- {h}d: 高于随机但未超越基线（{acc:.1f}%，最佳基线 {bl_best:.1f}%）")
        else:
            lines.append(f"- {h}d: 低于随机水平（{acc:.1f}%，最佳基线 {bl_best:.1f}%）")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="技术预判回测")
    parser.add_argument("code", help="A 股代码")
    parser.add_argument("--period", type=int, default=200, help="回测天数 (default: 200)")
    parser.add_argument("--temperature", type=float, default=0.10,
                        help="softmax 温度 (default: 0.10)")
    parser.add_argument("--similarity", default="pearson_volume_hamming",
                        choices=["pearson", "pearson_volume", "pearson_volume_hamming"],
                        help="相似度度量 (default: pearson_volume_hamming)")
    parser.add_argument("--output", default=None,
                        help="输出文件路径（默认 stdout）")
    parser.add_argument("--no-plot", action="store_true", help="不生成图表")

    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(levelname)s [%(name)s] %(message)s")

    result = run_backtest(args.code, period=args.period,
                           temperature=args.temperature,
                           similarity_method=args.similarity)
    report = render_backtest_markdown(result)

    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(report, encoding="utf-8")
        print(f"回测报告已写入: {args.output}")
    else:
        print(report)


if __name__ == "__main__":
    main()
