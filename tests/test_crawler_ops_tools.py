from __future__ import annotations

import json
from pathlib import Path

from scripts import crawler_cron_reconcile, repair_crawler_pid_completion, sanitize_crawler_logs


def test_crawler_cron_reconcile_reports_artifact_mismatches(tmp_path: Path) -> None:
    cron_dir = tmp_path / "cron"
    log_dir = tmp_path / "logs"
    pid_dir = tmp_path / "pids"
    cron_dir.mkdir()
    log_dir.mkdir()
    pid_dir.mkdir()
    (cron_dir / "jobs.json").write_text(
        json.dumps(
            {
                "jobs": [
                    {
                        "id": "crawl-02-morning",
                        "enabled": True,
                        "agent": "qingshe",
                        "schedule": {"kind": "cron", "expr": "0 8 * * *"},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (log_dir / "crawl-02-morning.log").write_bytes(
        b"ok\nHERMES_CRAWLER_EXIT crawl-02-morning rc=0 at=now\n"
    )
    (log_dir / "crawl-04-post-market.log").write_bytes(b"bad\x00log\n")
    (pid_dir / "crawl-04-post-market.pid").write_text("state=running\n", encoding="utf-8")

    report = crawler_cron_reconcile.build_report(cron_dir=cron_dir, log_dir=log_dir, pid_dir=pid_dir)
    records = {record["job_id"]: record for record in report["records"]}

    assert records["crawl-02-morning"]["findings"] == []
    assert "log_or_pid_without_enabled_cron_job" in records["crawl-04-post-market"]["findings"]
    assert "log_contains_nul" in records["crawl-04-post-market"]["findings"]
    assert "pid_missing_completion" in records["crawl-04-post-market"]["findings"]


def test_sanitize_crawler_logs_removes_nul_only_when_write(tmp_path: Path) -> None:
    log_path = tmp_path / "crawl-02-morning.log"
    log_path.write_bytes(b"a\x00b\n")

    dry = sanitize_crawler_logs.sanitize_one(log_path, write=False)
    assert dry["nul_count"] == 1
    assert dry["changed"] is False
    assert log_path.read_bytes() == b"a\x00b\n"

    fixed = sanitize_crawler_logs.sanitize_one(log_path, write=True)
    assert fixed["changed"] is True
    assert log_path.read_bytes() == b"ab\n"


def test_repair_crawler_pid_completion_appends_from_matching_exit_marker(tmp_path: Path) -> None:
    pid_dir = tmp_path / "pids"
    log_dir = tmp_path / "logs"
    pid_dir.mkdir()
    log_dir.mkdir()
    pid_path = pid_dir / "crawl-04-post-market.pid"
    pid_path.write_text("pid=123\nstate=running\n", encoding="utf-8")
    (log_dir / "crawl-04-post-market.log").write_text(
        "\n".join(
            [
                "HERMES_CRAWLER_EXIT crawl-02-morning rc=0 at=old",
                "HERMES_CRAWLER_EXIT crawl-04-post-market rc=0 at=2026-06-05T16:51:10+0800",
            ]
        ),
        encoding="utf-8",
    )

    dry = repair_crawler_pid_completion.repair_one(pid_path, log_dir=log_dir, write=False)
    assert dry["changed"] is False
    assert dry["repair"] == {"rc": "0", "finished_at": "2026-06-05T16:51:10+0800"}

    fixed = repair_crawler_pid_completion.repair_one(pid_path, log_dir=log_dir, write=True)
    assert fixed["changed"] is True
    content = pid_path.read_text(encoding="utf-8")
    assert "state=finished" in content
    assert "rc=0" in content
    assert "finished_at=2026-06-05T16:51:10+0800" in content
