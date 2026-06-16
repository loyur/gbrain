from __future__ import annotations

from datetime import date, timedelta

from skills.SupremeFormless.analysis.agent_forum import run_agent_forum
from skills.SupremeFormless.sentiment.evening_report_fused import _build_part3_investment_advice


def _sample_fact_pack(**overrides):
    pack = {
        "trade_date": date.today(),
        "data_health": {"data_health_risk": False},
        "market_performance": {
            "market_direction": "看涨",
            "market_probability": 68,
            "market_breadth_score": 0.4,
            "indices": {
                "000001.SH": {"pct_chg": 0.8},
                "399006.SZ": {"pct_chg": 1.1},
            },
        },
        "market_sentiment": {"score": 50, "label": "中性", "total": 0},
        "pool_rows": [
            ("000001.SZ", "平安银行", None, None, None, None, 73.0, None, 61.0),
            ("000002.SZ", "万科A", None, None, None, None, 58.0, None, 54.0),
        ],
        "holdings": [{"ts_code": "000001.SZ", "name": "平安银行", "shares": 100}],
        "holding_scores": {"000001.SZ": {"total_score": 72, "trend_score": 68, "pnl_score": 58}},
        "important_news": [{"title": "政策支持科技创新", "content": "产业方向持续推进"}],
        "strong_boards": [{"board_name": "人工智能"}],
    }
    pack.update(overrides)
    return pack


def test_agent_forum_outputs_structured_json_with_evidence_ids():
    forum = run_agent_forum(_sample_fact_pack())

    assert set(["claims", "risks", "disagreements", "final_actions"]).issubset(forum)
    assert forum["claims"]
    assert forum["final_actions"]
    fact_ids = {fact["id"] for fact in forum["facts"]}

    for claim in forum["claims"]:
        assert claim["role"] in {"数据校验员", "看多分析员", "看空分析员", "风控员"}
        assert claim["evidence_ids"]
        assert set(claim["evidence_ids"]).issubset(fact_ids)
        assert 0.0 < claim["confidence"] <= 0.95

    for action in forum["final_actions"]:
        assert action["evidence_ids"]
        assert set(action["evidence_ids"]).issubset(fact_ids)
        assert "下单" not in action["action"]


def test_agent_forum_downweights_stale_and_fallback_data():
    forum = run_agent_forum(
        _sample_fact_pack(
            trade_date=date.today() - timedelta(days=7),
            data_health={"data_health_risk": True, "missing": ["stock_index_daily"]},
            market_performance={"indices": {}},
            pool_rows=[],
            important_news=[],
        )
    )

    assert any(fact["stale"] or fact["fallback"] for fact in forum["facts"])
    assert any(risk["severity"] in {"high", "medium"} for risk in forum["risks"])
    assert any(action["priority"] == "high" for action in forum["final_actions"])


def test_agent_forum_accepts_string_missing_index_entries():
    forum = run_agent_forum(
        _sample_fact_pack(
            data_health={
                "data_health_risk": True,
                "trade_date": "20260529",
                "checked_table": "public.stock_index_daily",
                "missing_indices": ["000001.SH", {"ts_code": "399001.SZ", "name": "深证成指"}],
            }
        )
    )

    risks = " ".join(str(item.get("risk") or "") for item in forum["risks"])
    assert "000001.SH" in risks
    assert "深证成指" in risks
    assert "{'data_health_risk'" not in risks


def test_sentiment_only_signal_cannot_create_strong_action():
    forum = run_agent_forum(
        _sample_fact_pack(
            market_performance={
                "market_direction": "震荡",
                "market_probability": 55,
                "market_breadth_score": 0.0,
                "indices": {
                    "000001.SH": {"pct_chg": 0.0},
                    "399006.SZ": {"pct_chg": 0.0},
                },
            },
            market_sentiment={"score": 30, "label": "偏弱", "total": 12},
            data_health={},
            pool_rows=[("000002.SZ", "万科A", None, None, None, None, 58.0, None, 54.0)],
            holdings=[],
            holding_scores={},
            strong_boards=[],
        )
    )

    assert forum["final_actions"]
    assert all(action["priority"] != "high" for action in forum["final_actions"])
    assert any("情绪" in action["action"] for action in forum["final_actions"])


def test_evening_report_embeds_forum_as_readable_text():
    forum = run_agent_forum(_sample_fact_pack())
    section = _build_part3_investment_advice(
        pool_rows=[],
        holdings=[],
        holding_scores={},
        sentiment=None,
        market={},
        agent_forum=forum,
    )

    assert "轻量投研论坛" in section
    assert "核心观点" in section
    assert "行动草案" in section
    assert "```json" not in section
    assert '"claims"' not in section
