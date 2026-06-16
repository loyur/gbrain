#!/usr/bin/env python3
"""Utilities for keeping stock code/name pairs aligned.

The finance pipeline stores stock identity in several shapes:
- ``stock_codes``: PostgreSQL text[]
- ``stock_names``: PostgreSQL text[]
- ``stocks``: jsonb array, sometimes strings, sometimes objects

Downstream wiki generation assumes these arrays are positionally aligned.  A
common failure mode is a crawler returning several codes but only one/few names;
then ``zip``/first-element logic labels unrelated codes with the wrong name.
This module centralizes resolution against ``stock_basic`` so every code has its
canonical display name before data is written or consumed.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Mapping, Sequence

import psycopg

try:  # Works both as ``skills.SupremeFormless.core`` and as top-level ``common`` package.
    from skills.SupremeFormless.core.settings import get_db_url
except ModuleNotFoundError:  # pragma: no cover - exercised by script entrypoints
    from common.settings import get_db_url

_CODE_WITH_PREFIX_RE = re.compile(r"^(?P<prefix>sh|sz|bj)(?P<symbol>\d{6})$", re.IGNORECASE)
_TS_CODE_RE = re.compile(r"^(?P<symbol>\d{6})\.(?P<exchange>SH|SZ|BJ)$", re.IGNORECASE)
_DIGIT_CODE_RE = re.compile(r"^(?P<symbol>\d{6})$")


def normalize_ts_code(value: Any) -> str:
    """Normalize common A-share code forms to Tushare ``000001.SZ`` shape."""
    text = str(value or "").strip()
    if not text:
        return ""

    match = _CODE_WITH_PREFIX_RE.match(text)
    if match:
        return f"{match.group('symbol')}.{match.group('prefix').upper()}"

    match = _TS_CODE_RE.match(text)
    if match:
        return f"{match.group('symbol')}.{match.group('exchange').upper()}"

    match = _DIGIT_CODE_RE.match(text)
    if match:
        symbol = match.group("symbol")
        if symbol.startswith("6"):
            return f"{symbol}.SH"
        if symbol.startswith(("0", "3")):
            return f"{symbol}.SZ"
        if symbol.startswith(("4", "8")):
            return f"{symbol}.BJ"

    return text.upper()


@lru_cache(maxsize=1)
def load_stock_basic_name_map() -> dict[str, str]:
    """Load canonical stock names by ts_code from ``stock_basic``.

    Fail-open with an empty map so offline/unit-test contexts can still run.
    """
    mapping: dict[str, str] = {}
    try:
        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT ts_code, name FROM stock_basic WHERE name IS NOT NULL AND name <> ''")
                for ts_code, name in cur.fetchall():
                    normalized = normalize_ts_code(ts_code)
                    if normalized and name:
                        mapping[normalized] = str(name).strip()
    except Exception:
        return {}
    return mapping


def get_canonical_stock_name(ts_code: Any, fallback: Any = "") -> str:
    """Return stock_basic name for ``ts_code``; fallback to provided name/code."""
    normalized = normalize_ts_code(ts_code)
    if normalized:
        name = load_stock_basic_name_map().get(normalized)
        if name:
            return name
    fallback_text = str(fallback or "").strip()
    return fallback_text or normalized


def _coerce_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("{") and text.endswith("}"):
            text = text[1:-1]
            return [part.strip().strip('"') for part in text.split(",") if part.strip().strip('"')]
        return [text]
    return [value]


def align_stock_codes_and_names(
    stock_codes: Sequence[Any] | Any,
    stock_names: Sequence[Any] | Any = None,
) -> tuple[list[str], list[str]]:
    """Normalize codes and rebuild a same-length canonical name array.

    Existing ``stock_names`` are only used as per-position fallback when
    ``stock_basic`` lacks a matching row.  They are never shifted across codes.
    """
    codes = [normalize_ts_code(code) for code in _coerce_list(stock_codes)]
    codes = [code for code in codes if code]
    names_in = [str(name).strip() for name in _coerce_list(stock_names)]

    names: list[str] = []
    for idx, code in enumerate(codes):
        fallback = names_in[idx] if idx < len(names_in) else code
        names.append(get_canonical_stock_name(code, fallback=fallback))
    return codes, names


def normalize_stock_payloads(stocks: Sequence[Any] | Any) -> tuple[list[dict[str, str]], list[str], list[str]]:
    """Normalize a ``stocks`` payload into aligned objects/codes/names."""
    raw_items = _coerce_list(stocks)
    normalized_stocks: list[dict[str, str]] = []
    seen: set[str] = set()

    for item in raw_items:
        raw_code: Any = ""
        raw_name: Any = ""
        if isinstance(item, Mapping):
            raw_code = item.get("ts_code") or item.get("code") or item.get("stock_code") or ""
            raw_name = item.get("name") or item.get("stock_name") or ""
        else:
            raw_code = item

        code = normalize_ts_code(raw_code)
        if not code or code in seen:
            continue
        seen.add(code)
        name = get_canonical_stock_name(code, fallback=raw_name or code)
        normalized_stocks.append({"ts_code": code, "name": name})

    codes = [stock["ts_code"] for stock in normalized_stocks]
    names = [stock["name"] for stock in normalized_stocks]
    return normalized_stocks, codes, names


def build_stock_json_from_codes(
    stock_codes: Sequence[Any] | Any,
    stock_names: Sequence[Any] | Any = None,
) -> list[dict[str, str]]:
    """Build canonical ``stocks`` json objects from arrays."""
    codes, names = align_stock_codes_and_names(stock_codes, stock_names)
    return [{"ts_code": code, "name": name} for code, name in zip(codes, names)]
