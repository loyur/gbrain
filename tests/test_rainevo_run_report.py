import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skills.rainevo.wiki_manager.run_report import RunReport, build_quality_summary


def test_run_report_save_load_latest(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    old_report = RunReport(
        run_id="ai-20260520T010000Z",
        domain="ai",
        started_at="2026-05-20T01:00:00+00:00",
        finished_at="2026-05-20T01:00:01+00:00",
        duration_seconds=1.0,
        total_sources=3,
        compiled_count=1,
        failed_count=0,
        skipped_count=2,
        fallback_summary={"total": 1},
        quality_summary={"passed": 1},
        compiled_files=["ai/compiled/a.md"],
        failed_files=[],
    )
    latest_report = RunReport(
        run_id="ai-20260520T020000Z",
        domain="ai",
        started_at="2026-05-20T02:00:00+00:00",
        finished_at="2026-05-20T02:00:01+00:00",
        duration_seconds=1.0,
        total_sources=4,
        compiled_count=2,
        failed_count=1,
        skipped_count=1,
        fallback_summary={"total": 2},
        quality_summary={"passed": 2},
        compiled_files=["ai/compiled/b.md"],
        failed_files=[{"path": "ai/raw/c.md", "error": "boom"}],
    )
    old_report.save(state_dir)
    latest_path = latest_report.save(state_dir)

    loaded = RunReport.load(latest_path)
    assert loaded.run_id == latest_report.run_id
    assert loaded.failed_files == [{"path": "ai/raw/c.md", "error": "boom"}]

    latest = RunReport.latest(state_dir, "ai")
    assert latest is not None
    assert latest.run_id == latest_report.run_id
    assert RunReport.latest(state_dir, "finance") is None


def test_build_quality_summary_counts_scores_and_failed_files() -> None:
    summary = build_quality_summary([
        {"compiled": "ok.md", "quality": {"passed": True, "score": 90, "issues": []}},
        {"compiled": "bad.md", "quality": {"passed": False, "score": 55, "issues": [{"check": "empty"}]}},
        {"compiled": "missing.md"},
    ])

    assert summary["total"] == 2
    assert summary["passed"] == 1
    assert summary["failed"] == 1
    assert summary["missing"] == 1
    assert summary["avg_score"] == 72.5
    assert summary["failed_files"][0]["path"] == "bad.md"


def test_report_cli_prints_latest_report(tmp_path: Path, monkeypatch, capsys) -> None:
    from skills.rainevo.wiki_manager import core

    monkeypatch.setattr(core, "WORKSPACE_ROOT", tmp_path)
    report = RunReport(
        run_id="reading-20260520T030000Z",
        domain="reading",
        started_at="2026-05-20T03:00:00+00:00",
        finished_at="2026-05-20T03:00:01+00:00",
        duration_seconds=1.0,
        total_sources=1,
        compiled_count=1,
        failed_count=0,
        skipped_count=0,
        fallback_summary={},
        quality_summary={},
        compiled_files=["reading/compiled/a.md"],
        failed_files=[],
    )
    report.save(tmp_path / "state")

    assert core.main(["report", "--latest", "--domain", "reading"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["reading"]["run_id"] == report.run_id
