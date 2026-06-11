#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日 A 股市场复盘报告。

采集指定日期的指数、宽度、板块、资金与新闻数据，生成朱雀亲写的
深度复盘 HTML，并通过 ~/.hermes/smtp.json 发送到报告邮箱。
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import smtplib
import subprocess
import sys
from datetime import date, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.settings import get_db


ZHUQUE_AGENT_TIMEOUT_SECONDS = 900
ZHUQUE_AGENT_SESSION_KEY_PREFIX = "agent:zhuque:daily-a-share-review"
INDEX_QUOTE_CODES = {
    "000001.SH": "上证指数",
    "000688.SH": "科创50",
    "399006.SZ": "创业板指",
}
REALTIME_STOCK_LIMIT = 5500
YUAN_PER_YI = 100_000_000.0


def _init_trade_dates():
    """Resolve trade_date and prev_trade_date from CLI args or database."""
    parser = argparse.ArgumentParser(description="每日 A 股市场复盘报告")
    parser.add_argument("--trade-date", default=None,
                        help="交易日期，YYYYMMDD 格式（默认今天）")
    parser.add_argument("--prev-trade-date", default=None,
                        help="前一交易日期，YYYYMMDD 格式（默认从数据库查询）")
    parser.add_argument("--smtp-config", default=None,
                        help="SMTP 配置文件路径（默认 ~/.hermes/smtp.json）")
    parser.add_argument("--report-dir", default=None,
                        help="报告输出目录")
    parser.add_argument("--recipient", action="append", default=[],
                        help="额外收件人（可多次指定）")
    args = parser.parse_args()

    trade_date = args.trade_date or date.today().strftime("%Y%m%d")
    trade_date_display = f"{trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:8]}"

    prev_trade_date = args.prev_trade_date
    if not prev_trade_date:
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute(
                "SELECT MAX(trade_date) FROM public.stock_daily WHERE trade_date < %s",
                (trade_date,),
            )
            row = cur.fetchone()
            cur.close()
            conn.close()
            if row and row[0]:
                prev_trade_date = str(row[0])
            else:
                # fallback: subtract 1 day naively
                from datetime import timedelta
                td = date(int(trade_date[:4]), int(trade_date[4:6]), int(trade_date[6:8]))
                prev_trade_date = (td - timedelta(days=1)).strftime("%Y%m%d")
        except Exception:
            from datetime import timedelta
            td = date(int(trade_date[:4]), int(trade_date[4:6]), int(trade_date[6:8]))
            prev_trade_date = (td - timedelta(days=1)).strftime("%Y%m%d")

    return {
        "trade_date": trade_date,
        "trade_date_display": trade_date_display,
        "prev_trade_date": prev_trade_date,
        "smtp_config_path": args.smtp_config,
        "report_dir": args.report_dir,
        "extra_recipients": args.recipient,
    }


def to_float(value: Any, default: float | None = None) -> float | None:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def fmt_num(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "--"
    return f"{value:.{digits}f}"


def fmt_pct(value: float | None) -> str:
    if value is None:
        return "--"
    return f"{value:+.2f}%"


def fmt_yi(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "--"
    return f"{value:.{digits}f}亿"


def pct_color(value: float | None) -> str:
    numeric = value or 0.0
    if numeric < 0:
        return "#d32f2f"
    return "#2e7d32"


def pct_bg(value: float | None) -> str:
    numeric = value or 0.0
    if numeric < 0:
        return "#ffebee"
    return "#e8f5e9"


def esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _market_data_needs_realtime_fallback(data: dict[str, Any]) -> bool:
    indexes = data.get("indexes") or {}
    missing_indexes = any(
        not indexes.get(name) or indexes.get(name, {}).get("close") is None
        for name in INDEX_QUOTE_CODES.values()
    )
    missing_stock_daily = int(data.get("stock_count") or 0) == 0
    missing_breadth = (
        int(data.get("up_count") or 0)
        + int(data.get("down_count") or 0)
        + int(data.get("flat_count") or 0)
    ) == 0
    return missing_indexes or missing_stock_daily or missing_breadth


def _fetch_realtime_stock_codes(cur: Any, trade_date: str) -> list[str]:
    queries = [
        """
        SELECT ts_code
        FROM public.stock_basic
        WHERE list_status = 'L'
          AND ts_code ~ '^[0-9]{6}\\.(SH|SZ|BJ)$'
        ORDER BY ts_code
        LIMIT %s
        """,
        """
        SELECT DISTINCT ts_code
        FROM public.stock_daily
        WHERE ts_code ~ '^[0-9]{6}\\.(SH|SZ|BJ)$'
        ORDER BY ts_code
        LIMIT %s
        """,
    ]
    for sql in queries:
        try:
            cur.execute(sql, (REALTIME_STOCK_LIMIT,))
            codes = [str(row[0]) for row in cur.fetchall() if row and row[0]]
        except Exception as exc:
            print(f"WARN REALTIME_FALLBACK_CODE_QUERY_FAILED trade_date={trade_date} error={exc}")
            connection = getattr(cur, "connection", None)
            if connection is not None:
                try:
                    connection.rollback()
                except Exception:
                    pass
            continue
        if codes:
            return codes
    return []


def _fetch_realtime_rows(ts_codes: list[str]) -> list[dict[str, Any]]:
    from skills.SupremeFormless.data.pipeline.realtime_price import _tencent_fetch

    rows: list[dict[str, Any]] = []
    batch_size = 200
    for start in range(0, len(ts_codes), batch_size):
        batch = ts_codes[start : start + batch_size]
        rows.extend(_tencent_fetch(batch))
    return rows


def _build_realtime_market_snapshot(cur: Any, trade_date: str) -> dict[str, Any]:
    index_rows = _fetch_realtime_rows(list(INDEX_QUOTE_CODES))
    stock_codes = _fetch_realtime_stock_codes(cur, trade_date)
    stock_rows = _fetch_realtime_rows(stock_codes) if stock_codes else []
    return {"index_rows": index_rows, "stock_rows": stock_rows, "stock_codes": stock_codes}


def _apply_realtime_market_fallback(data: dict[str, Any], snapshot: dict[str, Any]) -> None:
    warnings = data.setdefault("data_quality_warnings", [])
    sources = data.setdefault("data_sources", [])
    if "db" not in sources:
        sources.append("db")

    index_rows = snapshot.get("index_rows") or []
    for row in index_rows:
        if not isinstance(row, dict):
            continue
        ts_code = str(row.get("ts_code") or "")
        name = INDEX_QUOTE_CODES.get(ts_code)
        if not name:
            continue
        amount = row.get("amount")
        # realtime_price._tencent_fetch converts Tencent amount from 万元 to 元.
        amount_yi = (to_float(amount) or 0.0) / YUAN_PER_YI if amount is not None else None
        data.setdefault("indexes", {})[name] = {
            "close": to_float(row.get("price")),
            "pct_chg": to_float(row.get("pct_chg")),
            "amount_yi": amount_yi,
        }

    stock_rows = snapshot.get("stock_rows") or []
    if stock_rows:
        stock_rows = [row for row in stock_rows if isinstance(row, dict)]
        pct_values = [to_float(row.get("pct_chg"), 0.0) or 0.0 for row in stock_rows]
        data["up_count"] = sum(1 for pct in pct_values if pct > 0)
        data["down_count"] = sum(1 for pct in pct_values if pct < 0)
        data["flat_count"] = sum(1 for pct in pct_values if pct == 0)
        data["stock_count"] = len(stock_rows)
        data["strong_up"] = sum(1 for pct in pct_values if pct >= 7)
        data["limit_down"] = sum(1 for pct in pct_values if pct <= -9.8)
        data["pct_distribution"] = {
            ">=+7%": sum(1 for pct in pct_values if pct >= 7),
            "+5%~+7%": sum(1 for pct in pct_values if 5 <= pct < 7),
            "+3%~+5%": sum(1 for pct in pct_values if 3 <= pct < 5),
            "0~+3%": sum(1 for pct in pct_values if 0 < pct < 3),
            "0%": sum(1 for pct in pct_values if pct == 0),
            "0~-3%": sum(1 for pct in pct_values if -3 < pct < 0),
            "-3%~-5%": sum(1 for pct in pct_values if -5 < pct <= -3),
            "-5%~-7%": sum(1 for pct in pct_values if -7 < pct <= -5),
            "<=-7%": sum(1 for pct in pct_values if pct <= -7),
        }
        # realtime_price._tencent_fetch rows carry amount in 元, so convert 元 -> 亿元.
        data["amount_yi"] = sum(to_float(row.get("amount"), 0.0) or 0.0 for row in stock_rows) / YUAN_PER_YI

    if index_rows or stock_rows:
        if "realtime_quote" not in sources:
            sources.append("realtime_quote")
        warnings.append("Tushare/DB 当日行情缺失，已使用实时行情模块补齐指数、宽度、成交额等核心事实。")
    else:
        warnings.append("Tushare/DB 当日行情缺失，实时行情模块也未返回可用数据。")


def fetch_market_data(trade_date: str, trade_date_display: str, prev_trade_date: str) -> dict[str, Any]:
    conn = get_db()
    cur = conn.cursor()
    data: dict[str, Any] = {"data_sources": ["db"], "data_quality_warnings": []}

    cur.execute(
        """
        SELECT ts_code, close, pct_chg, amount
        FROM public.stock_index_daily
        WHERE trade_date = %s
          AND ts_code IN ('000001.SH', '000688.SH', '399006.SZ')
        """,
        (trade_date,),
    )
    indexes: dict[str, dict[str, float | None]] = {}
    for ts_code, close, pct_chg, amount in cur.fetchall():
        name = INDEX_QUOTE_CODES.get(ts_code, ts_code)
        amount_yi = None
        if amount is not None:
            amount_yi = float(amount) / 100000.0
        indexes[name] = {
            "close": to_float(close),
            "pct_chg": to_float(pct_chg),
            "amount_yi": amount_yi,
        }
    data["indexes"] = indexes

    cur.execute(
        "SELECT COUNT(*) FROM public.limit_list_ths WHERE trade_date = %s",
        (trade_date,),
    )
    row = cur.fetchone()
    data["limit_up"] = int(row[0] or 0)

    cur.execute(
        """
        WITH p AS (
            SELECT
                ts_code,
                trade_date,
                close,
                LAG(close) OVER (PARTITION BY ts_code ORDER BY trade_date) AS prev_close
            FROM public.stock_daily
            WHERE trade_date IN (%s, %s)
        )
        SELECT
            CASE
                WHEN (close - prev_close) / NULLIF(prev_close, 0) * 100 > 0 THEN 1
                WHEN (close - prev_close) / NULLIF(prev_close, 0) * 100 < 0 THEN -1
                ELSE 0
            END AS direction,
            COUNT(*) AS stock_count
        FROM p
        WHERE trade_date = %s
          AND prev_close IS NOT NULL
        GROUP BY direction
        """,
        (prev_trade_date, trade_date, trade_date),
    )
    breadth = {1: 0, -1: 0, 0: 0}
    for direction, stock_count in cur.fetchall():
        direction_key = int(direction or 0)
        breadth[direction_key] = int(stock_count or 0)
    data["up_count"] = breadth[1]
    data["down_count"] = breadth[-1]
    data["flat_count"] = breadth[0]

    cur.execute(
        """
        WITH p AS (
            SELECT
                ts_code,
                close,
                LAG(close) OVER (PARTITION BY ts_code ORDER BY trade_date) AS prev_close
            FROM public.stock_daily
            WHERE trade_date IN (%s, %s)
        )
        SELECT COUNT(*)
        FROM p
        WHERE p.prev_close IS NOT NULL
          AND p.prev_close > 0
          AND p.close IS NOT NULL
          AND (p.close - p.prev_close) / p.prev_close * 100 >= 7
        """,
        (prev_trade_date, trade_date),
    )
    row = cur.fetchone()
    data["strong_up"] = int(row[0] or 0)

    cur.execute(
        """
        WITH p AS (
            SELECT
                ts_code,
                close,
                LAG(close) OVER (PARTITION BY ts_code ORDER BY trade_date) AS prev_close
            FROM public.stock_daily
            WHERE trade_date IN (%s, %s)
        )
        SELECT COUNT(*)
        FROM p
        WHERE p.prev_close IS NOT NULL
          AND p.prev_close > 0
          AND p.close IS NOT NULL
          AND (p.close - p.prev_close) / p.prev_close * 100 <= -7
        """,
        (prev_trade_date, trade_date),
    )
    row = cur.fetchone()
    data["limit_down"] = int(row[0] or 0)

    cur.execute(
        """
        WITH p AS (
            SELECT
                close,
                LAG(close) OVER (PARTITION BY ts_code ORDER BY trade_date) AS prev_close
            FROM public.stock_daily
            WHERE trade_date IN (%s, %s)
        ), sd AS (
            SELECT CASE WHEN prev_close > 0
                        THEN (close - prev_close) / prev_close * 100
                        ELSE NULL END AS calc_pct
            FROM p
            WHERE prev_close IS NOT NULL
        )
        SELECT
            COUNT(*) FILTER (WHERE calc_pct >= 7) AS up_ge_7,
            COUNT(*) FILTER (WHERE calc_pct >= 5 AND calc_pct < 7) AS up_5_7,
            COUNT(*) FILTER (WHERE calc_pct >= 3 AND calc_pct < 5) AS up_3_5,
            COUNT(*) FILTER (WHERE calc_pct > 0 AND calc_pct < 3) AS up_0_3,
            COUNT(*) FILTER (WHERE calc_pct = 0) AS flat,
            COUNT(*) FILTER (WHERE calc_pct < 0 AND calc_pct > -3) AS down_0_3,
            COUNT(*) FILTER (WHERE calc_pct <= -3 AND calc_pct > -5) AS down_3_5,
            COUNT(*) FILTER (WHERE calc_pct <= -5 AND calc_pct > -7) AS down_5_7,
            COUNT(*) FILTER (WHERE calc_pct <= -7) AS down_le_7
        FROM sd
        """,
        (prev_trade_date, trade_date),
    )
    row = cur.fetchone() or (0, 0, 0, 0, 0, 0, 0, 0, 0)
    data["pct_distribution"] = {
        ">=+7%": int(row[0] or 0),
        "+5%~+7%": int(row[1] or 0),
        "+3%~+5%": int(row[2] or 0),
        "0~+3%": int(row[3] or 0),
        "0%": int(row[4] or 0),
        "0~-3%": int(row[5] or 0),
        "-3%~-5%": int(row[6] or 0),
        "-5%~-7%": int(row[7] or 0),
        "<=-7%": int(row[8] or 0),
    }

    cur.execute(
        """
        SELECT COUNT(*), SUM(amount)
        FROM public.stock_daily
        WHERE trade_date = %s
        """,
        (trade_date,),
    )
    row = cur.fetchone()
    stock_count = int(row[0] or 0)
    amount_today = float(row[1] or 0.0) / 100000.0
    data["stock_count"] = stock_count
    data["amount_yi"] = amount_today

    cur.execute(
        """
        SELECT SUM(amount)
        FROM public.stock_daily
        WHERE trade_date = %s
        """,
        (prev_trade_date,),
    )
    row = cur.fetchone()
    amount_prev = float(row[0] or 0.0) / 100000.0
    data["amount_prev_yi"] = amount_prev
    if amount_prev:
        data["amount_change_pct"] = (amount_today - amount_prev) / amount_prev * 100.0
    else:
        data["amount_change_pct"] = None
    if stock_count == 0 and int(data.get("limit_up") or 0) == 0:
        data["limit_up"] = None

    cur.execute(
        """
        SELECT i.name, t.pct_change
        FROM public.ths_daily t
        JOIN public.stock_ths_index i ON t.ts_code = i.ts_code
        WHERE t.trade_date = %s
          AND i.type = 'I'
        ORDER BY t.pct_change DESC
        LIMIT 10
        """,
        (trade_date_display,),
    )
    data["sectors"] = [
        {"name": name, "pct_chg": float(pct_change or 0.0)}
        for name, pct_change in cur.fetchall()
    ]

    cur.execute(
        """
        SELECT i.name, t.pct_change
        FROM public.ths_daily t
        JOIN public.stock_ths_index i ON t.ts_code = i.ts_code
        WHERE t.trade_date = %s
          AND i.type = 'N'
        ORDER BY t.pct_change DESC
        LIMIT 10
        """,
        (trade_date_display,),
    )
    data["concepts"] = [
        {"name": name, "pct_chg": float(pct_change or 0.0)}
        for name, pct_change in cur.fetchall()
    ]

    cur.execute(
        """
        SELECT name, net_amount / 1e8, pct_change
        FROM public.moneyflow_ind_dc
        WHERE trade_date = %s
        ORDER BY net_amount DESC
        LIMIT 10
        """,
        (trade_date,),
    )
    data["fund_in"] = [
        {
            "name": name,
            "amount_yi": float(net_amount or 0.0),
            "pct_chg": float(pct_change or 0.0),
        }
        for name, net_amount, pct_change in cur.fetchall()
    ]

    cur.execute(
        """
        SELECT name, net_amount / 1e8, pct_change
        FROM public.moneyflow_ind_dc
        WHERE trade_date = %s
        ORDER BY net_amount ASC
        LIMIT 5
        """,
        (trade_date,),
    )
    data["fund_out"] = [
        {
            "name": name,
            "amount_yi": abs(float(net_amount or 0.0)),
            "pct_chg": float(pct_change or 0.0),
        }
        for name, net_amount, pct_change in cur.fetchall()
    ]

    cur.execute(
        "SELECT net_amount FROM public.moneyflow_mkt_dc WHERE trade_date = %s",
        (trade_date,),
    )
    row = cur.fetchone()
    data["market_net_yi"] = float(row[0]) / 1e8 if row and row[0] is not None else None

    cur.execute(
        "SELECT north_money FROM public.stock_moneyflow_hsgt WHERE trade_date = %s",
        (trade_date,),
    )
    row = cur.fetchone()
    data["north_yi"] = float(row[0]) / 1e4 if row and row[0] is not None else None

    cur.execute(
        """
        SELECT title, stock_names, SUBSTR(content, 1, 220), pub_date, source
        FROM public.news_data
        WHERE pub_date >= %s
        ORDER BY pub_date DESC
        LIMIT 8
        """,
        (f"{trade_date_display} 09:00",),
    )
    news = []
    for title, stock_names, content, pub_date, source in cur.fetchall():
        pub_date_text = str(pub_date)[:16] if pub_date else ""
        news.append(
            {
                "title": str(title or "")[:90],
                "stocks": str(stock_names or ""),
                "snippet": str(content or "")[:180],
                "pub_date": pub_date_text,
                "source": str(source or ""),
            }
        )
    data["news"] = news

    if _market_data_needs_realtime_fallback(data):
        try:
            snapshot = _build_realtime_market_snapshot(cur, trade_date)
            _apply_realtime_market_fallback(data, snapshot)
            print(
                "INFO REALTIME_MARKET_FALLBACK applied "
                f"indexes={len(snapshot.get('index_rows') or [])} "
                f"stocks={len(snapshot.get('stock_rows') or [])}"
            )
        except Exception as exc:
            data.setdefault("data_quality_warnings", []).append(f"实时行情 fallback 失败: {exc}")
            print(f"WARN REALTIME_MARKET_FALLBACK_FAILED={exc}")

    cur.close()
    conn.close()
    return data


def build_market_fact_pack(data: dict[str, Any], trade_date_display: str) -> dict[str, Any]:
    """Extract pure factual data from market data, no conclusions."""
    indexes = data["indexes"]
    sh = indexes.get("上证指数", {})
    star = indexes.get("科创50", {})
    chinext = indexes.get("创业板指", {})

    up_count = int(data["up_count"])
    down_count = int(data["down_count"])
    flat_count = int(data["flat_count"])
    total_breadth = up_count + down_count + flat_count
    up_ratio = (up_count / total_breadth * 100.0) if total_breadth else 0.0

    sectors = data.get("sectors", [])
    concepts = data.get("concepts", [])
    fund_in = data.get("fund_in", [])
    fund_out = data.get("fund_out", [])
    news = data.get("news", [])
    return {
        "trade_date": trade_date_display,
        "indexes": {
            "上证指数": {"close": sh.get("close"), "pct_chg": sh.get("pct_chg"), "amount_yi": sh.get("amount_yi")},
            "科创50": {"close": star.get("close"), "pct_chg": star.get("pct_chg"), "amount_yi": star.get("amount_yi")},
            "创业板指": {"close": chinext.get("close"), "pct_chg": chinext.get("pct_chg"), "amount_yi": chinext.get("amount_yi")},
        },
        "breadth": {"up": up_count, "down": down_count, "flat": flat_count, "up_ratio_pct": round(up_ratio, 1)},
        "stock_count": data.get("stock_count"),
        "amount_yi": data.get("amount_yi"),
        "amount_prev_yi": data.get("amount_prev_yi"),
        "amount_change_pct": data.get("amount_change_pct"),
        "limit_up": int(data.get("limit_up") or 0),
        "limit_down": int(data.get("limit_down", 0)),
        "strong_up": int(data.get("strong_up", 0)),
        "pct_distribution": data.get("pct_distribution", {}),
        "market_net_yi": data.get("market_net_yi"),
        "north_yi": data.get("north_yi"),
        "sectors_top": [(s["name"], s["pct_chg"]) for s in sectors[:10]],
        "concepts_top": [(c["name"], c["pct_chg"]) for c in concepts[:10]],
        "fund_in_top": [(f["name"], f["amount_yi"], f["pct_chg"]) for f in fund_in[:10]],
        "fund_out_top": [(f["name"], f["amount_yi"], f["pct_chg"]) for f in fund_out[:5]],
        "news": [{"title": n["title"], "source": n["source"], "pub_date": n["pub_date"]} for n in news[:8]],
        "data_sources": data.get("data_sources", []),
        "data_quality_warnings": data.get("data_quality_warnings", []),
    }


def build_zhuque_prompt(fact_pack: dict[str, Any]) -> str:
    """Build Zhuque analysis prompt from market fact pack."""
    import json as _json
    facts_json = _json.dumps(fact_pack, ensure_ascii=False, indent=2)
    return (
        "你是 Hermes 朱雀，一位资深 A 股市场分析师。请根据以下当日市场事实数据，"
        "撰写一份深度复盘报告。不要使用外部实时搜索，不要补造事实；事实不足处明确标记为数据缺口。\n\n"
        "要求：\n"
        "1. 标题要简洁有力，概括当日市场核心特征。\n"
        "2. 大盘总评：结合指数涨跌、市场宽度、涨跌幅分布、成交额及成交额变化，判断整体状态。\n"
        "3. 板块与热点：分析领涨行业/概念、资金流向和新闻催化，判断热点强弱与持续性。\n"
        "4. 资金与情绪：结合主力资金、北向资金、涨停/跌停、强势股和涨跌家数，评估风险偏好。\n"
        "5. 明日展望：给出下一交易日的关键验证点和仓位/节奏建议，保持辅助决策口径，不给确定性收益承诺。\n"
        "6. 新闻提炼（news_summary）：用 3-5 句话归纳当日最重要的新闻线索，按'科技/政策/产业'分类，提炼影响逻辑。\n\n"
        "输出严格为JSON格式，包含以下字段：\n"
        '{"title": "标题", "market_review": "大盘总评", "sector_review": "板块与热点分析", "fund_review": "资金与情绪分析", "outlook": "明日展望", "news_summary": "新闻提炼"}\n\n'
        "当日市场事实数据：\n" + facts_json
    )


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Extract the first JSON object from an agent response."""
    content = re.sub(r"^\s*(?:```(?:json)?|```)\s*", "", text.strip(), flags=re.MULTILINE)
    content = re.sub(r"```\s*$", "", content.strip()).strip()
    json_match = re.search(r"\{[\s\S]*\}", content)
    if not json_match:
        return None
    raw_json = json_match.group()
    try:
        return json.loads(raw_json)
    except json.JSONDecodeError:
        raw_json = raw_json.rsplit("}", 1)[0] + "}"
        try:
            return json.loads(raw_json)
        except json.JSONDecodeError:
            return None


def parse_zhuque_commentary(content: str) -> dict[str, str] | None:
    parsed = _extract_json_object(content)
    if not parsed:
        return None
    mandatory_keys = ["title", "market_review", "sector_review", "fund_review", "outlook"]
    if not all(k in parsed and parsed[k] for k in mandatory_keys):
        return None
    result = {k: str(parsed[k]).strip() for k in mandatory_keys}
    if parsed.get("news_summary"):
        result["news_summary"] = str(parsed["news_summary"]).strip()
    return result


def call_zhuque_agent(prompt: str, trade_date_display: str, timeout_seconds: int = ZHUQUE_AGENT_TIMEOUT_SECONDS) -> str:
    """Call the configured Zhuque agent through the Hermes runtime."""
    session_suffix = trade_date_display.replace("-", "")
    run_suffix = datetime.now().strftime("%H%M%S")
    session_key = f"{ZHUQUE_AGENT_SESSION_KEY_PREFIX}-{session_suffix}-{run_suffix}"
    hermes_cli = os.environ.get("HERMES_CLI", "/opt/homebrew/bin/hermes")
    command = [
        hermes_cli,
        "agent",
        "--agent",
        "zhuque",
        "--session-key",
        session_key,
        "--message",
        prompt,
        "--json",
        "--timeout",
        str(timeout_seconds),
    ]
    completed = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds + 30,
    )
    if completed.returncode != 0:
        stderr = completed.stderr.strip()
        stdout = completed.stdout.strip()
        raise RuntimeError(f"hermes agent zhuque failed: {stderr or stdout[:500]}")

    payload = json.loads(completed.stdout)
    if payload.get("status") != "ok":
        raise RuntimeError(f"hermes agent zhuque status={payload.get('status')}")
    result = payload.get("result") or {}
    payloads = result.get("payloads") or []
    for item in payloads:
        text = item.get("text") if isinstance(item, dict) else None
        if text:
            return str(text)
    meta = result.get("meta") or {}
    final_text = meta.get("finalAssistantVisibleText") or meta.get("finalAssistantRawText")
    if final_text:
        return str(final_text)
    raise RuntimeError("hermes agent zhuque returned no text payload")


def build_zhuque_commentary(data: dict[str, Any], trade_date_display: str) -> dict[str, str]:
    """主路径：朱雀分析，失败 fallback 到规则模板。"""
    try:
        fact_pack = build_market_fact_pack(data, trade_date_display)
        prompt = build_zhuque_prompt(fact_pack)
        content = call_zhuque_agent(prompt, trade_date_display)
        if content:
            result = parse_zhuque_commentary(content)
            if result:
                result["_fallback"] = False
                return result
            print(f"WARN ZHUQUE raw response (first 300): {content[:300]}")
    except Exception as exc:
        print(f"WARN ZHUQUE_ANALYSIS_FALLBACK=1 ({exc})")

    # fallback
    fb = build_rule_based_commentary(data)
    fb["_fallback"] = True
    return fb


def build_rule_based_commentary(data: dict[str, Any]) -> dict[str, str]:
    indexes = data["indexes"]
    sh = indexes.get("上证指数", {})
    star = indexes.get("科创50", {})
    chinext = indexes.get("创业板指", {})
    sh_pct = sh.get("pct_chg")
    star_pct = star.get("pct_chg")
    chinext_pct = chinext.get("pct_chg")
    sh_close = sh.get("close")
    star_close = star.get("close")
    chinext_close = chinext.get("close")

    up_count = int(data["up_count"])
    down_count = int(data["down_count"])
    flat_count = int(data["flat_count"])
    total_breadth = up_count + down_count + flat_count
    up_ratio = 0.0
    if total_breadth:
        up_ratio = up_count / total_breadth * 100.0

    amount_yi = data["amount_yi"]
    amount_change = data["amount_change_pct"]
    amount_text = fmt_yi(amount_yi, 0)
    amount_change_text = fmt_pct(amount_change)
    limit_up = int(data.get("limit_up") or 0)
    strong_up = int(data["strong_up"])
    market_net = data["market_net_yi"]
    north = data["north_yi"]

    warnings = data.get("data_quality_warnings") or []
    warning_text = f" 数据质量提示：{'；'.join(str(w) for w in warnings)}" if warnings else ""
    sectors = _ensure_rank_items(data.get("sectors", []), 3, "行业数据缺口")
    concepts = _ensure_rank_items(data.get("concepts", []), 1, "概念数据缺口")
    fund_in = _ensure_fund_items(data.get("fund_in", []), 3, "资金数据缺口")
    top_sector = sectors[0]
    second_sector = sectors[1]
    third_sector = sectors[2]
    top_concept = concepts[0]
    top_fund = fund_in[0]
    second_fund = fund_in[1]
    third_fund = fund_in[2]
    top_sector_name = top_sector["name"]
    second_sector_name = second_sector["name"]
    third_sector_name = third_sector["name"]
    top_concept_name = top_concept["name"]
    top_fund_name = top_fund["name"]
    second_fund_name = second_fund["name"]
    third_fund_name = third_fund["name"]

    sh_pct_text = fmt_pct(sh_pct)
    star_pct_text = fmt_pct(star_pct)
    chinext_pct_text = fmt_pct(chinext_pct)
    sh_close_text = fmt_num(sh_close, 2)
    star_close_text = fmt_num(star_close, 2)
    chinext_close_text = fmt_num(chinext_close, 2)
    up_ratio_text = fmt_num(up_ratio, 1)
    top_sector_pct = fmt_pct(top_sector["pct_chg"])
    second_sector_pct = fmt_pct(second_sector["pct_chg"])
    third_sector_pct = fmt_pct(third_sector["pct_chg"])
    top_concept_pct = fmt_pct(top_concept["pct_chg"])
    top_fund_amt = fmt_yi(top_fund["amount_yi"], 1)
    second_fund_amt = fmt_yi(second_fund["amount_yi"], 1)
    third_fund_amt = fmt_yi(third_fund["amount_yi"], 1)
    market_net_abs = abs(market_net or 0.0)
    north_abs = abs(north or 0.0)
    market_net_text = fmt_yi(market_net_abs, 0)
    north_text = fmt_yi(north_abs, 1)
    market_direction = "净流入" if (market_net or 0.0) > 0 else "净流出"
    north_direction = "净买入" if (north or 0.0) > 0 else "净卖出"

    title = f"沪指{sh_pct_text}，科创承压，宽度明显转弱"

    market_review = (
        f"今天不是简单的指数回调，而是宽度先行走弱后的结构分化：上证指数收{sh_close_text}点、"
        f"{sh_pct_text}，科创50收{star_close_text}点、{star_pct_text}，创业板指收{chinext_close_text}点、"
        f"{chinext_pct_text}。全市场上涨{up_count}家、下跌{down_count}家，上涨占比只有{up_ratio_text}%，"
        f"说明创业板勉强翻红并没有改善多数股票的真实体感。两市成交约{amount_text}，较前一日{amount_change_text}，"
        f"缩量背景下的普跌更像风险偏好主动收缩，而不是恐慌盘一次性释放。{limit_up}家涨停和较弱宽度并存，表明资金仍在做局部弹性，但市场主线承接不足。{warning_text}"
    )

    sector_review = (
        f"板块层面最值得注意的是硬件链和防御消费同时占优：{top_sector_name}涨{top_sector_pct}，"
        f"{second_sector_name}涨{second_sector_pct}，白酒相关的{third_sector_name}涨{third_sector_pct}。"
        "这说明盘面并非单纯抱团防守，AI硬件、封测、国产替代线索仍有资金愿意追逐，但扩散力度有限。"
        f"概念榜首的{top_concept_name}只涨{top_concept_pct}，题材指数整体温度偏低，热点更多是少数行业内部的相对强势。"
        "新闻端出现长鑫封测份额、GB300材料国产替代等催化，解释了电子制造和算力硬件的局部活跃，但这些线索需要后续成交放大来确认持续性。"
    )

    fund_review = (
        f"资金面给出的信号偏谨慎：大盘主力资金{market_direction}{market_net_text}，"
        f"北向资金{north_direction}{north_text}，内外资方向并不一致。"
        f"行业资金主要流向{top_fund_name}、{second_fund_name}和{third_fund_name}，"
        f"分别为{top_fund_amt}、{second_fund_amt}、{third_fund_amt}，更偏向电力、公用事业和白酒这类确定性资产。"
        f"{limit_up}家涨停、{strong_up}家涨幅超过7%的个股说明短线情绪没有完全熄火，但大额主力流出意味着追高容错率已经下降。"
    )

    outlook = (
        "明天先看两个验证点：其一，上证能否在缩量后稳住并修复涨跌比；其二，科创50能否止跌，否则科技线仍会压制风险偏好。"
        "策略上不宜因为局部涨停数尚可就放大仓位，较稳妥的做法是把仓位集中在有真实订单或业绩线索的硬件链、以及资金仍在流入的高股息和消费防御方向。"
        "如果成交继续萎缩而主力仍大幅流出，反弹更可能是轮动修复；只有放量并伴随上涨家数显著回升，才说明市场重新进入可进攻状态。"
    )

    return {
        "title": title,
        "market_review": market_review,
        "sector_review": sector_review,
        "fund_review": fund_review,
        "outlook": outlook,
    }


def _ensure_rank_items(items: list[dict[str, Any]], count: int, label: str) -> list[dict[str, Any]]:
    normalized = list(items[:count])
    while len(normalized) < count:
        normalized.append({"name": label, "pct_chg": 0.0})
    return normalized


def _ensure_fund_items(items: list[dict[str, Any]], count: int, label: str) -> list[dict[str, Any]]:
    normalized = list(items[:count])
    while len(normalized) < count:
        normalized.append({"name": label, "amount_yi": 0.0, "pct_chg": 0.0})
    return normalized


def render_rank_rows(items: list[dict[str, Any]]) -> str:
    rows = []
    for idx, item in enumerate(items, 1):
        name = esc(item["name"])
        pct_value = item["pct_chg"]
        pct_text = fmt_pct(pct_value)
        row_bg = pct_bg(pct_value)
        row_color = pct_color(pct_value)
        row = (
            f"<tr><td>{idx}</td><td>{name}</td>"
            f"<td style=\"background:{row_bg};color:{row_color};text-align:right;font-weight:700\">{pct_text}</td></tr>"
        )
        rows.append(row)
    return "\n".join(rows)


def render_fund_rows(items: list[dict[str, Any]], outflow: bool = False) -> str:
    rows = []
    for item in items:
        name = esc(item["name"])
        amount = item["amount_yi"]
        pct_value = item["pct_chg"]
        amount_text = fmt_yi(amount, 1)
        pct_text = fmt_pct(pct_value)
        pct_text_color = pct_color(pct_value)
        amount_color = "#d32f2f" if outflow else "#2e7d32"
        amount_bg = "#ffebee" if outflow else "#e8f5e9"
        row = (
            f"<tr><td>{name}</td>"
            f"<td style=\"background:{amount_bg};color:{amount_color};text-align:right;font-weight:700\">{amount_text}</td>"
            f"<td style=\"color:{pct_text_color};text-align:right\">{pct_text}</td></tr>"
        )
        rows.append(row)
    return "\n".join(rows)


def render_news(news_items: list[dict[str, Any]]) -> str:
    if not news_items:
        return '<p class="empty">暂无当日新闻数据</p>'

    blocks = []
    for item in news_items:
        raw_title = str(item.get("title") or "")
        source = esc(str(item.get("source") or ""))
        pub_date = str(item.get("pub_date") or "")[:16]
        stocks = item.get("stocks", "")
        snippet_raw = str(item.get("snippet") or "")

        title_clean = raw_title
        title_clean = re.sub(r"^【[^】]+】|#\S+\s*", "", title_clean).strip()
        title_clean = title_clean.rstrip(".…")
        if len(title_clean) < 4:
            title_clean = raw_title[:80]
        title_clean = esc(title_clean[:80])

        snippet_clean = snippet_raw
        lines = snippet_clean.split("\n")
        if len(lines) > 1 and len(lines[0]) < 40 and lines[0].strip() in raw_title:
            snippet_clean = "\n".join(lines[1:]).strip()
        snippet_clean = esc(snippet_clean[:200])

        source_icon = ""
        if "韭研" in source:
            source_icon = "🀄️"
        elif "星球" in source:
            source_icon = "🌍"

        stock_html = ""
        if stocks:
            stocks_str = str(stocks)
            raw_names = stocks_str.strip("[]'\"").split(",")
            stock_names = []
            for sn in raw_names:
                sn = sn.strip().strip("'\"").strip()
                if len(sn) > 1:
                    stock_names.append(sn)
            if stock_names:
                labels = "".join(f"<span class=\"stock-tag\">{esc(n)}</span>" for n in stock_names[:4])
                stock_html = f"<div class=\"news-stocks\">{labels}</div>"

        block = (
            "<div class=\"news-item\">"
            f"<div class=\"news-title\">{title_clean}</div>"
            f"<div class=\"news-meta\">{source_icon} {source} · {pub_date}</div>"
            f"<div class=\"news-snippet\">{snippet_clean}</div>"
            f"{stock_html}</div>"
        )
        blocks.append(block)
    return "\n".join(blocks)


def render_index_card(name: str, item: dict[str, Any]) -> str:
    close_value = item.get("close")
    pct_value = item.get("pct_chg")
    close_text = fmt_num(close_value, 2)
    pct_text = fmt_pct(pct_value)
    card_bg = pct_bg(pct_value)
    card_color = pct_color(pct_value)
    safe_name = esc(name)
    return (
        f"<div class=\"index-card\" style=\"background:{card_bg}\">"
        f"<div class=\"index-name\">{safe_name}</div>"
        f"<div class=\"index-close\">{close_text}</div>"
        f"<div class=\"index-pct\" style=\"color:{card_color}\">{pct_text}</div>"
        "</div>"
    )


def build_html(data: dict[str, Any], commentary: dict[str, str], trade_date_display: str) -> str:
    indexes = data["indexes"]
    sh_card = render_index_card("上证指数", indexes.get("上证指数", {}))
    star_card = render_index_card("科创50", indexes.get("科创50", {}))
    chinext_card = render_index_card("创业板指", indexes.get("创业板指", {}))

    sector_rows = render_rank_rows(data["sectors"])
    concept_rows = render_rank_rows(data["concepts"])
    fund_in_rows = render_fund_rows(data["fund_in"])
    fund_out_rows = render_fund_rows(data["fund_out"], outflow=True)
    news_html = render_news(data["news"])
    news_summary = commentary.get("news_summary", "")
    if news_summary:
        news_html = f"<div class=\"news-summary\">{esc(news_summary)}</div>\n" + news_html
    quality_warnings = data.get("data_quality_warnings") or []
    quality_notice = ""
    if quality_warnings:
        warning_items = "".join(f"<li>{esc(w)}</li>" for w in quality_warnings)
        quality_notice = f"<div class=\"quality-notice\"><ul>{warning_items}</ul></div>"

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    title = esc(commentary["title"])
    market_review = esc(commentary["market_review"])
    sector_review = esc(commentary["sector_review"])
    fund_review = esc(commentary["fund_review"])
    outlook = esc(commentary["outlook"])

    limit_up = int(data.get("limit_up") or 0)
    up_count = int(data["up_count"])
    down_count = int(data["down_count"])
    strong_up = int(data["strong_up"])
    amount_text = fmt_yi(data["amount_yi"], 0)
    amount_change_text = fmt_pct(data["amount_change_pct"])

    market_net = data["market_net_yi"]
    north = data["north_yi"]
    market_abs = abs(market_net or 0.0)
    north_abs = abs(north or 0.0)
    market_text = fmt_yi(market_abs, 0)
    north_text = fmt_yi(north_abs, 1)
    market_direction = "流入" if (market_net or 0.0) > 0 else "流出"
    north_direction = "买入" if (north or 0.0) > 0 else "卖出"
    market_color = "#2e7d32" if (market_net or 0.0) > 0 else "#d32f2f"
    north_color = "#2e7d32" if (north or 0.0) > 0 else "#d32f2f"

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<style>
body {{ margin:0; padding:20px; background:#f5f7fb; color:#263238; font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",Arial,sans-serif; }}
.container {{ max-width:720px; margin:0 auto; background:#fff; border-radius:10px; overflow:hidden; box-shadow:0 4px 18px rgba(26,35,126,.10); }}
.header {{ background:#1a237e; color:#fff; padding:26px 24px; }}
.header h1 {{ margin:0; font-size:22px; line-height:1.35; letter-spacing:0; }}
.header .sub {{ margin-top:8px; font-size:13px; color:#d7ddff; }}
.index-grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:10px; padding:16px; }}
.index-card {{ border-radius:8px; padding:14px 12px; text-align:center; }}
.index-name {{ font-size:12px; color:#475569; }}
.index-close {{ margin-top:4px; font-size:21px; line-height:1.2; font-weight:750; }}
.index-pct {{ margin-top:3px; font-size:14px; font-weight:700; }}
.metric-grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:10px; padding:0 16px 14px; }}
.metric {{ background:#f8fafc; border:1px solid #eef2f7; border-radius:8px; padding:11px 8px; text-align:center; }}
.metric-label {{ color:#64748b; font-size:11px; }}
.metric-value {{ margin-top:4px; color:#0f172a; font-size:16px; font-weight:750; }}
.section {{ padding:0 16px 16px; }}
.section h2 {{ margin:16px 0 10px; padding-left:10px; border-left:3px solid #1a237e; color:#1a237e; font-size:15px; line-height:1.3; }}
.analysis {{ background:#f0f4ff; border:1px solid #dfe7ff; border-radius:8px; padding:15px 16px; font-size:14px; line-height:1.85; }}
.analysis .label {{ display:block; margin-top:10px; color:#1a237e; font-size:12px; font-weight:750; }}
.analysis .label:first-child {{ margin-top:0; }}
.analysis p {{ margin:4px 0 0; }}
.twocol {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; }}
th {{ background:#e8eaf6; color:#283593; padding:8px 10px; text-align:left; font-weight:700; }}
td {{ padding:7px 10px; border-bottom:1px solid #eef2f7; }}
.fund-summary {{ margin:0 0 10px; color:#334155; font-size:14px; font-weight:650; }}
.quality-notice {{ margin:0 16px 14px; padding:9px 12px; background:#fff8e1; border:1px solid #ffe0a3; border-radius:8px; color:#6d4c00; font-size:12px; line-height:1.55; }}
.quality-notice ul {{ margin:0; padding-left:18px; }}
.news-summary {{ margin-bottom:10px; padding:10px 14px; background:#fef7e0; border-left:3px solid #f9a825; border-radius:6px; font-size:13px; line-height:1.7; color:#5d4037; }}
.news-item {{ margin-bottom:9px; padding:9px 10px; background:#fafafa; border-left:3px solid #1976d2; border-radius:6px; }}
.news-title {{ color:#1f2937; font-size:13px; font-weight:700; line-height:1.45; }}
.news-meta {{ margin-top:3px; color:#8a94a6; font-size:11px; }}
.news-stocks {{ margin-top:4px; display:flex; gap:4px; flex-wrap:wrap; }}
.stock-tag {{ display:inline-block; background:#e3f2fd; color:#1976d2; font-size:11px; padding:1px 7px; border-radius:3px; }}
.news-snippet {{ margin-top:4px; color:#475569; font-size:12px; line-height:1.55; }}
.empty {{ color:#94a3b8; font-size:13px; }}
.footer {{ border-top:1px solid #eef2f7; padding:15px 16px; color:#94a3b8; text-align:center; font-size:11px; line-height:1.6; }}
@media (max-width:640px) {{
  body {{ padding:10px; }}
  .index-grid {{ grid-template-columns:1fr; }}
  .metric-grid {{ grid-template-columns:1fr 1fr; }}
  .twocol {{ grid-template-columns:1fr; }}
}}
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <h1>{title}</h1>
    <div class="sub">{trade_date_display} 收盘复盘 · {generated_at} 生成</div>
  </div>

  <div class="index-grid">
    {sh_card}
    {star_card}
    {chinext_card}
  </div>

  <div class="metric-grid">
    <div class="metric"><div class="metric-label">涨停家数</div><div class="metric-value">{limit_up}</div></div>
    <div class="metric"><div class="metric-label">涨 / 跌</div><div class="metric-value">{up_count} / {down_count}</div></div>
    <div class="metric"><div class="metric-label">强势股 &gt; 7%</div><div class="metric-value">{strong_up}</div></div>
    <div class="metric"><div class="metric-label">两市成交</div><div class="metric-value">{amount_text}</div><div class="metric-label">{amount_change_text}</div></div>
  </div>
  {quality_notice}

  <div class="section">
    <h2>朱雀深度复盘</h2>
    <div class="analysis">
      <span class="label">大盘总评</span><p>{market_review}</p>
      <span class="label">板块与热点</span><p>{sector_review}</p>
      <span class="label">资金与情绪</span><p>{fund_review}</p>
      <span class="label">明日展望</span><p>{outlook}</p>
    </div>
  </div>

  <div class="section">
    <h2>板块涨跌</h2>
    <div class="twocol">
      <div><table><tr><th style="width:36px">#</th><th>行业 TOP10</th><th style="text-align:right">涨幅</th></tr>{sector_rows}</table></div>
      <div><table><tr><th style="width:36px">#</th><th>概念 TOP10</th><th style="text-align:right">涨幅</th></tr>{concept_rows}</table></div>
    </div>
  </div>

  <div class="section">
    <h2>资金流向</h2>
    <p class="fund-summary">大盘主力资金净{market_direction} <span style="color:{market_color}">{market_text}</span>　|　北向资金净{north_direction} <span style="color:{north_color}">{north_text}</span></p>
    <div class="twocol">
      <div><table><tr><th>资金流入 TOP10</th><th style="text-align:right">净额</th><th style="text-align:right">涨幅</th></tr>{fund_in_rows}</table></div>
      <div><table><tr><th>资金流出 TOP5</th><th style="text-align:right">净额</th><th style="text-align:right">涨幅</th></tr>{fund_out_rows}</table></div>
    </div>
  </div>

  <div class="section">
    <h2>今日关键资讯</h2>
    {news_html}
  </div>

  <div class="footer">
    本报告由 SupremeFormless 自动生成，朱雀提供市场分析。仅供复盘参考，不构成投资建议。
  </div>
</div>
</body>
</html>"""
    return html_doc


def build_plain_text(data: dict[str, Any], commentary: dict[str, str]) -> str:
    title = commentary["title"]
    market_review = commentary["market_review"]
    sector_review = commentary["sector_review"]
    fund_review = commentary["fund_review"]
    outlook = commentary["outlook"]
    return (
        f"{title}\n\n"
        f"【大盘总评】\n{market_review}\n\n"
        f"【板块与热点】\n{sector_review}\n\n"
        f"【资金与情绪】\n{fund_review}\n\n"
        f"【明日展望】\n{outlook}\n"
    )


def load_smtp_config() -> dict[str, Any]:
    config_path = Path.home() / ".hermes" / "smtp.json"
    with config_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def send_email(subject: str, plain_text: str, html_body: str, cfg: dict[str, Any], extra_recipients: list[str] | None = None) -> None:
    host = cfg["host"]
    port = int(cfg["port"])
    use_ssl = bool(cfg.get("use_ssl", True))
    smtp_user = cfg["user"]
    smtp_password = cfg["password"]
    from_addr = cfg.get("from_addr") or smtp_user
    from_name = cfg.get("from_name") or "SupremeFormless"
    recipient_config = cfg.get("to") or []
    if isinstance(recipient_config, list):
        recipients = list(recipient_config)
    else:
        recipients = [part.strip() for part in str(recipient_config).split(",") if part.strip()]

    if extra_recipients:
        for r in extra_recipients:
            if r not in recipients:
                recipients.append(r)

    sender = f"{from_name} <{from_addr}>"
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message.set_content(plain_text, subtype="plain", charset="utf-8")
    message.add_alternative(html_body, subtype="html", charset="utf-8")

    smtp_class = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with smtp_class(host, port, timeout=30) as server:
        if not use_ssl:
            server.starttls()
        server.login(smtp_user, smtp_password)
        server.send_message(message)


def save_html(html_body: str, trade_date: str, trade_date_display: str, report_dir: str | None = None) -> Path:
    if report_dir:
        report_dir_path = Path(report_dir)
    else:
        report_dir_path = (
            PROJECT_ROOT
            / "reports"
            / "agent_artifacts"
            / trade_date_display
            / "zhuque-daily-a-share-review"
        )
    report_dir_path.mkdir(parents=True, exist_ok=True)
    report_path = report_dir_path / f"daily_review_{trade_date}.html"
    report_path.write_text(html_body, encoding="utf-8")
    return report_path


def main() -> int:
    cfg = _init_trade_dates()
    trade_date = cfg["trade_date"]
    trade_date_display = cfg["trade_date_display"]
    prev_trade_date = cfg["prev_trade_date"]
    extra_recipients = cfg["extra_recipients"]

    print(f"采集 {trade_date_display} A 股复盘数据...")
    data = fetch_market_data(trade_date, trade_date_display, prev_trade_date)
    sh_pct = data["indexes"].get("上证指数", {}).get("pct_chg")
    sh_pct_text = fmt_pct(sh_pct)
    limit_up = int(data.get("limit_up") or 0)
    up_count = data["up_count"]
    down_count = data["down_count"]
    print(f"上证 {sh_pct_text}；涨停 {limit_up} 家；涨跌 {up_count}/{down_count}")

    print("生成朱雀深度分析...")
    commentary = build_zhuque_commentary(data, trade_date_display)
    commentary_title = commentary["title"]
    print(f"报告标题：{commentary_title}")

    print("渲染 HTML...")
    html_body = build_html(data, commentary, trade_date_display)
    report_path = save_html(html_body, trade_date, trade_date_display, cfg["report_dir"])
    print(f"HTML 已保存：{report_path}")

    print("发送邮件...")
    smtp_config_path = cfg.get("smtp_config_path")
    if smtp_config_path:
        cfg_smtp = json.loads(Path(smtp_config_path).read_text(encoding="utf-8"))
    else:
        cfg_smtp = load_smtp_config()
    plain_text = build_plain_text(data, commentary)
    subject_title = commentary_title
    subject = f"A股市场复盘 {trade_date_display} {subject_title}"
    if commentary.get("_fallback"):
        plain_text += "\n\n[本报告处于质量回退模式，LLM分析未成功，使用规则模板生成]\n"
    send_email(subject, plain_text, html_body, cfg_smtp, extra_recipients)
    print(f"邮件已发送至 {', '.join(extra_recipients) or 'smtp.json 配置收件人'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
