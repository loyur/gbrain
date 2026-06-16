from decimal import Decimal

import pytest

from skills.SupremeFormless.portfolio.cash_balance import (
    normalize_cash_rows,
    normalize_fund_source,
)


def test_normalize_cash_rows_interprets_legacy_negative_fund_cash_as_margin_used():
    breakdown = normalize_cash_rows({"FUND_CASH": Decimal("-104359.10")})

    assert breakdown.own_cash == Decimal("0.00")
    assert breakdown.margin_used == Decimal("104359.10")
    assert breakdown.net_cash == Decimal("-104359.10")
    assert breakdown.legacy_negative_cash is True


def test_normalize_cash_rows_prefers_dedicated_margin_row_when_present():
    breakdown = normalize_cash_rows(
        {"FUND_CASH": Decimal("5000.00"), "MARGIN_USED": Decimal("12000.00")}
    )

    assert breakdown.own_cash == Decimal("5000.00")
    assert breakdown.margin_used == Decimal("12000.00")
    assert breakdown.net_cash == Decimal("-7000.00")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("self", "self"),
        ("自有", "self"),
        ("margin", "margin"),
        ("融资买入", "margin"),
        ("auto", "auto"),
    ],
)
def test_normalize_fund_source_aliases(raw, expected):
    assert normalize_fund_source(raw) == expected
