# -*- coding: utf-8 -*-
"""
Forecaster — 概率估计 + 输出表组装

算法：
  1. 对每个相似案例，计算后续区间累计涨跌幅
  2. 分类：>+threshold% → 上涨，< -threshold% → 下跌，否则横盘
  3. softmax 加权概率
  4. 期望收益 + 置信区间
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def softmax_weights(similarities: list[float], temperature: float = 0.10) -> np.ndarray:
    """对相似度列表应用 softmax。

    Args:
        similarities: 相似度列表
        temperature: 温度参数（越小权重越集中）

    Returns:
        numpy 权重数组，sum = 1
    """
    s = np.array(similarities, dtype=float)
    s = s / temperature
    # 数值稳定性
    s = s - s.max()
    exp_s = np.exp(s)
    return exp_s / exp_s.sum()


def estimate(recent_window: pd.DataFrame,
             df: pd.DataFrame,
             similar_cases: list[dict[str, Any]],
             k: int = 10,
             horizon_days: list[int] | None = None,
             threshold: float = 2.0,
             temperature: float = 0.10,
             min_similarity: float = 0.5) -> dict[str, Any]:
    """对相似案例进行概率估计。

    Args:
        recent_window: 近期窗口（含 trade_date, pct_chg）
        df: 完整日线数据（用于提取后续涨跌幅）
        similar_cases: calc_similarities 输出的 Top-K 案例
        k: K 值
        horizon_days: 预测周期列表 [1, 5, 10]
        threshold: 涨跌分类阈值（百分比）
        temperature: softmax 温度
        min_similarity: 最低相似度阈值

    Returns:
        dict:
          - status: "ok" | "low_similarity" | "no_data"
          - message: 状态说明
          - window_start, window_end: 窗口起止日期
          - lookback_period: 历史检索范围描述
          - avg_similarity: 案例平均相似度
          - horizons: {horizon_days: {up_prob, flat_prob, down_prob,
                       expected_return, conf_low, conf_high, case_count,
                       cases: [{start_date, similarity, followup_return, ...}]}}
    """
    result: dict[str, Any] = {
        "status": "ok",
        "message": "",
        "window_start": "",
        "window_end": "",
        "lookback_period": "",
        "avg_similarity": 0.0,
        "horizons": {},
    }

    if recent_window is not None and not recent_window.empty:
        result["window_start"] = str(recent_window.iloc[0]["trade_date"])
        result["window_end"] = str(recent_window.iloc[-1]["trade_date"])

    if not similar_cases:
        result["status"] = "no_data"
        result["message"] = "未找到相似历史案例"
        return result

    # top-1 相似度检查
    top_sim = similar_cases[0]["similarity"]
    if top_sim < min_similarity:
        result["status"] = "low_similarity"
        result["message"] = (f"当前形态在历史中罕见（top-1 相似度={top_sim:.3f} < "
                             f"{min_similarity}），预判可靠性不足")

    # 计算平均相似度
    sims = [c["similarity"] for c in similar_cases]
    result["avg_similarity"] = float(np.mean(sims))

    # 自动截断：只保留相似度 > 0.6 的案例
    high_sim_cases = [c for c in similar_cases if c["similarity"] > 0.6]
    effective_k = max(k, len(high_sim_cases)) if high_sim_cases else k
    effective_k = min(effective_k, len(similar_cases))

    # 取相似度最高的 effective_k 个（子集）
    used_cases = similar_cases[:effective_k]
    used_sims = [c["similarity"] for c in used_cases]

    # 权重
    weights = softmax_weights(used_sims, temperature)

    if horizon_days is None:
        horizon_days = [1, 5, 10]

    # 按起始日期取后续走势
    df_pct = df["pct_chg"].values.astype(float)
    df_dates = df["trade_date"].values

    for h in horizon_days:
        up_count = 0
        flat_count = 0
        down_count = 0
        weighted_up = 0.0
        weighted_flat = 0.0
        weighted_down = 0.0
        expected_return = 0.0
        followup_returns = []
        case_details = []

        for i, case in enumerate(used_cases):
            start_idx = case.get("start_idx", 0)
            end_idx = start_idx + 20  # window length
            # 后续区间：窗口结束日 + 1 到 +horizon
            fut_start = end_idx  # 窗口结束的下一日
            fut_end = end_idx + h

            if fut_end >= len(df_pct):
                # 后续数据不足
                continue

            fut_returns = df_pct[fut_start:fut_end]
            # 累计收益率：连乘 (1+r/100) - 1
            cum_return = float(np.prod(1 + fut_returns / 100) - 1) * 100

            followup_returns.append(cum_return)
            expected_return += weights[i] * cum_return

            # 分类
            if cum_return > threshold:
                up_count += 1
                weighted_up += weights[i]
            elif cum_return < -threshold:
                down_count += 1
                weighted_down += weights[i]
            else:
                flat_count += 1
                weighted_flat += weights[i]

            case_details.append({
                "start_date": case["start_date"],
                "similarity": case["similarity"],
                "followup_return": round(cum_return, 2),
                "direction": "↑" if cum_return > threshold
                             else ("↓" if cum_return < -threshold else "→"),
            })

        total_weight = weighted_up + weighted_flat + weighted_down
        if total_weight > 0:
            up_prob = weighted_up / total_weight * 100
            flat_prob = weighted_flat / total_weight * 100
            down_prob = weighted_down / total_weight * 100
        else:
            up_prob = flat_prob = down_prob = 0.0

        # 置信区间（用加权收益序列）
        if followup_returns:
            ret_std = float(np.std(followup_returns))
            conf_low = expected_return - 1.96 * ret_std
            conf_high = expected_return + 1.96 * ret_std
        else:
            conf_low = conf_high = 0.0

        result["horizons"][h] = {
            "up_prob": round(up_prob, 1),
            "flat_prob": round(flat_prob, 1),
            "down_prob": round(down_prob, 1),
            "expected_return": round(expected_return, 2),
            "conf_low": round(conf_low, 2),
            "conf_high": round(conf_high, 2),
            "case_count": len(followup_returns),
            "cases": case_details,
        }

    return result


def predict(ts_code: str,
            df: pd.DataFrame | None = None,
            lookback: str = "3y",
            window: int = 20,
            top_k: int = 10,
            threshold: float = 2.0,
            temperature: float = 0.10,
            min_similarity: float = 0.5,
            similarity_method: str = "pearson_volume_hamming") -> dict[str, Any]:
    """统一预测入口（供 stock_analysis 集成用）。

    如果 df 为 None，会自动调用 fetcher.fetch_history_by_lookback 获取数据。

    Args:
        ts_code: A 股代码
        df: 日线数据（可选）
        lookback: 历史检索范围 "1y"|"3y"|"5y"
        window: 近期窗口长度
        top_k: K 值
        threshold: 涨跌分类阈值
        temperature: softmax 温度 (default: 0.10)
        min_similarity: 最低相似度阈值
        similarity_method: 相似度度量 (default: pearson_volume_hamming)

    Returns:
        estimate() 的 dict 结果
    """
    from .fetcher import fetch_history_by_lookback
    from .similarity import build_recent_window, build_candidate_windows, calc_similarities

    if df is None:
        df = fetch_history_by_lookback(ts_code, lookback)
        if df.empty:
            return {"status": "no_data", "message": f"无法获取 {ts_code} 的行情数据", "horizons": {}}

    recent = build_recent_window(df, window)
    if recent is None:
        return {"status": "no_data", "message": f"{ts_code} 数据不足以构建近期窗口", "horizons": {}}

    candidates = build_candidate_windows(df, window, exclude_margin=window * 2)
    if not candidates:
        return {"status": "no_data", "message": "无法构建候选窗口（数据不足）", "horizons": {}}

    similar = calc_similarities(recent, candidates, top_k=top_k, min_similarity=min_similarity,
                                method=similarity_method)
    if not similar:
        return {"status": "no_data", "message": "未找到相似历史案例", "horizons": {}}

    result = estimate(recent, df, similar, k=top_k, threshold=threshold,
                      temperature=temperature, min_similarity=min_similarity)
    result["lookback_period"] = lookback
    result["similarity_method"] = similarity_method
    result["temperature"] = temperature
    return result
