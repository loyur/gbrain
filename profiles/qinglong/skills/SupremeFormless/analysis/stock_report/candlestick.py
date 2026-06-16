# -*- coding: utf-8 -*-
"""K 线形态检测 — 15 种经典形态，纯 pandas 向量化实现。

参考 vibe-trading candlestick skill 思路，不依赖 TA-Lib pattern recognition。
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_PATTERN_NAMES = {
    "HAMMER": "锤子线",
    "HANGING_MAN": "上吊线",
    "DOJI": "十字星",
    "BULLISH_ENGULFING": "看涨吞没",
    "BEARISH_ENGULFING": "看跌吞没",
    "PIERCING": "刺透形态",
    "DARK_CLOUD": "乌云盖顶",
    "MORNING_STAR": "早晨之星",
    "EVENING_STAR": "黄昏之星",
    "THREE_WHITE": "三只白兵",
    "THREE_BLACK": "三只乌鸦",
    "BULLISH_SEPARATING": "看涨分手线",
    "BEARISH_SEPARATING": "看跌分手线",
    "DRAGONFLY": "蜻蜓十字星",
    "GRAVESTONE": "墓碑线",
}

_LOOKUP = {v: k for k, v in _PATTERN_NAMES.items()}


def detect_patterns(df: pd.DataFrame) -> pd.DataFrame:
    """检测全部 15 种 K 线形态。

    Args:
        df: 必须含 open / high / low / close 列。

    Returns:
        DataFrame，每列为 pattern_XXX，值：1（看涨）/-1（看跌）/0（无）
    """
    result = pd.DataFrame(index=df.index)
    n = len(df)
    if n < 5:
        return result

    o = df["open"].values.astype(float)
    h = df["high"].values.astype(float)
    l_ = df["low"].values.astype(float)
    c = df["close"].values.astype(float)
    body = abs(c - o)
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l_
    total_range = h - l_

    safe = np.where(total_range < 0.001, 0.001, total_range)
    ratio_body = body / safe
    is_bull = c > o
    is_bear = c < o

    for i in range(1, n):
        # 锤子线
        if is_bull[i] and lower[i] >= 2 * body[i] and upper[i] < 0.3 * body[i] and body[i] > 0:
            result.loc[result.index[i], "pattern_HAMMER"] = 1

        # 上吊线
        if is_bear[i] and lower[i] >= 2 * body[i] and upper[i] < 0.3 * body[i] and body[i] > 0:
            result.loc[result.index[i], "pattern_HANGING_MAN"] = -1

        # 十字星
        if body[i] < 0.1 * safe[i] and total_range[i] > 0.01:
            result.loc[result.index[i], "pattern_DOJI"] = 0

        # 蜻蜓十字星
        if body[i] < 0.05 * safe[i] and lower[i] > 2 * body[i] and upper[i] < body[i]:
            result.loc[result.index[i], "pattern_DRAGONFLY"] = 1

        # 墓碑线
        if body[i] < 0.05 * safe[i] and upper[i] > 2 * body[i] and lower[i] < body[i]:
            result.loc[result.index[i], "pattern_GRAVESTONE"] = -1

        if i >= 1:
            # 看涨吞没
            if is_bull[i] and is_bear[i - 1] and o[i] <= c[i - 1] and c[i] >= o[i - 1]:
                result.loc[result.index[i], "pattern_BULLISH_ENGULFING"] = 1

            # 看跌吞没
            if is_bear[i] and is_bull[i - 1] and o[i] >= c[i - 1] and c[i] <= o[i - 1]:
                result.loc[result.index[i], "pattern_BEARISH_ENGULFING"] = -1

            # 刺透形态
            if is_bull[i] and is_bear[i - 1] and c[i] > (o[i - 1] + c[i - 1]) / 2 and c[i] < o[i - 1] and o[i] < c[i - 1]:
                result.loc[result.index[i], "pattern_PIERCING"] = 1

            # 乌云盖顶
            if is_bear[i] and is_bull[i - 1] and o[i] > c[i - 1] and c[i] < (o[i - 1] + c[i - 1]) / 2:
                result.loc[result.index[i], "pattern_DARK_CLOUD"] = -1

            # 看涨分手线
            if is_bull[i] and is_bear[i - 1] and abs(o[i] - c[i - 1]) / max(c[i - 1], 0.01) < 0.005:
                result.loc[result.index[i], "pattern_BULLISH_SEPARATING"] = 1

            # 看跌分手线
            if is_bear[i] and is_bull[i - 1] and abs(o[i] - o[i - 1]) / max(o[i - 1], 0.01) < 0.005:
                result.loc[result.index[i], "pattern_BEARISH_SEPARATING"] = -1

        if i >= 2:
            # 早晨之星
            if is_bear[i - 2] and body[i - 1] < 0.3 * safe[i - 1] and is_bull[i] and c[i] > (o[i - 2] + c[i - 2]) / 2:
                result.loc[result.index[i], "pattern_MORNING_STAR"] = 1

            # 黄昏之星
            if is_bull[i - 2] and body[i - 1] < 0.3 * safe[i - 1] and is_bear[i] and c[i] < (o[i - 2] + c[i - 2]) / 2:
                result.loc[result.index[i], "pattern_EVENING_STAR"] = -1

            # 三只白兵
            if all(is_bull[j] for j in range(i - 2, i + 1)) and all(c[j] > o[j] for j in range(i - 2, i + 1)):
                result.loc[result.index[i], "pattern_THREE_WHITE"] = 1

            # 三只乌鸦
            if all(is_bear[j] for j in range(i - 2, i + 1)) and all(c[j] < o[j] for j in range(i - 2, i + 1)):
                result.loc[result.index[i], "pattern_THREE_BLACK"] = -1

    return result


def get_active_patterns(df: pd.DataFrame, lookback: int = 10) -> list[dict]:
    """获取最近 N 根 K 线中活跃的形态。

    Returns:
        [{"name": "锤子线", "direction": "看涨 📈", "signal": 1}, ...]
    """
    if df.empty or len(df) < 5:
        return []

    pattern_cols = [c for c in df.columns if c.startswith("pattern_")]
    if not pattern_cols:
        # 先检测形态
        pat_df = detect_patterns(df)
        if pat_df.empty:
            return []
        # 合并到 df
        for col in pat_df.columns:
            df[col] = pat_df[col]
        pattern_cols = list(pat_df.columns)

    last_n = min(lookback, len(df))
    recent = df.tail(last_n)
    patterns = []

    for col in pattern_cols:
        values = recent[col].dropna()
        if values.empty:
            continue
        last_val = int(values.iloc[-1])
        if last_val == 0:
            continue
        raw_name = col.replace("pattern_", "")
        cn_name = _PATTERN_NAMES.get(raw_name, raw_name)
        direction = "看涨 📈" if last_val > 0 else "看跌 📉"
        patterns.append({"name": cn_name, "direction": direction, "signal": last_val})

    return patterns
