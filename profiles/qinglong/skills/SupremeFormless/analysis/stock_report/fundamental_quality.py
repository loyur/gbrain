# -*- coding: utf-8 -*-
"""财务质量分析。

营收/利润趋势、毛利率/净利率、ROE 趋势、YoY/QoQ。
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


PERIOD_TO_QUARTER = {"0331": 1, "0630": 2, "0930": 3, "1231": 4}
_LEGACY_PERIOD_TO_QUARTER = {"033": 1, "063": 2, "093": 3, "123": 4}


def _quarter_of(end_date: str) -> int | None:
    s = str(end_date)
    if len(s) < 3:
        return None
    if len(s) >= 8:
        return PERIOD_TO_QUARTER.get(s[-4:])
    return _LEGACY_PERIOD_TO_QUARTER.get(s[-3:])


def _to_period_key(end_date: str) -> str:
    s = str(end_date)
    if len(s) >= 7:
        return s[:7]
    if len(s) > 4:
        return s[:6]
    return s


def _prev_quarter(year: int, quarter: int) -> tuple[int, int]:
    if quarter == 1:
        return year - 1, 4
    return year, quarter - 1


def _build_cumulative_map(financials: list[dict], field: str) -> dict[tuple[int, int], float]:
    values = {}
    for row in financials:
        end_date = str(row.get("end_date", ""))
        if len(end_date) < 7:
            continue
        quarter = _quarter_of(end_date)
        if quarter is None:
            continue
        values[(int(end_date[:4]), quarter)] = float(row.get(field, 0) or 0)
    return values


def _to_single_quarter_values(financials: list[dict], field: str) -> dict[tuple[int, int], float]:
    cumulative = _build_cumulative_map(financials, field)
    single = {}
    for (year, quarter), value in cumulative.items():
        if quarter == 1:
            single[(year, quarter)] = value
            continue
        prev_value = cumulative.get((year, quarter - 1))
        if prev_value is None:
            # 缺少本年上一累计期，不能可靠解单季；不回退到累计比较。
            continue
        single[(year, quarter)] = value - prev_value
    return single


def _qoq(financials: list[dict], field: str) -> float | None:
    latest_row = None
    latest_end = ""
    for row in financials:
        end_date = str(row.get("end_date", ""))
        if _quarter_of(end_date) is None or len(end_date) < 7:
            continue
        if end_date > latest_end:
            latest_end = end_date
            latest_row = row

    if latest_row is None:
        return None

    year = int(latest_end[:4])
    quarter = _quarter_of(latest_end)
    if quarter is None:
        return None

    single = _to_single_quarter_values(financials, field)
    cur = single.get((year, quarter))
    prev = single.get(_prev_quarter(year, quarter))
    if cur is None or prev is None or prev <= 0:
        return None
    return round((cur / prev - 1) * 100, 1)


def _same_period_year_ago(sorted_f: list[dict], latest: dict) -> dict | None:
    latest_end = str(latest.get("end_date", ""))
    if len(latest_end) < 7:
        return None
    target_year = str(int(latest_end[:4]) - 1)
    target_suffix = latest_end[-4:]
    for row in sorted_f[1:]:
        end_date = str(row.get("end_date", ""))
        if end_date[:4] == target_year and end_date[-4:] == target_suffix:
            return row
    return None


def _format_period(end_date: str) -> str:
    q = _quarter_of(end_date)
    if q:
        return f"{str(end_date)[:4]}Q{q}"
    return str(end_date)[:6]


def _calc_growth(curr: Any, prev: Any) -> float | None:
    try:
        curr_v = float(curr or 0)
        prev_v = float(prev or 0)
    except (TypeError, ValueError):
        return None
    if prev_v <= 0:
        return None
    return round((curr_v / prev_v - 1) * 100, 1)


def analyze_financials(financials: list[dict], roe_data: dict | None = None) -> dict:
    """分析财务质量。

    Args:
        financials: 按 end_date 倒序的财务数据
            [{"end_date": "20260331", "revenue": 14.95, "n_income": 2.71}, ...]
        roe_data: 可选的 ROE 数据，{period_prefix: roe_value}
            例如 {"202603": 12.5} 由 fetch_roa_roe() 提供

    Returns:
        {
            "rows": [{"period": "202603", "revenue": ..., "profit": ..., "roa": ..., "roe": ...}],
            "rev_yoy": float | None,   # 营收同比
            "profit_yoy": float | None, # 净利润同比
            "rev_qoq": float | None,    # 营收环比
            "profit_qoq": float | None, # 净利润环比
            "rev_trend": str,           # 增长/下滑/震荡
            "profit_trend": str,
            "roe_trend": str,
            "assessment": str,          # 综合评估
        }
    """
    if not financials:
        return {"rows": [], "assessment": "财务数据不足"}

    sorted_f = sorted(financials, key=lambda x: str(x.get("end_date", "")), reverse=True)
    if not sorted_f:
        return {
            "rows": [],
            "rev_yoy": None,
            "profit_yoy": None,
            "rev_qoq": None,
            "profit_qoq": None,
            "rev_trend": "数据不足",
            "profit_trend": "数据不足",
            "roe_trend": "数据不足",
            "assessment": "财务数据不足，趋势需结合公告复核",
        }
    rows = []
    for f in sorted_f[:4]:
        end_date = str(f.get("end_date", ""))
        period_key = _to_period_key(end_date)
        row: dict[str, Any] = {
            "period": _format_period(end_date),
            "period_key": period_key,
            "revenue": f.get("revenue"),
            "profit": f.get("n_income"),
            "roa": f.get("roa"),
            "roe": f.get("roe"),
        }
        # 合并外部 roe_data
        if roe_data and period_key in roe_data:
            row["roe"] = roe_data[period_key]
        rows.append(row)

    result: dict[str, Any] = {"rows": rows}

    # YoY（同一季度同比）
    latest = sorted_f[0]
    year_ago = _same_period_year_ago(sorted_f, latest)
    if year_ago:
        result["rev_yoy"] = _calc_growth(latest.get("revenue", 0), year_ago.get("revenue", 0))
        result["profit_yoy"] = _calc_growth(latest.get("n_income", 0), year_ago.get("n_income", 0))
    else:
        result["rev_yoy"] = None
        result["profit_yoy"] = None

    # QoQ（基于同口径单季值）
    result["rev_qoq"] = _qoq(sorted_f, "revenue")
    result["profit_qoq"] = _qoq(sorted_f, "n_income")

    rev_series = [float(r.get("revenue") or 0) for r in rows if r.get("revenue") not in (None, "")]
    profit_series = [float(r.get("profit") or 0) for r in rows if r.get("profit") not in (None, "")]
    roe_series = [float(r.get("roe") or 0) for r in rows if r.get("roe") not in (None, "", 0)]

    result["rev_trend"] = _detect_trend(rev_series)
    result["profit_trend"] = _detect_trend(profit_series)
    result["roe_trend"] = _detect_trend(roe_series)

    rev_yoy = result["rev_yoy"]
    profit_yoy = result["profit_yoy"]
    if rev_yoy is None and profit_yoy is None:
        result["assessment"] = "财务口径不一致或数据缺失，趋势需结合公告复核"
        return result
    if (rev_yoy or 0) > 10 and (profit_yoy or 0) > 10:
        result["assessment"] = "营收与利润同比均保持较快增长，财务动能偏强"
    elif (rev_yoy or 0) > 0 and (profit_yoy or 0) > 0:
        result["assessment"] = "营收与利润保持正增长，财务表现改善中"
    elif (rev_yoy or 0) < 0 and (profit_yoy or 0) < 0:
        result["assessment"] = "营收与利润同比转弱，需关注利润修复节奏"
    else:
        result["assessment"] = "业绩结构分化，短期波动较大，保持关注"

    return result


def _detect_trend(values: list) -> str:
    """检测数值序列趋势。"""
    if len(values) < 3:
        return "数据不足"
    nums = []
    for v in values:
        try:
            nums.append(float(v))
        except (ValueError, TypeError):
            return "数据不足"
    # 按时序从新到旧；连续增长
    if all(nums[i] >= nums[i + 1] for i in range(len(nums) - 1)):
        return "持续增长 🟢"
    # 连续下滑
    if all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1)):
        return "持续下滑 🔴"
    return "震荡 ⚪"
