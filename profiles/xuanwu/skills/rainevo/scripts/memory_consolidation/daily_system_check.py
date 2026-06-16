#!/usr/bin/env python3
"""Daily system check for rainevo and cron health monitoring.

Usage:
    daily_system_check.py [--json]

Outputs:
    - Plain text summary (default)
    - JSON report (--json)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path("/Users/loyuruan/.hermes/workspace")
LOGS_DIR = Path("/Users/loyuruan/.hermes/logs")
RAINEVO_STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo"
ALERTS_FILE = RAINEVO_STATE_DIR / "alerts.jsonl"
PENDING_QUEUE = RAINEVO_STATE_DIR / "pending_fusion_write.jsonl"
BACKLOG_THRESHOLD = 100
CRON_LOG_MAX_AGE_HOURS = 48


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, **kwargs)


def _parse_cron_line(line: str) -> dict[str, Any] | None:
    """Parse a crontab line into schedule + command. Skip comments and empty lines."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    # Match standard 5-field cron: minute hour dom month dow command...
    m = re.match(r"^(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(.+)$", stripped)
    if not m:
        return None
    minute, hour, dom, month, dow, command = m.groups()
    return {
        "schedule": f"{minute} {hour} {dom} {month} {dow}",
        "command": command.strip(),
        "raw": stripped,
    }


def _extract_log_path_from_command(command: str) -> Path | None:
    """Try to extract the log file path from a cron command (>> file 2>&1 pattern)."""
    # Match >> path 2>&1 or > path 2>&1
    m = re.search(r">>\s+(\S+)\s+2>&1", command)
    if m:
        p = Path(m.group(1).replace("~", str(Path.home())))
        if p.is_absolute():
            return p
    m2 = re.search(r">\s+(\S+)\s+2>&1", command)
    if m2:
        p = Path(m2.group(1).replace("~", str(Path.home())))
        if p.is_absolute():
            return p
    return None


def _is_holiday() -> bool:
    """Simple holiday check: weekend is considered holiday for cron monitoring."""
    now = datetime.now(timezone.utc)
    return now.weekday() >= 5  # Saturday=5, Sunday=6


def check_pending_queue_backlog() -> dict[str, Any]:
    result: dict[str, Any] = {
        "check": "pending_queue_backlog",
        "ok": True,
        "backlog_count": 0,
        "warning": False,
    }
    if not PENDING_QUEUE.exists():
        result["status"] = "ok"
        result["note"] = "pending queue does not exist"
        return result

    try:
        with PENDING_QUEUE.open("r", encoding="utf-8") as f:
            count = sum(1 for line in f if line.strip())
        result["backlog_count"] = count
        if count > BACKLOG_THRESHOLD:
            result["warning"] = True
            result["ok"] = False
            result["status"] = "warn"
            result["message"] = f"pending_fusion_write backlog is {count}, above threshold {BACKLOG_THRESHOLD}"
        else:
            result["status"] = "ok"
    except Exception as exc:
        result["ok"] = False
        result["status"] = "error"
        result["error"] = str(exc)
    return result


def check_cron_health() -> dict[str, Any]:
    """Parse crontab, check each job's log file mtime."""
    result: dict[str, Any] = {
        "check": "cron_health",
        "ok": True,
        "jobs_checked": 0,
        "jobs_warning": 0,
        "jobs": [],
    }

    proc = _run(["crontab", "-l"])
    if proc.returncode != 0:
        result["ok"] = False
        result["status"] = "error"
        result["error"] = f"crontab -l failed: {proc.stderr}"
        return result

    now = datetime.now(timezone.utc)
    is_holiday = _is_holiday()

    for line in proc.stdout.splitlines():
        parsed = _parse_cron_line(line)
        if not parsed:
            continue

        job_result: dict[str, Any] = {
            "command_preview": parsed["command"][:120],
            "schedule": parsed["schedule"],
        }
        result["jobs_checked"] += 1

        log_path = _extract_log_path_from_command(parsed["command"])
        if not log_path:
            job_result["status"] = "unknown"
            job_result["note"] = "could not extract log path"
            result["jobs"].append(job_result)
            continue

        job_result["log_path"] = str(log_path)

        if not log_path.exists():
            # Log file may not exist yet for new jobs — not a failure
            job_result["status"] = "no_log_yet"
            result["jobs"].append(job_result)
            continue

        try:
            mtime = datetime.fromtimestamp(log_path.stat().st_mtime, tz=timezone.utc)
            age_hours = (now - mtime).total_seconds() / 3600
            job_result["log_mtime"] = mtime.isoformat()
            job_result["log_age_hours"] = round(age_hours, 1)

            if age_hours > CRON_LOG_MAX_AGE_HOURS and not is_holiday:
                job_result["status"] = "warn"
                job_result["message"] = f"log not updated for {age_hours:.1f}h (threshold {CRON_LOG_MAX_AGE_HOURS}h)"
                result["jobs_warning"] += 1
                result["ok"] = False
            else:
                job_result["status"] = "ok"
        except Exception as exc:
            job_result["status"] = "error"
            job_result["error"] = str(exc)
            result["ok"] = False

        result["jobs"].append(job_result)

    result["status"] = "warn" if result["jobs_warning"] > 0 else ("ok" if result["ok"] else "error")
    return result


def check_alerts() -> dict[str, Any]:
    """Check alerts.jsonl for unprocessed alerts."""
    result: dict[str, Any] = {
        "check": "alerts",
        "ok": True,
        "unprocessed_count": 0,
        "alerts": [],
    }
    if not ALERTS_FILE.exists():
        result["status"] = "ok"
        result["note"] = "alerts file does not exist"
        return result

    try:
        with ALERTS_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    alert = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # Consider alert unprocessed if no "resolved" or "acknowledged" field
                if not alert.get("resolved") and not alert.get("acknowledged"):
                    result["unprocessed_count"] += 1
                    result["alerts"].append({
                        "timestamp": alert.get("timestamp"),
                        "message": alert.get("message", "")[:200],
                        "severity": alert.get("severity", "unknown"),
                    })
        if result["unprocessed_count"] > 0:
            result["ok"] = False
            result["status"] = "warn"
            result["message"] = f"{result['unprocessed_count']} unprocessed alert(s)"
        else:
            result["status"] = "ok"
    except Exception as exc:
        result["ok"] = False
        result["status"] = "error"
        result["error"] = str(exc)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily system check for rainevo and cron health")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    checks = [
        check_pending_queue_backlog(),
        check_cron_health(),
        check_alerts(),
    ]

    overall_ok = all(c["ok"] for c in checks)
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "overall_ok": overall_ok,
        "overall_status": "ok" if overall_ok else "warn",
        "checks": checks,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Daily System Check — {report['timestamp']}")
        print(f"Overall: {'OK' if overall_ok else 'WARN'}")
        print("-" * 50)
        for c in checks:
            status_icon = "✅" if c["status"] == "ok" else ("⚠️" if c["status"] == "warn" else "❌")
            print(f"{status_icon} {c['check']}: {c.get('status', 'unknown')}")
            if "message" in c:
                print(f"   → {c['message']}")
            if c["check"] == "cron_health":
                print(f"   Jobs checked: {c['jobs_checked']}, warnings: {c['jobs_warning']}")
                for job in c.get("jobs", []):
                    if job.get("status") in ("warn", "error"):
                        print(f"   ! {job.get('command_preview', '')[:80]}")
                        if "message" in job:
                            print(f"     → {job['message']}")
        print("-" * 50)

    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
