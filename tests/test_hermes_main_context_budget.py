from __future__ import annotations

import json
from pathlib import Path

from scripts import hermes_main_context_budget as budget


def write_config(root: Path, *, context_limits: dict | None = None, tools: dict | None = None) -> None:
    config = {
        "agents": {
            "list": [
                {
                    "id": "main",
                    "model": {"primary": "deepseek/deepseek-v4-flash"},
                    "skills": ["session-logs", "rainevo", "perplexity-search"],
                    "skillsLimits": {"maxSkillsPromptChars": 900},
                    "contextLimits": context_limits
                    or {
                        "memoryGetMaxChars": 3000,
                        "memoryGetDefaultLines": 40,
                        "toolResultMaxChars": 5000,
                        "postCompactionMaxChars": 1200,
                    },
                    "tools": tools
                    or {
                        "profile": "minimal",
                        "alsoAllow": [
                            "sessions_list",
                            "sessions_send",
                            "sessions_spawn",
                            "sessions_yield",
                        ],
                        "deny": ["write", "edit", "apply_patch", "zhipu-vision__*"],
                    },
                    "thinkingDefault": "off",
                }
            ]
        }
    }
    (root / "config.yaml").write_text(json.dumps(config), encoding="utf-8")


def write_bootstrap_files(workspace: Path, *, chars_per_file: int = 5) -> None:
    for name in budget.BOOTSTRAP_FILES:
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x" * chars_per_file, encoding="utf-8")


def test_collect_budget_accepts_lightweight_main_policy(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write_config(tmp_path)
    write_bootstrap_files(workspace)

    report = budget.collect_budget(tmp_path, workspace)

    assert report["summary"]["errors"] == 0
    assert report["summary"]["warnings"] == 0
    assert report["config"]["main"]["skills"] == [
        "session-logs",
        "rainevo",
        "perplexity-search",
    ]
    assert report["config"]["main"]["tools"]["profile"] == "minimal"


def test_collect_budget_warns_when_main_context_limits_are_too_large(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write_config(
        tmp_path,
        context_limits={
            "memoryGetMaxChars": 6000,
            "memoryGetDefaultLines": 80,
            "toolResultMaxChars": 8000,
            "postCompactionMaxChars": 1200,
        },
    )
    write_bootstrap_files(workspace)

    report = budget.collect_budget(tmp_path, workspace)

    issue_codes = {issue["code"] for issue in report["issues"]}
    assert report["summary"]["warnings"] == 3
    assert "memory_get_chars_high" in issue_codes
    assert "memory_get_lines_high" in issue_codes
    assert "tool_result_chars_high" in issue_codes


def test_collect_budget_errors_when_required_main_skill_or_dispatch_tool_is_missing(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write_config(
        tmp_path,
        tools={
            "profile": "minimal",
            "alsoAllow": ["sessions_list"],
            "deny": ["write", "edit", "apply_patch"],
        },
    )
    write_bootstrap_files(workspace)
    config = json.loads((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    config["agents"]["list"][0]["skills"] = ["session-logs"]
    (tmp_path / "config.yaml").write_text(json.dumps(config), encoding="utf-8")

    report = budget.collect_budget(tmp_path, workspace)

    issue_codes = {issue["code"] for issue in report["issues"]}
    assert report["summary"]["errors"] == 3
    assert "missing_main_skill_rainevo" in issue_codes
    assert "missing_main_skill_perplexity-search" in issue_codes
    assert "missing_dispatch_tools" in issue_codes


def test_collect_budget_warns_when_bootstrap_files_exceed_target(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write_config(tmp_path)
    write_bootstrap_files(workspace, chars_per_file=1400)

    report = budget.collect_budget(tmp_path, workspace, bootstrap_target_chars=8000)

    expected_total = 1400 * len(budget.BOOTSTRAP_FILES)
    assert report["summary"]["bootstrapTotalChars"] == expected_total
    assert report["issues"] == [
        {
            "level": "warning",
            "code": "bootstrap_chars_high",
            "message": f"bootstrap files total {expected_total} chars exceeds target 8000",
            "suggestion": "keep AGENTS/MEMORY as indexes and move details to rules or skills",
        }
    ]
