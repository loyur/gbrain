from __future__ import annotations

import json

from skills.rainevo.scripts import rainevo_recall_eval as recall_eval


def test_default_fixture_has_twenty_cases() -> None:
    cases = recall_eval.load_cases(recall_eval.DEFAULT_CASES)

    assert len(cases) >= 20


def test_load_cases_skips_comments_and_defaults_id(tmp_path) -> None:
    path = tmp_path / "cases.jsonl"
    path.write_text(
        "# comment\n"
        '{"query":"Rainevo active recall","must_hit":["Rainevo"]}\n',
        encoding="utf-8",
    )

    [case] = recall_eval.load_cases(path)

    assert case["id"] == "case-2"
    assert case["query"] == "Rainevo active recall"
    assert case["must_hit"] == ["Rainevo"]


def test_run_eval_scores_must_hit_with_fake_runner() -> None:
    cases = [
        {
            "id": "active-recall",
            "query": "Rainevo 主动召回",
            "must_hit": ["主动召回"],
            "precision_terms": ["Rainevo", "主动召回"],
        }
    ]

    def runner(query: str, limit: int, timeout: int) -> dict:
        return {
            "ok": True,
            "stdout": json.dumps(
                [
                    {
                        "title": "Rainevo 主动召回",
                        "excerpt": f"{query} bounded fail-open",
                        "source": "wiki-ai-active-recall",
                    }
                ],
                ensure_ascii=False,
            ),
        }

    summary = recall_eval.run_eval(cases, runner=runner)

    assert summary["ok"] is True
    assert summary["passed"] == 1
    assert summary["results"][0]["precision_at_k"] == 0.2


def test_score_case_precision_uses_requested_k_denominator() -> None:
    score = recall_eval.score_case(
        {"id": "p", "query": "x", "must_hit": [], "precision_terms": ["relevant"]},
        {"hits": [{"title": "relevant", "excerpt": ""}]},
        k=5,
    )

    assert score["precision_at_k"] == 0.2


def test_score_case_reports_missing_terms() -> None:
    score = recall_eval.score_case(
        {"id": "missing", "query": "x", "must_hit": ["must"]},
        {"hits": [{"title": "other", "excerpt": "text"}]},
        k=5,
    )

    assert score["ok"] is False
    assert score["missing"] == ["must"]
