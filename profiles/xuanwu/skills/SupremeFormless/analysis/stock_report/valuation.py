# -*- coding: utf-8 -*-
"""估值分析。

PE-Band 分位、PB-ROE 框架、股息率、目标价估算。
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


def analyze_valuation(
    pe_ttm: float | None,
    pb: float | None,
    dividend_yield: float | None,
    roe: float | None,
    historical_pes: list[float] | None = None,
    current_price: float | None = None,
) -> dict:
    """估值综合分析。

    Returns:
        {
            "pe_text": str,       # PE-Band 分位描述
            "pb_roe_text": str,    # PB-ROE 框架描述
            "pe_percentile": float | None,
            "target_price": str,   # 目标价区间
            "rating_hint": str,    # 估值评级提示
        }
    """
    result = {
        "pe_text": "PE 数据不足",
        "pb_roe_text": "PB-ROE 数据不足",
        "pe_percentile": None,
        "target_price": "—",
        "rating_hint": "",
    }

    # ─── PE-Band 分位分析 ───
    if pe_ttm is not None and pe_ttm > 0:
        result["pe_value"] = pe_ttm
        if historical_pes and len(historical_pes) >= 20:
            sorted_pes = sorted(historical_pes)
            n = len(sorted_pes)
            count_below = sum(1 for p in sorted_pes if p <= pe_ttm)
            percentile = round(count_below / n * 100)
            result["pe_percentile"] = percentile
            if percentile < 20:
                result["pe_text"] = f"PE {pe_ttm:.1f}x，处于历史{percentile}%分位（偏低区间）"
            elif percentile < 40:
                result["pe_text"] = f"PE {pe_ttm:.1f}x，处于历史{percentile}%分位（偏低-中位）"
            elif percentile < 70:
                result["pe_text"] = f"PE {pe_ttm:.1f}x，处于历史{percentile}%分位（合理区间）"
            else:
                result["pe_text"] = f"PE {pe_ttm:.1f}x，处于历史{percentile}%分位（偏高区间）"
        else:
            # 无历史分位时用绝对估值判断
            if pe_ttm < 10:
                result["pe_text"] = f"PE {pe_ttm:.1f}x（极低）"
            elif pe_ttm < 20:
                result["pe_text"] = f"PE {pe_ttm:.1f}x（偏低）"
            elif pe_ttm < 30:
                result["pe_text"] = f"PE {pe_ttm:.1f}x（合理）"
            elif pe_ttm < 50:
                result["pe_text"] = f"PE {pe_ttm:.1f}x（偏高）"
            else:
                result["pe_text"] = f"PE {pe_ttm:.1f}x（极高）"

        # 目标价（基于 PE 乘数法）
        if current_price and current_price > 0:
            # 保守：行业均值 15x，乐观 20x
            lower = current_price * (15 / pe_ttm) if pe_ttm > 0 else current_price * 0.9
            upper = current_price * (20 / pe_ttm) if pe_ttm > 0 else current_price * 1.1
            result["target_price"] = f"¥{lower:.0f} — ¥{upper:.0f}"

    # ─── PB-ROE 框架 ───
    if pb is not None and pb > 0 and roe is not None and roe > 0:
        if roe < 1:
            roe_pct = roe * 100
        else:
            roe_pct = roe
        # 简化 PB-ROE 框架：合理 PB ≈ ROE% * 0.8
        implied_pb = roe_pct * 0.8
        if pb < implied_pb * 0.7:
            result["pb_roe_text"] = f"PB {pb:.2f}x vs 隐含 {implied_pb:.1f}x（相对低估）"
        elif pb > implied_pb * 1.3:
            result["pb_roe_text"] = f"PB {pb:.2f}x vs 隐含 {implied_pb:.1f}x（相对高估）"
        else:
            result["pb_roe_text"] = f"PB-ROE 匹配（PB {pb:.2f}x / ROE {roe_pct:.1f}%）"

    # ─── 估值评级 ───
    val_score = _calc_val_score(pe_ttm, pb)
    if val_score >= 7:
        result["rating_hint"] = "低估"
    elif val_score >= 4:
        result["rating_hint"] = "合理"
    else:
        result["rating_hint"] = "高估"

    return result


def _calc_val_score(pe_ttm: float | None, pb: float | None) -> float:
    """估值面评分 1-10。"""
    score = 5.0
    if pe_ttm and pe_ttm > 0:
        if pe_ttm < 10:
            score += 3
        elif pe_ttm < 20:
            score += 2
        elif pe_ttm < 30:
            score += 0
        elif pe_ttm < 50:
            score -= 1
        else:
            score -= 2
    if pb and pb > 0:
        if pb < 1:
            score += 2
        elif pb < 3:
            score += 1
        elif pb > 10:
            score -= 2
    return max(1, min(10, score))
