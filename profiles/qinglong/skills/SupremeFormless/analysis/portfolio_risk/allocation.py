# -*- coding: utf-8 -*-
"""配置优化建议。

基于现有持仓给出分散度、集中度检查及调整建议。
"""

from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)

from skills.SupremeFormless.core.settings import get_db_url

SINGLE_POSITION_LIMIT_PCT = 50
SINGLE_POSITION_WARN_PCT = 45


def suggest_allocation(holdings: list[dict] | None = None) -> dict:
    """基于现有持仓给出配置优化建议。

    Returns:
        {
            "warnings": [str],
            "suggestions": [str],
            "risk_level": "high" | "medium" | "low",
        }
    """
    if holdings is None:
        holdings = _fetch_holdings()

    result: dict = {"warnings": [], "suggestions": [], "risk_level": "low"}
    if not holdings:
        result["warnings"] = ["当前无持仓"]
        result["risk_level"] = "low"
        return result

    # 计算市值和权重
    items = []
    total_mv = 0.0
    for h in holdings:
        shares = float(h.get("shares", 0) or 0)
        price = float(h.get("current_price", 0) or 0)
        mv = shares * price
        if mv > 0:
            sector = h.get("sector") or h.get("industry") or "其他"
            items.append({
                "code": h.get("ts_code", ""),
                "name": h.get("name", ""),
                "market_value": mv,
                "sector": sector,
            })
            total_mv += mv

    if total_mv <= 0 or not items:
        result["warnings"].append("持仓市值合计为零或无效")
        result["risk_level"] = "low"
        return result

    items.sort(key=lambda x: x["market_value"], reverse=True)

    # 单只仓位检查
    for item in items:
        weight = item["market_value"] / total_mv * 100
        item["weight"] = weight
        if weight > SINGLE_POSITION_LIMIT_PCT:
            result["warnings"].append(
                f"「{item['name']}」({weight:.1f}%) 仓位超过 {SINGLE_POSITION_LIMIT_PCT}% 上限，建议减仓控制单票风险"
            )
        elif weight > SINGLE_POSITION_WARN_PCT:
            result["suggestions"].append(
                f"「{item['name']}」({weight:.1f}%) 仓位较高，接近 {SINGLE_POSITION_LIMIT_PCT}% 上限，注意回调风险"
            )

    # 持仓数量检查
    if len(items) <= 2:
        result["warnings"].append(f"仅 {len(items)} 只持仓，过于集中，建议至少分散到 5 只以上")
    elif len(items) < 5:
        result["suggestions"].append(f"仅 {len(items)} 只持仓，建议逐步分散到 5 只以上以降低非系统性风险")

    # 行业集中度检查
    sector_mv: dict[str, float] = defaultdict(float)
    for item in items:
        sector_mv[item["sector"]] += item["market_value"]

    top_sector, top_mv = max(sector_mv.items(), key=lambda x: x[1])
    top_weight = top_mv / total_mv * 100
    if top_weight > 40:
        result["warnings"].append(
            f"「{top_sector}」行业占比 {top_weight:.0f}%，超 40% 阈值，"
            f"建议增加其他行业配置以分散行业风险"
        )
    elif top_weight > 30:
        result["suggestions"].append(
            f"「{top_sector}」行业占比 {top_weight:.0f}%，接近 40% 警戒线"
        )

    # 风险等级
    if result["warnings"]:
        result["risk_level"] = "high"
    elif result["suggestions"]:
        result["risk_level"] = "medium"

    return result


def _fetch_holdings() -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT h.ts_code, h.name, h.shares, h.current_price,
                          COALESCE(b.industry, '其他') AS sector
                   FROM portfolio_holding h
                   LEFT JOIN stock_basic b ON h.ts_code = b.ts_code
                   WHERE h.status = 'active' AND h.shares > 0"""
            )
            return cur.fetchall()
