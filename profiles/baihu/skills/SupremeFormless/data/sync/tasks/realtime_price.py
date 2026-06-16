from __future__ import annotations

from datetime import datetime
from typing import Any

import requests

from skills.SupremeFormless.core.normalization import normalize_ts_code


class PriceQuote(dict):
    """Dict-like quote that also behaves like a numeric price."""

    def __float__(self) -> float:
        try:
            return float(self.get('price') or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def __gt__(self, other: Any) -> bool:
        return float(self) > float(other)

    def __lt__(self, other: Any) -> bool:
        return float(self) < float(other)


def _to_vendor_symbol(ts_code: str) -> str | None:
    normalized = normalize_ts_code(ts_code)
    if not normalized:
        return None
    digits, market = normalized.split('.')
    prefix = 'sh' if market == 'SH' else 'sz'
    return f'{prefix}{digits}'


def _parse_tencent_line(line: str) -> tuple[str, PriceQuote] | None:
    if not line or '="' not in line:
        return None

    left, right = line.split('="', 1)
    if not left.startswith('v_'):
        return None

    symbol = left[2:].strip()
    payload = right.rstrip('";\n\r')
    parts = payload.split('~')
    if len(parts) < 6:
        return None

    if len(symbol) < 8:
        return None

    market_prefix = symbol[:2].lower()
    digits = symbol[-6:]
    market = 'SH' if market_prefix == 'sh' else 'SZ'
    ts_code = f'{digits}.{market}'

    def _num(idx: int) -> float | None:
        if idx >= len(parts):
            return None
        raw = parts[idx].strip()
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    name = parts[1].strip() if len(parts) > 1 else ''
    price = _num(3)
    change_pct = _num(32)
    volume = _num(36)

    if price is None or price <= 0:
        return None

    quote = PriceQuote(
        {
            'price': price,
            'change_pct': change_pct,
            'volume': volume,
            'name': name,
            'symbol': symbol,
            'source': 'qt.gtimg.cn',
            'updated_at': datetime.now().isoformat(timespec='seconds'),
            'market_closed': False,
        }
    )
    return ts_code, quote


def fetch_realtime_price_values(ts_codes: list[str]) -> dict[str, dict]:
    """Fetch realtime stock prices from Tencent quote API.

    Returns mapping: ``{ts_code: {'price': float, 'change_pct': float, ...}}``.
    Stocks not found are excluded.
    """
    normalized_codes = [normalize_ts_code(code) for code in ts_codes if normalize_ts_code(code)]
    if not normalized_codes:
        return {}

    vendor_symbols = [_to_vendor_symbol(code) for code in normalized_codes]
    symbols = [symbol for symbol in vendor_symbols if symbol]
    if not symbols:
        return {}

    url = 'http://qt.gtimg.cn/q=' + ','.join(symbols)
    try:
        resp = requests.get(url, timeout=8)
        resp.raise_for_status()
        text = resp.content.decode('gbk', errors='ignore')
    except requests.RequestException:
        return {}

    result: dict[str, dict] = {}
    for line in text.splitlines():
        parsed = _parse_tencent_line(line.strip())
        if not parsed:
            continue
        ts_code, quote = parsed
        result[ts_code] = quote

    return result
