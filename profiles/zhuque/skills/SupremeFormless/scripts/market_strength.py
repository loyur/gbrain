#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A 股市场强度评分。

目标：
- 用 4 个维度给 A 股市场打 0~100 分：价格动量、资金流向、波动率、市场情绪
- 返回总分、等级、各维度分解
- 支持 6 个月历史回测与等级分布统计

数据源约束（按任务要求）：
- public.stock_index_daily
- public.stock_daily
- public.moneyflow
- public.market_sentiment

注意：当前库内存在两处现实限制：
1. public.market_sentiment 在 2025-10 ~ 2026-04 区间为空；
2. public.moneyflow 仅有 2026-04-03、2026-04-07 两个交易日。
因此本模块采取“主字段优先、缺失时代理回退”的办法：
- 情绪维度优先用 market_sentiment.daily_score；缺失时回退到市场广度情绪（上涨家数占比、涨停/大涨占比）
- 资金维度优先用 moneyflow 聚合净流入；缺失时回退到全市场成交额相对 20 日均量的放量/缩量
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd
import psycopg

from skills.SupremeFormless.core.settings import get_db_url

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = WORKSPACE_ROOT / "skills" / "SupremeFormless" / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

DB_DSN = get_db_url()
START_DATE = "20251001"
_END_DATE = date.today().strftime("%Y%m%d")
END_DATE = os.environ.get("MARKET_STRENGTH_END_DATE", _END_DATE)
INDEX_CODES = ("000001.SH", "000300.SH")


@dataclass
class DimensionResult:
    score: float
    signal: str
    detail: Dict[str, Any]
    source: str



def _clip(x: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, float(x)))



def _label(score: float) -> str:
    if score >= 75:
        return "强"
    if score >= 60:
        return "中"
    if score >= 40:
        return "弱"
    return "极弱"



def get_conn():
    return psycopg.connect(DB_DSN)



def load_index_daily(conn) -> pd.DataFrame:
    q = """
    SELECT ts_code, trade_date, open, high, low, close, pre_close, amount
    FROM public.stock_index_daily
    WHERE ts_code = ANY(%s)
      AND trade_date BETWEEN %s AND %s
    ORDER BY trade_date ASC, ts_code ASC
    """
    df = pd.read_sql(q, conn, params=(list(INDEX_CODES), START_DATE, END_DATE))
    df["trade_date"] = pd.to_datetime(df["trade_date"].astype(str), format="mixed")
    for c in ["open", "high", "low", "close", "pre_close", "amount"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df



def load_stock_daily(conn) -> pd.DataFrame:
    q = """
    SELECT trade_date, ts_code, close, pre_close, amount, pct_chg
    FROM public.stock_daily
    WHERE trade_date BETWEEN %s AND %s
    ORDER BY trade_date ASC
    """
    df = pd.read_sql(q, conn, params=(START_DATE, END_DATE))
    df["trade_date"] = pd.to_datetime(df["trade_date"].astype(str), format="mixed")
    for c in ["close", "pre_close", "amount", "pct_chg"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df



def load_moneyflow(conn) -> pd.DataFrame:
    q = """
    SELECT trade_date, net_inflow, main_net_inflow, super_net_inflow
    FROM public.moneyflow
    WHERE trade_date BETWEEN %s::date AND %s::date
    ORDER BY trade_date ASC
    """
    df = pd.read_sql(q, conn, params=(START_DATE[:4] + '-' + START_DATE[4:6] + '-' + START_DATE[6:], END_DATE[:4] + '-' + END_DATE[4:6] + '-' + END_DATE[6:]))
    if not df.empty:
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        for c in ["net_inflow", "main_net_inflow", "super_net_inflow"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df



def load_market_sentiment(conn) -> pd.DataFrame:
    q = """
    SELECT trade_date, index_code, daily_score, weekly_score
    FROM public.market_sentiment
    WHERE trade_date BETWEEN %s::date AND %s::date
    ORDER BY trade_date ASC
    """
    df = pd.read_sql(q, conn, params=(START_DATE[:4] + '-' + START_DATE[4:6] + '-' + START_DATE[6:], END_DATE[:4] + '-' + END_DATE[4:6] + '-' + END_DATE[6:]))
    if not df.empty:
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        for c in ["daily_score", "weekly_score"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df



def build_breadth(stock_df: pd.DataFrame) -> pd.DataFrame:
    df = stock_df.copy()
    df["ret"] = ((df["close"] / df["pre_close"]) - 1) * 100
    g = df.groupby("trade_date", as_index=False).agg(
        total_stocks=("ts_code", "count"),
        valid_prev=("pre_close", lambda s: int(s.notna().sum())),
        up_count=("ret", lambda s: int((s > 0).sum())),
        down_count=("ret", lambda s: int((s < 0).sum())),
        big_up_count=("ret", lambda s: int((s >= 3).sum())),
        big_down_count=("ret", lambda s: int((s <= -3).sum())),
        total_amount=("amount", "sum"),
        avg_ret=("ret", "mean"),
    )
    g["up_ratio"] = g["up_count"] / g["total_stocks"]
    g["adv_dec_ratio"] = g["up_count"] / g["down_count"].replace(0, pd.NA)
    g["big_up_ratio"] = g["big_up_count"] / g["total_stocks"]
    g["big_down_ratio"] = g["big_down_count"] / g["total_stocks"]
    g["amount_ma20"] = g["total_amount"].rolling(20, min_periods=5).mean()
    g["amount_ratio"] = g["total_amount"] / g["amount_ma20"]
    return g



def build_index_features(index_df: pd.DataFrame) -> pd.DataFrame:
    pivot_close = index_df.pivot(index="trade_date", columns="ts_code", values="close").sort_index()
    pivot_high = index_df.pivot(index="trade_date", columns="ts_code", values="high").sort_index()
    pivot_low = index_df.pivot(index="trade_date", columns="ts_code", values="low").sort_index()

    out = pd.DataFrame(index=pivot_close.index)
    out["sse_close"] = pivot_close["000001.SH"]
    out["hs300_close"] = pivot_close["000300.SH"]
    out["sse_ret_5"] = out["sse_close"].pct_change(5)
    out["sse_ret_20"] = out["sse_close"].pct_change(20)
    out["hs300_ret_5"] = out["hs300_close"].pct_change(5)
    out["hs300_ret_20"] = out["hs300_close"].pct_change(20)
    out["sse_ma20"] = out["sse_close"].rolling(20, min_periods=10).mean()
    out["hs300_ma20"] = out["hs300_close"].rolling(20, min_periods=10).mean()
    out["sse_ma60"] = out["sse_close"].rolling(60, min_periods=20).mean()
    out["hs300_ma60"] = out["hs300_close"].rolling(60, min_periods=20).mean()

    def tr(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
        prev = close.shift(1)
        a = (high - low).abs()
        b = (high - prev).abs()
        c = (low - prev).abs()
        return pd.concat([a, b, c], axis=1).max(axis=1)

    sse_tr = tr(pivot_high["000001.SH"], pivot_low["000001.SH"], pivot_close["000001.SH"])
    hs300_tr = tr(pivot_high["000300.SH"], pivot_low["000300.SH"], pivot_close["000300.SH"])
    out["sse_atr14_pct"] = sse_tr.rolling(14, min_periods=5).mean() / out["sse_close"]
    out["hs300_atr14_pct"] = hs300_tr.rolling(14, min_periods=5).mean() / out["hs300_close"]
    out = out.reset_index()
    return out



def build_moneyflow_daily(moneyflow_df: pd.DataFrame) -> pd.DataFrame:
    if moneyflow_df.empty:
        return pd.DataFrame(columns=["trade_date", "mf_net_inflow", "mf_main_inflow", "mf_super_inflow", "mf_source_available"])
    g = moneyflow_df.groupby("trade_date", as_index=False).agg(
        mf_net_inflow=("net_inflow", "sum"),
        mf_main_inflow=("main_net_inflow", "sum"),
        mf_super_inflow=("super_net_inflow", "sum"),
    )
    g["mf_ma5"] = g["mf_net_inflow"].rolling(5, min_periods=2).mean()
    g["mf_ma10"] = g["mf_net_inflow"].rolling(10, min_periods=2).mean()
    g["mf_source_available"] = True
    return g



def build_sentiment_daily(sentiment_df: pd.DataFrame, breadth_df: pd.DataFrame) -> pd.DataFrame:
    if sentiment_df.empty:
        base = breadth_df[["trade_date", "up_ratio", "big_up_ratio", "big_down_ratio", "adv_dec_ratio"]].copy()
        base["sent_daily_score"] = pd.NA
        base["sent_weekly_score"] = pd.NA
        base["sent_source_available"] = False
    else:
        g = sentiment_df.groupby("trade_date", as_index=False).agg(
            sent_daily_score=("daily_score", "mean"),
            sent_weekly_score=("weekly_score", "mean"),
        )
        g["sent_source_available"] = True
        base = breadth_df[["trade_date", "up_ratio", "big_up_ratio", "big_down_ratio", "adv_dec_ratio"]].merge(g, on="trade_date", how="left")
        base["sent_source_available"] = base["sent_source_available"].fillna(False)
    return base



def _num(value: Any, default: float = 0.0) -> float:
    if value is None or pd.isna(value):
        return float(default)
    return float(value)



def momentum_score(row: pd.Series) -> DimensionResult:
    ret5 = _num(row.get("ret5_avg"), 0)
    ret20 = _num(row.get("ret20_avg"), 0)
    above_ma20 = _num(row.get("above_ma20_ratio"), 0)
    above_ma60 = _num(row.get("above_ma60_ratio"), 0)
    score = (
        50
        + ret5 * 180
        + ret20 * 220
        + (above_ma20 - 0.5) * 35
        + (above_ma60 - 0.5) * 25
    )
    score = _clip(score)
    signal = "偏强" if score >= 60 else "偏弱" if score < 40 else "中性"
    return DimensionResult(round(score, 2), signal, {
        "ret5_avg": round(ret5, 4),
        "ret20_avg": round(ret20, 4),
        "above_ma20_ratio": round(above_ma20, 4),
        "above_ma60_ratio": round(above_ma60, 4),
    }, "stock_index_daily")



def flow_score(row: pd.Series) -> DimensionResult:
    if row.get("mf_source_available") is True:
        net = _num(row.get("mf_net_inflow"), 0)
        ma5 = _num(row.get("mf_ma5"), 0)
        ma10 = _num(row.get("mf_ma10"), 0)
        score = 50
        score += 25 if net > 0 else -25
        score += 15 if ma5 > 0 else -15
        score += 10 if ma10 > 0 else -10
        score = _clip(score)
        return DimensionResult(round(score, 2), "净流入" if score >= 60 else "净流出" if score < 40 else "中性", {
            "mf_net_inflow": round(net, 2),
            "mf_ma5": round(ma5, 2),
            "mf_ma10": round(ma10, 2),
        }, "moneyflow")

    amount_ratio = _num(row.get("amount_ratio"), 1)
    avg_ret = _num(row.get("avg_ret"), 0)
    up_ratio = _num(row.get("up_ratio"), 0.5)
    score = 50 + (amount_ratio - 1) * 25 + avg_ret * 2 + (up_ratio - 0.5) * 40
    score = _clip(score)
    return DimensionResult(round(score, 2), "放量支持" if score >= 60 else "缩量承压" if score < 40 else "中性", {
        "amount_ratio": round(amount_ratio, 4),
        "avg_ret": round(avg_ret, 4),
        "up_ratio": round(up_ratio, 4),
    }, "stock_daily(amount代理)")



def volatility_score(row: pd.Series) -> DimensionResult:
    atr_pct = _num(row.get("atr14_avg"), 0)
    ret5 = _num(row.get("ret5_avg"), 0)
    if atr_pct <= 0:
        score = 50
    else:
        score = 85 - atr_pct * 900
        if ret5 < 0:
            score -= abs(ret5) * 120
    score = _clip(score)
    signal = "波动可控" if score >= 60 else "波动偏大" if score < 40 else "中性"
    return DimensionResult(round(score, 2), signal, {
        "atr14_avg": round(atr_pct, 4),
        "ret5_avg": round(ret5, 4),
    }, "stock_index_daily")



def sentiment_score(row: pd.Series) -> DimensionResult:
    if row.get("sent_source_available") is True and pd.notna(row.get("sent_daily_score")):
        daily = _num(row.get("sent_daily_score"), 50)
        weekly = _num(row.get("sent_weekly_score"), daily)
        score = _clip(daily * 0.7 + weekly * 0.3)
        return DimensionResult(round(score, 2), "情绪偏暖" if score >= 60 else "情绪偏冷" if score < 40 else "中性", {
            "daily_score": round(daily, 2),
            "weekly_score": round(weekly, 2),
        }, "market_sentiment")

    up_ratio = _num(row.get("up_ratio"), 0.5)
    big_up_ratio = _num(row.get("big_up_ratio"), 0)
    big_down_ratio = _num(row.get("big_down_ratio"), 0)
    adv_dec_ratio = _num(row.get("adv_dec_ratio"), 1)
    score = 50 + (up_ratio - 0.5) * 60 + big_up_ratio * 120 - big_down_ratio * 120 + (adv_dec_ratio - 1) * 8
    score = _clip(score)
    return DimensionResult(round(score, 2), "赚钱效应偏强" if score >= 60 else "赚钱效应偏弱" if score < 40 else "中性", {
        "up_ratio": round(up_ratio, 4),
        "big_up_ratio": round(big_up_ratio, 4),
        "big_down_ratio": round(big_down_ratio, 4),
        "adv_dec_ratio": round(adv_dec_ratio, 4),
    }, "stock_daily(breadth代理)")



def prepare_dataset() -> pd.DataFrame:
    with get_conn() as conn:
        index_df = load_index_daily(conn)
        stock_df = load_stock_daily(conn)
        moneyflow_df = load_moneyflow(conn)
        sentiment_df = load_market_sentiment(conn)

    breadth_df = build_breadth(stock_df)
    idx_feat = build_index_features(index_df)
    mf_daily = build_moneyflow_daily(moneyflow_df)
    sent_daily = build_sentiment_daily(sentiment_df, breadth_df)

    df = idx_feat.merge(breadth_df, on="trade_date", how="left")
    df = df.merge(mf_daily, on="trade_date", how="left")
    df = df.merge(sent_daily[["trade_date", "sent_daily_score", "sent_weekly_score", "sent_source_available"]], on="trade_date", how="left")
    df["mf_source_available"] = df.get("mf_source_available", False).fillna(False).astype(bool)
    df["sent_source_available"] = df.get("sent_source_available", False).fillna(False).astype(bool)

    df["ret5_avg"] = (df["sse_ret_5"] + df["hs300_ret_5"]) / 2
    df["ret20_avg"] = (df["sse_ret_20"] + df["hs300_ret_20"]) / 2
    df["above_ma20_ratio"] = (
        (df["sse_close"] > df["sse_ma20"]).astype(float) +
        (df["hs300_close"] > df["hs300_ma20"]).astype(float)
    ) / 2
    df["above_ma60_ratio"] = (
        (df["sse_close"] > df["sse_ma60"]).astype(float) +
        (df["hs300_close"] > df["hs300_ma60"]).astype(float)
    ) / 2
    df["atr14_avg"] = (df["sse_atr14_pct"] + df["hs300_atr14_pct"]) / 2
    return df.sort_values("trade_date").reset_index(drop=True)


_DATASET_CACHE: Optional[pd.DataFrame] = None



def get_dataset() -> pd.DataFrame:
    global _DATASET_CACHE
    if _DATASET_CACHE is None:
        _DATASET_CACHE = prepare_dataset()
    return _DATASET_CACHE.copy()



def get_market_strength(trade_date: str | pd.Timestamp | None = None) -> Dict[str, Any]:
    df = get_dataset()
    if trade_date is None:
        row = df.iloc[-1]
    else:
        ts = pd.to_datetime(trade_date)
        hit = df[df["trade_date"] == ts]
        if hit.empty:
            raise ValueError(f"trade_date not found: {trade_date}")
        row = hit.iloc[-1]

    m = momentum_score(row)
    f = flow_score(row)
    v = volatility_score(row)
    s = sentiment_score(row)

    weights = {
        "价格动量": 0.35,
        "资金流向": 0.25,
        "波动率": 0.20,
        "市场情绪": 0.20,
    }
    total = (
        m.score * weights["价格动量"] +
        f.score * weights["资金流向"] +
        v.score * weights["波动率"] +
        s.score * weights["市场情绪"]
    )
    total = round(float(total), 2)

    return {
        "trade_date": pd.Timestamp(row["trade_date"]).strftime("%Y-%m-%d"),
        "score": total,
        "level": _label(total),
        "action": "允许开仓" if total >= 60 else "保守半仓" if total >= 40 else "强制空仓",
        "维度": {
            "价格动量": {"score": m.score, "signal": m.signal, "weight": weights["价格动量"], "source": m.source, **m.detail},
            "资金流向": {"score": f.score, "signal": f.signal, "weight": weights["资金流向"], "source": f.source, **f.detail},
            "波动率": {"score": v.score, "signal": v.signal, "weight": weights["波动率"], "source": v.source, **v.detail},
            "市场情绪": {"score": s.score, "signal": s.signal, "weight": weights["市场情绪"], "source": s.source, **s.detail},
        },
    }



def backtest_market_strength() -> pd.DataFrame:
    df = get_dataset()
    rows = []
    for d in df["trade_date"]:
        r = get_market_strength(d)
        rows.append({
            "trade_date": r["trade_date"],
            "score": r["score"],
            "level": r["level"],
            "action": r["action"],
            "price_momentum": r["维度"]["价格动量"]["score"],
            "money_flow": r["维度"]["资金流向"]["score"],
            "volatility": r["维度"]["波动率"]["score"],
            "sentiment": r["维度"]["市场情绪"]["score"],
        })
    out = pd.DataFrame(rows)
    out.to_csv(OUTPUT_DIR / "market_strength_daily_scores.csv", index=False)
    return out



def summarize_distribution(score_df: pd.DataFrame) -> pd.DataFrame:
    summary = score_df.groupby("level", as_index=False).agg(days=("trade_date", "count"))
    order = pd.CategoricalDtype(["强", "中", "弱", "极弱"], ordered=True)
    summary["level"] = summary["level"].astype(order)
    summary = summary.sort_values("level").reset_index(drop=True)
    summary["ratio"] = (summary["days"] / summary["days"].sum()).round(4)
    summary.to_csv(OUTPUT_DIR / "market_strength_distribution.csv", index=False)
    return summary


if __name__ == "__main__":
    current = get_market_strength()
    print(current)
    daily = backtest_market_strength()
    print(summarize_distribution(daily))
