"""Strict report score readers.

Report entrypoints may show different stock pools, but a stock's displayed
scores must come from the same persisted scoring outputs.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from psycopg.rows import dict_row


class ScoreDataError(RuntimeError):
    """Raised when persisted report scores are incomplete."""


def compact_trade_date(value: date | datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    compact = str(value).strip().replace("-", "")[:8]
    return compact if len(compact) == 8 and compact.isdigit() else None


def _pnl_label(score: float) -> str:
    if score < 30:
        return "negative"
    if score >= 70:
        return "positive"
    return "neutral"


def _score_float(value: Any) -> float | None:
    return float(value) if value is not None else None


def rows_to_score_map(
    ts_codes: list[str],
    rows: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    requested = sorted({str(code).strip() for code in ts_codes if str(code).strip()})
    by_code = {str(row.get("ts_code")): row for row in rows}
    missing: list[str] = []
    scores: dict[str, dict[str, Any]] = {}

    for ts_code in requested:
        row = by_code.get(ts_code)
        missing_fields: list[str] = []
        if row is None:
            missing_fields = ["stock_score.total_score", "stock_pattern_score_daily.pattern_score", "stock_pnl_score_daily.score"]
        else:
            if row.get("total_score") is None:
                missing_fields.append("stock_score.total_score")
            if row.get("trend_score") is None:
                missing_fields.append("stock_pattern_score_daily.pattern_score")
            if row.get("pnl_score") is None:
                missing_fields.append("stock_pnl_score_daily.score")
        if missing_fields:
            missing.append(f"{ts_code}({','.join(missing_fields)})")
            continue

        assert row is not None
        total_score = float(row["total_score"])
        trend_score = float(row["trend_score"])
        pnl_score = float(row["pnl_score"])
        scores[ts_code] = {
            "tech_score": _score_float(row.get("tech_score")),
            "fund_score": _score_float(row.get("fund_score")),
            "data_score": _score_float(row.get("data_score")),
            "news_score": _score_float(row.get("news_score")),
            "total_score": total_score,
            "trend_score": trend_score,
            "pnl_score": pnl_score,
            "pnl_label": _pnl_label(pnl_score),
            "score_trade_date": row.get("score_trade_date"),
            "trend_trade_date": row.get("trend_trade_date"),
            "pnl_trade_date": row.get("pnl_trade_date"),
        }

    if missing:
        preview = "，".join(missing[:5])
        import logging as _logging
        logger = _logging.getLogger("report_scores")
        logger.warning(
            "报告评分数据缺失 %d 只股票，跳过: %s", len(missing), preview
        )
    return scores


def fetch_report_score_map(
    conn: Any,
    ts_codes: list[str],
    trade_date: date | datetime | str | None = None,
) -> dict[str, dict[str, Any]]:
    """Fetch total/trend/pnl scores for reports without fallbacks."""
    cleaned_codes = sorted({str(code).strip() for code in ts_codes if str(code).strip()})
    if not cleaned_codes:
        return {}

    score_date = compact_trade_date(trade_date)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                c.ts_code,
                s.tech_score::float,
                s.fund_score::float,
                s.data_score::float,
                s.news_score::float,
                s.total_score::float,
                s.trade_date AS score_trade_date,
                t.pattern_score::float AS trend_score,
                t.trade_date AS trend_trade_date,
                p.score::float AS pnl_score,
                p.trade_date AS pnl_trade_date
            FROM unnest(%s::text[]) AS c(ts_code)
            LEFT JOIN LATERAL (
                SELECT tech_score, fund_score, data_score, news_score, total_score, trade_date, created_at
                FROM public.stock_score
                WHERE ts_code = c.ts_code
                  AND active = TRUE
                  AND (%s::text IS NULL OR left(replace(trade_date::text, '-', ''), 8) <= %s)
                ORDER BY trade_date DESC NULLS LAST, created_at DESC NULLS LAST
                LIMIT 1
            ) s ON TRUE
            LEFT JOIN LATERAL (
                SELECT pattern_score, trade_date, updated_at, created_at
                FROM public.stock_pattern_score_daily
                WHERE ts_code = c.ts_code
                  AND (%s::text IS NULL OR left(replace(trade_date::text, '-', ''), 8) <= %s)
                ORDER BY trade_date DESC NULLS LAST, updated_at DESC NULLS LAST, created_at DESC NULLS LAST
                LIMIT 1
            ) t ON TRUE
            LEFT JOIN LATERAL (
                SELECT score, trade_date, created_at
                FROM public.stock_pnl_score_daily
                WHERE ts_code = c.ts_code
                  AND (%s::text IS NULL OR left(replace(trade_date::text, '-', ''), 8) <= %s)
                ORDER BY left(replace(trade_date::text, '-', ''), 8) DESC, created_at DESC NULLS LAST
                LIMIT 1
            ) p ON TRUE
            ORDER BY c.ts_code
            """,
            (
                cleaned_codes,
                score_date,
                score_date,
                score_date,
                score_date,
                score_date,
                score_date,
            ),
        )
        rows = [dict(row) for row in cur.fetchall()]
    return rows_to_score_map(cleaned_codes, rows)
