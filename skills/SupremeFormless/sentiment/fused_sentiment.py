#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""雪球 × 韭研公社个股情绪融合接口。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.sentiment.portfolio_stocks import load_portfolio_stocks

SOURCE_WEIGHTS = {
    "xueqiu": 0.45,  # 更实时、讨论频率高
    "jiuyan": 0.30,  # 文章更深，但频率低
    "weibo": 0.25,   # 散户情绪风向标，覆盖面广
}


def _safe_json(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return default


def _label(score: float) -> str:
    if score >= 30:
        return "strongly_bullish"
    if score >= 10:
        return "bullish"
    if score <= -30:
        return "strongly_bearish"
    if score <= -10:
        return "bearish"
    return "neutral"


def _read_rows(ts_codes: list[str]) -> dict[str, dict[str, dict[str, Any]]]:
    if not ts_codes:
        return {}
    rows_by_code: dict[str, dict[str, dict[str, Any]]] = {}
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT ON (ts_code, source)
                       ts_code, source, sentiment_score, sentiment_label,
                       bullish, bearish, neutral, total_posts, relevant_posts,
                       topics, sample_comments, updated_at
                FROM sf.stock_social_sentiment
                WHERE ts_code = ANY(%s)
                  AND trade_date = CURRENT_DATE
                  AND source IN ('xueqiu', 'jiuyan', 'weibo')
                ORDER BY ts_code, source, updated_at DESC
                """,
                (ts_codes,),
            )
            for row in cur.fetchall():
                code = str(row["ts_code"])
                source = str(row["source"])
                item = dict(row)
                item["topics"] = _safe_json(item.get("topics"), [])
                item["sample_comments"] = _safe_json(item.get("sample_comments"), [])
                rows_by_code.setdefault(code, {})[source] = item
    return rows_by_code


def fuse_stock_sentiment(ts_code: str, source_rows: dict[str, dict[str, Any]]) -> Optional[dict[str, Any]]:
    """融合单只股票多个来源的情绪。"""
    available = {src: row for src, row in source_rows.items() if src in SOURCE_WEIGHTS and row}
    if not available:
        return None

    weight_sum = sum(SOURCE_WEIGHTS[src] for src in available)
    fused_score = sum(
        float(row.get("sentiment_score") or 0) * SOURCE_WEIGHTS[src]
        for src, row in available.items()
    ) / weight_sum

    bullish = sum(int(row.get("bullish") or 0) for row in available.values())
    bearish = sum(int(row.get("bearish") or 0) for row in available.values())
    neutral = sum(int(row.get("neutral") or 0) for row in available.values())
    total_posts = sum(int(row.get("total_posts") or 0) for row in available.values())
    relevant_posts = sum(int(row.get("relevant_posts") or 0) for row in available.values())

    topics: list[str] = []
    comments: list[str] = []
    for source in ("xueqiu", "jiuyan", "weibo"):
        row = available.get(source)
        if not row:
            continue
        for topic in row.get("topics") or []:
            topic_text = str(topic).strip()
            if topic_text and topic_text not in topics:
                topics.append(topic_text)
        for comment in row.get("sample_comments") or []:
            text = str(comment).strip()
            if text:
                comments.append(f"[{source}] {text}")

    return {
        "ts_code": ts_code,
        "source": "fused",
        "sources": sorted(available.keys()),
        "sentiment_score": round(fused_score, 1),
        "sentiment_label": _label(fused_score),
        "bullish": bullish,
        "bearish": bearish,
        "neutral": neutral,
        "total_posts": total_posts,
        "relevant_posts": relevant_posts,
        "topics": topics[:10],
        "sample_comments": comments[:6],
        "source_details": available,
    }


def get_fused_portfolio_sentiments() -> dict[str, dict[str, Any]]:
    """获取持仓 + 实盘池全部个股的融合情绪。"""
    stocks = load_portfolio_stocks()
    rows_by_code = _read_rows([stock.ts_code for stock in stocks])
    result: dict[str, dict[str, Any]] = {}
    for stock in stocks:
        fused = fuse_stock_sentiment(stock.ts_code, rows_by_code.get(stock.ts_code, {}))
        if not fused:
            continue
        fused["name"] = stock.name
        fused["pool_source"] = stock.source
        result[stock.ts_code] = fused
    return result


def get_portfolio_sentiments() -> dict[str, dict[str, Any]]:
    """兼容报告模块命名的融合入口。"""
    return get_fused_portfolio_sentiments()


if __name__ == "__main__":
    data = get_fused_portfolio_sentiments()
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
