# -*- coding: utf-8 -*-
"""
Similarity — 历史窗口构建 + 多维度相似度计算 (v2)

支持三种相似度方法:
  - pearson: 仅涨跌幅皮尔逊 r (v1)
  - pearson_volume: 0.7 * r_price + 0.3 * r_volume
  - pearson_volume_hamming: 0.5 * r_price + 0.3 * r_volume + 0.2 * r_hamming
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as np_pd
# 也用 pdpd 做 rolling 计算
import pandas as pd

logger = logging.getLogger(__name__)


def build_recent_window(df: np_pd.DataFrame, window: int = 20) -> np_pd.DataFrame | None:
    """取 DataFrame 最近 window 个交易日的涨跌幅和量比序列。

    Args:
        df: 日线数据，必须含 trade_date, close, vol 列，已按 trade_date 升序排列
        window: 窗口长度（交易日）

    Returns:
        DataFrame with columns: trade_date, close, pct_chg, vol_ratio
        如果数据不足 window+1 行，返回 None
    """
    if df is None or df.empty:
        return None
    if len(df) < window + 1:
        logger.warning(f"数据不足 {window + 1} 行（实际 {len(df)} 行），无法构建窗口")
        return None

    recent = df.tail(window + 1).copy()
    if "pct_chg" not in recent.columns:
        recent["pct_chg"] = recent["close"].pct_change() * 100

    # 量比 = volume / MA5(volume)
    if "volume" in recent.columns:
        vol_series = recent["volume"].astype(float)
        recent["vol_ratio"] = vol_series / vol_series.rolling(5, min_periods=1).mean()
        recent["vol_ratio"] = recent["vol_ratio"].fillna(1.0)
    else:
        recent["vol_ratio"] = 1.0

    recent = recent.iloc[1:].reset_index(drop=True)  # 去掉第一行 NaN
    return recent[["trade_date", "close", "pct_chg", "vol_ratio"]]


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

        # 量比序列
        if "volume" in df.columns:
            vol_series = df["volume"].values.astype(float)
            vol_ratio_seq = vol_series / pd.Series(vol_series).rolling(5, min_periods=1).mean().values
            vol_ratio_seq = np.nan_to_num(vol_ratio_seq, nan=1.0)
            vol_ratio_seq = vol_ratio_seq[start_idx:end_idx + 1]
        else:
            vol_ratio_seq = np.ones(window)

        candidates.append({
            "start_idx": start_idx,
            "end_idx": end_idx,
            "start_date": str(df.iloc[start_idx]["trade_date"]),
            "end_date": str(df.iloc[end_idx]["trade_date"]),
            "pct_chg_seq": seq,
            "vol_ratio_seq": vol_ratio_seq,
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

    recent_vol = recent_window["vol_ratio"].values.astype(float) if "vol_ratio" in recent_window.columns else None

    results = []
    for c in candidates:
        cand_norm = normalize_sequence(c["pct_chg_seq"], global_min, global_max)
        cand_vol = c.get("vol_ratio_seq", None)

        sim = calc_combined_similarity(recent_norm, cand_norm,
                                       method=method,
                                       recent_vol=recent_vol,
                                       candidate_vol=cand_vol)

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


# ── v2 新增：量能相关系数 ──────────────────────────────


def calc_volume_correlation(recent_vol: np.ndarray,
                             candidate_vol: np.ndarray) -> float:
    """计算两个量比序列的皮尔逊相关系数。

    Args:
        recent_vol: 近期窗口量比序列
        candidate_vol: 候选窗口量比序列

    Returns:
        皮尔逊 r [-1, 1]
    """
    if len(recent_vol) != len(candidate_vol):
        raise ValueError(f"序列长度不一致: {len(recent_vol)} vs {len(candidate_vol)}")
    if np.std(recent_vol) < 1e-10 or np.std(candidate_vol) < 1e-10:
        return 0.0
    r = np.corrcoef(recent_vol, candidate_vol)[0, 1]
    if np.isnan(r):
        return 0.0
    return float(r)


# ── v2 新增：汉明距离辅助 ──────────────────────────────


def discretize_to_direction(seq: np.ndarray, up_threshold: float = 0.5,
                             down_threshold: float = -0.5) -> np.ndarray:
    """将涨跌幅序列离散化为方向符号 {1, -1, 0}。

    规则:
      > +up_threshold%   → 1 (↑)
      < down_threshold%  → -1 (↓)
      其他               → 0 (→)

    Args:
        seq: 涨跌幅序列
        up_threshold: 上涨阈值（%）
        down_threshold: 下跌阈值（%）

    Returns:
        方向序列: 1=↑, -1=↓, 0=→
    """
    directions = np.zeros_like(seq, dtype=int)
    directions[seq > up_threshold] = 1
    directions[seq < down_threshold] = -1
    return directions


def calc_hamming_similarity(recent: np.ndarray, candidate: np.ndarray) -> float:
    """计算两个涨跌幅序列的汉明相似度。

    先离散化为 {↑, ↓, →}，再算汉明距离 → 相似度 = 1 - d/N。

    Args:
        recent: 近期涨跌幅序列
        candidate: 候选涨跌幅序列

    Returns:
        汉明相似度 [0, 1]
    """
    if len(recent) != len(candidate):
        raise ValueError(f"序列长度不一致: {len(recent)} vs {len(candidate)}")
    N = len(recent)
    d1 = discretize_to_direction(recent)
    d2 = discretize_to_direction(candidate)
    d_hamming = float(np.sum(d1 != d2))
    return 1.0 - d_hamming / N


# ── v2 新增：复合相似度入口 ──────────────────────────


def calc_combined_similarity(
    recent_seq: np.ndarray,
    candidate_seq: np.ndarray,
    method: str = "pearson",
    recent_vol: np.ndarray | None = None,
    candidate_vol: np.ndarray | None = None,
) -> float:
    """计算复合相似度。

    Args:
        recent_seq: 近期窗口涨跌幅序列
        candidate_seq: 候选窗口涨跌幅序列
        method: 相似度方法
        recent_vol: 近期窗口量比序列（volume method 需要）
        candidate_vol: 候选窗口量比序列

    Returns:
        复合相似度 [-1, 1] 区间（hamming 方法会映射到 [0,1]）
    """
    if method == "pearson":
        return calc_pearson_similarity(recent_seq, candidate_seq)

    if method == "pearson_volume":
        r_price = calc_pearson_similarity(recent_seq, candidate_seq)
        if recent_vol is not None and candidate_vol is not None:
            r_vol = calc_volume_correlation(recent_vol, candidate_vol)
        else:
            r_vol = 0.0
        return 0.7 * r_price + 0.3 * r_vol

    if method == "pearson_volume_hamming":
        r_price = calc_pearson_similarity(recent_seq, candidate_seq)
        if recent_vol is not None and candidate_vol is not None:
            r_vol = calc_volume_correlation(recent_vol, candidate_vol)
        else:
            r_vol = 0.0
        r_hamming = calc_hamming_similarity(recent_seq, candidate_seq)
        return 0.5 * r_price + 0.3 * r_vol + 0.2 * r_hamming

    # fallback
    return calc_pearson_similarity(recent_seq, candidate_seq)
