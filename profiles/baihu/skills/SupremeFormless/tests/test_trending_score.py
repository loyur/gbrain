from datetime import date, timedelta

from skills.SupremeFormless.scoring.trending.bull_stock_analyzer import PriceVolumeBar
from skills.SupremeFormless.scoring.trending.trending_score import (
    TrendInput,
    _score_stock_from_records,
    score_one_stock,
)


def test_trend_score_keeps_base_score_for_non_startup_uptrend():
    start = date(2026, 1, 1)
    records = [
        PriceVolumeBar(
            trade_date=start + timedelta(days=idx),
            close=10.0 + idx * 0.04,
            vol=10000.0,
        )
        for idx in range(60)
    ]

    result = _score_stock_from_records(
        ts_code="000001.SZ",
        name="平安银行",
        records=records,
        bull_profile={"rank_map": {}, "count": 0, "sector_counter": {}},
        concepts=["NA"],
        min_history=20,
    )

    assert result is not None
    assert result.base_score > 50
    assert result.startup_coeff == 1.0
    assert result.raw_adjusted_score > 50


def test_db_trend_score_matches_pure_trend_score():
    start = date(2026, 1, 1)
    records = [
        PriceVolumeBar(
            trade_date=start + timedelta(days=idx),
            close=10.0 + idx * 0.04,
            vol=10000.0,
        )
        for idx in range(60)
    ]

    db_result = _score_stock_from_records(
        ts_code="000001.SZ",
        name="平安银行",
        records=records,
        bull_profile={"rank_map": {}, "count": 0, "sector_counter": {}},
        concepts=["NA"],
        min_history=20,
    )
    pure_result = score_one_stock(
        TrendInput(
            ts_code="000001.SZ",
            name="平安银行",
            closes=[bar.close for bar in records],
        )
    )

    assert db_result is not None
    assert db_result.score == pure_result.score
