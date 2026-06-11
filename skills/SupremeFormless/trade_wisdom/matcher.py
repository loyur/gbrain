"""Closed-trade extraction from normalized statement rows."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

import pandas as pd

PAIRED_REQUIRED_COLUMNS = {"ts_code", "buy_date", "sell_date", "buy_price", "sell_price"}


def extract_closed_trades(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Extract closed trades, preferring already-paired statement formats."""
    if df.empty:
        return []
    if _has_paired_columns(df):
        return _extract_paired(df)
    return _extract_fifo(df)


def _has_paired_columns(df: pd.DataFrame) -> bool:
    if not PAIRED_REQUIRED_COLUMNS.issubset(set(df.columns)):
        return False
    required = ["buy_date", "sell_date", "buy_price", "sell_price"]
    return any(not _is_blank(row.get(col)) for _, row in df.iterrows() for col in required)


def _extract_paired(df: pd.DataFrame) -> list[dict[str, Any]]:
    trades: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        ts_code = str(row.get("ts_code") or "").strip()
        buy_date = str(row.get("buy_date") or "").strip()
        sell_date = str(row.get("sell_date") or "").strip()
        buy_price = _to_float(row.get("buy_price"))
        sell_price = _to_float(row.get("sell_price"))
        if not ts_code or not buy_date or not sell_date or not buy_price or not sell_price:
            continue
        quantity = _to_int(row.get("quantity"))
        pnl_pct = _to_float(row.get("pnl_pct"))
        if pnl_pct is None and buy_price:
            pnl_pct = (sell_price - buy_price) / buy_price * 100.0
        trades.append(
            {
                "ts_code": ts_code,
                "name": _clean_text(row.get("name")),
                "buy_date": buy_date,
                "sell_date": sell_date,
                "buy_price": buy_price,
                "sell_price": sell_price,
                "quantity": quantity,
                "pnl_pct": pnl_pct,
            }
        )
    return trades


def _extract_fifo(df: pd.DataFrame) -> list[dict[str, Any]]:
    buys: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
    trades: list[dict[str, Any]] = []

    rows = df.copy()
    if "trade_date" in rows.columns:
        rows = rows.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)

    for _, row in rows.iterrows():
        ts_code = str(row.get("ts_code") or "").strip()
        trade_type = str(row.get("trade_type") or "").strip()
        trade_date = str(row.get("trade_date") or "").strip()
        quantity = _to_int(row.get("quantity")) or 0
        price = _to_float(row.get("price"))
        if not ts_code or not trade_date or not quantity or price is None:
            continue

        if trade_type == "买入":
            buys[ts_code].append(
                {
                    "ts_code": ts_code,
                    "name": _clean_text(row.get("name")),
                    "buy_date": trade_date,
                    "buy_price": price,
                    "remaining": quantity,
                }
            )
            continue

        if trade_type != "卖出":
            continue

        remaining_sell = quantity
        while remaining_sell > 0 and buys[ts_code]:
            buy_lot = buys[ts_code][0]
            matched_qty = min(int(buy_lot["remaining"]), remaining_sell)
            buy_price = float(buy_lot["buy_price"])
            pnl_pct = (price - buy_price) / buy_price * 100.0 if buy_price else None
            trades.append(
                {
                    "ts_code": ts_code,
                    "name": _clean_text(row.get("name")) or buy_lot.get("name", ""),
                    "buy_date": buy_lot["buy_date"],
                    "sell_date": trade_date,
                    "buy_price": buy_price,
                    "sell_price": price,
                    "quantity": matched_qty,
                    "pnl_pct": pnl_pct,
                }
            )
            buy_lot["remaining"] = int(buy_lot["remaining"]) - matched_qty
            remaining_sell -= matched_qty
            if int(buy_lot["remaining"]) <= 0:
                buys[ts_code].popleft()

    return trades


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except Exception:
        pass
    return str(value).strip() == ""


def _to_float(value: Any) -> float | None:
    if _is_blank(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    number = _to_float(value)
    if number is None:
        return None
    return int(abs(number))


def _clean_text(value: Any) -> str:
    if _is_blank(value):
        return ""
    return str(value).strip()
