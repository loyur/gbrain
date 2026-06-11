#!/usr/bin/env python3
"""Reconcile crawler cron truth with local launcher artifacts.

This is a read-only operations helper. It does not modify Hermes cron,
pid files, logs, or run history.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
CRAWLER_JOB_RE = re.compile(r"^crawl-\d{2}-[A-Za-z0-9_-]+$")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def load_jobs(cron_dir: Path) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    # Try SQLite first
    _state_db = Path.home() / ".hermes" / "state" / "hermes.sqlite"
    if _state_db.exists():
        try:
            import sqlite3
            conn = sqlite3.connect(str(_state_db)); conn.row_factory = sqlite3.Row
            rows = conn.cursor().execute("SELECT job_json FROM cron_jobs").fetchall()
            conn.close()
            for r in rows:
                job = json.loads(r["job_json"])
                if not isinstance(job, dict):
                    continue
                job_id_val = str(job.get("id") or "")
                if CRAWLER_JOB_RE.match(job_id_val):
                    result[job_id_val] = job
            if result:
                return result
        except Exception:
            pass
    # Fallback to JSON file
    for name in ("jobs.json", "jobs.json.migrated"):
        jobs_path = cron_dir / name
        if not jobs_path.exists():
            continue
        try:
            data = json.loads(jobs_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        jobs = data.get("jobs", []) if isinstance(data, dict) else []
        for job in jobs:
            if not isinstance(job, dict):
                continue
            job_id_val = str(job.get("id") or "")
            if CRAWLER_JOB_RE.match(job_id_val):
                result[job_id_val] = job
    return result


def parse_pid_file(path: Path) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in read_text(path).splitlines():
        key, sep, value = line.partition("=")
        if sep:
            parsed[key.strip()] = value.strip()
    return parsed


def scan_logs(log_dir: Path) -> dict[str, dict[str, Any]]:
    logs: dict[str, dict[str, Any]] = {}
    if not log_dir.exists():
        return logs
    for path in sorted(log_dir.glob("crawl-*.log")):
        job_id = path.stem
        logs[job_id] = {
            "path": path.as_posix(),
            "size_bytes": path.stat().st_size,
            "has_nul": b"\x00" in path.read_bytes() if path.stat().st_size <= 10_000_000 else None,
            "has_exit_marker": f"HERMES_CRAWLER_EXIT {job_id} " in read_text(path)[-8000:],
        }
    return logs


def scan_pids(pid_dir: Path) -> dict[str, dict[str, Any]]:
    pids: dict[str, dict[str, Any]] = {}
    if not pid_dir.exists():
        return pids
    for path in sorted(pid_dir.glob("crawl-*.pid")):
        job_id = path.stem
        parsed = parse_pid_file(path)
        pids[job_id] = {
            "path": path.as_posix(),
            "state": parsed.get("state"),
            "rc": parsed.get("rc"),
            "run_id": parsed.get("run_id"),
            "started_at": parsed.get("started_at"),
            "finished_at": parsed.get("finished_at"),
            "has_completion": "rc" in parsed and "finished_at" in parsed,
        }
    return pids


def build_report(*, cron_dir: Path, log_dir: Path, pid_dir: Path) -> dict[str, Any]:
    jobs = load_jobs(cron_dir)
    logs = scan_logs(log_dir)
    pids = scan_pids(pid_dir)
    job_ids = sorted(set(jobs) | set(logs) | set(pids))
    records = []
    for job_id in job_ids:
        job = jobs.get(job_id)
        log = logs.get(job_id)
        pid = pids.get(job_id)
        findings: list[str] = []
        if job is None:
            findings.append("log_or_pid_without_enabled_cron_job")
        elif not job.get("enabled", False):
            findings.append("cron_job_disabled")
        if log and log.get("has_nul"):
            findings.append("log_contains_nul")
        if log and not log.get("has_exit_marker"):
            findings.append("log_missing_recent_exit_marker")
        if pid and not pid.get("has_completion"):
            findings.append("pid_missing_completion")
        if job and not log:
            findings.append("cron_job_without_local_log")
        records.append(
            {
                "job_id": job_id,
                "cron_enabled": bool(job.get("enabled")) if job else False,
                "cron_agent": job.get("agent") or job.get("agentId") if job else "",
                "log": log,
                "pid": pid,
                "findings": findings,
            }
        )
    return {
        "schema_version": 1,
        "mode": "read_only",
        "cron_dir": cron_dir.as_posix(),
        "log_dir": log_dir.as_posix(),
        "pid_dir": pid_dir.as_posix(),
        "records": records,
        "finding_count": sum(len(record["findings"]) for record in records),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only crawler cron/log/pid reconciliation")
    parser.add_argument("--cron-dir", type=Path, default=Path.home() / ".hermes" / "cron")
    parser.add_argument("--log-dir", type=Path, default=WORKSPACE_ROOT / "logs" / "system_crontab")
    parser.add_argument("--pid-dir", type=Path, default=WORKSPACE_ROOT / "run" / "crawler_cron")
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    report = build_report(cron_dir=args.cron_dir, log_dir=args.log_dir, pid_dir=args.pid_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
