from __future__ import annotations

import errno
import os
import textwrap
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from skills.rainevo.heal.cron_failure_modes import (
    classify_cron_event_failure,
    classify_failure_text,
    retry_write_operation,
)
from scripts import cron_health_report
from skills.rainevo.heal import cron_heal_watcher


def test_edit_failure_is_auxiliary_not_core_failure() -> None:
    mode = classify_cron_event_failure(
        {
            "status": "error",
            "error": "⚠️ 📝 Edit: in ~/.hermes/workspace/logs/review.log failed",
            "diagnostics": {
                "entries": [
                    {
                        "source": "tool",
                        "severity": "error",
                        "message": "⚠️ 📝 Edit: in ~/.hermes/workspace/logs/review.log failed",
                    }
                ]
            },
        }
    )

    assert mode.mode == "auxiliary_operation_failure"
    assert mode.operation == "edit"


def test_core_timeout_stays_core_failure() -> None:
    mode = classify_failure_text("cron: job execution timed out", "error")

    assert mode.mode == "core_failure"


def test_backticked_edit_and_write_failures_are_auxiliary() -> None:
    edit_mode = classify_failure_text("⚠️ 📝 Edit: `in AGENTS.md` failed", "error")
    write_mode = classify_failure_text(
        "⚠️ ✍️ Write: to ~/.hermes/workspace/memory/logs/routing.md (2753 chars) failed",
        "error",
    )

    assert edit_mode.mode == "auxiliary_operation_failure"
    assert edit_mode.operation == "edit"
    assert write_mode.mode == "auxiliary_operation_failure"
    assert write_mode.operation == "write"


def test_retry_write_operation_retries_then_succeeds() -> None:
    attempts = {"count": 0}
    retry_events = []

    def flaky_write() -> str:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise OSError(errno.EBUSY, "resource busy")
        return "ok"

    result = retry_write_operation(
        flaky_write,
        attempts=3,
        delay_seconds=0,
        on_retry=lambda attempt, exc: retry_events.append((attempt, exc.errno)),
    )

    assert result == "ok"
    assert attempts["count"] == 3
    assert retry_events == [(1, errno.EBUSY), (2, errno.EBUSY)]


def test_cron_health_report_counts_auxiliary_failure_as_success() -> None:
    stats_by_id = {"job-a": cron_health_report.JobStats(job_id="job-a", job_type="agentTurn")}
    cron_health_report.add_event(
        {
            "jobId": "job-a",
            "status": "error",
            "error": "⚠️ 📝 Edit: in ~/.hermes/workspace/logs/review.log failed",
            "durationMs": 1000,
        },
        stats_by_id,
        1,
    )

    stats = stats_by_id["job-a"]
    assert stats.success == 1
    assert stats.failed == 0
    assert stats.auxiliary_failures == 1
    assert "辅助操作失败" in stats.flags


def test_cron_heal_watcher_ignores_auxiliary_edit_failure() -> None:
    run = cron_heal_watcher.RunRecord(
        status="error",
        summary="⚠️ 📝 Edit: in ~/.hermes/workspace/logs/review.log failed",
        duration_ms=1000,
        completed_at_ms=1,
        raw={},
    )

    classification = cron_heal_watcher.classify_run("daily-review", run)

    assert classification.trigger == "ignore"
    assert classification.failure_type == "auxiliary_operation_failure"


def test_cron_heal_watcher_routes_traceback_to_repair() -> None:
    run = cron_heal_watcher.RunRecord(
        status="error",
        summary="Traceback (most recent call last):\nValueError: broken",
        duration_ms=1000,
        completed_at_ms=1,
        raw={},
    )

    classification = cron_heal_watcher.classify_run("daily-job", run)

    assert classification.trigger == "retry"
    assert classification.failure_type == "script_bug"


def test_task_registry_parser_finds_crontab_rows() -> None:
    tasks = cron_heal_watcher.parse_task_registry_table(
        textwrap.dedent(
            """
            | ID | 名称 | Schedule | 命令摘要 | 日志 | 状态 |
            |---|---|---:|---|---|---|
            | `crawl-04-post-market` | `内容爬虫-盘后` | `0 16 * * *` | `run_all.sh` | `logs/system_crontab/crawl-04-post-market.log` | crontab-active; hermes-disabled |
            | `daily-review` | `复盘` | `12 21 * * 0-5` | `daily.py` | `logs/review.log` | hermes-cron-active; crontab-保留 |
            """
        )
    )

    active = [task for task in tasks if cron_heal_watcher.is_crontab_active_task(task)]

    assert [task.task_id for task in active] == ["crawl-04-post-market"]
    assert active[0].log_path == "logs/system_crontab/crawl-04-post-market.log"


def test_crawler_expected_run_skips_weekends() -> None:
    now = datetime(2026, 6, 1, 10, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    slot = cron_heal_watcher.CrawlerSlot("crawl-04-post-market", "16:02", weekdays_only=True)

    previous = cron_heal_watcher.previous_expected_run(slot, now)
    next_run = cron_heal_watcher.next_expected_run(slot, now)

    assert previous.isoformat() == "2026-05-29T16:02:00+08:00"
    assert next_run.isoformat() == "2026-06-01T16:02:00+08:00"


def test_crawl_guardrails_alert_disabled_without_system_crontab(tmp_path, monkeypatch) -> None:
    workspace = tmp_path
    log_dir = workspace / "logs" / "system_crontab"
    log_dir.mkdir(parents=True)
    fresh_ts = datetime(2026, 6, 1, 12, 30, tzinfo=ZoneInfo("UTC")).timestamp()
    for slot in cron_heal_watcher.CRAWL_SLOTS:
        (log_dir / f"{slot.job_id}.log").write_text("ok\n", encoding="utf-8")
        os.utime(log_dir / f"{slot.job_id}.log", (fresh_ts, fresh_ts))

    monkeypatch.setattr(cron_heal_watcher, "WORKSPACE", workspace)
    monkeypatch.setattr(cron_heal_watcher, "CRON_HEALTH_PATH", workspace / "state" / "cron_health.json")
    monkeypatch.setattr(
        cron_heal_watcher,
        "now_utc",
        lambda: datetime(2026, 6, 1, 13, 0, tzinfo=ZoneInfo("UTC")),
    )

    jobs = [{"id": slot.job_id, "enabled": True} for slot in cron_heal_watcher.CRAWL_SLOTS]
    jobs[-1]["enabled"] = False

    issues = cron_heal_watcher.check_crawl_staleness(jobs, crontab_text="", dry_run=True)

    assert "crawl-05-evening" in issues
    assert not (workspace / "state" / "cron_health.json").exists()


def test_inspect_crontab_log_detects_traceback_and_nonzero_exit(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "INFO start",
                "Traceback (most recent call last):",
                "ValueError: broken",
                "=== [fxbaogao] exit=1 ===",
            ]
        ),
        encoding="utf-8",
    )

    inspection = cron_heal_watcher.inspect_crontab_log(str(log_path))

    assert inspection.healthy is False
    assert inspection.failure_type == "nonzero_exit"
    assert inspection.error_summary == "exit code 1"


def test_inspect_crontab_log_ignores_old_failure_before_latest_crawl_success(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=old",
                "=== [zsxq] exit=124 ===",
                "❌ 统一爬虫完成但有 1 个子任务失败 @ old",
                "🔥 统一爬虫入口 job=latest",
                "=== [zsxq] ok (159s) ===",
                "✅ 统一爬虫完成 @ latest",
            ]
        ),
        encoding="utf-8",
    )

    inspection = cron_heal_watcher.inspect_crontab_log(str(log_path))

    assert inspection.healthy is True
    assert inspection.failure_type is None
    assert inspection.status == "healthy"


def test_inspect_crontab_log_detects_latest_crawl_failure_after_old_success(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=old",
                "=== [zsxq] ok (159s) ===",
                "✅ 统一爬虫完成 @ old",
                "🔥 统一爬虫入口 job=latest",
                "=== [jiuyan] exit=1 ===",
                "❌ 统一爬虫完成但有 1 个子任务失败 @ latest",
            ]
        ),
        encoding="utf-8",
    )

    inspection = cron_heal_watcher.inspect_crontab_log(str(log_path))

    assert inspection.healthy is False
    assert inspection.failure_type == "nonzero_exit"
    assert inspection.error_summary == "exit code 1"


def test_inspect_crontab_log_treats_latest_crawl_timeout_as_degraded(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=latest",
                "=== [jiuyan] TIMEOUT after 360s ===",
                "📊 爬虫执行摘要",
                "crawler              status     duration   log",
                "-------              ------     --------   ---",
                "jiuyan               exit=124   360       s /tmp/jiuyan.log",
                "❌ 统一爬虫完成但有 1 个子任务失败 @ latest",
                "HERMES_CRAWLER_EXIT crawl-02-morning rc=0 at=2026-05-29T08:13:06+0800",
            ]
        ),
        encoding="utf-8",
    )

    inspection = cron_heal_watcher.inspect_crontab_log(str(log_path))

    assert inspection.healthy is True
    assert inspection.failure_type is None
    assert inspection.status == "degraded"


def test_inspect_crontab_log_keeps_missing_token_as_failure(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=latest",
                "[WARNING] 知识星球 HTTP 抓取失败: 缺少 ZSXQ_ACCESS_TOKEN",
                "=== [zsxq] exit=1 ===",
                "📊 爬虫执行摘要",
                "crawler              status     duration   log",
                "-------              ------     --------   ---",
                "zsxq                 exit=1     0         s /tmp/zsxq.log",
                "❌ 统一爬虫完成但有 1 个子任务失败 @ latest",
            ]
        ),
        encoding="utf-8",
    )

    inspection = cron_heal_watcher.inspect_crontab_log(str(log_path))

    assert inspection.healthy is False
    assert inspection.failure_type == "config_error"
    assert inspection.error_summary == "缺少 ZSXQ_ACCESS_TOKEN"


def test_inspect_crontab_log_detects_incomplete_latest_crawl(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text("🔥 统一爬虫入口 job=latest\n", encoding="utf-8")

    inspection = cron_heal_watcher.inspect_crontab_log(str(log_path))

    assert inspection.healthy is False
    assert inspection.failure_type == "incomplete_crawl"


def test_inspect_crontab_log_accepts_launcher_exit_zero_marker(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=latest",
                "HERMES_CRAWLER_EXIT crawl-04-post-market rc=0 at=2026-05-29T13:44:06+0800",
            ]
        ),
        encoding="utf-8",
    )

    inspection = cron_heal_watcher.inspect_crontab_log(str(log_path))

    assert inspection.healthy is True
    assert inspection.failure_type is None


def test_process_crontab_task_records_failure_state(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text("INFO start\nTraceback (most recent call last):\n", encoding="utf-8")
    task = cron_heal_watcher.ManagedTask(
        task_id="crawl-04-post-market",
        name="内容爬虫-盘后",
        schedule="0 16 * * *",
        command_summary="run_all.sh",
        log_path=str(log_path),
        status="crontab-active; hermes-disabled",
    )
    state = cron_heal_watcher.default_state()

    result = cron_heal_watcher.process_crontab_task(task, state, dry_run=True)

    assert result["failures"] == 1
    job_state = state["crontab_jobs"]["crawl-04-post-market"]
    assert job_state["healthy"] is False
    assert job_state["consecutive_failures"] == 1
    assert job_state["last_failure_type"] == "core_failure"


def test_extract_exec_log_paths_from_payload() -> None:
    message = (
        "exec:/bin/zsh -lc 'cd /tmp/app && python missing.py "
        ">> /tmp/hermes/job.log 2>&1 && python noisy.py >> /dev/null 2>&1 && echo HERMES_CRON_OK job'"
    )

    assert cron_heal_watcher.extract_exec_log_paths(message) == ["/tmp/hermes/job.log"]


def test_extract_job_exec_log_paths_infers_crawler_launcher_log() -> None:
    job = {
        "payload": {
            "message": (
                "exec:/bin/zsh -lc "
                '"/Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/'
                'run_all_cron_launcher.sh crawl-01-midnight"'
            )
        }
    }

    assert cron_heal_watcher.extract_job_exec_log_paths(job) == [
        "/Users/loyuruan/.hermes/logs/system_crontab/crawl-01-midnight.log"
    ]


def test_process_job_detects_exec_log_failure_after_ok_run(tmp_path, monkeypatch) -> None:
    log_path = tmp_path / "forward_zsjx.log"
    log_path.write_text(
        "/usr/bin/python: can't open file '/tmp/missing.py': [Errno 2] No such file or directory\n",
        encoding="utf-8",
    )
    log_mtime_ms = int(log_path.stat().st_mtime * 1000)
    completed_at_ms = int((time.time() - 300) * 1000)
    run = cron_heal_watcher.RunRecord(
        status="ok",
        summary="exec: command dispatched",
        duration_ms=1000,
        completed_at_ms=completed_at_ms,
        raw={},
    )
    job = {
        "id": "forward-zsjx-2030",
        "name": "转发-知识精选",
        "enabled": True,
        "updatedAtMs": log_mtime_ms - 60_000,
        "payload": {
            "kind": "agentTurn",
            "message": f"exec:/bin/zsh -lc 'python missing.py >> {log_path} 2>&1 && echo ok'",
        },
    }
    state = cron_heal_watcher.default_state()

    monkeypatch.setattr(cron_heal_watcher, "fetch_recent_runs", lambda _job_id: [run])

    result = cron_heal_watcher.process_job(job, state, dry_run=True)

    assert result["failures"] == 1
    job_state = state["jobs"]["forward-zsjx-2030"]
    assert job_state["last_failure_type"] == "FileNotFoundError"
    assert job_state["last_exec_log_path"] == str(log_path)


def test_process_job_ignores_exec_log_older_than_job_update(tmp_path, monkeypatch) -> None:
    log_path = tmp_path / "forward_zsjx.log"
    log_path.write_text(
        "/usr/bin/python: can't open file '/tmp/missing.py': [Errno 2] No such file or directory\n",
        encoding="utf-8",
    )
    old_mtime = time.time() - 600
    os.utime(log_path, (old_mtime, old_mtime))
    completed_at_ms = int((time.time() - 300) * 1000)
    run = cron_heal_watcher.RunRecord(
        status="ok",
        summary="exec: command dispatched",
        duration_ms=1000,
        completed_at_ms=completed_at_ms,
        raw={},
    )
    job = {
        "id": "forward-zsjx-2030",
        "name": "转发-知识精选",
        "enabled": True,
        "updatedAtMs": int(time.time() * 1000),
        "payload": {
            "kind": "agentTurn",
            "message": f"exec:/bin/zsh -lc 'python missing.py >> {log_path} 2>&1 && echo ok'",
        },
    }
    state = cron_heal_watcher.default_state()

    monkeypatch.setattr(cron_heal_watcher, "fetch_recent_runs", lambda _job_id: [run])

    result = cron_heal_watcher.process_job(job, state, dry_run=True)

    assert result["failures"] == 0
    assert state["jobs"]["forward-zsjx-2030"]["consecutive_failures"] == 0


def test_process_crawler_job_ignores_outer_timeout_when_exec_log_is_degraded(tmp_path, monkeypatch) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=latest",
                "=== [jiuyan] TIMEOUT after 360s ===",
                "📊 爬虫执行摘要",
                "crawler              status     duration   log",
                "-------              ------     --------   ---",
                "jiuyan               exit=124   360       s /tmp/jiuyan.log",
                "❌ 统一爬虫完成但有 1 个子任务失败 @ latest",
                "HERMES_CRAWLER_EXIT crawl-02-morning rc=0 at=2026-05-29T08:13:06+0800",
            ]
        ),
        encoding="utf-8",
    )
    run = cron_heal_watcher.RunRecord(
        status="error",
        summary="cron: job execution timed out (last phase: model-call-started)",
        duration_ms=120000,
        completed_at_ms=int((time.time() - 300) * 1000),
        raw={},
    )
    job = {
        "id": "crawl-02-morning",
        "name": "爬虫-早间",
        "enabled": True,
        "payload": {
            "kind": "agentTurn",
            "message": f"exec:/bin/zsh -lc 'run_all_cron_launcher.sh crawl-02-morning >> {log_path} 2>&1'",
        },
    }
    state = cron_heal_watcher.default_state()

    monkeypatch.setattr(cron_heal_watcher, "fetch_recent_runs", lambda _job_id: [run])

    result = cron_heal_watcher.process_job(job, state, dry_run=True)

    assert result["failures"] == 0
    assert state["jobs"]["crawl-02-morning"]["consecutive_failures"] == 0


def test_process_crawler_job_does_not_ignore_outer_timeout_without_exit_marker(tmp_path, monkeypatch) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=latest",
                "=== [zsxq] ok (159s) ===",
                "✅ 统一爬虫完成 @ latest",
            ]
        ),
        encoding="utf-8",
    )
    run = cron_heal_watcher.RunRecord(
        status="error",
        summary="cron: job execution timed out (last phase: model-call-started)",
        duration_ms=120000,
        completed_at_ms=int((time.time() - 300) * 1000),
        raw={},
    )
    job = {
        "id": "crawl-02-morning",
        "name": "爬虫-早间",
        "enabled": True,
        "payload": {
            "kind": "agentTurn",
            "message": f"exec:/bin/zsh -lc 'run_all_cron_launcher.sh crawl-02-morning >> {log_path} 2>&1'",
        },
    }
    state = cron_heal_watcher.default_state()

    monkeypatch.setattr(cron_heal_watcher, "fetch_recent_runs", lambda _job_id: [run])

    result = cron_heal_watcher.process_job(job, state, dry_run=True)

    assert result["failures"] == 1
    assert state["jobs"]["crawl-02-morning"]["consecutive_failures"] == 1


def test_process_crawler_job_does_not_ignore_outer_timeout_with_old_exit_marker(tmp_path, monkeypatch) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=old",
                "=== [zsxq] ok (159s) ===",
                "✅ 统一爬虫完成 @ old",
                "HERMES_CRAWLER_EXIT crawl-04-post-market rc=0 at=2026-05-29T16:08:06+0800",
            ]
        ),
        encoding="utf-8",
    )
    old_mtime = time.time() - 600
    os.utime(log_path, (old_mtime, old_mtime))
    run = cron_heal_watcher.RunRecord(
        status="error",
        summary="cron: job execution timed out (last phase: model-call-started)",
        duration_ms=120000,
        completed_at_ms=int((time.time() - 300) * 1000),
        raw={},
    )
    job = {
        "id": "crawl-04-post-market",
        "name": "爬虫-盘后",
        "enabled": True,
        "payload": {
            "kind": "agentTurn",
            "message": f"exec:/bin/zsh -lc 'run_all_cron_launcher.sh crawl-04-post-market >> {log_path} 2>&1'",
        },
    }
    state = cron_heal_watcher.default_state()

    monkeypatch.setattr(cron_heal_watcher, "fetch_recent_runs", lambda _job_id: [run])

    result = cron_heal_watcher.process_job(job, state, dry_run=True)

    assert result["failures"] == 1
    assert state["jobs"]["crawl-04-post-market"]["consecutive_failures"] == 1


def test_process_suspended_crawler_job_auto_unfreezes_on_healthy_exec_log(tmp_path, monkeypatch) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=latest",
                "=== [zsxq] ok (159s) ===",
                "✅ 统一爬虫完成 @ latest",
                "HERMES_CRAWLER_EXIT crawl-04-post-market rc=0 at=2026-05-29T16:08:06+0800",
            ]
        ),
        encoding="utf-8",
    )
    run = cron_heal_watcher.RunRecord(
        status="error",
        summary="cron: job execution timed out (last phase: model-call-started)",
        duration_ms=120000,
        completed_at_ms=int((time.time() - 300) * 1000),
        raw={},
    )
    job = {
        "id": "crawl-04-post-market",
        "name": "爬虫-盘后",
        "enabled": True,
        "payload": {
            "kind": "agentTurn",
            "message": f"exec:/bin/zsh -lc 'run_all_cron_launcher.sh crawl-04-post-market >> {log_path} 2>&1'",
        },
    }
    state = cron_heal_watcher.default_state()
    job_state = cron_heal_watcher.ensure_job_state(state, "crawl-04-post-market")
    job_state["suspended"] = True
    job_state["suspended_reason"] = "old false positive"
    job_state["consecutive_failures"] = 3

    monkeypatch.setattr(cron_heal_watcher, "fetch_recent_runs", lambda _job_id: [run])

    result = cron_heal_watcher.process_job(job, state, dry_run=True)

    assert result["failures"] == 0
    assert job_state["suspended"] is False
    assert job_state["suspended_reason"] is None
    assert job_state["consecutive_failures"] == 0


def test_process_crawler_job_does_not_suspend_under_no_auto_retry_policy(monkeypatch) -> None:
    run = cron_heal_watcher.RunRecord(
        status="error",
        summary="cron: job execution timed out (last phase: model-call-started)",
        duration_ms=120000,
        completed_at_ms=int((time.time() - 300) * 1000),
        raw={},
    )
    job = {
        "id": "crawl-01-midnight",
        "name": "爬虫-午夜",
        "enabled": True,
        "payload": {"kind": "agentTurn", "message": "agent task without exec log"},
    }
    state = cron_heal_watcher.default_state()
    job_state = cron_heal_watcher.ensure_job_state(state, "crawl-01-midnight")
    job_state["consecutive_failures"] = 2

    monkeypatch.setattr(cron_heal_watcher, "fetch_recent_runs", lambda _job_id: [run])

    result = cron_heal_watcher.process_job(job, state, dry_run=True)

    assert result["failures"] == 1
    assert job_state["suspended"] is False
    assert job_state["consecutive_failures"] == 3
    assert job_state["last_failure_class"] == "transient"


def test_process_suspended_crontab_task_auto_unfreezes_on_healthy_log(tmp_path) -> None:
    log_path = tmp_path / "crawl.log"
    log_path.write_text(
        "\n".join(
            [
                "🔥 统一爬虫入口 job=latest",
                "=== [zsxq] ok (159s) ===",
                "✅ 统一爬虫完成 @ latest",
            ]
        ),
        encoding="utf-8",
    )
    task = cron_heal_watcher.ManagedTask(
        task_id="crawl-04-post-market",
        name="内容爬虫-盘后",
        schedule="0 16 * * *",
        command_summary="run_all.sh",
        log_path=str(log_path),
        status="crontab-active; hermes-disabled",
    )
    state = cron_heal_watcher.default_state()
    job_state = cron_heal_watcher.ensure_crontab_job_state(state, "crawl-04-post-market")
    job_state["suspended"] = True
    job_state["suspended_reason"] = "old false positive"
    job_state["consecutive_failures"] = 3

    result = cron_heal_watcher.process_crontab_task(task, state, dry_run=True)

    assert result["failures"] == 0
    assert job_state["suspended"] is False
    assert job_state["suspended_reason"] is None
    assert job_state["consecutive_failures"] == 0
