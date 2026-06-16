from __future__ import annotations

from typing import Any

from skills.SupremeFormless.core.normalization import normalize_ts_code


def _fetch_latest_close_map(cur, ts_codes: list[str]) -> dict[str, float]:
    """Fetch latest close prices from ``public.stock_daily`` for given ts_codes."""
    normalized = [normalize_ts_code(code) for code in ts_codes if normalize_ts_code(code)]
    if not normalized:
        return {}

    cur.execute(
        """
        SELECT DISTINCT ON (ts_code) ts_code, close
        FROM public.stock_daily
        WHERE ts_code = ANY(%s)
          AND close IS NOT NULL
        ORDER BY ts_code, trade_date DESC
        """,
        (normalized,),
    )
    rows = cur.fetchall()

    result: dict[str, float] = {}
    for ts_code, close_price in rows:
        normalized_code = normalize_ts_code(ts_code)
        if not normalized_code:
            continue
        try:
            close_value = float(close_price)
        except (TypeError, ValueError):
            continue
        if close_value > 0:
            result[normalized_code] = close_value
    return result


def _needs_latest_close_fallback(realtime_prices: dict, ts_code: str) -> bool:
    """Return ``True`` when realtime price is missing/invalid or explicitly marked closed."""
    code = normalize_ts_code(ts_code)
    if not code:
        return True

    quote = realtime_prices.get(code) if isinstance(realtime_prices, dict) else None
    if quote is None:
        return True

    if isinstance(quote, dict):
        if quote.get('market_closed') is True:
            return True
        if str(quote.get('trade_status', '')).lower() in {'closed', 'halted', 'suspend'}:
            return True
        price_raw: Any = quote.get('price')
    else:
        price_raw = quote

    try:
        return float(price_raw) <= 0
    except (TypeError, ValueError):
        return True
