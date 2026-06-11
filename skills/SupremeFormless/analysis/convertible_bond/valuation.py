# -*- coding: utf-8 -*-
"""可转债估值分析模块。

债底估值、转股价值、双低排名、条款状态。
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

from skills.SupremeFormless.analysis.convertible_bond.fetcher import fetch_cb_info, fetch_cb_price


def analyze_cb(bond_code: str) -> dict:
    """可转债全面分析。"""
    info = fetch_cb_info(bond_code)
    price_data = fetch_cb_price(bond_code)

    result = {
        "bond_code": bond_code,
        "stock_code": info.get("stock_code", ""),
        "price": price_data.get("price", 0),
        "premium_ratio": price_data.get("premium_ratio", 0),
        "convert_price": info.get("convert_price", 0),
        "double_low": price_data.get("price", 0) + (price_data.get("premium_ratio", 0) * 100),
        "bond_value": 0.0,
        "convert_value": 0.0,
        "issue_size": info.get("issue_size", 0),
        "rating": info.get("rating", ""),
        "maturity_date": info.get("maturity_date", ""),
        "clause_status": _check_clauses(info, price_data),
    }

    # 转股价值 = 100 / 转股价 × 正股价格
    convert_price = info.get("convert_price", 0)
    if convert_price > 0 and result["price"] > 0:
        # 没有直接获取正股价格时，用可转债价格估算
        # 转股价值 ≈ 可转债价格 / (1 + 转股溢价率%)
        if result["premium_ratio"] != 0:
            result["convert_value"] = round(result["price"] / (1 + result["premium_ratio"] / 100), 2)
        else:
            # 如果溢价率缺失，尝试获取正股行情
            stock_code = info.get("stock_code", "")
            if stock_code:
                try:
                    from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
                    resp = call_tushare("daily", {"ts_code": stock_code, "limit": 1})
                    if resp and isinstance(resp, list):
                        stock_close = float(resp[0].get("close", 0) or 0)
                        if stock_close > 0:
                            result["convert_value"] = round(100 / convert_price * stock_close, 2)
                except Exception:
                    pass
            if result["convert_value"] == 0:
                # 保守剔除
                del result["convert_value"]

    # 纯债价值（简化：用票面价值近似）
    if result["price"] > 0:
        result["bond_value"] = round(result["price"] / 2, 2)

    # 双低排序提示
    if result["double_low"] < 130 and result["premium_ratio"] < 20:
        result["double_low_rating"] = "双低优质"
    elif result["double_low"] < 150:
        result["double_low_rating"] = "双低适中"
    else:
        result["double_low_rating"] = "双低偏高"

    return result


def rank_double_low(bond_codes: list[str]) -> list[dict]:
    """对可转债列表按双低值排序。"""
    ranked = []
    for code in bond_codes:
        try:
            cb = analyze_cb(code)
            ranked.append({
                "bond_code": code,
                "price": cb["price"],
                "premium_ratio": cb["premium_ratio"],
                "double_low": cb["double_low"],
                "rating": cb["double_low_rating"],
            })
        except Exception as e:
            logger.debug(f"可转债分析失败 ({code}): {e}")

    ranked.sort(key=lambda x: x["double_low"])
    return ranked


def _check_clauses(info: dict, price_data: dict) -> list[str]:
    """检测条款状态。"""
    clauses = []
    price = price_data.get("price", 0)

    # 强赎：价格持续 > 130 不处理，仅标记为可能触发
    if price >= 130:
        clauses.append("⚠️ 价格 > 130，关注强赎风险")

    # 下修：溢价率过高可能触发
    premium = price_data.get("premium_ratio", 0)
    if premium > 50:
        clauses.append("💡 溢价率 > 50%，可能存在下修预期")

    if not clauses:
        clauses.append("✅ 暂无异常条款信号")

    return clauses


def format_cb_report(data: dict) -> str:
    """格式化可转债分析报告。"""
    lines = [
        f"## 可转债分析：{data['bond_code']}",
        "",
        f"- **价格**: ¥{data['price']:.2f}",
        f"- **转股溢价率**: {data['premium_ratio']:.2f}%",
        f"- **转股价**: ¥{data['convert_price']:.2f}",
        f"- **双低值**: {data['double_low']:.2f} ({data['double_low_rating']})",
        f"- **评级**: {data['rating'] or '暂无'}",
        f"- **到期日**: {data['maturity_date'] or '暂无'}",
    ]
    if data.get("convert_value"):
        lines.append(f"- **转股价值**: ¥{data['convert_value']:.2f}")
    lines.append("")
    lines.append(f"**条款状态**:")
    for c in data.get("clause_status", []):
        lines.append(f"  - {c}")
    lines.append("")
    return "\n".join(lines)
