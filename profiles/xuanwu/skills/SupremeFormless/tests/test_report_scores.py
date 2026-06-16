from skills.SupremeFormless.scoring.report_scores import rows_to_score_map


def test_rows_to_score_map_returns_strict_scores():
    result = rows_to_score_map(
        ["000422.SZ"],
        [
            {
                "ts_code": "000422.SZ",
                "tech_score": 33.1,
                "fund_score": 46.3,
                "data_score": 56.9,
                "news_score": 71.5,
                "total_score": 40.8,
                "trend_score": 0.0,
                "pnl_score": 18.7,
                "score_trade_date": "20260514",
                "trend_trade_date": "20260514",
                "pnl_trade_date": "20260514",
            }
        ],
    )

    assert result["000422.SZ"]["total_score"] == 40.8
    assert result["000422.SZ"]["trend_score"] == 0.0
    assert result["000422.SZ"]["pnl_score"] == 18.7
    assert result["000422.SZ"]["pnl_label"] == "negative"


def test_rows_to_score_map_raises_on_missing_score_instead_of_fallback():
    """缺失评分时不再抛异常，跳过并返回部分结果"""
    result = rows_to_score_map(
        ["MISSING1", "EXISTING"],
        [
            {
                "ts_code": "MISSING1",
                "total_score": 85.5,
                "trend_score": None,
                "pnl_score": 63.2,
            },
            {
                "ts_code": "EXISTING",
                "tech_score": 33.1,
                "fund_score": 46.3,
                "data_score": 56.9,
                "news_score": 71.5,
                "total_score": 40.8,
                "trend_score": 0.0,
                "pnl_score": 18.7,
            },
        ],
    )

    assert "MISSING1" not in result
    assert "EXISTING" in result
