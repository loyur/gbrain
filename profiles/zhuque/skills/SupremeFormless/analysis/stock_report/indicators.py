# -*- coding: utf-8 -*-
"""
技术指标计算模块。

组合 TA-Lib（MA/MACD/RSI） 和 SupremeFormless src/indicators（BOLL/KDJ/CCI/OBV）。
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ── TA-Lib (if available) ────────────────────────────

try:
    import talib

    _HAS_TALIB = True
except ImportError:
    _HAS_TALIB = False
    logger.info("TA-Lib not available, using pandas-based fallback")


# ── SupremFormless 本地指标库 ─────────────────────────

def _import_sf_indicators():
    """延迟导入本地指标库。"""
    from skills.SupremeFormless.src.indicators.advanced_indicators import (
        calc_bollinger_bands,
        calc_atr,
        calc_obv,
        calc_kdj,
        calc_williams_r,
        calc_cci,
    )
    return {
        "boll": calc_bollinger_bands,
        "atr": calc_atr,
        "obv": calc_obv,
        "kdj": calc_kdj,
        "wr": calc_williams_r,
        "cci": calc_cci,
    }


# ── 主计算函数 ──────────────────────────────────────


def compute_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """对行情 DataFrame 计算全套技术指标，返回增强后的 DataFrame。

    Args:
        df: 必须包含 close 列，最好有 open/high/low/volume。

    Returns:
        增加了技术指标列的 DataFrame。
    """
    if df.empty:
        return df

    df = df.copy()
    # 确保列名统一（小写 ohlcv）
    rename_map = {}
    for col in df.columns:
        low = col.lower()
        if low in ("open", "high", "low", "close", "volume", "amount"):
            rename_map[col] = low
    df.rename(columns=rename_map, inplace=True)

    close = df["close"].values.astype(float)
    high = df["high"].values.astype(float) if "high" in df else close
    low = df["low"].values.astype(float) if "low" in df else close
    volume = df["volume"].values.astype(float) if "volume" in df else None

    # ── MA（移动均线） ──
    for period in (5, 10, 20, 50, 60, 120, 200):
        if _HAS_TALIB:
            arr = talib.SMA(close, timeperiod=period)
        else:
            arr = pd.Series(close).rolling(period).mean().values
        df[f"MA{period}"] = np.where(np.isnan(arr), None, np.round(arr, 2))

    # ── MACD ──
    if _HAS_TALIB:
        macd, signal, hist = talib.MACD(close, fastperiod=12, slowperiod=26, signalperiod=9)
    else:
        exp12 = pd.Series(close).ewm(span=12, adjust=False).mean()
        exp26 = pd.Series(close).ewm(span=26, adjust=False).mean()
        macd = (exp12 - exp26).values
        signal = pd.Series(macd).ewm(span=9, adjust=False).mean().values
        hist = macd - signal
    df["MACD"] = np.round(macd, 4)
    df["MACD_Signal"] = np.round(signal, 4)
    df["MACD_Hist"] = np.round(hist, 4)

    # ── RSI ──
    if _HAS_TALIB:
        rsi = talib.RSI(close, timeperiod=14)
    else:
        delta = pd.Series(close).diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, np.nan)
        rsi = 100 - (100 / (1 + rs))
    df["RSI"] = np.where(np.isnan(rsi), None, np.round(rsi, 2))

    # ── 本地指标（advanced_indicators） ──
    try:
        sf = _import_sf_indicators()
        df = sf["boll"](df)
        df = sf["atr"](df)
        df = sf["kdj"](df)
        df = sf["wr"](df)
        df = sf["cci"](df)
        if volume is not None:
            df = sf["obv"](df)
    except Exception as e:
        logger.warning(f"Local indicators failed (non-fatal): {e}")

    # ── ADX（趋势强度） ──
    df = _calc_adx(df)

    # ── 量比 ──
    if volume is not None:
        df["Volume_MA20"] = pd.Series(volume).rolling(20).mean()
        df["Volume_Ratio"] = np.where(
            df["Volume_MA20"].values > 0,
            np.round(volume / df["Volume_MA20"].values, 2),
            None,
        )

    return df


# ─── ADX（趋势强度） ────────────────────────────────


def _calc_adx(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    """计算 ADX 趋势强度指标。"""
    high = df["high"].values.astype(float)
    low = df["low"].values.astype(float)
    close = df["close"].values.astype(float)
    n = len(close)

    tr = np.full(n, np.nan)
    plus_dm = np.full(n, np.nan)
    minus_dm = np.full(n, np.nan)

    for i in range(1, n):
        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        tr[i] = max(hl, hc, lc)
        up_move = high[i] - high[i - 1]
        down_move = low[i - 1] - low[i]
        if up_move > down_move and up_move > 0:
            plus_dm[i] = up_move
        else:
            plus_dm[i] = 0.0
        if down_move > up_move and down_move > 0:
            minus_dm[i] = down_move
        else:
            minus_dm[i] = 0.0

    tr_ema = pd.Series(tr).ewm(alpha=1 / period, adjust=False).mean()
    pdm_ema = pd.Series(plus_dm).ewm(alpha=1 / period, adjust=False).mean()
    mdm_ema = pd.Series(minus_dm).ewm(alpha=1 / period, adjust=False).mean()

    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = np.where(tr_ema.values > 0, 100 * pdm_ema.values / tr_ema.values, 0)
        mdi = np.where(tr_ema.values > 0, 100 * mdm_ema.values / tr_ema.values, 0)
        dx = np.where((pdi + mdi) > 0, 100 * np.abs(pdi - mdi) / (pdi + mdi), 0)

    adx = pd.Series(dx).ewm(alpha=1 / period, adjust=False).mean()
    df["ADX"] = np.round(adx, 2)
    df["DI_plus"] = np.round(pdi, 2)
    df["DI_minus"] = np.round(mdi, 2)
    return df


# ── 辅助：获取最新指标的判断文本 ────────────────────


def ma_status(df: pd.DataFrame) -> str:
    """均线排列状态。"""
    if df.empty or len(df) < 60:
        return "数据不足"
    last = df.iloc[-1]
    m5, m10, m20 = last.get("MA5"), last.get("MA10"), last.get("MA20")
    if m5 is None or m10 is None or m20 is None:
        return "数据不足"
    price = float(last.get("close", 0))
    if price > m5 > m10 > m20:
        return "多头排列（价格 > MA5 > MA10 > MA20）"
    if price < m5 < m10 < m20:
        return "空头排列（价格 < MA5 < MA10 < MA20）"
    if price > m20:
        return "震荡偏多（价格在 MA20 之上）"
    return "震荡偏空（价格在 MA20 之下）"


def boll_position(df: pd.DataFrame) -> str:
    """布林带位置。"""
    if df.empty:
        return ""
    last = df.iloc[-1]
    price = float(last.get("close", 0))
    upper = last.get("BOLL_UPPER")
    lower = last.get("BOLL_LOWER")
    mid = last.get("BOLL_MID")
    if any(v is None for v in (upper, lower, mid)):
        return ""
    if price >= upper:
        return f"触及上轨 {upper:.2f}（超买区）"
    if price <= lower:
        return f"触及下轨 {lower:.2f}（超卖区）"
    return f"中轨 {mid:.2f} 附近（{mid - lower:.2f} / {upper - mid:.2f}）"


def kdj_status(df: pd.DataFrame) -> str:
    """KDJ 状态。"""
    if df.empty:
        return ""
    last = df.iloc[-1]
    k, d, j = last.get("KDJ_K"), last.get("KDJ_D"), last.get("KDJ_J")
    if any(v is None for v in (k, d, j)):
        return ""
    status = f"K={k:.1f} D={d:.1f} J={j:.1f}"
    if k > 80 and d > 80:
        return f"{status} — 超买区"
    if k < 20 and d < 20:
        return f"{status} — 超卖区"
    if k > d and j > k:
        return f"{status} — 偏多"
    if k < d and j < k:
        return f"{status} — 偏空"
    return status
