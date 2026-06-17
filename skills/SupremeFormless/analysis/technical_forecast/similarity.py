# -*- coding: utf-8 -*-
"""
Similarity — 历史窗口构建 + 标准化皮尔逊相关系数
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as np_pd

logger = logging.getLogger(__name__)


def build_recent_window(df: np_pd.DataFrame, window: int = 20) -> np_pd.DataFrame | None:
    """取 DataFrame 最近 window 个交易日的涨跌幅序列。

    Args:
        df: 日线数据，必须含 trade_date, close 列，已按 trade_date 升序排列
        window: 窗口长度（交易日）

    Returns:
        DataFrame with columns: trade_date, pct_chg, (close 保留作为参考)
        如果数据不足 window+1 行，返回 None
    """
    if df is None or df.empty:
        return None
    if len(df) < window + 1:
        logger.warning(f"数据不足 {window + 1} 行（实际 {len(df)} 行），无法构建窗口")
        return None

    # 计算涨跌幅
    recent = df.tail(window + 1).copy()
    if "pct_chg" not in recent.columns:
        recent["pct_chg"] = recent["close"].pct_change() * 100

    recent = recent.iloc[1:].reset_index(drop=True)  # 去掉第一行 NaN
    return recent[["trade_date", "close", "pct_chg"]]


def build_candidate_windows(df: np_pd.DataFrame, window: int = 20,
                            exclude_margin: int = 40) -> list[dict[str, Any]]:
    """滚动构建历史窗口，排除与当前窗口前后各 20 日的记录。

    注意：此函数假设当前窗口在 DataFrame 末尾，排除末尾 exclude_margin 行。

    Args:
        df: 完整日线数据，已按 trade_date 升序排列
        window: 窗口长度（交易日）
        exclude_margin: 排除末尾行数（当前窗口 + 前后各 20 = 40）

    Returns:
        list of dict: [{start_idx, end_idx, start_date, end_date, pct_chg_seq}, ...]
    """
    if df is None or df.empty:
        return []
    if len(df) < window + 1 + exclude_margin:
        logger.warning(f"数据不足，需要至少 {window + 1 + exclude_margin} 行")
        return []

    if "pct_chg" not in df.columns:
        # 用 pct_chg 如果有；否则从 close 计算
        if "pct_chg" not in df.columns:
            df = df.copy()
            df["pct_chg"] = df["close"].pct_change() * 100

    # 排除末尾 exclude_margin 行（当前窗口 + 前后 20 日）
    effective_end = len(df) - exclude_margin

    candidates = []
    # 从第一行开始滑动，但跳过第一行（pct_chg 为 NaN）
    for start_idx in range(1, effective_end - window + 1):
        end_idx = start_idx + window - 1
        seq = df.iloc[start_idx:end_idx + 1]["pct_chg"].values.astype(float)
        if np.any(np.isnan(seq)):
            continue

        # 检查是否有极端异常值（停牌后复牌等）
        if np.any(np.abs(seq) > 50):
            continue

        candidates.append({
            "start_idx": start_idx,
            "end_idx": end_idx,
            "start_date": str(df.iloc[start_idx]["trade_date"]),
            "end_date": str(df.iloc[end_idx]["trade_date"]),
            "pct_chg_seq": seq,
        })

    logger.info(f"构建了 {len(candidates)} 个候选窗口")
    return candidates


def normalize_sequence(seq: np.ndarray, global_min: float = 0.0,
                        global_max: float = 0.0) -> np.ndarray:
    """Min-max 归一化涨跌幅序列到 [0, 1]。

    Args:
        seq: 涨跌幅序列
        global_min: 全局最小值（如提供，用于跨窗口统一尺度）
        global_max: 全局最大值

    Returns:
        归一化后的序列
    """
    if global_max == global_min:
        return np.zeros_like(seq)

    return (seq - global_min) / (global_max - global_min)


def calc_pearson_similarity(recent: np.ndarray, candidate: np.ndarray) -> float:
    """计算两个涨跌幅序列的皮尔逊相关系数。

    Args:
        recent: 近期窗口归一化序列
        candidate: 候选窗口归一化序列

    Returns:
        皮尔逊相关系数 [-1, 1]
    """
    if len(recent) != len(candidate):
        raise ValueError(f"序列长度不一致: {len(recent)} vs {len(candidate)}")
    if np.std(recent) < 1e-10 or np.std(candidate) < 1e-10:
        return 0.0
    r = np.corrcoef(recent, candidate)[0, 1]
    if np.isnan(r):
        return 0.0
    return float(r)


def calc_similarities(recent_window: np_pd.DataFrame,
                      candidates: list[dict[str, Any]],
                      method: str = "pearson",
                      top_k: int = 10,
                      min_similarity: float = 0.5) -> list[dict[str, Any]]:
    """计算近期窗口与所有候选窗口的相似度，返回 Top-K 结果。

    Args:
        recent_window: 近期窗口 DataFrame (trade_date, pct_chg)
        candidates: 候选窗口列表
        method: 相似度度量 ("pearson")
        top_k: 返回的 Top-K 数量
        min_similarity: 最低相似度阈值（top-1 低于此值则结果不可靠）

    Returns:
        list of dict: [{start_date, similarity, pct_chg_seq,
                       followup_returns: {1: x, 5: x, 10: x}}, ...]
                     按相似度降序排列
    """
    if recent_window is None or recent_window.empty:
        logger.warning("近期窗口为空")
        return []

    recent_seq = recent_window["pct_chg"].values.astype(float)

    # 全数据极值归一化
    global_min = recent_seq.min()
    global_max = recent_seq.max()
    for c in candidates:
        global_min = min(global_min, c["pct_chg_seq"].min())
        global_max = max(global_max, c["pct_chg_seq"].max())

    recent_norm = normalize_sequence(recent_seq, global_min, global_max)

    results = []
    for c in candidates:
        cand_norm = normalize_sequence(c["pct_chg_seq"], global_min, global_max)

        if method == "pearson":
            sim = calc_pearson_similarity(recent_norm, cand_norm)
        else:
            sim = calc_pearson_similarity(recent_norm, cand_norm)

        results.append({
            "start_date": c["start_date"],
            "end_date": c["end_date"],
            "start_idx": c["start_idx"],
            "similarity": sim,
            "pct_chg_seq": c["pct_chg_seq"],
        })

    # 按相似度降序排列
    results.sort(key=lambda x: x["similarity"], reverse=True)

    # top-1 最低相似度检查
    if results and results[0]["similarity"] < min_similarity:
        logger.warning(f"Top-1 相似度 {results[0]['similarity']:.3f} < {min_similarity}，形态罕见")

    return results[:top_k]
