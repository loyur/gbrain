from __future__ import annotations

from pathlib import Path

from scripts import hermes_main_context_budget as budget


def write_config(root: Path, *, delegation: str | None = None) -> None:
    (root / "config.yaml").write_text(
        f"""
model:
  default: evomap-deepseek-v4-flash
memory:
  memory_enabled: true
  user_profile_enabled: true
delegation:
{delegation or "  child_timeout_seconds: 600\n  max_concurrent_children: 3"}
""",
        encoding="utf-8",
    )


def write_bootstrap_files(workspace: Path, *, chars_per_file: int = 5) -> None:
    for name in budget.BOOTSTRAP_FILES:
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x" * chars_per_file, encoding="utf-8")


def test_collect_budget_accepts_native_hermes_config(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write_config(tmp_path)
    write_bootstrap_files(workspace)

    report = budget.collect_budget(tmp_path, workspace)

    assert report["summary"]["errors"] == 0
    assert report["summary"]["warnings"] == 0
    assert report["config"]["hermes"]["model"]["default"] == "evomap-deepseek-v4-flash"
    assert report["config"]["hermes"]["delegation"]["child_timeout_seconds"] == 600


def test_collect_budget_warns_when_delegation_baselines_missing(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write_config(tmp_path, delegation="  {}")
    write_bootstrap_files(workspace)

    report = budget.collect_budget(tmp_path, workspace)

    issue_codes = {issue["code"] for issue in report["issues"]}
    assert report["summary"]["errors"] == 0
    assert "delegation_timeout_missing" in issue_codes
    assert "delegation_concurrency_missing" in issue_codes


def test_collect_budget_warns_when_bootstrap_files_exceed_target(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write_config(tmp_path)
    write_bootstrap_files(workspace, chars_per_file=2100)

    report = budget.collect_budget(tmp_path, workspace, bootstrap_target_chars=8000)

    expected_total = 2100 * len(budget.BOOTSTRAP_FILES)
    assert report["summary"]["bootstrapTotalChars"] == expected_total
    assert {
        "level": "warning",
        "code": "bootstrap_chars_high",
        "message": f"bootstrap files total {expected_total} chars exceeds target 8000",
        "suggestion": "keep AGENTS/MEMORY as indexes and move details to rules or skills",
    } in report["issues"]
