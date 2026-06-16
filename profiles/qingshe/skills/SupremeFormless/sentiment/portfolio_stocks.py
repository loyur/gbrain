#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""持仓 + 实盘股票池读取工具。"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Iterable

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url


@dataclass(frozen=True)
class PortfolioStock:
    """需要做个股情绪扫描的股票。"""

    crawl_code: str  # SZ301123 / SH600198，用于站点 URL 或 stock_list 匹配
    ts_code: str     # 301123.SZ / 600198.SH，DB 标准代码
    name: str
    source: str      # portfolio / live / recommended / fallback / combined sources


FALLBACK_STOCKS: dict[str, str] = {
    "SZ301123": "奕东电子",
    "SH600198": "大唐电信",
    "SZ000422": "湖北宜化",
}


def stock_symbol(crawl_code: str) -> str:
    """SZ301123 → 301123.SZ。"""
    text = str(crawl_code or "").strip().upper()
    if "." in text:
        code, market = text.split(".", 1)
        return f"{code}.{market.upper()}"
    if len(text) >= 8 and text[:2] in {"SH", "SZ", "BJ"}:
        return f"{text[2:]}.{text[:2]}"
    if text.isdigit() and len(text) == 6:
        market = "SH" if text.startswith("6") else "BJ" if text.startswith(("8", "4")) else "SZ"
        return f"{text}.{market}"
    return text


def crawl_symbol(ts_code: str) -> str:
    """301123.SZ / sz301123 / 301123 → SZ301123。"""
    text = str(ts_code or "").strip().upper()
    if not text:
        return ""
    if len(text) == 8 and text[:2] in {"SH", "SZ", "BJ"}:
        return text
    if "." in text:
        code, market = text.split(".", 1)
        return f"{market}{code}"
    if text.isdigit() and len(text) == 6:
        market = "SH" if text.startswith("6") else "BJ" if text.startswith(("8", "4")) else "SZ"
        return f"{market}{text}"
    return text


def _merge_stock(
    stocks: "OrderedDict[str, PortfolioStock]",
    raw_code: str,
    name: str,
    source: str,
) -> None:
    crawl_code = crawl_symbol(raw_code)
    if not crawl_code:
        return
    ts_code = stock_symbol(crawl_code)
    clean_name = str(name or ts_code).strip() or ts_code
    if crawl_code in stocks:
        prev = stocks[crawl_code]
        sources = set(prev.source.split("+")) | {source}
        stocks[crawl_code] = PortfolioStock(
            crawl_code=crawl_code,
            ts_code=prev.ts_code,
            name=prev.name if prev.name != prev.ts_code else clean_name,
            source="+".join(sorted(sources)),
        )
    else:
        stocks[crawl_code] = PortfolioStock(crawl_code, ts_code, clean_name, source)


def _load_from_db(*, include_recommended: bool = False) -> list[PortfolioStock]:
    stocks: "OrderedDict[str, PortfolioStock]" = OrderedDict()
    with psycopg.connect(get_db_url(), row_factory=dict_row, autocommit=True) as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    SELECT ts_code, name
                    FROM public.portfolio_holding
                    WHERE COALESCE(status, 'active') = 'active'
                      AND COALESCE(shares, 0) > 0
                    ORDER BY ts_code, buy_date DESC NULLS LAST, id DESC
                    """
                )
                for row in cur.fetchall():
                    _merge_stock(stocks, row.get("ts_code"), row.get("name"), "portfolio")
            except Exception:
                # 表可能不存在；由调用方决定是否 fallback。
                pass

            try:
                cur.execute(
                    """
                    SELECT ts_code, name
                    FROM sf.live_trading_pool
                    WHERE COALESCE(filled_shares, 0) > 0
                    ORDER BY ts_code
                    """
                )
                for row in cur.fetchall():
                    _merge_stock(stocks, row.get("ts_code"), row.get("name"), "live")
            except Exception:
                pass

            if include_recommended:
                try:
                    cur.execute(
                        """
                        SELECT ts_code, name
                        FROM public.pool_recommend
                        WHERE active = true
                        ORDER BY ts_code
                        """
                    )
                    for row in cur.fetchall():
                        _merge_stock(stocks, row.get("ts_code"), row.get("name"), "recommended")
                except Exception:
                    pass
    return list(stocks.values())


def load_portfolio_stocks(
    *,
    fallback: bool = True,
    include_recommended: bool = False,
) -> list[PortfolioStock]:
    """读取主公持仓池 + AI 实盘池；可显式附加推荐池。"""
    try:
        stocks = _load_from_db(include_recommended=include_recommended)
    except Exception:
        stocks = []

    if stocks or not fallback:
        return stocks

    fallback_stocks: list[PortfolioStock] = []
    for code, name in FALLBACK_STOCKS.items():
        fallback_stocks.append(
            PortfolioStock(
                crawl_code=code,
                ts_code=stock_symbol(code),
                name=name,
                source="fallback",
            )
        )
    return fallback_stocks


def load_stocks_from_codes(codes: Iterable[str], source: str = "manual") -> list[PortfolioStock]:
    """按指定代码构造情绪扫描目标，并尽量从本地股票/池表补齐名称。"""
    normalized: list[tuple[str, str]] = []
    for raw_code in codes:
        crawl_code = crawl_symbol(raw_code)
        if not crawl_code:
            continue
        ts_code = stock_symbol(crawl_code)
        normalized.append((crawl_code, ts_code))

    if not normalized:
        return []

    names: dict[str, str] = {}
    ts_codes = sorted({ts_code for _, ts_code in normalized})
    try:
        with psycopg.connect(get_db_url(), row_factory=dict_row, autocommit=True) as conn:
            with conn.cursor() as cur:
                for table in ("public.stock_basic", "public.pool_recommend", "public.pool_candidate"):
                    try:
                        cur.execute(
                            f"SELECT ts_code, name FROM {table} WHERE ts_code = ANY(%s)",
                            (ts_codes,),
                        )
                    except Exception:
                        continue
                    for row in cur.fetchall():
                        ts_code = str(row.get("ts_code") or "")
                        name = str(row.get("name") or "").strip()
                        if ts_code and name:
                            names.setdefault(ts_code, name)
    except Exception:
        pass

    stocks: "OrderedDict[str, PortfolioStock]" = OrderedDict()
    for crawl_code, ts_code in normalized:
        _merge_stock(stocks, ts_code, names.get(ts_code, ts_code), source)
    return list(stocks.values())


def stocks_dict(
    stocks: Iterable[PortfolioStock] | None = None,
    *,
    include_recommended: bool = False,
) -> dict[str, str]:
    """兼容旧代码的 {SZ301123: 名称} 字典。"""
    return {
        s.crawl_code: s.name
        for s in (stocks or load_portfolio_stocks(include_recommended=include_recommended))
    }
