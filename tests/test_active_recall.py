from __future__ import annotations

from skills.rainevo.scripts import active_recall


def test_build_query_plan_adds_single_term_fallbacks() -> None:
    plan = active_recall.build_query_plan("Rainevo LLM Wiki GBrain 混合架构 主动召回")

    queries = [item.query for item in plan]

    assert "Rainevo" in queries
    assert "Wiki" in queries
    assert any(item.reason == "term" for item in plan)


def test_build_query_plan_keeps_two_character_cjk_terms() -> None:
    plan = active_recall.build_query_plan("青蛇 青龙 朱雀 triage 派工 wiki-route")
    queries = [item.query for item in plan if item.reason == "term"]

    assert "青蛇" in queries
    assert "青龙" in queries


def test_parse_recall_output_ignores_no_results_lines() -> None:
    payload = {"stdout": "No results.\n"}

    assert active_recall.parse_recall_output("missing", payload) == []
