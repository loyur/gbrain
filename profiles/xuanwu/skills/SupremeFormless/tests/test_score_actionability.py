from __future__ import annotations

from skills.SupremeFormless.scoring.three_dimension.batch_scoring import ScoreResult
from skills.SupremeFormless.scoring.pool.actionability import is_score_result_actionable


def make_result(**overrides):
    data = {
        "ts_code": "000001.SZ",
        "name": "平安银行",
        "tech_score": 50.0,
        "news_score": 50.0,
        "data_score": 50.0,
        "fund_score": 50.0,
        "total_score": 50.0,
        "trending_score": 0.0,
        "trending_is_valid": False,
        "pnl_score": 50.0,
        "used_tushare_fallback": False,
        "error": None,
    }
    data.update(overrides)
    return ScoreResult(**data)


def test_neutral_default_score_is_not_actionable():
    actionable, reason = is_score_result_actionable(make_result())
    assert actionable is False
    assert reason == "neutral_default_score"


def test_tushare_fallback_score_is_not_actionable():
    actionable, reason = is_score_result_actionable(make_result(used_tushare_fallback=True))
    assert actionable is False
    assert reason == "tushare_fallback"


def test_real_non_neutral_score_is_actionable():
    actionable, reason = is_score_result_actionable(
        make_result(tech_score=71.0, news_score=62.0, data_score=66.0, fund_score=59.0, total_score=65.3)
    )
    assert actionable is True
    assert reason is None


def test_real_pnl_signal_with_neutral_dimensions_is_actionable():
    actionable, reason = is_score_result_actionable(make_result(pnl_score=20.0))
    assert actionable is True
    assert reason is None


def test_zero_pnl_signal_with_neutral_dimensions_is_actionable():
    actionable, reason = is_score_result_actionable(make_result(pnl_score=0.0))
    assert actionable is True
    assert reason is None
