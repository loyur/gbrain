# -*- coding: utf-8 -*-
"""持仓组合风险指标。

从 DB portfolio_holding 计算持仓集中度、行业分布、最大浮亏、波动率。
"""

from __future__ import annotations

import logging
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)

from skills.SupremeFormless.core.settings import get_db_url


def analyze_portfolio_risk(holdings: list[dict] | None = None) -> dict:
    """计算持仓组合风险指标。"""
    if holdings is None:
        holdings = _fetch_holdings()

    if not holdings:
        return {
            "holding_count": 0,
            "total_market_value": 0,
            "top3_concentration": 0,
            "top5_concentration": 0,
            "total_pnl": 0,
            "max_drawdown_single": {},
            "sector_concentration": {},
            "estimated_volatility": 0,
        }

    # 总市值 & 按市值排序
    holdings_with_mv = []
    for h in holdings:
        shares = float(h.get("shares", 0) or 0)
        price = float(h.get("current_price", 0) or 0)
        mv = shares * price
        pnl = float(h.get("pnl", 0) or 0)
        pnl_pct = float(h.get("pnl_pct", 0) or 0)
        holdings_with_mv.append({**h, "market_value": mv, "pnl_num": pnl, "pnl_pct_num": pnl_pct})

    # 按市值降序
    holdings_with_mv.sort(key=lambda x: x["market_value"], reverse=True)
    total_mv = sum(h["market_value"] for h in holdings_with_mv)

    result = {
        "holding_count": len(holdings_with_mv),
        "total_market_value": round(total_mv, 2),
        "top3_concentration": _calc_concentration(holdings_with_mv, total_mv, 3),
        "top5_concentration": _calc_concentration(holdings_with_mv, total_mv, 5),
        "total_pnl": round(sum(h["pnl_num"] for h in holdings_with_mv), 2),
        "max_drawdown_single": _max_drawdown(holdings_with_mv),
        "sector_concentration": _sector_concentration(holdings_with_mv, total_mv),
        "estimated_volatility": 0,
    }

    # 波动率（使用最近行情数据估算）
    try:
        codes = [h.get("ts_code", "") for h in holdings_with_mv if h.get("ts_code")]
        result["estimated_volatility"] = _estimate_volatility(codes)
    except Exception as e:
        logger.debug(f"波动率估算失败: {e}")

    return result


def _calc_concentration(holdings: list[dict], total_mv: float, top_n: int) -> float:
    if total_mv <= 0 or not holdings:
        return 0.0
    top_mv = sum(h["market_value"] for h in holdings[:top_n])
    return round(top_mv / total_mv * 100, 1)


def _max_drawdown(holdings: list[dict]) -> dict:
    worst = None
    worst_pct = 0
    for h in holdings:
        pnl_pct = h.get("pnl_pct_num", 0)
        if pnl_pct < worst_pct:
            worst_pct = pnl_pct
            worst = h
    if worst:
        return {
            "code": worst.get("ts_code", ""),
            "name": worst.get("name", ""),
            "pnl_pct": round(worst_pct, 1),
        }
    return {}


def _sector_concentration(holdings: list[dict], total_mv: float) -> dict:
    sector_mv: dict[str, float] = {}
    for h in holdings:
        sector = h.get("sector") or h.get("industry") or "其他"
        sector_mv[sector] = sector_mv.get(sector, 0) + h["market_value"]
    if total_mv <= 0:
        return {}
    return {s: round(v / total_mv * 100, 1) for s, v in sorted(sector_mv.items(), key=lambda x: -x[1])}


def _estimate_volatility(codes: list[str]) -> float:
    """使用最近 60 个交易日的 stock_daily 数据估算波动率。"""
    import psycopg
    from psycopg.rows import dict_row
    import numpy as np

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            # 获取所有持仓标的近 60 日涨跌幅
            placeholders = ",".join("%s" for _ in codes)
            cur.execute(
                f"""SELECT ts_code, pct_chg, trade_date
                     FROM stock_daily
                     WHERE ts_code IN ({placeholders})
                       AND trade_date::date >= CURRENT_DATE - INTERVAL '60 days'
                     ORDER BY ts_code, trade_date""",
                codes,
            )
            rows = cur.fetchall()

    if not rows:
        return 0.0

    # 按标的聚合
    from collections import defaultdict
    code_returns: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        pct = float(r["pct_chg"] or 0)
        if pct != 0:
            code_returns[r["ts_code"]].append(pct)

    if not code_returns:
        return 0.0

    # 取所有标的日内波动率的均值
    all_vols = []
    for rets in code_returns.values():
        if len(rets) >= 10:
            all_vols.append(np.std(rets, ddof=1))

    if not all_vols:
        return 0.0

    return round(float(np.mean(all_vols)), 2)


def _fetch_holdings() -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT h.ts_code, h.name, h.shares, h.cost_price, h.current_price,
                          h.pnl, h.pnl_pct, h.status,
                          COALESCE(b.industry, '其他') AS sector
                   FROM portfolio_holding h
                   LEFT JOIN stock_basic b ON h.ts_code = b.ts_code
                   WHERE h.status = 'active' AND h.shares > 0
                   ORDER BY (h.pnl_pct::numeric) DESC"""
            )
            return cur.fetchall()
