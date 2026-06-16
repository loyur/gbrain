#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大盘方向概率预计算模块

从 stock_index_daily 读取 5 大指数近 60 日数据，
计算技术方向概率，UPSERT 到 public.market_direction_daily。

可被 batch_score_promote.py 在评分流程末尾调用，
也可被 evening_report_fused.py 优先查询复用。
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime
import json
import logging

from typing import Any, Dict, List, Optional

WORKSPACE_ROOT = "/Users/loyuruan/.hermes/workspace"
sys.path.insert(0, WORKSPACE_ROOT)

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url

# ─── 5 大指数 ────────────────────────────────────────────────────
INDEX_CODES = {
    "000001.SH": "上证指数",
    "399001.SZ": "深证成指",
    "399006.SZ": "创业板指",
    "000688.SH": "科创50",
    "000300.SH": "沪深300",
}


def _safe_float(val, default=0.0):
    try:
        return float(val) if val is not None else default
    except (ValueError, TypeError):
        return default


def _analyze_index_technical(rows: List[Dict[str, Any]], breadth_score: float = 0.0) -> Dict[str, Any]:
    """计算单指数技术方向（与 evening_report_fused.py 逻辑一致）。"""
    if not rows:
        return {"direction": "震荡", "probability": 55, "technical_score": 0.0}

    latest = rows[-1]
    closes = [_safe_float(row.get("close")) for row in rows if row.get("close") is not None]
    amounts = [_safe_float(row.get("amount")) for row in rows if row.get("amount") is not None]
    close = closes[-1] if closes else 0.0

    def ma(n: int) -> Optional[float]:
        return sum(closes[-n:]) / n if len(closes) >= n else None

    def pct(n: int) -> Optional[float]:
        if len(closes) <= n or closes[-n - 1] == 0:
            return None
        return (closes[-1] / closes[-n - 1] - 1.0) * 100

    ma5, ma10, ma20, ma60 = ma(5), ma(10), ma(20), ma(60)
    pct5, pct20 = pct(5), pct(20)
    amount = amounts[-1] if amounts else 0.0
    amount_ma20 = sum(amounts[-20:]) / 20 if len(amounts) >= 20 else None
    volume_ratio = amount / amount_ma20 if amount_ma20 else None

    # trend score
    trend_points = 0.0
    for avg, weight in ((ma5, 0.30), (ma10, 0.25), (ma20, 0.25), (ma60, 0.20)):
        if avg:
            trend_points += (1 if close >= avg else -1) * weight

    # momentum score
    momentum_points = ((_safe_float(pct5) / 3.0) * 0.45) + ((_safe_float(pct20) / 8.0) * 0.55)
    momentum_points = max(-1.0, min(1.0, momentum_points))

    # volume score
    volume_points = 0.0
    if volume_ratio is not None:
        latest_pct = _safe_float(latest.get("pct_chg"))
        if volume_ratio >= 1.15:
            volume_points = 0.7 if latest_pct >= 0 else -0.7
        elif volume_ratio <= 0.85:
            volume_points = -0.2 if latest_pct < 0 else 0.1

    composite = (
        trend_points * 40
        + momentum_points * 25
        + volume_points * 15
        + max(-1.0, min(1.0, breadth_score)) * 20
    )

    if composite >= 18:
        direction = "看涨"
    elif composite <= -18:
        direction = "看跌"
    else:
        direction = "震荡"

    probability = int(round(55 + min(20, abs(composite) * 0.45)))
    probability = max(55, min(75, probability))

    return {
        "direction": direction,
        "probability": probability,
        "technical_score": round(composite, 2),
        "trend_score": round(trend_points, 2),
        "momentum_score": round(momentum_points, 2),
        "volume_score": round(volume_points, 2),
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "ma60": ma60,
        "pct_5d": pct5,
        "pct_20d": pct20,
        "volume_ratio": volume_ratio,
    }


def _coerce_trade_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip().replace("-", "")[:8]
    if len(text) == 8 and text.isdigit():
        return datetime.strptime(text, "%Y%m%d").date()
    return date.today()


def compute_and_save_market_direction(trade_date=None) -> Dict[str, Any]:
    """
    计算大盘技术方向概率并存入 market_direction_daily。

    返回字典包含：direction, probability, composite_score, trend_score,
    momentum_score, volume_score, breadth_score, index_details, trade_date
    """
    target = _coerce_trade_date(trade_date)
    codes = list(INDEX_CODES.keys())
    db_url = get_db_url()

    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH latest_dates AS (
                    SELECT DISTINCT left(replace(trade_date::text, '-', ''), 8) AS d
                    FROM public.stock_index_daily
                    WHERE left(replace(trade_date::text, '-', ''), 8) <= %s
                      AND ts_code = ANY(%s)
                    ORDER BY d DESC
                    LIMIT 61
                )
                SELECT ts_code,
                       left(replace(trade_date::text, '-', ''), 8) AS trade_date,
                       close, open, high, low, vol, amount
                FROM public.stock_index_daily
                WHERE ts_code = ANY(%s)
                  AND left(replace(trade_date::text, '-', ''), 8) IN (SELECT d FROM latest_dates)
                ORDER BY ts_code, left(replace(trade_date::text, '-', ''), 8)
                """,
                (target.strftime("%Y%m%d"), codes, codes),
            )
            rows = [dict(row) for row in cur.fetchall()]

    by_code: Dict[str, List[Dict[str, Any]]] = {code: [] for code in codes}
    for row in rows:
        by_code.setdefault(str(row.get("ts_code")), []).append(row)

    # 计算 breadth_score（涨跌家数差）
    latest_pct_map: Dict[str, float] = {}
    for code, code_rows in by_code.items():
        if not code_rows or len(code_rows) < 2:
            continue
        latest = code_rows[-1]
        prev = code_rows[-2]
        close = _safe_float(latest.get("close"))
        prev_close = _safe_float(prev.get("close"))
        pct_chg = (close / prev_close - 1.0) * 100 if prev_close else 0.0
        latest["pct_chg"] = pct_chg
        latest_pct_map[code] = pct_chg

    up_count = sum(1 for v in latest_pct_map.values() if v > 0)
    down_count = sum(1 for v in latest_pct_map.values() if v < 0)
    breadth_score = (up_count - down_count) / max(1, len(latest_pct_map))

    # 逐指数计算技术分
    index_details: Dict[str, Dict[str, Any]] = {}
    direction_scores = []
    for code, code_rows in by_code.items():
        if not code_rows:
            continue
        tech = _analyze_index_technical(code_rows[-60:], breadth_score=breadth_score)
        direction_scores.append(_safe_float(tech.get("technical_score")))
        index_details[code] = {
            "name": INDEX_CODES.get(code, code),
            "close": code_rows[-1].get("close"),
            "pct_chg": code_rows[-1].get("pct_chg"),
            **tech,
        }

    # 综合方向：以 5 指数技术分均值代表大盘
    avg_score = sum(direction_scores) / max(1, len(direction_scores)) if direction_scores else 0.0
    if avg_score >= 18:
        direction = "看涨"
    elif avg_score <= -18:
        direction = "看跌"
    else:
        direction = "震荡"

    probability = int(round(55 + min(20, abs(avg_score) * 0.45)))
    probability = max(55, min(75, probability))

    result = {
        "trade_date": target,
        "direction": direction,
        "probability": probability,
        "composite_score": round(avg_score, 2),
        "trend_score": round(
            sum(_safe_float(d.get("trend_score")) for d in index_details.values()) / max(1, len(index_details)), 2
        ),
        "momentum_score": round(
            sum(_safe_float(d.get("momentum_score")) for d in index_details.values()) / max(1, len(index_details)), 2
        ),
        "volume_score": round(
            sum(_safe_float(d.get("volume_score")) for d in index_details.values()) / max(1, len(index_details)), 2
        ),
        "breadth_score": round(breadth_score, 2),
        "index_details": index_details,
    }

    # UPSERT 到 DB
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.market_direction_daily (
                    trade_date, direction, probability,
                    composite_score, trend_score, momentum_score,
                    volume_score, breadth_score, index_details
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (trade_date) DO UPDATE SET
                    direction = EXCLUDED.direction,
                    probability = EXCLUDED.probability,
                    composite_score = EXCLUDED.composite_score,
                    trend_score = EXCLUDED.trend_score,
                    momentum_score = EXCLUDED.momentum_score,
                    volume_score = EXCLUDED.volume_score,
                    breadth_score = EXCLUDED.breadth_score,
                    index_details = EXCLUDED.index_details,
                    created_at = NOW()
                """,
                (
                    result["trade_date"],
                    result["direction"],
                    result["probability"],
                    result["composite_score"],
                    result["trend_score"],
                    result["momentum_score"],
                    result["volume_score"],
                    result["breadth_score"],
                    json.dumps(result["index_details"], ensure_ascii=False, default=str),
                ),
            )
        conn.commit()

    return result


def fetch_market_direction(trade_date=None) -> Optional[Dict[str, Any]]:
    """从 DB 查询已预计算的大盘方向（evening_report 优先使用）。"""
    target = _coerce_trade_date(trade_date)
    db_url = get_db_url()
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT trade_date, direction, probability,
                       composite_score, trend_score, momentum_score,
                       volume_score, breadth_score, index_details
                FROM public.market_direction_daily
                WHERE trade_date = %s
                """,
                (target,),
            )
            row = cur.fetchone()
    if not row:
        return None
    return dict(row)


if __name__ == "__main__":
    import json
    import argparse

    parser = argparse.ArgumentParser(description="大盘方向概率预计算")
    parser.add_argument("--date", type=str, default=None, help="交易日期 YYYYMMDD，默认今天")
    parser.add_argument("--dry-run", action="store_true", help="仅计算不写入")
    args = parser.parse_args()

    td = args.date or date.today()
    if args.dry_run:
        # dry-run：只计算不写入
        target = _coerce_trade_date(td)
        codes = list(INDEX_CODES.keys())
        db_url = get_db_url()
        with psycopg.connect(db_url, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH latest_dates AS (
                        SELECT DISTINCT left(replace(trade_date::text, '-', ''), 8) AS d
                        FROM public.stock_index_daily
                        WHERE left(replace(trade_date::text, '-', ''), 8) <= %s
                          AND ts_code = ANY(%s)
                        ORDER BY d DESC
                        LIMIT 61
                    )
                    SELECT ts_code,
                           left(replace(trade_date::text, '-', ''), 8) AS trade_date,
                           close, open, high, low, vol, amount
                    FROM public.stock_index_daily
                    WHERE ts_code = ANY(%s)
                      AND left(replace(trade_date::text, '-', ''), 8) IN (SELECT d FROM latest_dates)
                    ORDER BY ts_code, left(replace(trade_date::text, '-', ''), 8)
                    """,
                    (target.strftime("%Y%m%d"), codes, codes),
                )
                rows = [dict(row) for row in cur.fetchall()]

        by_code = {code: [] for code in codes}
        for row in rows:
            by_code.setdefault(str(row.get("ts_code")), []).append(row)

        latest_pct_map = {}
        for code, code_rows in by_code.items():
            if not code_rows or len(code_rows) < 2:
                continue
            latest = code_rows[-1]
            prev = code_rows[-2]
            close = _safe_float(latest.get("close"))
            prev_close = _safe_float(prev.get("close"))
            pct_chg = (close / prev_close - 1.0) * 100 if prev_close else 0.0
            latest["pct_chg"] = pct_chg
            latest_pct_map[code] = pct_chg

        up_count = sum(1 for v in latest_pct_map.values() if v > 0)
        down_count = sum(1 for v in latest_pct_map.values() if v < 0)
        breadth_score = (up_count - down_count) / max(1, len(latest_pct_map))

        index_details = {}
        direction_scores = []
        for code, code_rows in by_code.items():
            if not code_rows:
                continue
            tech = _analyze_index_technical(code_rows[-60:], breadth_score=breadth_score)
            direction_scores.append(_safe_float(tech.get("technical_score")))
            index_details[code] = {
                "name": INDEX_CODES.get(code, code),
                "close": code_rows[-1].get("close"),
                "pct_chg": code_rows[-1].get("pct_chg"),
                **tech,
            }

        avg_score = sum(direction_scores) / max(1, len(direction_scores)) if direction_scores else 0.0
        if avg_score >= 18:
            direction = "看涨"
        elif avg_score <= -18:
            direction = "看跌"
        else:
            direction = "震荡"
        probability = int(round(55 + min(20, abs(avg_score) * 0.45)))
        probability = max(55, min(75, probability))

        print(json.dumps({
            "trade_date": target.isoformat(),
            "direction": direction,
            "probability": probability,
            "composite_score": round(avg_score, 2),
            "breadth_score": round(breadth_score, 2),
            "index_details": index_details,
        }, ensure_ascii=False, indent=2, default=str))
    else:
        result = compute_and_save_market_direction(td)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
