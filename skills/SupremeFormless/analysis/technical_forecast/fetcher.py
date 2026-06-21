# -*- coding: utf-8 -*-
"""
| Data Fetcher for Technical Forecast — 复用 stock_analysis/fetcher.py 的 fetch_daily()（多市场路由）

降级路径：直调 tushare_mcp_client.call_tushare('daily', ...)
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
import sys
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


# ── 主路径：复用 stock_analysis/fetcher ──────────────────
def _try_stock_analysis_fetcher(ts_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """尝试通过 stock_analysis.fetcher.fetch_daily 获取数据（多市场路由）。"""
    try:
        from skills.SupremeFormless.analysis.stock_analysis.fetcher import fetch_daily
        df = fetch_daily(ts_code, start_date=start_date, end_date=end_date)
        if df is not None and not df.empty:
            logger.info(f"stock_analysis fetcher OK: {len(df)} rows for {ts_code}")
            return df
    except Exception as e:
        logger.warning(f"stock_analysis fetcher failed for {ts_code}: {e}")
    return pd.DataFrame()


# ── 降级路径：直调 tushare_mcp_client ──────────────────
def _try_tushare_direct(ts_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """降级：直调 tushare_mcp_client.call_tushare('daily', ...)。"""
    try:
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
        raw = call_tushare("daily", ts_code=ts_code, start_date=start_date, end_date=end_date)
        if raw:
            df = pd.DataFrame(raw)
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            df = df.sort_values("trade_date").reset_index(drop=True)
            df.rename(columns={"vol": "volume", "amount": "amount"}, inplace=True)
            logger.info(f"tushare direct OK: {len(df)} rows for {ts_code}")
            return df
    except Exception as e:
        logger.warning(f"tushare direct failed for {ts_code}: {e}")
    return pd.DataFrame()


# ── 统一入口 ─────────────────────────────────────────
def fetch_history(ts_code: str, start_date: str | None = None,
                  end_date: str | None = None) -> pd.DataFrame:
    """获取日线行情（前复权），多市场路由。

    优先级：
      1. stock_analysis.fetcher.fetch_daily()（多市场路由）
      2. tushare_mcp_client.call_tushare('daily', ...)（仅 A 股）
      3. 返回空 DataFrame

    Args:
        ts_code: 股票代码，如 "002600.SZ"、"02233.HK"、"AAPL.US"
        start_date: 起始日 YYYYMMDD，默认 3 年前
        end_date: 截止日 YYYYMMDD，默认今天

    Returns:
        DataFrame columns: trade_date, open, high, low, close, volume, amount, pct_chg
    """
    if end_date is None:
        end_date = datetime.now().strftime("%Y%m%d")
    if start_date is None:
        start_date = (datetime.now() - timedelta(days=365 * 3)).strftime("%Y%m%d")

    # 主路径
    df = _try_stock_analysis_fetcher(ts_code, start_date, end_date)
    if not df.empty:
        return df

    # 降级
    df = _try_tushare_direct(ts_code, start_date, end_date)
    if not df.empty:
        return df

    logger.error(f"All data sources failed for {ts_code}, start={start_date}, end={end_date}")
    return pd.DataFrame()


def fetch_history_by_lookback(ts_code: str, lookback: str = "3y") -> pd.DataFrame:
    """根据 lookback 字符串获取数据。

    Args:
        ts_code: A 股代码
        lookback: "1y" / "3y" / "5y"

    Returns:
        DataFrame
    """
    now = datetime.now()
    days_map = {"1y": 365, "3y": 365 * 3, "5y": 365 * 5}
    days = days_map.get(lookback, 365 * 3)
    start_date = (now - timedelta(days=days)).strftime("%Y%m%d")
    end_date = now.strftime("%Y%m%d")
    return fetch_history(ts_code, start_date=start_date, end_date=end_date)
