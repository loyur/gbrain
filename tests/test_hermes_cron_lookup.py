from __future__ import annotations

import json
from pathlib import Path

from scripts import hermes_cron_lookup


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def make_cron_dir(tmp_path: Path) -> Path:
    cron_dir = tmp_path / "cron"
    (cron_dir / "runs").mkdir(parents=True)
    write_json(
        cron_dir / "jobs.json",
        {
            "jobs": [
                {
                    "id": "crawl-05-evening",
                    "enabled": True,
                    "agent": "qingshe",
                    "name": "内容爬虫-晚间",
                    "schedule": {"kind": "cron", "expr": "4 20 * * *", "tz": "Asia/Shanghai"},
                    "payload": {"message": "run_all_cron_launcher.sh crawl-05-evening"},
                },
                {
                    "id": "wiki-rainevo-index-daily",
                    "enabled": True,
                    "agent": "xuanwu",
                    "name": "Wiki index",
                    "schedule": {"kind": "cron", "expr": "0 4 * * *", "tz": "Asia/Shanghai"},
                },
                {
                    "id": "disabled-job",
                    "enabled": False,
                    "agentId": "main",
                    "schedule": {"kind": "cron", "expr": "0 1 * * *", "tz": "Asia/Shanghai"},
                },
            ]
        },
    )
    write_json(
        cron_dir / "jobs-state.json",
        {
            "jobs": {
                "crawl-05-evening": {
                    "state": {
                        "nextRunAtMs": 1780401840000,
                        "lastRunAtMs": 1780369970519,
                        "lastRunStatus": "error",
                    }
                },
                "wiki-rainevo-index-daily": {
                    "state": {
                        "nextRunAtMs": 1780344000000,
                        "lastRunAtMs": 1780265183221,
                        "lastRunStatus": "ok",
                    }
                },
            }
        },
    )
    (cron_dir / "runs" / "crawl-05-evening.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"ts": 1780229479765, "jobId": "crawl-05-evening", "status": "ok"}),
                json.dumps(
                    {
                        "ts": 1780370321603,
                        "jobId": "crawl-05-evening",
                        "status": "error",
                        "error": "cron: job interrupted by gateway restart",
                        "runAtMs": 1780369970519,
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )
    return cron_dir


def test_filter_jobs_by_id_and_state(tmp_path: Path) -> None:
    cron_dir = make_cron_dir(tmp_path)
    jobs = hermes_cron_lookup.iter_jobs(hermes_cron_lookup.load_json(cron_dir / "jobs.json"))
    state = hermes_cron_lookup.load_json(cron_dir / "jobs-state.json")
    records = [hermes_cron_lookup.job_record(job, state) for job in jobs]

    filtered = hermes_cron_lookup.filter_records(
        records,
        type("Args", (), {"id": ["crawl-05-evening"], "grep": None, "enabled": False, "runner": "all"})(),
    )
    record = filtered[0]

    assert record["id"] == "crawl-05-evening"
    assert record["runner"] == "hermes-cron"
    assert record["agent"] == "qingshe"
    assert record["lastStatus"] == "error"
    assert "20 * * *" in record["schedule"]
    assert record["nextRunAt"] != "-"


def test_grep_searches_payload_and_enabled_filter(tmp_path: Path) -> None:
    cron_dir = make_cron_dir(tmp_path)
    jobs = hermes_cron_lookup.iter_jobs(hermes_cron_lookup.load_json(cron_dir / "jobs.json"))
    state = hermes_cron_lookup.load_json(cron_dir / "jobs-state.json")
    records = [hermes_cron_lookup.job_record(job, state) for job in jobs]

    filtered = hermes_cron_lookup.filter_records(
        records,
        type("Args", (), {"id": None, "grep": "crawl-05", "enabled": True, "runner": "all"})(),
    )

    assert [record["id"] for record in filtered] == ["crawl-05-evening"]


def test_load_runs_returns_tail_records(tmp_path: Path) -> None:
    cron_dir = make_cron_dir(tmp_path)

    runs = [hermes_cron_lookup.run_record(event) for event in hermes_cron_lookup.load_runs(cron_dir / "runs", "crawl-05-evening", 1)]

    assert len(runs) == 1
    assert runs[0]["status"] == "error"
    assert runs[0]["error"] == "cron: job interrupted by gateway restart"


def test_main_json_next_sorts_by_next_run(tmp_path: Path, capsys) -> None:
    cron_dir = make_cron_dir(tmp_path)

    rc = hermes_cron_lookup.main(["--cron-dir", str(cron_dir), "--enabled", "--next", "1", "--json"])

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert [job["id"] for job in payload["jobs"]] == ["wiki-rainevo-index-daily"]


def test_parse_crontab_records_uses_preceding_comment_as_id() -> None:
    records = hermes_cron_lookup.parse_crontab_records(
        "\n".join(
            [
                "SHELL=/bin/zsh",
                "# BEGIN HERMES-MANAGED TASKS",
                "# media-inbound-wiki-watcher",
                "*/5 * * * * cd /workspace && scripts/media_inbound_wiki_watcher.sh",
                "# END HERMES-MANAGED TASKS",
            ]
        ),
        source="fixture",
    )

    assert len(records) == 1
    assert records[0]["runner"] == "system-crontab"
    assert records[0]["id"] == "media-inbound-wiki-watcher"
    assert records[0]["schedule"] == "*/5 * * * *"
    assert records[0]["source"] == "fixture"


def test_main_can_include_crontab_file(tmp_path: Path, capsys) -> None:
    cron_dir = make_cron_dir(tmp_path)
    crontab_file = tmp_path / "crontab.txt"
    crontab_file.write_text(
        "# high-frequency-watch\n*/2 * * * * /bin/echo ok\n",
        encoding="utf-8",
    )

    rc = hermes_cron_lookup.main(
        [
            "--cron-dir",
            str(cron_dir),
            "--include-crontab",
            "--crontab-file",
            str(crontab_file),
            "--runner",
            "system-crontab",
            "--json",
        ]
    )

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert [job["id"] for job in payload["jobs"]] == ["high-frequency-watch"]
