# -*- coding: utf-8 -*-
"""收益归因分析。

将持仓按行业分类，统计各行业权重、收益率、贡献度。
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)

from skills.SupremeFormless.core.settings import get_db_url


def analyze_attribution(holdings: list[dict] | None = None) -> dict:
    """收益归因分析。

    Args:
        holdings: 持仓列表（可选）

    Returns:
        {
            "sectors": [...],
            "total_return": float,
            "benchmark": str,
            "benchmark_return": float,
        }
    """
    if holdings is None:
        holdings = _fetch_holdings_full()

    if not holdings:
        return {"sectors": [], "total_return": 0, "benchmark": "沪深300", "benchmark_return": 0}

    # 计算每只持仓的个股收益率
    holding_returns = []
    for h in holdings:
        cost = float(h.get("cost_price", 0) or 0)
        cur = float(h.get("current_price", 0) or 0)
        sector = h.get("sector", "其他")
        if cost > 0 and cur > 0:
            ret_pct = (cur - cost) / cost * 100
        else:
            ret_pct = 0
        shares = float(h.get("shares", 0) or 0)
        mv = cur * shares
        holding_returns.append({
            "code": h.get("ts_code", ""),
            "name": h.get("name", ""),
            "sector": sector,
            "return_pct": round(ret_pct, 2),
            "market_value": mv,
        })

    total_mv = sum(h["market_value"] for h in holding_returns)

    # 按行业归因
    sector_data: dict[str, dict] = defaultdict(lambda: {"mv": 0, "ret_sum": 0, "ret_weighted": 0, "codes": []})
    for h in holding_returns:
        s = h["sector"]
        sector_data[s]["mv"] += h["market_value"]
        sector_data[s]["codes"].append(h["code"])
        # 用持仓市值加权收益率
        sector_data[s]["ret_weighted"] += h["return_pct"] * h["market_value"]

    sectors_out = []
    for s, d in sector_data.items():
        if total_mv > 0:
            weight = d["mv"] / total_mv * 100
            sector_ret = d["ret_weighted"] / d["mv"] if d["mv"] > 0 else 0
            contribution = sector_ret * (d["mv"] / total_mv) / 100
        else:
            weight = 0
            sector_ret = 0
            contribution = 0
        sectors_out.append({
            "sector": s,
            "codes": ", ".join(d["codes"][:3]),
            "weight": round(weight, 1),
            "return": round(sector_ret, 2),
            "contribution": round(contribution * 100, 2),
        })

    sectors_out.sort(key=lambda x: -x["weight"])

    # 总收益率 = 各标的市值加权平均
    if total_mv > 0:
        total_ret = sum(h["return_pct"] * h["market_value"] for h in holding_returns) / total_mv
    else:
        total_ret = 0

    # 基准收益率
    benchmark_ret = _fetch_benchmark_return()

    return {
        "sectors": sectors_out,
        "total_return": round(total_ret, 2),
        "benchmark": "沪深300",
        "benchmark_return": round(benchmark_ret, 2),
    }


def _fetch_holdings_full() -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT h.ts_code, h.name, h.shares, h.cost_price, h.current_price,
                          h.pnl_pct, h.status,
                          COALESCE(b.industry, '其他') AS sector
                   FROM portfolio_holding h
                   LEFT JOIN stock_basic b ON h.ts_code = b.ts_code
                   WHERE h.status = 'active' AND h.shares > 0"""
            )
            return cur.fetchall()


def _fetch_benchmark_return() -> float:
    """获取沪深300指数同期收益率。"""
    try:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                # 最新收盘价
                cur.execute(
                    """SELECT close FROM stock_daily
                       WHERE ts_code = '000300.SH'
                       ORDER BY trade_date DESC LIMIT 1"""
                )
                latest = cur.fetchone()
                # 60 日前收盘价
                cur.execute(
                    """SELECT close FROM stock_daily
                       WHERE ts_code = '000300.SH'
                       ORDER BY trade_date DESC OFFSET 59 LIMIT 1"""
                )
                oldest = cur.fetchone()
                if latest and oldest:
                    return (float(latest["close"]) / float(oldest["close"]) - 1) * 100
    except Exception as e:
        logger.debug(f"基准收益率获取失败: {e}")
    return 0.0
