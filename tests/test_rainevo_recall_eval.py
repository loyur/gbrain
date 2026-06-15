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
        + json.dumps({"query": "Rainevo active recall", "must_hit": ["Rainevo"]}, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )

    [case] = recall_eval.load_cases(path)

    assert case["id"] == "case-2"
    assert case["query"] == "Rainevo active recall"
    assert case["must_hit"] == ["Rainevo"]
    assert case["must_hit_any"] == []


def test_score_case_matches_terms_across_source_excerpt_and_raw() -> None:
    packet = {
        "hits": [
            {
                "source": "ai/compiled/03-AI工程与工具链/cron-timeout-and-sigkill-misdiagnosis",
                "excerpt": "Cron error 不一定是执行失败",
                "raw": {"path": "skills/rainevo/memory/MacClaw/ai/compiled/foo.md"},
            }
        ]
    }
    case = {
        "id": "cron-error",
        "query": "cron error",
        "must_hit": ["cron-timeout", "执行失败"],
        "precision_terms": ["Cron error"],
    }

    result = recall_eval.score_case(case, packet, k=1)

    assert result["ok"] is True
    assert result["precision_at_k"] == 1.0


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


def test_score_case_supports_must_hit_any() -> None:
    packet = {"hits": [{"title": "review gate pass with commit pending"}]}
    case = {
        "id": "pending",
        "query": "commit pending",
        "must_hit_any": ["commit=pending", "commit pending"],
    }

    result = recall_eval.score_case(case, packet, k=1)

    assert result["ok"] is True


def test_score_case_matches_multi_word_term_within_one_hit() -> None:
    packet = {"hits": [{"title": "ops/gbrain-changelog", "excerpt": "doctor fixed stale DB state"}]}
    case = {
        "id": "gbrain-doctor",
        "query": "gbrain doctor",
        "must_hit_any": ["gbrain doctor"],
    }

    result = recall_eval.score_case(case, packet, k=1)

    assert result["ok"] is True


def test_score_case_reports_missing_any_group() -> None:
    packet = {"hits": [{"title": "unrelated"}]}
    case = {"id": "x", "query": "x", "must_hit_any": ["alpha", "beta"]}

    result = recall_eval.score_case(case, packet, k=1)

    assert result["ok"] is False
    assert result["missing"] == ["any(alpha, beta)"]
