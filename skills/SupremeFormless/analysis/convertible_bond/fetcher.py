# -*- coding: utf-8 -*-
"""可转债数据获取。

优先从 DB 查，降级到 tushare MCP。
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


def fetch_cb_info(bond_code: str) -> dict:
    """获取可转债基本信息。"""
    result = {
        "bond_code": bond_code,
        "stock_code": "",
        "convert_price": 0.0,
        "issue_size": 0.0,
        "maturity_date": "",
        "convert_start": "",
        "convert_end": "",
        "rating": "",
    }

    try:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT ts_code, stk_code, convert_price, issue_size,
                              maturity_dt, convert_dt_start, convert_dt_end, rate
                       FROM convertible_bond_basic
                       WHERE ts_code = %s LIMIT 1""",
                    (bond_code,),
                )
                row = cur.fetchone()
                if row:
                    result["stock_code"] = row.get("stk_code", "") or ""
                    result["convert_price"] = float(row["convert_price"]) if row.get("convert_price") else 0.0
                    result["issue_size"] = float(row["issue_size"]) if row.get("issue_size") else 0.0
                    result["maturity_date"] = str(row.get("maturity_dt", ""))[:10]
                    result["convert_start"] = str(row.get("convert_dt_start", ""))[:10]
                    result["convert_end"] = str(row.get("convert_dt_end", ""))[:10]
                    result["rating"] = str(row.get("rate", ""))
                    return result
    except Exception as e:
        logger.debug(f"DB 可转债信息查询失败 ({bond_code}): {e}")

    # 用 tushare MCP 降级
    try:
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
        resp = call_tushare("cb_basic", {"ts_code": bond_code})
        if resp and isinstance(resp, list):
            r = resp[0]
            result["stock_code"] = r.get("stk_code", "")
            result["convert_price"] = float(r.get("convert_price", 0) or 0)
            result["issue_size"] = float(r.get("issue_size", 0) or 0)
            result["maturity_date"] = str(r.get("maturity_dt", ""))[:10]
            result["rating"] = r.get("rate", "")
    except Exception as e:
        logger.debug(f"tushare 可转债信息失败 ({bond_code}): {e}")

    return result


def fetch_cb_price(bond_code: str) -> dict:
    """获取可转债最新行情。"""
    result = {
        "bond_code": bond_code,
        "price": 0.0,
        "premium_ratio": 0.0,
        "convert_value": 0.0,
        "double_low": 0.0,
    }

    try:
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
        resp = call_tushare("cb_daily", {"ts_code": bond_code})
        if resp and isinstance(resp, list):
            r = resp[0]
            price = float(r.get("close", 0) or 0)
            premium = float(r.get("premium_ratio", 0) or 0)
            result["price"] = price
            result["premium_ratio"] = premium
            result["double_low"] = price + premium * 100 if price > 0 else 0.0
    except Exception as e:
        logger.debug(f"可转债行情获取失败 ({bond_code}): {e}")

    return result
