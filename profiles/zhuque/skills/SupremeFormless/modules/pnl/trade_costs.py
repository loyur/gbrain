"""Shared trade cost helpers for SupremeFormless portfolio scripts."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from skills.SupremeFormless.modules.pnl.realized_pnl import STAMP_TAX_RATE, TRADE_FEE_RATE

Q2 = Decimal("0.01")


def calc_trade_fee(shares: int, price: Decimal | float | str) -> Decimal:
    """Calculate one-way broker fee for a trade."""
    price_d = price if isinstance(price, Decimal) else Decimal(str(price))
    return (Decimal(str(shares)) * price_d * TRADE_FEE_RATE).quantize(Q2, rounding=ROUND_HALF_UP)


def calc_sell_cost(shares: int, price: Decimal | float | str) -> Decimal:
    """Calculate sell-side total cost: broker fee + stamp tax."""
    price_d = price if isinstance(price, Decimal) else Decimal(str(price))
    fee = calc_trade_fee(shares, price_d)
    stamp_tax = (Decimal(str(shares)) * price_d * STAMP_TAX_RATE).quantize(Q2, rounding=ROUND_HALF_UP)
    return fee + stamp_tax
