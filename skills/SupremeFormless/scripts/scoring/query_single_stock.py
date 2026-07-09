#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单票查询接口。"""

from __future__ import annotations

import argparse
import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SKILLS_ROOT = PROJECT_ROOT.parent
WORKSPACE_ROOT = SKILLS_ROOT.parent
for _path in (WORKSPACE_ROOT, SKILLS_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url
from skills.SupremeFormless.data.akshare_client import default_client as akshare_client
from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
from skills.SupremeFormless.scoring.three_dimension.batch_scoring import quick_score as sf_quick_score
from skills.SupremeFormless.scoring.trending.trending_score import score_one_stock as sf_score_one_stock, TrendInput
from skills.SupremeFormless.scoring.pnl.pnl_score import (
    calc_pnl_score,
    get_conn as get_pnl_conn,
    put_conn as put_pnl_conn,
)
from skills.SupremeFormless.scoring.trending.trending_score import compute_trend_score

ensure_project_paths()

LOW_DATA_SCORE_THRESHOLD = 40.0
LOW_NEWS_SCORE_THRESHOLD = 40.0
STALE_NEWS_DAYS = 30
NEWS_LOOKBACK_DAYS = 180
NEWS_LIMIT = 60
PRICE_LOOKBACK_DAYS = 120
FUND_LOOKBACK_DAYS = 20


@dataclass
class MarketSnapshot:
    df: pd.DataFrame
    source: str
    trade_date: Any
    current_price: float | None


@dataclass
class FundFlowSnapshot:
    df: pd.DataFrame
    source: str
    trade_date: Any


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="查询单只股票三维评分、趋势、PnL 和新闻摘要")
    parser.add_argument("ts_code", help="股票代码，例如 300723.SZ")
    return parser.parse_args()


def normalize_ts_code(value: str) -> str:
    return value.strip().upper()


def get_db_conn() -> psycopg.Connection[Any]:
    return psycopg.connect(get_db_url(), row_factory=dict_row)


def is_missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except Exception:
        return False


def safe_float(value: Any, default: float | None = None) -> float | None:
    if is_missing(value):
        return default
    try:
        result = float(value)
    except Exception:
        return default
    if math.isnan(result) or math.isinf(result):
        return default
    return result


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def fmt_score(value: Any) -> str:
    number = safe_float(value)
    if number is None:
        return "无数据"
    return f"{number:.2f}"


def fmt_dt(value: Any, default: str = "无数据") -> str:
    if value is None:
        return default
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime().strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, str) and len(value) == 8 and value.isdigit():
        return f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return str(value)


def direction_from_score(score: float | None, momentum_5d: float | None = None, strength: float | None = None) -> str:
    if score is None:
        return "无数据"
    if momentum_5d is not None and strength is not None:
        if score >= 65 and (momentum_5d > 0 or strength > 0):
            return "上涨"
        if score <= 40 and (momentum_5d < 0 or strength < 0):
            return "下跌"
    if score >= 65:
        return "上涨"
    if score <= 40:
        return "下跌"
    return "震荡"


def split_ts_code(ts_code: str) -> tuple[str, str]:
    symbol, suffix = ts_code.split(".", 1)
    suffix = suffix.lower()
    market = "sh" if suffix == "sh" else "sz" if suffix == "sz" else suffix
    return symbol, market


def latest_stock_name(conn: psycopg.Connection[Any], ts_code: str) -> str:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT name
            FROM (
                SELECT name, 1 AS priority FROM public.stock_basic WHERE ts_code = %s
                UNION ALL
                SELECT name, 2 AS priority FROM public.portfolio_holding
                WHERE ts_code = %s AND COALESCE(status, 'active') = 'active'
                UNION ALL
                SELECT name, 3 AS priority FROM public.pool_recommend WHERE ts_code = %s AND active = TRUE
                UNION ALL
                SELECT name, 4 AS priority FROM public.pool_candidate WHERE ts_code = %s AND active = TRUE
            ) t
            WHERE name IS NOT NULL AND BTRIM(name) <> ''
            ORDER BY priority
            LIMIT 1
            """,
            (ts_code, ts_code, ts_code, ts_code),
        )
        row = cur.fetchone()
        return str(row["name"]) if row and row.get("name") else ts_code


def latest_symbol(conn: psycopg.Connection[Any], ts_code: str) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT symbol FROM public.stock_basic WHERE ts_code = %s LIMIT 1", (ts_code,))
        row = cur.fetchone()
        if row and row.get("symbol"):
            return str(row["symbol"])
    return ts_code.split(".", 1)[0]


def _normalize_price_df(df: pd.DataFrame) -> pd.DataFrame:
    frame = df.copy()
    if frame.empty:
        return frame
    frame["date"] = pd.to_datetime(frame["date"])
    for col in ["open", "high", "low", "close", "volume", "amount", "turnover_rate", "pct_change", "volume_ratio"]:
        if col in frame.columns:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame = frame.sort_values("date").tail(PRICE_LOOKBACK_DAYS).reset_index(drop=True)
    return frame


def fetch_price_data_from_akshare(ts_code: str) -> MarketSnapshot | None:
    try:
        rows = akshare_client.fetch_stock_daily(ts_code)
        raw_df = pd.DataFrame(rows)
        if raw_df.empty:
            return None
        frame = raw_df.rename(columns={"trade_date": "date", "vol": "volume", "pct_chg": "pct_change"})
        frame = _normalize_price_df(frame[[c for c in frame.columns if c in {"date", "open", "high", "low", "close", "volume", "amount", "turnover_rate", "pct_change"}]])
        if frame.empty:
            return None
        return MarketSnapshot(
            df=frame,
            source="akshare.stock_zh_a_hist",
            trade_date=frame.iloc[-1]["date"],
            current_price=safe_float(frame.iloc[-1]["close"]),
        )
    except Exception:
        return None


def fetch_price_data_from_tushare(ts_code: str) -> MarketSnapshot | None:
    try:
        end_date = datetime.now().strftime("%Y%m%d")
        start_date = (datetime.now() - timedelta(days=PRICE_LOOKBACK_DAYS * 2)).strftime("%Y%m%d")
        rows = call_tushare("daily", ts_code=ts_code, start_date=start_date, end_date=end_date)
        raw_df = pd.DataFrame(rows)
        if raw_df.empty:
            return None
        frame = raw_df.rename(
            columns={
                "trade_date": "date",
                "open": "open",
                "high": "high",
                "low": "low",
                "close": "close",
                "vol": "volume",
                "amount": "amount",
                "pct_chg": "pct_change",
            }
        )
        frame = _normalize_price_df(frame[[c for c in frame.columns if c in {"date", "open", "high", "low", "close", "volume", "amount", "pct_change"}]])
        if frame.empty:
            return None
        return MarketSnapshot(
            df=frame,
            source="tushare_mcp.daily",
            trade_date=frame.iloc[-1]["date"],
            current_price=safe_float(frame.iloc[-1]["close"]),
        )
    except Exception:
        return None


def fetch_price_data_from_db(conn: psycopg.Connection[Any], ts_code: str) -> MarketSnapshot:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                d.trade_date AS date,
                d.open,
                d.high,
                d.low,
                d.close,
                d.vol AS volume,
                d.amount,
                d.pct_chg AS pct_change,
                b.turnover_rate,
                b.volume_ratio
            FROM public.stock_daily d
            LEFT JOIN public.stock_daily_basic b
              ON b.ts_code = d.ts_code AND b.trade_date = d.trade_date
            WHERE d.ts_code = %s
            ORDER BY d.trade_date DESC
            LIMIT %s
            """,
            (ts_code, PRICE_LOOKBACK_DAYS),
        )
        rows = [dict(row) for row in cur.fetchall()]

    frame = pd.DataFrame(reversed(rows)) if rows else pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume", "amount", "pct_change", "turnover_rate", "volume_ratio"])
    frame = _normalize_price_df(frame)
    trade_date = frame.iloc[-1]["date"] if not frame.empty else None
    current_price = safe_float(frame.iloc[-1]["close"]) if not frame.empty else None
    return MarketSnapshot(df=frame, source="public.stock_daily", trade_date=trade_date, current_price=current_price)


def fetch_price_snapshot(conn: psycopg.Connection[Any], ts_code: str) -> MarketSnapshot:
    for loader in (fetch_price_data_from_tushare, fetch_price_data_from_akshare):
        snapshot = loader(ts_code)
        if snapshot is not None and not snapshot.df.empty:
            return snapshot
    return fetch_price_data_from_db(conn, ts_code)


def prepare_price_indicators(df: pd.DataFrame) -> pd.DataFrame:
    frame = _normalize_price_df(df)
    if frame.empty:
        return frame

    close = frame["close"].astype(float)
    volume = frame["volume"].astype(float) if "volume" in frame.columns else pd.Series([0.0] * len(frame))

    for window in (5, 10, 20, 60):
        frame[f"ma{window}"] = close.rolling(window=window, min_periods=1).mean()

    frame["ema12"] = close.ewm(span=12, adjust=False).mean()
    frame["ema26"] = close.ewm(span=26, adjust=False).mean()
    frame["dif"] = frame["ema12"] - frame["ema26"]
    frame["dea"] = frame["dif"].ewm(span=9, adjust=False).mean()
    frame["macd_hist"] = (frame["dif"] - frame["dea"]) * 2

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(window=14, min_periods=14).mean()
    avg_loss = loss.rolling(window=14, min_periods=14).mean()
    rs = avg_gain / avg_loss.replace(0, pd.NA)
    frame["rsi14"] = (100 - (100 / (1 + rs))).fillna(50.0)

    frame["vol_ma5"] = volume.rolling(window=5, min_periods=1).mean()
    frame["vol_ma20"] = volume.rolling(window=20, min_periods=1).mean()
    frame["volume_ratio_calc"] = volume / frame["vol_ma20"].replace(0, pd.NA)
    frame["volume_ratio_calc"] = frame["volume_ratio_calc"].fillna(1.0)

    for window in (5, 10, 20):
        frame[f"momentum_{window}d"] = close.pct_change(window) * 100
        frame[f"ma{window}_slope"] = frame[f"ma{window}"].pct_change() * 100

    return frame


def score_rsi(rsi: float | None) -> float:
    value = safe_float(rsi, 50.0) or 50.0
    if 55 <= value <= 70:
        return 85.0
    if 50 <= value < 55:
        return 75.0
    if 70 < value <= 80:
        return 70.0
    if 45 <= value < 50:
        return 60.0
    if 35 <= value < 45:
        return 45.0
    if 25 <= value < 35:
        return 50.0
    if value < 25:
        return 40.0
    return 35.0


def compute_technical_score(snapshot: MarketSnapshot) -> dict[str, Any]:
    frame = prepare_price_indicators(snapshot.df)
    if frame.empty:
        return {"score": 50.0, "trade_date": snapshot.trade_date, "source": snapshot.source, "details": {}}

    latest = frame.iloc[-1]
    prev = frame.iloc[-2] if len(frame) >= 2 else latest

    ma_score = 45.0
    if safe_float(latest.get("close"), 0.0) >= safe_float(latest.get("ma5"), 0.0):
        ma_score += 10
    if safe_float(latest.get("ma5"), 0.0) >= safe_float(latest.get("ma10"), 0.0):
        ma_score += 10
    else:
        ma_score -= 8
    if safe_float(latest.get("ma10"), 0.0) >= safe_float(latest.get("ma20"), 0.0):
        ma_score += 12
    else:
        ma_score -= 10
    if safe_float(latest.get("ma20"), 0.0) >= safe_float(latest.get("ma60"), 0.0):
        ma_score += 8
    if safe_float(latest.get("ma5_slope"), 0.0) > 0:
        ma_score += 8
    else:
        ma_score -= 6
    if safe_float(latest.get("ma10_slope"), 0.0) > 0:
        ma_score += 6
    else:
        ma_score -= 4
    ma_score = clamp(ma_score)

    macd_score = 50.0
    dif = safe_float(latest.get("dif"), 0.0) or 0.0
    dea = safe_float(latest.get("dea"), 0.0) or 0.0
    hist = safe_float(latest.get("macd_hist"), 0.0) or 0.0
    prev_hist = safe_float(prev.get("macd_hist"), 0.0) or 0.0
    if dif > dea:
        macd_score += 15
    else:
        macd_score -= 12
    if hist > 0:
        macd_score += 15
    else:
        macd_score -= 12
    if hist > prev_hist:
        macd_score += 10
    else:
        macd_score -= 8
    if dif > 0 and dea > 0:
        macd_score += 10
    elif dif < 0 and dea < 0:
        macd_score -= 10
    macd_score = clamp(macd_score)

    rsi_score = score_rsi(safe_float(latest.get("rsi14")))
    momentum_score = clamp(
        50.0
        + (safe_float(latest.get("momentum_5d"), 0.0) or 0.0) * 1.5
        + (safe_float(latest.get("momentum_10d"), 0.0) or 0.0) * 1.0
        + (safe_float(latest.get("momentum_20d"), 0.0) or 0.0) * 0.6
    )

    total_score = round(0.35 * ma_score + 0.30 * macd_score + 0.20 * rsi_score + 0.15 * momentum_score, 2)
    return {
        "score": total_score,
        "trade_date": snapshot.trade_date,
        "source": snapshot.source,
        "details": {
            "ma_score": round(ma_score, 2),
            "macd_score": round(macd_score, 2),
            "rsi_score": round(rsi_score, 2),
            "momentum_score": round(momentum_score, 2),
            "ma5": safe_float(latest.get("ma5")),
            "ma10": safe_float(latest.get("ma10")),
            "ma20": safe_float(latest.get("ma20")),
            "rsi14": safe_float(latest.get("rsi14")),
            "macd_hist": round(hist, 4),
        },
    }


def fetch_fund_flow_from_akshare(ts_code: str) -> FundFlowSnapshot | None:
    try:
        raw_df = pd.DataFrame(akshare_client.fetch_fund_flow(ts_code))
        if raw_df.empty:
            return None
        frame = raw_df.copy()
        frame["date"] = pd.to_datetime(frame["date"])
        for col in frame.columns:
            if col not in {"date", "data_source", "data_source_tier", "source_api"}:
                frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame = frame.sort_values("date").tail(FUND_LOOKBACK_DAYS).reset_index(drop=True)
        if frame.empty:
            return None
        return FundFlowSnapshot(df=frame, source="akshare.stock_individual_fund_flow", trade_date=frame.iloc[-1]["date"])
    except Exception:
        return None
    return None


def fetch_fund_flow_from_db(snapshot: MarketSnapshot) -> FundFlowSnapshot:
    frame = prepare_price_indicators(snapshot.df).copy()
    if frame.empty:
        return FundFlowSnapshot(df=pd.DataFrame(), source="price_volume_proxy", trade_date=None)
    if "turnover_rate" not in frame.columns:
        frame["turnover_rate"] = pd.NA
    if "volume_ratio" not in frame.columns:
        frame["volume_ratio"] = pd.NA
    frame["volume_ratio"] = frame["volume_ratio"].fillna(frame.get("volume_ratio_calc", 1.0))
    frame["main_net_pct"] = (frame.get("pct_change", 0.0).fillna(0.0) * 0.8) + ((frame.get("volume_ratio", 1.0).fillna(1.0) - 1.0) * 10.0)
    frame["main_net_amount"] = frame.get("amount", pd.Series([0.0] * len(frame))).fillna(0.0) * frame["main_net_pct"] / 100.0
    frame = frame[[c for c in ["date", "close", "pct_change", "turnover_rate", "volume_ratio", "main_net_pct", "main_net_amount"] if c in frame.columns]]
    frame = frame.sort_values("date").tail(FUND_LOOKBACK_DAYS).reset_index(drop=True)
    trade_date = frame.iloc[-1]["date"] if not frame.empty else None
    return FundFlowSnapshot(df=frame, source="price_volume_proxy", trade_date=trade_date)


def fetch_fund_flow_snapshot(ts_code: str, price_snapshot: MarketSnapshot) -> FundFlowSnapshot:
    snapshot = fetch_fund_flow_from_akshare(ts_code)
    if snapshot is not None and not snapshot.df.empty:
        return snapshot
    return fetch_fund_flow_from_db(price_snapshot)


def compute_fund_score(snapshot: FundFlowSnapshot) -> dict[str, Any]:
    frame = snapshot.df.tail(5).copy()
    if frame.empty:
        return {"score": 50.0, "trade_date": snapshot.trade_date, "source": snapshot.source, "details": {}}

    avg_main_pct = safe_float(frame["main_net_pct"].mean(), 0.0) or 0.0
    last_main_pct = safe_float(frame.iloc[-1].get("main_net_pct"), 0.0) or 0.0
    positive_days = int((frame["main_net_pct"].fillna(0.0) > 0).sum())
    avg_abs_move = safe_float(frame.get("pct_change", pd.Series(dtype=float)).abs().mean(), 0.0) or 0.0
    avg_turnover = safe_float(frame.get("turnover_rate", pd.Series(dtype=float)).fillna(0.0).mean(), 0.0) or 0.0
    avg_volume_ratio = safe_float(frame.get("volume_ratio", pd.Series(dtype=float)).fillna(1.0).mean(), 1.0) or 1.0

    flow_score = clamp(60.0 + avg_main_pct * 2.0 + last_main_pct * 1.0 + positive_days * 6.0)
    activity_score = clamp(45.0 + avg_abs_move * 6.0 + min(avg_turnover, 15.0) * 1.2 + (avg_volume_ratio - 1.0) * 12.0)
    total_score = round(0.75 * flow_score + 0.25 * activity_score, 2)

    return {
        "score": total_score,
        "trade_date": snapshot.trade_date,
        "source": snapshot.source,
        "details": {
            "flow_score": round(flow_score, 2),
            "activity_score": round(activity_score, 2),
            "avg_main_pct": round(avg_main_pct, 2),
            "last_main_pct": round(last_main_pct, 2),
            "positive_days": positive_days,
        },
    }


def fetch_news_rows(conn: psycopg.Connection[Any], ts_code: str, symbol: str) -> list[dict[str, Any]]:
    since_dt = datetime.now() - timedelta(days=NEWS_LOOKBACK_DAYS)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                title,
                source,
                COALESCE(l2_sentiment, sentiment, 'neutral') AS sentiment_label,
                COALESCE(l2_score, score)::float AS sentiment_score,
                COALESCE(pub_date, created_at, updated_at) AS effective_time,
                updated_at,
                content
            FROM public.news_data
            WHERE COALESCE(pub_date, created_at, updated_at) >= %s
              AND (
                    %s = ANY(COALESCE(stock_codes, ARRAY[]::text[]))
                 OR stock_codes::text LIKE %s
                 OR stocks::text LIKE %s
                 OR stocks::text LIKE %s
              )
            ORDER BY COALESCE(pub_date, created_at, updated_at) DESC, updated_at DESC NULLS LAST
            """,
            (
                since_dt,
                ts_code,
                f"%{ts_code}%",
                f"%{ts_code}%",
                f"%{symbol}%",
            ),
        )
        return [dict(row) for row in cur.fetchall()]


def sentiment_label_score(label: str | None) -> float:
    text = (label or "neutral").strip().lower()
    mapping = {
        "positive": 75.0,
        "bullish": 78.0,
        "optimistic": 72.0,
        "积极": 75.0,
        "利好": 78.0,
        "neutral": 50.0,
        "中性": 50.0,
        "negative": 25.0,
        "bearish": 22.0,
        "pessimistic": 28.0,
        "消极": 25.0,
        "利空": 22.0,
    }
    return mapping.get(text, 50.0)


def effective_news_time(row: dict[str, Any]) -> datetime | None:
    value = row.get("effective_time") or row.get("updated_at")
    if isinstance(value, datetime):
        return value
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    return None


def compute_news_metrics(news_rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not news_rows:
        return {
            "news_score": 50.0,
            "data_score": 30.0,
            "news_count": 0,
            "latest_time": None,
        }

    now = datetime.now()
    weighted_sum = 0.0
    total_weight = 0.0
    latest_time: datetime | None = None

    for row in news_rows:
        score = safe_float(row.get("sentiment_score"))
        if score is None:
            score = sentiment_label_score(str(row.get("sentiment_label") or "neutral"))
        ts_value = effective_news_time(row)
        if ts_value and (latest_time is None or ts_value > latest_time):
            latest_time = ts_value
        age_days = (now - ts_value).days if ts_value else NEWS_LOOKBACK_DAYS
        weight = max(0.35, 1.0 - age_days / NEWS_LOOKBACK_DAYS)
        weighted_sum += score * weight
        total_weight += weight

    news_score = round(weighted_sum / total_weight, 2) if total_weight else 50.0

    count = len(news_rows)
    if count >= 20:
        coverage_score = 90.0
    elif count >= 10:
        coverage_score = 80.0
    elif count >= 5:
        coverage_score = 68.0
    elif count >= 2:
        coverage_score = 55.0
    else:
        coverage_score = 45.0

    age_days = (now - latest_time).days if latest_time else NEWS_LOOKBACK_DAYS
    if age_days <= 1:
        freshness_score = 90.0
    elif age_days <= 3:
        freshness_score = 82.0
    elif age_days <= 7:
        freshness_score = 72.0
    elif age_days <= 30:
        freshness_score = 55.0
    elif age_days <= 90:
        freshness_score = 40.0
    else:
        freshness_score = 30.0

    data_score = round(clamp(0.55 * coverage_score + 0.45 * freshness_score), 2)
    return {
        "news_score": news_score,
        "data_score": data_score,
        "news_count": count,
        "latest_time": latest_time,
    }


def compute_realtime_three_dimension_score(
    price_snapshot: MarketSnapshot,
    fund_snapshot: FundFlowSnapshot,
    news_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    tech_info = compute_technical_score(price_snapshot)
    fund_info = compute_fund_score(fund_snapshot)
    news_metrics = compute_news_metrics(news_rows)

    tech_score = safe_float(tech_info.get("score"), 50.0) or 50.0
    fund_score = safe_float(fund_info.get("score"), 50.0) or 50.0
    data_score = safe_float(news_metrics.get("data_score"), 30.0) or 30.0
    news_score = safe_float(news_metrics.get("news_score"), 50.0) or 50.0

    total_score = round(
        clamp(tech_score * 0.45 + fund_score * 0.25 + data_score * 0.10 + news_score * 0.20, 0.0, 100.0),
        2,
    )
    score_time = news_metrics.get("latest_time") or price_snapshot.trade_date

    return {
        "tech_score": round(tech_score, 2),
        "fund_score": round(fund_score, 2),
        "data_score": round(data_score, 2),
        "news_score": round(news_score, 2),
        "total_score": total_score,
        "trade_date": price_snapshot.trade_date,
        "created_at": score_time,
        "updated_at": score_time,
        "source": "实时计算",
        "price_source": price_snapshot.source,
        "fund_source": fund_snapshot.source,
        "news_source": "public.news_data",
        "news_count": news_metrics.get("news_count", 0),
        "details": {
            "tech": tech_info.get("details", {}),
            "fund": fund_info.get("details", {}),
            "news": news_metrics,
        },
    }


def compute_realtime_trend_info(snapshot: MarketSnapshot) -> dict[str, Any]:
    frame = prepare_price_indicators(snapshot.df)
    closes = [float(v) for v in frame.get("close", pd.Series(dtype=float)).tolist() if not is_missing(v)]
    if len(closes) < 6:
        return {
            "score": None,
            "direction": "无数据",
            "trade_date": snapshot.trade_date,
            "source": snapshot.source,
            "details": {},
        }

    base_score, details = compute_trend_score(closes[-60:])
    latest = frame.iloc[-1]
    prev = frame.iloc[-2] if len(frame) >= 2 else latest

    bonus = 0.0
    ma5 = safe_float(latest.get("ma5"), 0.0) or 0.0
    ma10 = safe_float(latest.get("ma10"), 0.0) or 0.0
    ma20 = safe_float(latest.get("ma20"), 0.0) or 0.0
    if ma5 > ma10 > ma20:
        bonus += 8.0
    elif ma5 > ma10:
        bonus += 4.0
    elif ma5 < ma10 < ma20:
        bonus -= 8.0

    ma5_slope = safe_float(latest.get("ma5_slope"), 0.0) or 0.0
    ma10_slope = safe_float(latest.get("ma10_slope"), 0.0) or 0.0
    if ma5_slope > 0 and ma10_slope > 0:
        bonus += 6.0
    elif ma5_slope < 0 and ma10_slope < 0:
        bonus -= 6.0

    hist = safe_float(latest.get("macd_hist"), 0.0) or 0.0
    prev_hist = safe_float(prev.get("macd_hist"), 0.0) or 0.0
    if hist > 0 and hist > prev_hist:
        bonus += 4.0
    elif hist < 0 and hist < prev_hist:
        bonus -= 4.0

    score = round(clamp(float(base_score) + bonus), 2)
    return {
        "score": score,
        "direction": direction_from_score(score, details.get("momentum_5d"), details.get("trend_strength")),
        "trade_date": snapshot.trade_date,
        "source": snapshot.source,
        "details": {
            **details,
            "ma5": safe_float(latest.get("ma5")),
            "ma10": safe_float(latest.get("ma10")),
            "ma20": safe_float(latest.get("ma20")),
        },
    }


def fetch_latest_trade_date_for_pnl(conn: Any, ts_code: str) -> str | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT MAX(trade_date)
            FROM public.stock_daily
            WHERE ts_code = %s
            """,
            (ts_code,),
        )
        row = cur.fetchone()
        return str(row[0]) if row and row[0] else None


def fetch_pnl_info(
    conn: psycopg.Connection[Any],
    ts_code: str,
    current_price: float | None,
    trade_date: Any,
) -> dict[str, Any]:
    # 单票查询与批量调池统一走独立 PnL 评分最终口径。
    pnl_conn = get_pnl_conn()
    try:
        effective_trade_date = str(trade_date).replace("-", "")[:8] if trade_date else None
        if not effective_trade_date:
            effective_trade_date = fetch_latest_trade_date_for_pnl(pnl_conn, ts_code)
        if not effective_trade_date:
            return {"score": None, "label": "无数据", "trade_date": None, "source": "sf.pnl_score.calc_pnl_score", "holding": False}

        score, level, detail = calc_pnl_score(ts_code, trade_date=effective_trade_date, conn=pnl_conn)
        if score is None:
            return {
                "score": None,
                "label": "无数据",
                "trade_date": effective_trade_date,
                "source": "sf.pnl_score.calc_pnl_score",
                "holding": False,
                "detail": detail,
            }
        return {
            "score": float(score),
            "label": level or "无数据",
            "trade_date": detail.get("trade_date") or effective_trade_date,
            "source": "sf.pnl_score.calc_pnl_score",
            "holding": False,
            "detail": detail,
        }
    finally:
        put_pnl_conn(pnl_conn)


def build_advice(total_score: float | None, trend_score: float | None, trend_direction: str, pnl_score: float | None, pnl_label: str) -> tuple[str, str]:
    if total_score is None:
        base = "关注"
    elif total_score >= 70:
        base = "持有"
    elif total_score >= 55:
        base = "关注"
    else:
        base = "谨慎"

    trend_up = trend_direction == "上涨" or (trend_score is not None and trend_score >= 65)
    trend_down = trend_direction == "下跌" or (trend_score is not None and trend_score <= 40)
    pnl_positive = pnl_label == "positive" or (pnl_score is not None and pnl_score >= 70)
    pnl_negative = pnl_label == "negative" or (pnl_score is not None and pnl_score < 30)

    if total_score is None:
        if trend_up and pnl_positive:
            detail = "三维评分暂缺，但趋势与PnL偏强，可列入重点观察。"
        elif trend_down or pnl_negative:
            detail = "三维评分暂缺，且短线或PnL偏弱，建议谨慎观察。"
        else:
            detail = "三维评分暂缺，建议等待更多数据后再判断。"
        return base, detail

    if base == "持有":
        if trend_down or pnl_negative:
            detail = "综合分较高，但短线信号转弱，宜持有为主，避免追高。"
        elif trend_up and pnl_positive:
            detail = "综合分、趋势和PnL共振偏强，持有为主，可继续跟踪上行延续。"
        else:
            detail = "综合分较高，先按持有处理，等待趋势进一步确认。"
        return base, detail

    if base == "关注":
        if trend_up and pnl_positive:
            detail = "综合分中等，但短线改善明显，建议持续关注，等待转强确认。"
        elif trend_down or pnl_negative:
            detail = "综合分中等且短线偏弱，先观察，暂不激进。"
        else:
            detail = "综合分中等，维持关注，等待更多催化。"
        return base, detail

    if trend_up and not pnl_negative:
        detail = "综合分偏低，虽有短线修复迹象，仍以谨慎观察为主。"
    else:
        detail = "综合分偏低，建议谨慎，控制仓位或等待更清晰信号。"
    return base, detail


def build_risks(score_info: dict[str, Any], pnl_info: dict[str, Any], news_rows: list[dict[str, Any]]) -> list[str]:
    risks: list[str] = []
    data_score = score_info.get("data_score")
    news_score = score_info.get("news_score")
    pnl_label = pnl_info.get("label")
    pnl_score = pnl_info.get("score")

    if data_score is not None and float(data_score) < LOW_DATA_SCORE_THRESHOLD:
        risks.append("数据覆盖不足，评分置信度低")
    if news_score is not None and float(news_score) < LOW_NEWS_SCORE_THRESHOLD:
        risks.append("市场情绪偏弱")
    if pnl_label == "negative" or (pnl_score is not None and float(pnl_score) < 30):
        risks.append("近期盈亏承压，注意止损")

    if not news_rows:
        risks.append("新闻覆盖较少，数据可能偏旧")
    else:
        latest_news_time = effective_news_time(news_rows[0])
        if latest_news_time and latest_news_time < datetime.now() - timedelta(days=STALE_NEWS_DAYS):
            risks.append("新闻更新不够新，需结合盘中信息")

    return risks


def render_three_dimension_section(score_info: dict[str, Any]) -> str:
    lines = ["## 1. 三维评分（实时计算）", ""]
    lines.append("| 指标 | 数值 |")
    lines.append("|---|---:|")
    lines.append(f"| 技术分 | {fmt_score(score_info.get('tech_score'))} |")
    lines.append(f"| 资金分 | {fmt_score(score_info.get('fund_score'))} |")
    lines.append(f"| 数据分 | {fmt_score(score_info.get('data_score'))} |")
    lines.append(f"| 消息分 | {fmt_score(score_info.get('news_score'))} |")
    lines.append(f"| 总分 | {fmt_score(score_info.get('total_score'))} |")
    score_time = score_info.get("trade_date") or score_info.get("updated_at") or score_info.get("created_at")
    lines.append(f"| 评分时间 | {fmt_dt(score_time)} |")
    lines.append("")
    src = score_info.get('source', '')
    if 'quick_score' in src or 'batch_scoring' in src:
        lines.append("- 数据来源: `sf.scoring.quick_score`")
    else:
        lines.append(f"- 数据来源: 价格=`{score_info.get('price_source', '无数据')}`，资金=`{score_info.get('fund_source', '无数据')}`，新闻=`{score_info.get('news_source', '无数据')}`")
    lines.append("")
    return "\n".join(lines)


def render_trend_section(trend_info: dict[str, Any]) -> str:
    details = trend_info.get("details", {}) or {}
    lines = ["## 2. 趋势评分（短线）", ""]
    lines.append(f"- 趋势分: **{fmt_score(trend_info.get('score'))}**")
    lines.append(f"- 趋势方向: **{trend_info.get('direction', '无数据')}**")
    lines.append(f"- 评分时间: {fmt_dt(trend_info.get('trade_date'))}")
    lines.append(f"- 数据来源: `{trend_info.get('source', '无数据')}`")
    if details:
        lines.append(
            f"- 动量(5/10/20日): {fmt_score(details.get('momentum_5d'))}% / {fmt_score(details.get('momentum_10d'))}% / {fmt_score(details.get('momentum_20d'))}%"
        )
    lines.append("")
    return "\n".join(lines)


def render_pnl_section(pnl_info: dict[str, Any]) -> str:
    lines = ["## 3. 盈亏评分", ""]
    lines.append(f"- PnL Score: **{fmt_score(pnl_info.get('score'))}**")
    lines.append(f"- Label: **{pnl_info.get('label', '无数据')}**")
    lines.append(f"- 评分时间: {fmt_dt(pnl_info.get('trade_date'))}")
    lines.append(f"- 数据来源: `{pnl_info.get('source', '无数据')}`")
    lines.append("")
    return "\n".join(lines)


def render_news_section(news_rows: list[dict[str, Any]]) -> str:
    lines = ["## 4. 近6个月新闻汇总", ""]
    if not news_rows:
        lines.append("- 无数据")
        lines.append("")
        return "\n".join(lines)

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in news_rows[:NEWS_LIMIT]:
        effective_time = effective_news_time(row)
        month_key = effective_time.strftime("%Y-%m") if effective_time else "未知月份"
        grouped[month_key].append(row)

    for month_key in sorted(grouped.keys(), reverse=True):
        lines.append(f"### {month_key}")
        for item in grouped[month_key]:
            title = (item.get("title") or "无标题").strip()
            sentiment = item.get("sentiment_label") or "neutral"
            effective_time = effective_news_time(item)
            time_str = effective_time.strftime("%Y-%m-%d") if effective_time else "无时间"
            lines.append(f"- [{sentiment}] {title}（{time_str}）")
        lines.append("")
    return "\n".join(lines)


def render_advice_section(base_advice: str, detail_advice: str) -> str:
    lines = ["## 5. 操作建议", ""]
    lines.append(f"- 基础建议: **{base_advice}**")
    lines.append(f"- 操作方向: {detail_advice}")
    lines.append("")
    return "\n".join(lines)


def render_risk_section(risks: list[str]) -> str:
    lines = ["## 6. 风险提示", ""]
    if not risks:
        lines.append("- 暂无明显风险提示")
        lines.append("")
        return "\n".join(lines)
    for item in risks:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)



def _fetch_total_score_baseline() -> tuple[float | None, float | None]:
    """读取最近一次批量评分（stock_score 最新交易日）的 total_score 均值/标准差。

    单股查询只有 1 个样本，无法做横截面归一化；用最近批量入库的全市场基准做 z-score
    拉伸，使单股 total 与批量入库的拉伸后 total 语义一致。返回 (mean, std)，
    查不到（空表/无数据）则返回 (None, None)，调用方退回不拉伸。
    """
    try:
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH latest AS (
                        SELECT trade_date
                        FROM stock_score
                        WHERE trade_date IS NOT NULL
                        ORDER BY trade_date DESC
                        LIMIT 1
                    )
                    SELECT AVG(total_score)::float AS mean_score,
                           STDDEV(total_score)::float AS std_score
                    FROM stock_score
                    WHERE trade_date = (SELECT trade_date FROM latest)
                    """
                )
                row = cur.fetchone()
    except Exception:
        return None, None
    if not row:
        return None, None
    mean = row.get("mean_score") if isinstance(row, dict) else None
    std = row.get("std_score") if isinstance(row, dict) else None
    if mean is None or std is None or std < 1e-6:
        return None, None
    return float(mean), float(std)


def _stretch_single_total(raw_score: float, mean: float, std: float) -> float:
    """单值 z-score 拉伸到 [0,100]，与 batch_scoring.stretch_total_scores 同公式。"""
    z = max(-3.0, min(3.0, (raw_score - mean) / std))
    return round(z / 3.0 * 40.0 + 50.0, 2)


def _sf_three_dimension_score(ts_code: str, name: str, price_snapshot, fund_snapshot, news_rows) -> dict:
    """三维评分：单票查询与批量评分使用同一个历史库口径。"""
    results = sf_quick_score([ts_code], workers=1, save_db=False, use_realtime=False)
    if not results:
        raise RuntimeError(f"三维评分失败: {ts_code} 无评分结果")
    sr = results[0]
    if getattr(sr, 'error', None):
        raise RuntimeError(f"三维评分失败: {ts_code} {sr.error}")
    # 单股无横截面样本，用最近批量入库基准拉伸 total，与批量语义对齐
    total_score = sr.total_score
    total_stretched = False
    baseline_mean, baseline_std = _fetch_total_score_baseline()
    if baseline_mean is not None and baseline_std is not None:
        total_score = _stretch_single_total(sr.total_score, baseline_mean, baseline_std)
        total_stretched = True
    return {
        "ts_code": ts_code,
        "name": name or getattr(sr, 'name', ts_code),
        "tech_score": sr.tech_score,
        "news_score": sr.news_score,
        "data_score": getattr(sr, 'data_score', 50.0),
        "fund_score": sr.fund_score,
        "total_score": total_score,
        "raw_total_score": sr.total_score,
        "total_score_stretched": total_stretched,
        "trade_date": getattr(sr, 'scored_at', None),
        "source": "sf.scoring.batch_scoring.quick_score",
        "used_realtime_quote": getattr(sr, 'used_realtime_quote', False),
        "realtime_quote_time": getattr(sr, 'realtime_quote_time', None),
        "realtime_dimensions": getattr(sr, 'realtime_dimensions', None),
        "historical_dimensions": getattr(sr, 'historical_dimensions', None),
    }

def _sf_trend_info(ts_code: str, name: str, snapshot) -> dict:
    """趋势评分：优先用sf.score_one_stock，fallback到compute_realtime_trend_info"""
    try:
        if not (hasattr(snapshot, 'df') and not snapshot.df.empty):
            raise ValueError("no df")
        closes: list[float] = snapshot.df["close"].astype(float).tolist()
        if len(closes) < 6:
            raise ValueError("not enough data")
        closes = closes[-60:]
        trend_input = TrendInput(ts_code=ts_code, name=name, closes=closes)
        result = sf_score_one_stock(trend_input)
        direction = "上涨" if result.score >= 60 else "震荡" if result.score >= 40 else "下跌"
        return {
            "score": result.score,
            "direction": direction,
            "trade_date": getattr(snapshot, 'trade_date', None),
            "source": "sf.trending.trending_score.score_one_stock",
            "details": {
                "momentum_5d": getattr(result, 'momentum_5d', None),
                "momentum_10d": getattr(result, 'momentum_10d', None),
                "momentum_20d": getattr(result, 'momentum_20d', None),
                "trend_strength": getattr(result, 'trend_strength', None),
            },
        }
    except Exception:
        pass
    return compute_realtime_trend_info(snapshot)

def build_report(ts_code: str) -> str:
    with get_db_conn() as conn:
        name = latest_stock_name(conn, ts_code)
        symbol = latest_symbol(conn, ts_code)
        price_snapshot = fetch_price_snapshot(conn, ts_code)
        fund_snapshot = fetch_fund_flow_snapshot(ts_code, price_snapshot)
        news_rows = fetch_news_rows(conn, ts_code, symbol)
        score_info = _sf_three_dimension_score(ts_code, name, price_snapshot, fund_snapshot, news_rows)
        trend_info = _sf_trend_info(ts_code, name, price_snapshot)
        pnl_info = fetch_pnl_info(conn, ts_code, price_snapshot.current_price, price_snapshot.trade_date)

    base_advice, detail_advice = build_advice(
        score_info.get("total_score"),
        trend_info.get("score"),
        trend_info.get("direction", "无数据"),
        pnl_info.get("score"),
        str(pnl_info.get("label") or "无数据"),
    )
    risks = build_risks(score_info, pnl_info, news_rows)

    parts = [
        f"# 单票查询报告：{name}（{ts_code}）",
        "",
        f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        render_three_dimension_section(score_info),
        render_trend_section(trend_info),
        render_pnl_section(pnl_info),
        render_news_section(news_rows),
        render_advice_section(base_advice, detail_advice),
        render_risk_section(risks),
    ]
    return "\n".join(parts).strip() + "\n"


def main() -> int:
    args = parse_args()
    ts_code = normalize_ts_code(args.ts_code)
    print(build_report(ts_code))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
