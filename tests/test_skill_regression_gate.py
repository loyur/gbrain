from __future__ import annotations

import json
from pathlib import Path

from scripts import skill_regression_gate


def test_run_cases_supports_file_contains_and_not_contains(tmp_path: Path) -> None:
    target = tmp_path / "sample.txt"
    target.write_text("alpha\nbeta\n", encoding="utf-8")

    cases = [
        {
            "id": "sample",
            "description": "sample case",
            "checks": [
                {"type": "file_contains", "path": str(target), "pattern": "alpha"},
                {"type": "file_not_contains", "path": str(target), "pattern": "gamma"},
            ],
        }
    ]

    results = skill_regression_gate.run_cases(cases)

    assert len(results) == 1
    assert results[0].status == "pass"
    assert [check.status for check in results[0].checks] == ["pass", "pass"]


def test_summary_marks_failed_case() -> None:
    cases = [
        {
            "id": "missing-pattern",
            "description": "should fail",
            "checks": [
                {"type": "file_contains", "path": "AGENTS.md", "pattern": "this pattern should not exist"},
            ],
        }
    ]

    results = skill_regression_gate.run_cases(cases)
    summary = skill_regression_gate.build_summary({"version": 1}, results)

    assert summary["status"] == "fail"
    assert summary["failed"] == 1


def test_default_fixture_is_valid_json() -> None:
    data = json.loads(skill_regression_gate.DEFAULT_CASES.read_text(encoding="utf-8"))

    assert data["version"] == 1
    assert data["cases"]
    assert all("id" in case and "checks" in case for case in data["cases"])
