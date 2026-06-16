# -*- coding: utf-8 -*-
"""持仓相关性分析。

计算持仓标的两两 Pearson 相关系数，识别高相关性对。
"""

from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path
import sys

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)

from skills.SupremeFormless.core.settings import get_db_url


def analyze_holding_correlation(holdings: list[dict] | None = None) -> dict:
    """计算持仓标的两两相关系数。"""
    if holdings is None:
        holdings = _fetch_holdings()

    codes = list({h.get("ts_code", "") for h in holdings if h.get("ts_code")})
    if len(codes) < 2:
        return {"high_corr_pairs": [], "pair_count": 0}

    returns = _fetch_daily_returns(codes)
    if len(returns) < 2:
        return {"high_corr_pairs": [], "pair_count": 0}

    all_dates = sorted(set.union(*[set(r.keys()) for r in returns.values()]))
    matrix = {}
    for code in returns:
        matrix[code] = np.array([returns[code].get(d, 0.0) for d in all_dates])

    high_pairs = []
    code_names = {h["ts_code"]: h.get("name", "") for h in holdings}

    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            a, b = codes[i], codes[j]
            if a in matrix and b in matrix:
                va, vb = matrix[a], matrix[b]
                mask = (va != 0) | (vb != 0)
                if mask.sum() < 10:
                    continue
                corr = np.corrcoef(va[mask], vb[mask])[0, 1]
                if abs(corr) > 0.7:
                    high_pairs.append({
                        "code_a": a,
                        "name_a": code_names.get(a, a),
                        "code_b": b,
                        "name_b": code_names.get(b, b),
                        "correlation": round(float(corr), 2),
                    })

    high_pairs.sort(key=lambda x: -abs(x["correlation"]))
    return {"high_corr_pairs": high_pairs, "pair_count": len(high_pairs)}


def _fetch_daily_returns(codes: list[str], lookback: int = 60) -> dict[str, dict[str, float]]:
    """获取近 N 日收益率序列。"""
    import psycopg
    from psycopg.rows import dict_row

    placeholders = ",".join("%s" for _ in codes)
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""SELECT ts_code, trade_date::text, pct_chg::numeric
                     FROM stock_daily
                     WHERE ts_code IN ({placeholders})
                       AND trade_date::date >= CURRENT_DATE - INTERVAL '{lookback} days'
                     ORDER BY ts_code, trade_date""",
                codes,
            )
            rows = cur.fetchall()

    result: dict[str, dict[str, float]] = defaultdict(dict)
    for r in rows:
        code = r["ts_code"]
        pct = float(r["pct_chg"] or 0) / 100.0
        result[code][str(r["trade_date"])[:10]] = pct

    return dict(result)


def _fetch_holdings() -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT ts_code, name FROM portfolio_holding WHERE status = 'active' AND shares > 0"
            )
            return cur.fetchall()
