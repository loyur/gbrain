#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Data source health checks shared by scoring and reports."""

from __future__ import annotations

from typing import Any

import psycopg

from skills.SupremeFormless.core.settings import get_db_url


KEY_INDEX_CODES: tuple[tuple[str, str], ...] = (
    ("000001.SH", "上证指数"),
    ("399001.SZ", "深证成指"),
    ("399006.SZ", "创业板指"),
    ("000688.SH", "科创50"),
    ("000300.SH", "沪深300"),
)


def _compact_trade_date(value: Any) -> str | None:
    if value is None:
        return None
    compact = str(value).strip().replace("-", "")[:8]
    return compact if len(compact) == 8 and compact.isdigit() else None


def _risk_result(
    *,
    risk: bool,
    trade_date: str | None,
    present_codes: list[str] | None = None,
    reason: str = "",
    error: str | None = None,
) -> dict[str, Any]:
    present_set = set(present_codes or [])
    missing = [
        {"ts_code": ts_code, "name": name}
        for ts_code, name in KEY_INDEX_CODES
        if ts_code not in present_set
    ]
    required = [{"ts_code": ts_code, "name": name} for ts_code, name in KEY_INDEX_CODES]
    if risk and missing:
        missing_text = "、".join(f"{item['name']}({item['ts_code']})" for item in missing)
        message = f"关键指数行情缺失: {missing_text}"
    elif risk:
        message = reason or "关键指数数据健康检查失败"
    else:
        message = "关键指数行情完整"

    return {
        "data_health_risk": bool(risk),
        "trade_date": trade_date,
        "checked_table": "public.stock_index_daily",
        "required_indices": required,
        "present_indices": sorted(present_set),
        "missing_indices": missing,
        "reason": reason,
        "error": error,
        "message": message,
    }


def check_key_index_health(
    db_url: str | None = None,
    trade_date: Any = None,
) -> dict[str, Any]:
    """Check whether key A-share indices exist in public.stock_index_daily.

    The check is intentionally non-blocking for callers: failures are converted
    into a risk marker so scoring can continue with visible data-quality risk.
    """
    requested_trade_date = _compact_trade_date(trade_date)
    try:
        with psycopg.connect(db_url or get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.stock_index_daily')")
                row = cur.fetchone()
                if not row or row[0] is None:
                    return _risk_result(
                        risk=True,
                        trade_date=requested_trade_date,
                        reason="stock_index_daily_missing",
                    )

                resolved_trade_date = requested_trade_date
                if resolved_trade_date is None:
                    cur.execute(
                        """
                        SELECT MAX(left(replace(trade_date::text, '-', ''), 8))
                        FROM public.stock_index_daily
                        WHERE trade_date IS NOT NULL
                        """
                    )
                    row = cur.fetchone()
                    resolved_trade_date = _compact_trade_date(row[0] if row else None)

                if resolved_trade_date is None:
                    return _risk_result(
                        risk=True,
                        trade_date=None,
                        reason="stock_index_daily_empty",
                    )

                required_codes = [ts_code for ts_code, _ in KEY_INDEX_CODES]
                cur.execute(
                    """
                    SELECT DISTINCT ts_code
                    FROM public.stock_index_daily
                    WHERE left(replace(trade_date::text, '-', ''), 8) = %s
                      AND ts_code = ANY(%s)
                    """,
                    (resolved_trade_date, required_codes),
                )
                present_codes = [str(item[0]).strip().upper() for item in cur.fetchall()]

        missing_count = len(KEY_INDEX_CODES) - len(set(present_codes))
        return _risk_result(
            risk=missing_count > 0,
            trade_date=resolved_trade_date,
            present_codes=present_codes,
            reason="missing_key_indices" if missing_count else "",
        )
    except Exception as exc:
        return _risk_result(
            risk=True,
            trade_date=requested_trade_date,
            reason="check_failed",
            error=str(exc),
        )


def format_data_health_warning(health: dict[str, Any]) -> str:
    """Return a compact human-readable warning for reports and logs."""
    trade_date = health.get("trade_date") or "未知交易日"
    message = health.get("message") or "关键指数数据健康检查失败"
    return f"{trade_date} {message}，评分未阻断，但需降低决策置信度。"
