from __future__ import annotations

from skills.SupremeFormless.scripts.report import daily_a_share_review as review


def test_market_data_needs_realtime_fallback_when_daily_missing() -> None:
    data = {
        "indexes": {},
        "stock_count": 0,
        "up_count": 0,
        "down_count": 0,
        "flat_count": 0,
    }

    assert review._market_data_needs_realtime_fallback(data) is True


def test_apply_realtime_market_fallback_populates_core_facts() -> None:
    data = {
        "indexes": {},
        "stock_count": 0,
        "up_count": 0,
        "down_count": 0,
        "flat_count": 0,
        "limit_up": None,
        "data_sources": ["db"],
        "data_quality_warnings": [],
    }
    snapshot = {
        "index_rows": [
            {"ts_code": "000001.SH", "price": 3100.5, "pct_chg": 0.5, "amount": 200_000_000_000},
            {"ts_code": "000688.SH", "price": 900.0, "pct_chg": -1.2, "amount": 50_000_000_000},
            {"ts_code": "399006.SZ", "price": 1900.0, "pct_chg": 1.0, "amount": 80_000_000_000},
        ],
        "stock_rows": [
            {"ts_code": "000001.SZ", "pct_chg": 10.0, "amount": 1_000_000_000},
            {"ts_code": "000002.SZ", "pct_chg": -2.0, "amount": 2_000_000_000},
            {"ts_code": "600000.SH", "pct_chg": 0.0, "amount": 3_000_000_000},
        ],
    }

    review._apply_realtime_market_fallback(data, snapshot)

    assert data["indexes"]["上证指数"]["close"] == 3100.5
    assert data["indexes"]["科创50"]["pct_chg"] == -1.2
    assert data["up_count"] == 1
    assert data["down_count"] == 1
    assert data["flat_count"] == 1
    assert data["stock_count"] == 3
    assert data["limit_up"] is None
    assert "limit_up_estimated" not in data
    assert data["strong_up"] == 1
    assert data["amount_yi"] == 60.0
    assert data["pct_distribution"][">=+7%"] == 1
    assert "realtime_quote" in data["data_sources"]
    assert data["data_quality_warnings"]


def test_apply_realtime_market_fallback_preserves_existing_limit_up_and_amount_change() -> None:
    data = {
        "indexes": {},
        "stock_count": 0,
        "up_count": 0,
        "down_count": 0,
        "flat_count": 0,
        "limit_up": 5,
        "amount_change_pct": 12.3,
        "data_sources": ["db"],
        "data_quality_warnings": [],
    }
    snapshot = {
        "index_rows": [],
        "stock_rows": [
            {"ts_code": "000001.SZ", "pct_chg": 10.0, "amount": "100000000"},
            {"ts_code": "000002.SZ", "pct_chg": 9.9, "amount": 200_000_000},
            {"ts_code": "600000.SH", "pct_chg": -1.0, "amount": 300_000_000},
        ],
    }

    review._apply_realtime_market_fallback(data, snapshot)

    assert data["limit_up"] == 5
    assert "limit_up_estimated" not in data
    assert data["up_count"] == 2
    assert data["down_count"] == 1
    assert data["amount_yi"] == 6.0
    assert data["amount_change_pct"] == 12.3


def test_rule_based_commentary_handles_missing_sector_and_fund_lists() -> None:
    data = {
        "indexes": {
            "上证指数": {"close": 3100.5, "pct_chg": 0.5},
            "科创50": {"close": 900.0, "pct_chg": -1.2},
            "创业板指": {"close": 1900.0, "pct_chg": 1.0},
        },
        "up_count": 1,
        "down_count": 1,
        "flat_count": 1,
        "amount_yi": 60.0,
        "amount_change_pct": None,
        "limit_up": 1,
        "strong_up": 1,
        "market_net_yi": None,
        "north_yi": None,
        "sectors": [],
        "concepts": [],
        "fund_in": [],
        "data_quality_warnings": ["实时行情 fallback 已启用"],
    }

    commentary = review.build_rule_based_commentary(data)

    assert "数据质量提示" in commentary["market_review"]
    assert "行业数据缺口" in commentary["sector_review"]
    assert "资金数据缺口" in commentary["fund_review"]
