from __future__ import annotations

from skills.SupremeFormless.analysis.stock_analysis import cli


def test_resolve_stock_target_keeps_explicit_ts_code():
    assert cli.resolve_stock_target("300750.SZ") == "300750.SZ"


def test_resolve_stock_target_keeps_six_digit_symbol_for_reporter_suffixing():
    assert cli.resolve_stock_target("300750") == "300750"
