from __future__ import annotations

from skills.SupremeFormless.qmt.scripts import sim_morning_trade


def test_build_candidate_pool_uses_independent_score_gate_source() -> None:
    candidates = sim_morning_trade.build_candidate_pool(
        pool_stocks=[],
        hot_topic_stocks=[],
        learning_matched_stocks=[],
        held_codes=set(),
        score_gate_stocks=[
            {
                "ts_code": "600001.SH",
                "name": "score gate",
                "current_price": 12.3,
                "trend_score": 86,
                "pnl_score": 84,
                "bias_pct": 0,
                "vol_ratio": 1.1,
            }
        ],
    )

    assert len(candidates) == 1
    assert candidates[0]["ts_code"] == "600001.SH"
    assert candidates[0]["_source"] == "score_gate"


def test_enrich_with_quotes_uses_latest_close_when_realtime_fails(monkeypatch) -> None:
    monkeypatch.setattr(
        sim_morning_trade,
        "get_realtime_quotes",
        lambda _codes: (_ for _ in ()).throw(RuntimeError("quote down")),
    )
    monkeypatch.setattr(
        sim_morning_trade,
        "_fetch_latest_close_map",
        lambda _trader, _codes: {"600001": 12.3},
    )

    enriched = sim_morning_trade.enrich_with_quotes(
        [
            {
                "ts_code": "600001.SH",
                "name": "fallback",
                "current_price": 0,
                "trend_score": 86,
                "pnl_score": 84,
                "bias_pct": 0,
                "vol_ratio": 1.1,
            }
        ],
        trader=object(),  # type: ignore[arg-type]
    )

    assert len(enriched) == 1
    assert enriched[0]["current_price"] == 12.3
    assert enriched[0]["price"] == 12.3


def test_enrich_with_quotes_skips_only_when_quote_and_fallback_missing(monkeypatch) -> None:
    monkeypatch.setattr(sim_morning_trade, "get_realtime_quotes", lambda _codes: [])
    monkeypatch.setattr(sim_morning_trade, "_fetch_latest_close_map", lambda _trader, _codes: {})

    enriched = sim_morning_trade.enrich_with_quotes(
        [{"ts_code": "600001.SH", "current_price": 0}],
        trader=object(),  # type: ignore[arg-type]
    )

    assert enriched == []
