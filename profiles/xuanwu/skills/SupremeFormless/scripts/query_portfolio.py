#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""查询持仓股票池 - 实时评分 + 资金全貌.

直接执行:
    ./venv/bin/python scripts/query_portfolio.py
"""

from __future__ import annotations

import json
import math
import os
import sys
import warnings
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row


WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

warnings.filterwarnings("ignore", message=r"urllib3 .* doesn't match a supported version!")

from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes  # noqa: E402
from skills.SupremeFormless.scoring.three_dimension.parallel_score import (  # noqa: E402
    ParallelStockScoring,
)
from skills.SupremeFormless.scoring.trending.trending_score import (  # noqa: E402
    score_single_stock,
)


DEFAULT_DB_CONN = "postgresql://postgres@127.0.0.1:5432/supremeformless"


def _db_conn() -> str:
    return (
        os.environ.get("SUPREMEFORMLESS_DB_CONN")
        or os.environ.get("DATABASE_URL")
        or DEFAULT_DB_CONN
    )


def _finite_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _money(value: Any) -> float | None:
    number = _finite_float(value)
    if number is None:
        return None
    return float(Decimal(str(number)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _round(value: Any, digits: int = 2) -> float | None:
    number = _finite_float(value)
    if number is None:
        return None
    return round(number, digits)


def _plain_code(ts_code: str) -> str:
    return str(ts_code or "").strip().upper().split(".", 1)[0]


def _quote_map(holdings: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    codes = [str(row["ts_code"]) for row in holdings if row.get("ts_code")]
    if not codes:
        return {}
    try:
        quotes = get_realtime_quotes(codes)
    except Exception as exc:
        print(f"[query_portfolio] realtime quotes failed: {exc}", file=sys.stderr)
        return {}

    mapped: dict[str, dict[str, Any]] = {}
    for quote in quotes or []:
        code = _plain_code(str(quote.get("code") or ""))
        if code:
            mapped[code] = quote
    return mapped


def _query_holdings(conn) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ts_code, name, shares, cost_price
            FROM public.portfolio_holding
            WHERE status = 'active'
              AND COALESCE(shares, 0) > 0
            ORDER BY shares * COALESCE(cost_price, 0) DESC, ts_code
            """
        )
        return [dict(row) for row in cur.fetchall()]


def _query_account_summary(conn, total_market_value: float) -> dict[str, float | None]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT cash_amount, margin_debt, net_assets, withdrawn_profit
            FROM public.portfolio_cash_balance
            WHERE ts_code = 'FUND_CASH'
            LIMIT 1
            """
        )
        row = cur.fetchone()

    cash = dict(row) if row else {}
    available_cash = _money(cash.get("cash_amount"))
    margin_debt = _money(cash.get("margin_debt")) or 0.0
    net_assets = _money(cash.get("net_assets"))
    withdrawn_profit = _money(cash.get("withdrawn_profit")) or 0.0

    if net_assets is None:
        net_assets = _money(total_market_value + (available_cash or 0.0) - margin_debt)
    total_assets = _money(net_assets + margin_debt) if net_assets is not None else None

    return {
        "total_assets": total_assets,
        "net_assets": net_assets,
        "margin_debt": margin_debt,
        "available_cash": available_cash,
        "withdrawn_profit": withdrawn_profit,
    }


def _extract_trend_score(result: Any) -> float | None:
    if result is None:
        return None
    if isinstance(result, dict):
        return _finite_float(result.get("trend_score", result.get("score")))
    return _finite_float(
        getattr(result, "trend_score", getattr(result, "score", None))
    )


def _query_latest_pnl_scores(
    conn,
    holdings: list[dict[str, Any]],
) -> dict[str, float | None]:
    ts_codes = [str(row["ts_code"]) for row in holdings if row.get("ts_code")]
    if not ts_codes:
        return {}
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT DISTINCT ON (ts_code)
                    ts_code,
                    score::float AS pnl_score
                FROM public.stock_pnl_score_daily
                WHERE ts_code = ANY(%s)
                ORDER BY ts_code, trade_date DESC
                """,
                (ts_codes,),
            )
            return {
                str(row["ts_code"]): _finite_float(row.get("pnl_score"))
                for row in cur.fetchall()
            }
    except Exception as exc:
        print(f"[query_portfolio] pnl score query failed: {exc}", file=sys.stderr)
        return {ts_code: None for ts_code in ts_codes}


def _score_map(
    holdings: list[dict[str, Any]],
    db_conn: str,
    conn,
) -> dict[str, dict[str, Any]]:
    scorer = ParallelStockScoring(db_conn=db_conn)
    trend_cache: dict[str, Any] = {}
    pnl_scores = _query_latest_pnl_scores(conn, holdings)
    scores: dict[str, dict[str, Any]] = {}
    for holding in holdings:
        ts_code = str(holding.get("ts_code") or "")
        score_row: dict[str, Any] = {
            "three_dim_score": None,
            "trend_score": None,
            "pnl_score": pnl_scores.get(ts_code),
        }
        try:
            three_dim = scorer.calculate_total_score(ts_code, use_realtime=True)
            score_row["three_dim_score"] = _finite_float(three_dim.get("total_score"))
        except Exception as exc:
            print(
                f"[query_portfolio] three-dim score failed ts_code={ts_code}: {exc}",
                file=sys.stderr,
            )

        try:
            trend_result = score_single_stock(ts_code, conn=conn, cache=trend_cache)
            score_row["trend_score"] = _extract_trend_score(trend_result)
        except Exception as exc:
            print(f"[query_portfolio] trend score failed ts_code={ts_code}: {exc}", file=sys.stderr)

        scores[ts_code] = score_row
    return scores


def _build_holding_row(
    holding: dict[str, Any],
    quote: dict[str, Any] | None,
    score: dict[str, Any],
) -> dict[str, Any]:
    ts_code = str(holding.get("ts_code") or "")
    shares = int(holding.get("shares") or 0)
    cost_price = _finite_float(holding.get("cost_price"))
    current_price = _finite_float((quote or {}).get("price"))
    if current_price is not None and current_price <= 0:
        current_price = None

    pnl = None
    pnl_pct = None
    if current_price is not None and cost_price is not None:
        pnl = (current_price - cost_price) * shares
        if cost_price:
            pnl_pct = (current_price / cost_price - 1.0) * 100.0

    return {
        "ts_code": ts_code,
        "name": holding.get("name"),
        "shares": shares,
        "cost_price": _round(cost_price, 4),
        "current_price": _round(current_price, 4),
        "change_pct": _round((quote or {}).get("change_pct"), 2),
        "pnl": _money(pnl),
        "pnl_pct": _round(pnl_pct, 2),
        "three_dim_score": _round(score.get("three_dim_score"), 2),
        "trend_score": _round(score.get("trend_score"), 2),
        "pnl_score": _round(score.get("pnl_score"), 2),
    }


def query_portfolio_report(db_conn: str | None = None) -> dict[str, Any]:
    """Return the complete active portfolio report as a JSON-serializable dict."""
    conninfo = db_conn or _db_conn()
    with psycopg.connect(conninfo) as conn:
        holdings = _query_holdings(conn)
        quotes = _quote_map(holdings)
        scores = _score_map(holdings, conninfo, conn)

        holding_rows = []
        total_market_value = 0.0
        for holding in holdings:
            ts_code = str(holding.get("ts_code") or "")
            quote = quotes.get(_plain_code(ts_code))
            row = _build_holding_row(holding, quote, scores.get(ts_code, {}))
            holding_rows.append(row)
            if row["current_price"] is not None:
                total_market_value += float(row["current_price"]) * int(row["shares"])

        total_market_value = _money(total_market_value) or 0.0
        return {
            "account_summary": _query_account_summary(conn, total_market_value),
            "holdings": holding_rows,
            "total_market_value": total_market_value,
        }


def main() -> int:
    report = query_portfolio_report()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
