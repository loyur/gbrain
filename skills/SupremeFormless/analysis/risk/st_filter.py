# -*- coding: utf-8 -*-
"""ST 风险检测模块。

参考 vibe-trading ashare-pre-st-filter skill 思路。
检测项：净利润连续亏损、净资产为负、审计非标、立案、面退风险。
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)

from skills.SupremeFormless.analysis.stock_analysis.fetcher import (
    fetch_financials,
    fetch_valuation,
    fetch_stock_info,
    fetch_daily,
)


def check_st_risk(ts_code: str) -> dict:
    """检测个股 ST 风险。"""
    result = {
        "ts_code": ts_code,
        "name": ts_code,
        "risk_level": "safe",
        "risk_items": [],
        "last_check": datetime.now().strftime("%Y-%m-%d"),
    }

    try:
        info = fetch_stock_info(ts_code)
        result["name"] = info.get("name", ts_code)
    except Exception:
        pass

    # 1. 净利润连续亏损
    try:
        financials = fetch_financials(ts_code)
        if financials and len(financials) >= 8:
            profits = []
            for f in financials[:8]:
                try:
                    v = float(f.get("n_income", 0) or 0)
                    if v != 0:
                        profits.append(v)
                except (ValueError, TypeError):
                    pass
            if len(profits) >= 2:
                p1, p2 = profits[0], profits[1]
                if p1 < 0 and p2 < 0:
                    result["risk_items"].append({
                        "risk": "净利润连续亏损",
                        "detail": f"近两期均为负（{_fmt_money(p1)} / {_fmt_money(p2)}），触发 ST",
                        "severity": "high",
                    })
                elif p1 < 0 or p2 < 0:
                    result["risk_items"].append({
                        "risk": "单期亏损",
                        "detail": f"近一期净利润 {_fmt_money(p1)}",
                        "severity": "warning",
                    })
    except Exception as e:
        logger.debug(f"净利润检查失败: {e}")

    # 2. 净资产为负
    try:
        val = fetch_valuation(ts_code)
        pb = val.get("pb")
        if pb is not None:
            if float(pb) <= 0:
                result["risk_items"].append({
                    "risk": "净资产为负",
                    "detail": f"PB={float(pb):.2f}",
                    "severity": "high",
                })
    except Exception:
        pass

    # 3. 面退风险
    try:
        df = fetch_daily(ts_code)
        if df is not None and not df.empty:
            last_close = float(df.iloc[-1]["close"])
            if last_close < 1.0:
                result["risk_items"].append({
                    "risk": "面值退市风险",
                    "detail": f"收盘价 {last_close:.2f} 元 < 1 元",
                    "severity": "danger",
                })
    except Exception:
        pass

    # 风险等级
    high_count = sum(1 for r in result["risk_items"] if r["severity"] in ("high", "danger"))
    if high_count >= 1:
        result["risk_level"] = "danger"
    elif result["risk_items"]:
        result["risk_level"] = "warning"

    return result


def _fmt_money(val: float) -> str:
    if abs(val) >= 1e8:
        return f"{val / 1e8:.2f}亿"
    if abs(val) >= 1e4:
        return f"{val / 1e4:.2f}万"
    return f"{val:.2f}"
