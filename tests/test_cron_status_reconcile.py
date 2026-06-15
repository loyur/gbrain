from __future__ import annotations

import json
from pathlib import Path

from scripts import cron_status_reconcile as reconcile


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_daily_info_success_summary_marks_error_as_stale(tmp_path: Path) -> None:
    write_json(
        tmp_path / "cron" / "jobs.json",
        {
            "jobs": [
                {
                    "id": "daily-info-midday",
                    "name": "每日信息汇总-12:25（玄武增量-中午）",
                    "agentId": "xuanwu",
                    "last_status": "error",
                    "last_error": "Script exited with code 1",
                    "last_run_at": "2026-06-15T12:25:37+08:00",
                }
            ]
        },
    )
    write_json(
        tmp_path / "state" / "daily_info" / "2026-06-15" / "midday.daily_cron_summary.json",
        {"ok": True, "date": "2026-06-15", "window": "midday"},
    )

    report = reconcile.build_report(tmp_path)

    assert report["problem_count"] == 1
    record = report["records"][0]
    assert "stale_error_success_evidence" in record["findings"]
    assert record["evidence"][0]["kind"] == "daily_info_summary_ok"


def test_encoding_error_is_classified_and_latest_log_is_lossy_decoded(tmp_path: Path) -> None:
    write_json(
        tmp_path / "cron" / "jobs.json",
        {
            "jobs": [
                {
                    "id": "tushare-ths-member-weekly",
                    "name": "Tushare 同花顺会员",
                    "agent": "qingshe",
                    "last_status": "error",
                    "last_error": "Script execution failed: 'utf-8' codec can't decode byte 0xbc",
                }
            ]
        },
    )
    log_path = tmp_path / "logs" / "cron" / "no_agent" / "tushare-ths-member-weekly_20260615_060841.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_bytes(b"ok before invalid \xbc after")

    report = reconcile.build_report(tmp_path)

    record = report["records"][0]
    assert "encoding_decode_failure" in record["findings"]
    assert "log_contains_replacement_bytes" in record["findings"]
    log_evidence = record["evidence"][0]
    assert log_evidence["kind"] == "latest_no_agent_log"
    assert log_evidence["replacement_count"] >= 1
