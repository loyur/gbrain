"""
PnL Factor 评分模块 (v0.1)
=========================
公式框架（白起研究）：
  trend_score   = 0.35*ma_bull + 0.25*z(close/MA20) + 0.25*z(macd_hist) + 0.15*z(ret10)
  crowding_pen  = 0.6*z(volume_ratio) + 0.4*z(turnover_rate)
  market_pen    = 0.6*z(csi300_pct_chg) + 0.4*z(cyb_pct_chg)
  quality_bonus = 0.7*z(tech_score) + 0.3*z(total_score)

  raw = 1.2*trend_score - 0.8*crowding_pen - 0.6*market_pen + 0.5*quality_bonus
  pnl_score = clip(100 * sigmoid(raw), 0, 100)

标签: negative(0-30) / neutral(30-70) / positive(70-100)

DB: (from skills.SupremeFormless.core.settings.get_db_url)
"""

from __future__ import annotations
import numpy as np
import psycopg2
from psycopg2 import pool
from typing import Optional
import json as _json

from skills.SupremeFormless.core.settings import get_db_url

# ------------------------------------------------------------------
# DB pool
# ------------------------------------------------------------------
_POOL: Optional[psycopg2.pool.ThreadedConnectionPool] = None

def _get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    global _POOL
    if _POOL is None:
        _POOL = psycopg2.pool.ThreadedConnectionPool(
            minconn=1, maxconn=8, dsn=get_db_url(),
        )
    return _POOL

def get_conn():
    return _get_pool().getconn()

def put_conn(conn):
    _get_pool().putconn(conn)

# ------------------------------------------------------------------
# Math helpers
# ------------------------------------------------------------------

def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + np.exp(-max(x, -700)))  # guard against overflow

def _clip(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))

def _z(val: float, avg: float, std: float) -> float:
    if std is None or std == 0:
        return 0.0
    return (val - avg) / std

def _ema(prices: list, period: int) -> float:
    """Exponential moving average (newest price first in list)."""
    if not prices:
        return 0.0
    k = 2.0 / (period + 1)
    ema = float(prices[0])
    for p in prices[1:]:
        ema = float(p) * k + ema * (1 - k)
    return ema

# ------------------------------------------------------------------
# Universe stats (for z-score normalization)
# ------------------------------------------------------------------

def _fetch_universe_stats(
    conn: psycopg2.extensions.connection,
    prev_date: str,
) -> dict:
    """Fetch cross-sectional stats for z-score normalization."""
    try:
        with conn.cursor() as cur:
            cur.execute("""
                WITH vr_calc AS (
                    SELECT CASE WHEN prev_vol > 0 THEN vol / prev_vol ELSE 1.0 END AS vr
                    FROM (
                        SELECT d.vol,
                               LAG(d.vol, 1) OVER (PARTITION BY d.ts_code ORDER BY d.trade_date) AS prev_vol
                        FROM public.stock_daily d
                        WHERE d.trade_date = %s
                    ) t WHERE prev_vol > 0
                ),
                score_calc AS (
                    SELECT tech_score, total_score
                    FROM public.stock_score
                    WHERE trade_date::text <= %s
                )
                SELECT
                    (SELECT AVG(vr)      FROM vr_calc)      AS avg_vr,
                    (SELECT STDDEV(vr)  FROM vr_calc)      AS std_vr,
                    (SELECT AVG(tech_score)  FROM score_calc) AS avg_ts,
                    (SELECT STDDEV(tech_score) FROM score_calc) AS std_ts,
                    (SELECT AVG(total_score)  FROM score_calc) AS avg_tos,
                    (SELECT STDDEV(total_score) FROM score_calc) AS std_tos
            """, (prev_date, prev_date))
            row = cur.fetchone()
            if row:
                return {
                    "avg_vr":  float(row[0]) if row[0] is not None else 1.0,
                    "std_vr":  float(row[1]) if row[1] is not None else 1.0,
                    "avg_ts":  float(row[2]) if row[2] is not None else 50.0,
                    "std_ts":  float(row[3]) if row[3] is not None else 10.0,
                    "avg_tos": float(row[4]) if row[4] is not None else 50.0,
                    "std_tos": float(row[5]) if row[5] is not None else 10.0,
                }
    except Exception:
        pass
    return {
        "avg_vr": 1.0, "std_vr": 1.0,
        "avg_ts": 50.0, "std_ts": 10.0,
        "avg_tos": 50.0, "std_tos": 10.0,
    }

# ------------------------------------------------------------------
# Main computation
# ------------------------------------------------------------------

def compute_pnl_factor(
    conn: psycopg2.extensions.connection,
    ts_code: str,
    trade_date: str,          # format: YYYYMMDD
) -> dict:
    """
    计算单只股票在指定日期的 PnL Factor 评分。
    Returns dict: {ts_code, trade_date, pnl_score, label, components}
    """
    # T-1 日（避免 lookahead）
    with conn.cursor() as cur:
        cur.execute("""
            SELECT trade_date FROM public.stock_daily
            WHERE ts_code = %s AND trade_date < %s
            ORDER BY trade_date DESC LIMIT 1
        """, (ts_code, trade_date))
        row = cur.fetchone()
        if row is None:
            return _default(ts_code, trade_date, "no_history")
        prev_date = row[0]

    # 特征采集
    try:
        with conn.cursor() as cur:
            # MA20
            cur.execute("""
                SELECT AVG(close) FROM (
                    SELECT close FROM public.stock_daily
                    WHERE ts_code = %s AND trade_date <= %s
                    ORDER BY trade_date DESC LIMIT 20
                ) t
            """, (ts_code, prev_date))
            ma20 = float(cur.fetchone()[0] or 0.0)

            # T-1 and T-11 close
            cur.execute("""
                SELECT close FROM public.stock_daily
                WHERE ts_code = %s AND trade_date <= %s
                ORDER BY trade_date DESC LIMIT 11
            """, (ts_code, prev_date))
            rows = list(cur.fetchall())
            close_T1 = float(rows[0][0]) if len(rows) > 0 else 0.0
            if len(rows) > 10:
                close_T11 = float(rows[10][0])
                ret10 = (close_T1 - close_T11) / close_T11 if close_T11 and close_T11 != 0 else 0.0
            else:
                close_T11 = close_T1
                ret10 = 0.0

            # MA bull
            ma_bull = 1.0 if close_T1 > ma20 else 0.0

            # MACD (EMA12 - EMA26)
            cur.execute("""
                SELECT close FROM public.stock_daily
                WHERE ts_code = %s AND trade_date <= %s
                ORDER BY trade_date DESC LIMIT 30
            """, (ts_code, prev_date))
            prices = [float(r[0]) for r in cur.fetchall()]
            if len(prices) >= 26:
                ema12 = _ema(prices, 12)
                ema26 = _ema(prices, 26)
                macd_hist = ema12 - ema26
            else:
                macd_hist = 0.0

            # Basic
            cur.execute("""
                SELECT turnover_rate, volume_ratio
                FROM public.stock_daily_basic
                WHERE ts_code = %s AND trade_date = %s
            """, (ts_code, prev_date))
            row = cur.fetchone()
            turnover_rate = float(row[0]) if row and row[0] is not None else 0.0
            volume_ratio  = float(row[1]) if row and row[1] is not None else 1.0

            # Scores
            cur.execute("""
                SELECT tech_score, total_score
                FROM public.stock_score
                WHERE ts_code = %s AND trade_date::text <= %s
                ORDER BY trade_date DESC LIMIT 1
            """, (ts_code, prev_date))
            row = cur.fetchone()
            tech_score  = float(row[0]) if row and row[0] is not None else 50.0
            total_score = float(row[1]) if row and row[1] is not None else 50.0

            # Index
            cur.execute("""
                SELECT pct_chg FROM public.stock_index_daily
                WHERE ts_code = '000300.SH' AND trade_date = %s
            """, (prev_date,))
            row = cur.fetchone()
            csi300_pct = float(row[0]) if row and row[0] is not None else 0.0

            cur.execute("""
                SELECT pct_chg FROM public.stock_index_daily
                WHERE ts_code = '399006.SZ' AND trade_date = %s
            """, (prev_date,))
            row = cur.fetchone()
            cyb_pct = float(row[0]) if row and row[0] is not None else 0.0

    except Exception as e:
        return _default(ts_code, prev_date, str(e))

    # Z-score normalization using universe stats
    stats = _fetch_universe_stats(conn, prev_date)

    z_vr    = _z(volume_ratio,  stats["avg_vr"],  stats["std_vr"])
    z_tr    = _z(turnover_rate, 0.0, 5.0)
    z_ts    = _z(tech_score,    stats["avg_ts"],  stats["std_ts"])
    z_tos   = _z(total_score,   stats["avg_tos"], stats["std_tos"])
    z_csi   = _z(csi300_pct,    0.0, 1.0)
    z_cyb   = _z(cyb_pct,       0.0, 1.5)
    z_ret10 = _z(ret10,         0.0, 0.05)

    # close/MA20 ratio
    close_ma20_ratio = close_T1 / ma20 if ma20 and ma20 != 0 else 1.0
    z_close_ma20 = _z(close_ma20_ratio, 1.0, 0.1)

    # MACD hist z
    macd_hist_z = _z(macd_hist, 0.0, max(abs(macd_hist) * 2, 0.01))

    # MA bull z
    ma_bull_z = _z(float(ma_bull), 0.5, 0.5)

    # Formula
    trend_score      = 0.35 * ma_bull_z + 0.25 * z_close_ma20 + \
                       0.25 * macd_hist_z + 0.15 * z_ret10
    crowding_penalty  = 0.6 * z_vr + 0.4 * z_tr
    market_penalty   = 0.6 * z_csi + 0.4 * z_cyb
    quality_bonus    = 0.7 * z_ts + 0.3 * z_tos

    raw = 1.2 * trend_score - 0.8 * crowding_penalty - \
          0.6 * market_penalty + 0.5 * quality_bonus
    pnl_score = _clip(100.0 * _sigmoid(raw), 0.0, 100.0)

    if pnl_score < 30:
        label = "negative"
    elif pnl_score < 70:
        label = "neutral"
    else:
        label = "positive"

    return {
        "ts_code":   ts_code,
        "trade_date": str(trade_date),
        "pnl_score": round(float(pnl_score), 1),
        "label":     label,
        "components": {
            "trend_score":      round(float(trend_score), 3),
            "crowding_penalty": round(float(crowding_penalty), 3),
            "market_penalty":   round(float(market_penalty), 3),
            "quality_bonus":    round(float(quality_bonus), 3),
            "raw":              round(float(raw), 3),
        },
    }


def _default(ts_code: str, trade_date: str, reason: str) -> dict:
    return {
        "ts_code":   ts_code,
        "trade_date": str(trade_date),
        "pnl_score": 50.0,
        "label":     "neutral",
        "components": {
            "trend_score": 0.0, "crowding_penalty": 0.0,
            "market_penalty": 0.0, "quality_bonus": 0.0, "raw": 0.0,
        },
        "_error": reason,
    }


def fetch_pnl_factor_from_db(
    conn: psycopg2.extensions.connection,
    ts_code: str,
    trade_date: Optional[str] = None,
) -> Optional[dict]:
    """
    从 stock_pnl_factor_daily 表读取已有评分。
    trade_date 为 None 时取最近一条。
    """
    try:
        with conn.cursor() as cur:
            if trade_date is None:
                cur.execute("""
                    SELECT trade_date, pnl_score, label, components
                    FROM public.stock_pnl_factor_daily
                    WHERE ts_code = %s
                    ORDER BY trade_date DESC LIMIT 1
                """, (ts_code,))
            else:
                cur.execute("""
                    SELECT trade_date, pnl_score, label, components
                    FROM public.stock_pnl_factor_daily
                    WHERE ts_code = %s AND trade_date = %s
                """, (ts_code, trade_date))
            row = cur.fetchone()
            if row:
                comp = _json.loads(row[3]) if row[3] else {}
                return {
                    "ts_code":    ts_code,
                    "trade_date": str(row[0]),
                    "pnl_score":  float(row[1]),
                    "label":      str(row[2]),
                    "components": comp,
                }
    except Exception:
        pass
    return None


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default="20260507")
    parser.add_argument("--ts_code", default="600519.SH")
    args = parser.parse_args()
    
    conn = get_conn()
    try:
        r = compute_pnl_factor(conn, args.ts_code, args.date)
        print(_json.dumps(r, indent=2, ensure_ascii=False, default=str))
    finally:
        put_conn(conn)
