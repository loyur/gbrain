from __future__ import annotations

from skills.SupremeFormless.analysis.scoring.integration import _normalized_score_weights
from scoring.three_dimension.parallel_score import ParallelStockScoring


class StubScoring(ParallelStockScoring):
    def __init__(self):
        super().__init__("postgresql://example")

    def _calculate_tech_score(self, ts_code: str) -> float:
        return 80.0

    def _calculate_news_score_detail(self, ts_code: str) -> tuple[float, bool]:
        return 60.0, True

    def _calculate_fund_score(self, ts_code: str) -> float:
        return 40.0

    def _calculate_data_score(self, ts_code: str) -> float:
        return 70.0

    def _calculate_news_bonus(self, ts_code: str):
        return {
            "sentiment": "neutral",
            "score": 0.0,
            "reasoning": "test default",
            "news_count": 0,
            "model": "",
            "fallback": False,
        }


class PartialFailureScoring(StubScoring):
    def _calculate_news_score_detail(self, ts_code: str) -> tuple[float, bool]:
        raise RuntimeError("missing social sentiment table")


def test_calculate_total_score_uses_requested_weights_and_fields():
    result = StubScoring().calculate_total_score("600198.SH", 50.0)

    assert result == {
        "tech_score": 80.0,
        "news_score": 60.0,
        "news_sentiment_present": True,
        "data_score": 70.0,
        "fund_score": 40.0,
        "factor_score": 50.0,
        "factor_weight_effective": 0.0,
        "market_sentiment": 50.0,
        "news_bonus": {
            "sentiment": "neutral",
            "score": 0.0,
            "reasoning": "test default",
            "news_count": 0,
            "model": "",
            "fallback": False,
        },
        "total_score": 63.12,
        "used_tushare_fallback": False,
        "used_realtime_quote": False,
        "realtime_quote_time": None,
        "realtime_dimensions": [],
        "historical_dimensions": ["tech", "news", "fund", "data"],
    }


def test_calculate_total_score_falls_back_per_dimension_only():
    result = PartialFailureScoring().calculate_total_score("600198.SH", 50.0)

    assert result["tech_score"] == 80.0
    assert result["news_score"] == 50.0
    assert result["fund_score"] == 40.0
    assert result["data_score"] == 70.0
    assert result["factor_score"] == 50.0
    assert result["news_bonus"]["score"] == 0.0
    assert result["factor_weight_effective"] == 0.0
    assert result["total_score"] == 63.12
    assert result["used_tushare_fallback"] is False
    assert result["used_realtime_quote"] is False


def test_calculate_total_score_can_overlay_realtime_quote(monkeypatch):
    rows = [
        {
            "trade_date": "20260508",
            "open": 9.0,
            "high": 10.0,
            "low": 8.8,
            "close": 9.5,
            "vol": 100.0,
            "amount": 1000.0,
            "adj_factor": 1.0,
            "net_amount_main": 10.0,
            "sentiment_score": 60.0,
            "bullish": 1.0,
            "bearish": 1.0,
            "relevant_posts": 2.0,
        }
    ]

    class RealtimeScoring(StubScoring):
        def _fetch_stock_rows(self, ts_code: str):
            if ts_code in self._stock_rows_cache:
                return self._stock_rows_cache[ts_code]
            self._stock_rows_cache[ts_code] = [dict(row) for row in rows]
            return self._stock_rows_cache[ts_code]

        def _calculate_tech_score(self, ts_code: str) -> float:
            latest = self._fetch_stock_rows(ts_code)[-1]
            return latest["close"]

    def fake_quotes(codes):
        assert codes == ["600198"]
        return [{
            "price": 82.0,
            "open": 80.0,
            "high": 83.0,
            "low": 79.0,
            "volume": 200.0,
            "amount": 3000.0,
            "time": "20260508150000",
        }]

    monkeypatch.setattr(
        "scoring.three_dimension.parallel_score.get_realtime_quotes",
        fake_quotes,
    )

    result = RealtimeScoring().calculate_total_score("600198.SH", use_realtime=True)

    assert result["tech_score"] == 82.0
    assert result["used_realtime_quote"] is True
    assert result["realtime_quote_time"] == "20260508150000"
    assert "tech" in result["realtime_dimensions"]


def test_news_bonus_uses_llm_json(monkeypatch):
    class NewsBonusScoring(StubScoring):
        def _fetch_recent_news_for_bonus(self, ts_code: str):
            return [{
                "title": "公司签订重大订单",
                "source": "test",
                "sentiment": "positive",
                "sentiment_score": 80,
                "effective_time": "2026-05-14",
                "content": "订单金额较大，预计改善盈利。",
            }]

        def get_stock_name(self, ts_code: str) -> str:
            return "测试股份"

        def _calculate_news_bonus(self, ts_code: str):
            return ParallelStockScoring._calculate_news_bonus(self, ts_code)

    def fake_call_llm(*_args, **_kwargs):
        return {
            "ok": True,
            "content": '{"sentiment":"bullish","score":20,"reasoning":"重大订单改善盈利预期"}',
            "model": "fake/model",
        }

    monkeypatch.setattr(
        "scoring.three_dimension.parallel_score.call_llm",
        fake_call_llm,
    )

    result = NewsBonusScoring().calculate_total_score("600198.SH", 50.0)

    assert result["news_bonus"]["sentiment"] == "bullish"
    assert result["news_bonus"]["score"] == 20.0
    assert result["news_bonus"]["reasoning"] == "重大订单改善盈利预期"
    assert result["news_bonus"]["model"] == "fake/model"
    assert result["total_score"] == 83.12


def test_factor_score_preserves_zero_and_normalizes_custom_weight():
    result = StubScoring().calculate_total_score("600198.SH", 50.0, factor_score=0.0, factor_weight=0.7)

    assert result["factor_score"] == 0.0
    assert result["factor_weight_effective"] == 0.4667
    assert result["total_score"] == 33.67


def test_invalid_factor_weight_is_rejected():
    try:
        StubScoring().calculate_total_score("600198.SH", 50.0, factor_weight=1.2)
    except ValueError as exc:
        assert "factor_weight" in str(exc)
    else:
        raise AssertionError("invalid factor_weight should be rejected")


def test_normalized_score_weights_preserve_default_mix():
    assert _normalized_score_weights(0.20) == (0.20, 0.25, 0.35, 0.20)


def test_data_score_blends_market_data_with_financial_quality():
    class QualityScoring(StubScoring):
        def _calculate_market_data_score(self, ts_code: str) -> float:
            return 50.0

        def _calculate_fundamental_quality_score(self, ts_code: str) -> float:
            return 80.0

        def _calculate_data_score(self, ts_code: str) -> float:
            return ParallelStockScoring._calculate_data_score(self, ts_code)

    assert QualityScoring()._calculate_data_score("600198.SH") == 66.5


def test_news_bonus_skips_llm_for_neutralish_upstream_news(monkeypatch):
    class NeutralNewsScoring(StubScoring):
        def _fetch_recent_news_for_bonus(self, ts_code: str):
            return [{
                "title": "公司发布日常经营公告",
                "source": "test",
                "sentiment": "neutral",
                "sentiment_score": 50,
                "effective_time": "2026-05-14",
                "content": "未披露重大经营变化。",
            }]

        def _calculate_news_bonus(self, ts_code: str):
            return ParallelStockScoring._calculate_news_bonus(self, ts_code)

    def fail_call_llm(*_args, **_kwargs):
        raise AssertionError("neutralish news should not call LLM")

    monkeypatch.setattr(
        "scoring.three_dimension.parallel_score.call_llm",
        fail_call_llm,
    )

    result = NeutralNewsScoring().calculate_total_score("600198.SH", 50.0)

    assert result["news_bonus"]["sentiment"] == "neutral"
    assert result["news_bonus"]["score"] == 0.0
    assert result["news_bonus"]["news_count"] == 1
    assert result["news_bonus"]["model"] == "neutral-news-filter"


def test_get_stock_name_uses_prefetched_cache(monkeypatch):
    scorer = ParallelStockScoring("postgresql://example")
    scorer._stock_name_cache["600198.SH"] = "测试股份"

    def fail_connect(*_args, **_kwargs):
        raise AssertionError("prefetched stock name should not query database")

    monkeypatch.setattr(
        "scoring.three_dimension.parallel_score.psycopg.connect",
        fail_connect,
    )

    assert scorer.get_stock_name("600198.SH") == "测试股份"


def test_fetch_stock_rows_uses_prefetched_cache(monkeypatch):
    scorer = ParallelStockScoring("postgresql://example")
    rows = [{"trade_date": "20260514", "close": 10.0, "vol": 100.0}]
    scorer._stock_rows_cache["600198.SH"] = rows

    def fail_connect(*_args, **_kwargs):
        raise AssertionError("prefetched stock rows should not query database")

    monkeypatch.setattr(
        "scoring.three_dimension.parallel_score.psycopg.connect",
        fail_connect,
    )

    assert scorer._fetch_stock_rows("600198.SH") == rows
