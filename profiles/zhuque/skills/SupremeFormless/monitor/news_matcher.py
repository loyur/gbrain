#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stock-pool matching and major-news classification for EastMoney kuaixun."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .kuaixun_client import FastNewsItem

LOGGER = logging.getLogger(__name__)

MAJOR_KEYWORDS = (
    "央行",
    "证监会",
    "交易所",
    "国务院",
    "财政部",
    "发改委",
    "降准",
    "降息",
    "加息",
    "关税",
    "制裁",
    "战争",
    "冲突",
    "重组",
    "并购",
    "退市",
    "停牌",
    "复牌",
    "破产",
    "清算",
    "监管",
    "立案",
    "调查",
    "减持",
    "增持",
    "业绩预告",
    "回购",
    "汇率",
    "人民币",
)


@dataclass
class StockRef:
    ts_code: str
    name: str = ""
    sources: set[str] = field(default_factory=set)

    def merge_source(self, source: str) -> None:
        if source:
            self.sources.add(source)


@dataclass(frozen=True)
class StockHit:
    ts_code: str
    name: str
    sources: tuple[str, ...]
    match_type: str


def eastmoney_stock_to_ts_code(value: str) -> str:
    """Convert EastMoney stockList values such as 1.601360 to 601360.SH."""
    raw = str(value or "").strip()
    match = re.match(r"^(?P<market>[012])\.(?P<code>\d{6})$", raw)
    if not match:
        return ""
    suffix = {"1": "SH", "0": "SZ", "2": "BJ"}.get(match.group("market"))
    return f"{match.group('code')}.{suffix}" if suffix else ""


def load_stock_pool(db_url: str | None = None) -> dict[str, StockRef]:
    """Load stocks from portfolio holdings and trade records. This function is read-only."""
    import psycopg
    from psycopg.rows import dict_row

    from skills.SupremeFormless.core.settings import get_db_url

    pool: dict[str, StockRef] = {}
    conninfo = db_url or get_db_url()
    with psycopg.connect(conninfo, row_factory=dict_row, connect_timeout=8) as conn:
        _load_table_into_pool(
            conn,
            pool,
            schema="public",
            table="portfolio_holding",
            shares_column="shares",
            source="portfolio",
        )
        _load_stock_trades_into_pool(conn, pool)
    return pool


def _load_table_into_pool(
    conn: Any,
    pool: dict[str, StockRef],
    *,
    schema: str,
    table: str,
    shares_column: str,
    source: str,
) -> None:
    columns = _fetch_columns(conn, schema, table)
    if not columns or "ts_code" not in columns or shares_column not in columns:
        return
    name_expr = "name" if "name" in columns else "''"
    sql = (
        f"SELECT ts_code, {name_expr} AS name "
        f"FROM {schema}.{table} "
        f"WHERE COALESCE({shares_column}, 0) > 0"
    )
    if schema == "public" and table == "portfolio_holding" and "status" in columns:
        sql += " AND COALESCE(status, 'active') = 'active'"
    with conn.cursor() as cur:
        cur.execute(sql)
        for row in cur.fetchall():
            ts_code = str(row.get("ts_code") or "").strip().upper()
            if not ts_code:
                continue
            ref = pool.setdefault(ts_code, StockRef(ts_code=ts_code, name=str(row.get("name") or "").strip()))
            if not ref.name and row.get("name"):
                ref.name = str(row.get("name") or "").strip()
            ref.merge_source(source)


def _load_stock_trades_into_pool(
    conn: Any,
    pool: dict[str, StockRef],
) -> None:
    """Load distinct ts_codes from public.stock_trades as a stock-pool source."""
    columns = _fetch_columns(conn, "public", "stock_trades")
    if not columns or "ts_code" not in columns:
        return
    name_expr = "name" if "name" in columns else "''"
    sql = (
        f"SELECT DISTINCT ts_code, {name_expr} AS name "
        f"FROM public.stock_trades "
        f"WHERE ts_code IS NOT NULL AND TRIM(ts_code) <> ''"
    )
    with conn.cursor() as cur:
        cur.execute(sql)
        for row in cur.fetchall():
            ts_code = str(row.get("ts_code") or "").strip().upper()
            if not ts_code:
                continue
            ref = pool.setdefault(
                ts_code,
                StockRef(ts_code=ts_code, name=str(row.get("name") or "").strip()),
            )
            if not ref.name and row.get("name"):
                ref.name = str(row.get("name") or "").strip()
            ref.merge_source("trades")


def _fetch_columns(conn: Any, schema: str, table: str) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema, table),
        )
        return {str(row["column_name"]) for row in cur.fetchall()}


def match_stock_pool(item: FastNewsItem, pool: dict[str, StockRef], detail_text: str = "") -> list[StockHit]:
    hits: dict[str, StockHit] = {}
    for raw_stock in item.stock_list:
        ts_code = eastmoney_stock_to_ts_code(raw_stock)
        ref = pool.get(ts_code)
        if ref:
            hits[ts_code] = StockHit(
                ts_code=ref.ts_code,
                name=ref.name,
                sources=tuple(sorted(ref.sources)),
                match_type="stockList",
            )

    text = f"{item.title}\n{item.summary}\n{detail_text}"
    for ref in pool.values():
        if ref.ts_code in hits:
            continue
        name = ref.name.strip()
        if len(name) >= 2 and name in text:
            hits[ref.ts_code] = StockHit(
                ts_code=ref.ts_code,
                name=name,
                sources=tuple(sorted(ref.sources)),
                match_type="name",
            )
    return sorted(hits.values(), key=lambda hit: hit.ts_code)


def is_major_candidate(item: FastNewsItem) -> bool:
    text = f"{item.title}\n{item.summary}"
    return item.title_color == 3 or any(keyword in text for keyword in MAJOR_KEYWORDS)


def judge_major_news(item: FastNewsItem, detail_text: str = "") -> dict[str, Any]:
    """Ask the project LLM whether an unmatched kuaixun item is market-major."""
    from skills.SupremeFormless.core.llm.caller import call_llm

    prompt = f"""
请判断以下 A 股盘中快讯是否属于需要立刻提醒的重大市场新闻。
只返回 JSON，不要输出 Markdown。

要求：
- severity 取 1-5；4 表示较重大，可合并推送；5 表示极重大，应单条立即推送。
- is_major 为是否重大；push 为是否建议推送。
- market_scope 写影响范围，例如“全市场/券商/地产链/单一公司/海外扰动”。
- reason 用一句话说明原因。

快讯标题：{item.title}
快讯时间：{item.show_time}
摘要：{item.summary}
详情：{detail_text[:2000]}
""".strip()
    try:
        result = call_llm(
            prompt,
            system_prompt="你是 A 股盘中资讯风控助手，输出必须是严格 JSON。",
            max_tokens=512,
            temperature=0.1,
            response_format={"type": "json_object"},
        )
    except Exception as exc:
        LOGGER.warning("call_llm exception in judge_major_news: %s", exc)
        return {
            "is_major": False,
            "severity": 1,
            "market_scope": "",
            "reason": f"call_llm exception: {exc}",
            "push": False,
        }
    if not result.get("ok"):
        return {
            "is_major": False,
            "severity": 1,
            "market_scope": "",
            "reason": f"LLM failed: {result.get('error', 'unknown')}",
            "push": False,
        }
    parsed = _parse_json_object(str(result.get("content") or ""))
    severity = _coerce_severity(parsed.get("severity"))
    is_major = bool(parsed.get("is_major")) or severity >= 4
    push = bool(parsed.get("push")) or severity >= 4
    return {
        "is_major": is_major,
        "severity": severity,
        "market_scope": str(parsed.get("market_scope") or ""),
        "reason": str(parsed.get("reason") or ""),
        "push": push,
    }


def _parse_json_object(text: str) -> dict[str, Any]:
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}


def _coerce_severity(value: Any) -> int:
    try:
        return max(1, min(5, int(value)))
    except (TypeError, ValueError):
        return 1


def describe_hits(hits: Iterable[StockHit]) -> str:
    parts = []
    for hit in hits:
        source = "/".join(hit.sources) if hit.sources else "-"
        label = f"{hit.ts_code} {hit.name}".strip()
        parts.append(f"{label}｜来源：{source}")
    return "；".join(parts)
