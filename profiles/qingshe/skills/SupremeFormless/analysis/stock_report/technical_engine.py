# -*- coding: utf-8 -*-
"""三维复合信号引擎。

趋势(EMA+ADX) + 均值回归(BB+RSI) + 量价(OBV+量比) 三维投票。

参考 vibe-trading technical-basic skill 思路，结合 SupremeFormless 指标库实现。
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def get_composite_signal(df: pd.DataFrame) -> dict:
    """三维投票复合信号。

    返回格式：
    {
        "trend": str,          # 看多/看空/观望
        "mean_reversion": str, # 超买/超卖/中性
        "volume": str,         # 配合/背离/中性
        "composite": str,      # 强烈买入/偏多/观望/偏空/强烈卖出
        "composite_score": int, # -2 ~ +2
    }
    """
    result = {
        "trend": "观望",
        "mean_reversion": "中性",
        "volume": "中性",
        "composite": "观望",
        "composite_score": 0,
    }
    if df.empty or len(df) < 60:
        return result

    last = df.iloc[-1]
    close = df["close"].values.astype(float)

    # ─── 趋势信号（EMA12/26 + ADX） ───
    try:
        ema12 = pd.Series(close).ewm(span=12, adjust=False).mean()
        ema26 = pd.Series(close).ewm(span=26, adjust=False).mean()
        diff = ema12 - ema26
        trend_signal = 0

        if diff.iloc[-1] > 0 and diff.iloc[-2] <= 0:
            trend_signal = 1  # 金叉
        elif diff.iloc[-1] < 0 and diff.iloc[-2] >= 0:
            trend_signal = -1  # 死叉
        elif diff.iloc[-1] > 0:
            trend_signal = 1
        elif diff.iloc[-1] < 0:
            trend_signal = -1

        # ADX 过滤：低于 15 认为无趋势
        adx_val = last.get("ADX")
        if adx_val is not None and adx_val < 15:
            trend_signal = 0

        if trend_signal == 1:
            adx_txt = f"（ADX={adx_val:.1f}）" if adx_val else ""
            result["trend"] = f"看多{adx_txt}"
        elif trend_signal == -1:
            adx_txt = f"（ADX={adx_val:.1f}）" if adx_val else ""
            result["trend"] = f"看空{adx_txt}"
        else:
            result["trend"] = "观望"
    except Exception as e:
        logger.debug(f"趋势信号计算失败: {e}")

    # ─── 均值回归信号（RSI + BB） ───
    try:
        mr_signal = 0
        rsi_val = last.get("RSI")
        if rsi_val is not None:
            if rsi_val > 70:
                mr_signal = -1  # 超买→看空
                result["mean_reversion"] = "RSI超买区"
            elif rsi_val < 30:
                mr_signal = 1  # 超卖→看多
                result["mean_reversion"] = "RSI超卖区"
            else:
                result["mean_reversion"] = "中性区域"

        # BB 极端增强
        bb_u = last.get("BOLL_UPPER")
        bb_l = last.get("BOLL_LOWER")
        price = close[-1]
        if bb_u is not None and bb_l is not None:
            if price >= bb_u:
                mr_signal = -2
                result["mean_reversion"] = "触及BB上轨"
            elif price <= bb_l:
                mr_signal = 2
                result["mean_reversion"] = "触及BB下轨"
    except Exception as e:
        logger.debug(f"均值信号计算失败: {e}")
        mr_signal = 0

    # ─── 量价确认信号 ───
    v_signal = 0
    try:
        vr = last.get("Volume_Ratio")
        if vr is not None:
            if vr > 1.5:
                v_signal = 1 if mr_signal >= 0 else -1
                result["volume"] = f"放量（量比{vr:.2f}）"
            elif vr < 0.5:
                v_signal = -1 if mr_signal >= 0 else 1
                result["volume"] = f"缩量（量比{vr:.2f}）"
            else:
                result["volume"] = f"量能中性（量比{vr:.2f}）"
        # OBV 方向
        obv = df.get("OBV")
        if obv is not None and len(obv) > 5:
            obv_trend = float(obv.iloc[-1] - obv.iloc[-5])
            if obv_trend > 0:
                v_signal += 1
            elif obv_trend < 0:
                v_signal -= 1
    except Exception as e:
        logger.debug(f"量价信号计算失败: {e}")

    # ─── 综合投票 ───
    composite = trend_signal + mr_signal + v_signal
    result["composite_score"] = int(np.clip(composite, -3, 3))

    if result["composite_score"] >= 2:
        result["composite"] = "🟢 强烈买入信号"
    elif result["composite_score"] == 1:
        result["composite"] = "🟢 偏多信号"
    elif result["composite_score"] <= -2:
        result["composite"] = "🔴 强烈卖出信号"
    elif result["composite_score"] == -1:
        result["composite"] = "🔴 偏空信号"
    else:
        result["composite"] = "⚪ 观望/信号分歧"

    return result
