from __future__ import annotations

import json

from skills.rainevo.scripts import active_recall


def test_build_query_plan_includes_task_terms_and_extra_queries() -> None:
    plan = active_recall.build_query_plan(
        "Rainevo 主动召回 active recall 优化",
        ["Rainevo Wiki"],
    )

    assert plan[0].reason == "task"
    assert "Rainevo" in plan[0].query
    assert any(item.reason == "terms" for item in plan)
    assert plan[-1].query == "Rainevo Wiki"


def test_build_active_recall_merges_hits_from_json_runner() -> None:
    def runner(query: str, limit: int, timeout: int) -> dict:
        return {
            "ok": True,
            "stdout": json.dumps(
                {
                    "results": [
                        {
                            "title": "Rainevo Wiki 编译",
                            "excerpt": f"{query} raw compiled index",
                            "source": "wiki-ai-rainevo",
                            "final_score": 0.91,
                        }
                    ]
                },
                ensure_ascii=False,
            ),
        }

    packet = active_recall.build_active_recall(
        "Rainevo Wiki 编译",
        extra_queries=["主动召回"],
        runner=runner,
    )

    assert packet["ok"] is True
    assert packet["query_plan"]
    assert len(packet["hits"]) == 1
    assert packet["hits"][0]["source"] == "wiki-ai-rainevo"


def test_build_active_recall_round_robins_query_groups() -> None:
    def runner(query: str, limit: int, timeout: int) -> dict:
        if query == "extra-query":
            results = [{"title": "Extra query hit", "source": "extra", "excerpt": "more specific"}]
        else:
            results = [
                {"title": "Task hit A", "source": "task-a", "excerpt": "first"},
                {"title": "Task hit B", "source": "task-b", "excerpt": "second"},
            ]
        return {"ok": True, "stdout": json.dumps({"results": results}, ensure_ascii=False)}

    packet = active_recall.build_active_recall(
        "alpha",
        extra_queries=["extra-query"],
        limit=2,
        runner=runner,
    )

    assert [hit["source"] for hit in packet["hits"]] == ["task-a", "extra"]


def test_format_seed_is_fail_open_when_no_hits() -> None:
    text = active_recall.format_seed({"query_plan": [], "hits": []})

    assert "Rainevo 主动召回" in text
    assert "fail-open" in text
