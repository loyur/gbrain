from __future__ import annotations

import json
from pathlib import Path

from scripts import system_health_dashboard as dashboard


def write_receipt(
    root: Path,
    name: str,
    *,
    exit_code: int = 0,
    omit: set[str] | None = None,
    receipt_json: str = "{}\n",
    codex_log: str = "ok\n",
) -> Path:
    receipt_dir = root / "execution_receipt" / name
    receipt_dir.mkdir(parents=True)
    files = {
        "execution_receipt.json": receipt_json,
        "exit_code": f"{exit_code}\n",
        "codex.log": codex_log,
        "before.sha256": "before\n",
        "after.sha256": "after\n",
        "changed_files.txt": "",
    }
    for filename, content in files.items():
        if filename not in (omit or set()):
            (receipt_dir / filename).write_text(content, encoding="utf-8")
    return receipt_dir


def test_receipt_missing_required_files_is_reported(tmp_path: Path) -> None:
    write_receipt(tmp_path, "missing_after", omit={"after.sha256"})

    report = dashboard.collect_dashboard(tmp_path, git_log_runner=lambda _: [])

    assert report["receipts"]["missing_required_files"] == [
        {"receipt": "missing_after", "missing": ["after.sha256"]}
    ]


def test_nonzero_exit_code_is_reported(tmp_path: Path) -> None:
    write_receipt(tmp_path, "failed_job", exit_code=2)

    report = dashboard.collect_dashboard(tmp_path, git_log_runner=lambda _: [])

    assert report["receipts"]["nonzero_exit_codes"] == [
        {"receipt": "failed_job", "exit_code": 2}
    ]


def test_cron_job_count_is_included_when_cron_jobs_json_exists(tmp_path: Path) -> None:
    (tmp_path / "cron-jobs.json").write_text(
        json.dumps({"jobs": [{"id": "a"}, {"id": "b", "enabled": False}]}),
        encoding="utf-8",
    )

    report = dashboard.collect_dashboard(tmp_path, git_log_runner=lambda _: [])

    assert report["cron"]["present"] is True
    assert report["cron"]["job_count"] == 2
    assert report["cron"]["enabled_count"] == 1


def test_cron_job_count_prefers_current_cron_jobs_path(tmp_path: Path) -> None:
    cron_dir = tmp_path / "cron"
    cron_dir.mkdir()
    (cron_dir / "jobs.json").write_text(
        json.dumps({"jobs": [{"id": "a"}, {"id": "b", "enabled": False}, {"id": "c"}]}),
        encoding="utf-8",
    )

    report = dashboard.collect_dashboard(tmp_path, git_log_runner=lambda _: [])

    assert report["cron"]["present"] is True
    assert report["cron"]["job_count"] == 3
    assert report["cron"]["enabled_count"] == 2
    assert report["summary"]["cron_reconcile_problem_jobs"] == 0
    assert report["summary"]["pending_crystallization_commit_pending"] == 0
    assert report["summary"]["profile_preflight_issues"] == 0
    assert report["profiles"]["profile_count"] == 0


def test_json_output_is_valid_json(tmp_path: Path, capsys) -> None:
    write_receipt(tmp_path, "ok_job")

    exit_code = dashboard.main(
        ["--root", str(tmp_path), "--json"],
        git_log_runner=lambda _: ["abc123 test commit"],
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["git"]["recent_commits"] == ["abc123 test commit"]


def test_timeout_receipt_is_reported_from_bounded_codex_log(tmp_path: Path) -> None:
    write_receipt(
        tmp_path,
        "job_timeout",
        codex_log=("x" * 70_000) + " timeout after read limit\n",
    )
    write_receipt(
        tmp_path,
        "job_timed_out",
        codex_log="process timed out after 180s\n" + ("x" * 70_000),
    )

    report = dashboard.collect_dashboard(tmp_path, git_log_runner=lambda _: [])

    assert report["receipts"]["timeouts"] == [
        {"receipt": "job_timed_out", "source": "codex.log"}
    ]
    assert report["summary"]["receipt_timeouts"] == 1


def test_unreviewed_receipt_is_reported_when_review_fields_missing(tmp_path: Path) -> None:
    write_receipt(tmp_path, "needs_review", receipt_json='{"task": "x"}\n')
    write_receipt(tmp_path, "reviewed", receipt_json='{"reviewer": "baiqi", "verdict": "pass"}\n')

    report = dashboard.collect_dashboard(tmp_path, git_log_runner=lambda _: [])

    assert report["receipts"]["unreviewed_receipts"] == [
        {"receipt": "needs_review", "reason": "missing review metadata"}
    ]
    assert report["summary"]["unreviewed_receipts"] == 1


def test_email_requires_report_and_invokes_unified_sender(tmp_path: Path, capsys) -> None:
    calls = []

    def fake_sender(root: Path, report_path: Path, subject: str) -> int:
        calls.append((root, report_path, subject))
        return 0

    exit_code = dashboard.main(
        [
            "--root",
            str(tmp_path),
            "--email",
            "--subject",
            "Hermes Health Test",
            "--json",
        ],
        git_log_runner=lambda _: [],
        email_sender=fake_sender,
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert len(calls) == 1
    assert calls[0][0] == tmp_path
    assert calls[0][1] == Path(payload["report_path"])
    assert calls[0][1].parent == tmp_path / "reports" / "system_health"
    assert calls[0][2] == "Hermes Health Test"
    assert payload["email"]["sent"] is True


def test_without_email_does_not_invoke_sender(tmp_path: Path, capsys) -> None:
    calls = []

    def fake_sender(root: Path, report_path: Path, subject: str) -> int:
        calls.append((root, report_path, subject))
        return 0

    exit_code = dashboard.main(
        ["--root", str(tmp_path), "--write-report", "--json"],
        git_log_runner=lambda _: [],
        email_sender=fake_sender,
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert calls == []
    assert "report_path" in payload
    assert "email" not in payload
