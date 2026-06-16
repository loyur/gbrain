#!/Users/loyuruan/.hermes/workspace/.venv/bin/python
# DETERMINISTIC: true
"""Inspect crontab for rainevo-related jobs and emit JSON health stats."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path("/Users/loyuruan/.hermes/workspace")
STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo"
PENDING_QUEUE = STATE_DIR / "pending_fusion_write.jsonl"
LEGACY_PENDING_QUEUE = WORKSPACE_ROOT / "pending_fusion_write.jsonl"
ALERTS_FILE = STATE_DIR / "alerts.jsonl"
RAINEVO_KEYWORDS = (
    "rainevo",
    "memory_consolidation",
    "wiki_",
    "collect_ai_wiki_sources",
    "collect_finance_wiki_sources",
    "daily_news_to_knowledge",
    "promote_daily.py",
    "verify_promote.py",
)
LOG_RE = re.compile(r">>\s*(?P<path>(?:~|/|\.|\$\([^)]*\)|\${[^}]+}|[^\s'\"])+)")
SCRIPT_RE = re.compile(r"(?P<path>(?:~|/|\.{1,2}/)?[^\s'\"]+\.(?:py|sh))")
CD_RE = re.compile(r"\bcd\s+(?P<path>(?:~|/|\.{1,2}/)?[^\s;&]+)")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Emit JSON stats for rainevo cron jobs")
    parser.add_argument("--stale-hours-daily", type=int, default=36)
    parser.add_argument("--stale-hours-weekly", type=int, default=192)
    parser.add_argument("--stale-hours-weekday", type=int, default=72)
    return parser.parse_args()


def _load_crontab() -> list[str]:
    proc = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip().lower()
        if "no crontab" in stderr:
            return []
        raise RuntimeError((proc.stderr or proc.stdout or "failed to read crontab").strip())
    return (proc.stdout or "").splitlines()


def _normalize_path(raw: str, cwd: Path | None) -> Path:
    expanded = os.path.expandvars(os.path.expanduser(raw))
    if expanded.startswith("$(") or expanded.startswith("${"):
        return Path(expanded)
    path = Path(expanded)
    if path.is_absolute():
        return path
    if cwd is not None:
        return (cwd / path).resolve()
    return (WORKSPACE_ROOT / path).resolve()


def _extract_cwd(command: str) -> Path | None:
    matches = CD_RE.findall(command)
    if not matches:
        return None
    return _normalize_path(matches[-1], None)


def _extract_log_paths(command: str, cwd: Path | None) -> list[Path]:
    seen: list[Path] = []
    for match in LOG_RE.finditer(command):
        raw = match.group("path")
        if raw.startswith("$('"):
            continue
        path = _normalize_path(raw, cwd)
        if path not in seen:
            seen.append(path)
    return seen


def _extract_script_paths(command: str, cwd: Path | None) -> list[Path]:
    seen: list[Path] = []
    for match in SCRIPT_RE.finditer(command):
        raw = match.group("path")
        if raw.endswith('.log'):
            continue
        path = _normalize_path(raw, cwd)
        if path not in seen:
            seen.append(path)
    return seen


def _schedule_threshold_hours(expr: str, args: argparse.Namespace) -> int:
    parts = expr.split()
    if len(parts) != 5:
        return args.stale_hours_daily
    _, hour, dom, month, dow = parts
    if dom != "*" or month != "*":
        return max(args.stale_hours_weekly, 24 * 40)
    if dow in {"1-5", "1,2,3,4,5", "1,2,3,4,5,6"}:
        return args.stale_hours_weekday
    if dow != "*":
        return args.stale_hours_weekly
    if any(token in hour for token in [",", "-", "/"]):
        return min(args.stale_hours_daily, 18)
    return args.stale_hours_daily


def _status_from_logs(log_paths: list[Path], stale_hours: int) -> dict[str, Any]:
    existing_logs = [path for path in log_paths if path.exists()]
    if not existing_logs:
        return {
            "status": "missing",
            "last_run": None,
            "log_path": str(log_paths[0]) if log_paths else None,
            "log_size": 0,
        }

    latest = max(existing_logs, key=lambda path: path.stat().st_mtime)
    stat = latest.stat()
    last_run = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
    age_hours = (datetime.now(timezone.utc) - last_run).total_seconds() / 3600.0
    return {
        "status": "ok" if age_hours <= stale_hours else "stale",
        "last_run": last_run.isoformat(),
        "log_path": str(latest),
        "log_size": stat.st_size,
    }


def _is_rainevo_job(command: str, comment: str | None) -> bool:
    haystacks = [command.lower()]
    if comment:
        haystacks.append(comment.lower())
    return any(keyword in hay for hay in haystacks for keyword in RAINEVO_KEYWORDS)


def _iter_rainevo_jobs(lines: list[str], args: argparse.Namespace) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    pending_comment: str | None = None
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            pending_comment = None
            continue
        if line.startswith("#"):
            pending_comment = line.lstrip("# ").strip() or pending_comment
            continue
        parts = line.split(None, 5)
        if len(parts) < 6:
            pending_comment = None
            continue
        expr = " ".join(parts[:5])
        command = parts[5]
        if not _is_rainevo_job(command, pending_comment):
            pending_comment = None
            continue

        cwd = _extract_cwd(command)
        log_paths = _extract_log_paths(command, cwd)
        status_info = _status_from_logs(log_paths, _schedule_threshold_hours(expr, args))
        script_paths = [str(path) for path in _extract_script_paths(command, cwd)]
        name = pending_comment or (Path(script_paths[0]).stem if script_paths else command[:80])
        jobs.append(
            {
                "name": name,
                "expr": expr,
                "command": command,
                "scripts": script_paths,
                **status_info,
            }
        )
        pending_comment = None
    return jobs


def _jsonl_summary(path: Path) -> dict[str, Any]:
    summary = {
        "path": str(path),
        "exists": path.exists(),
        "count": 0,
        "status": "missing",
        "size": 0,
    }
    if not path.exists():
        return summary
    summary["size"] = path.stat().st_size
    try:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except Exception as exc:
        summary["status"] = "error"
        summary["error"] = str(exc)
        return summary
    summary["count"] = len(lines)
    summary["status"] = "ok" if lines else "empty"
    return summary


def _alerts_summary(path: Path) -> dict[str, Any]:
    summary = {
        "path": str(path),
        "exists": path.exists(),
        "unhandled_count": 0,
        "status": "missing",
        "size": 0,
    }
    if not path.exists():
        return summary
    summary["size"] = path.stat().st_size
    try:
        records = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                records.append({"raw": line, "handled": False})
    except Exception as exc:
        summary["status"] = "error"
        summary["error"] = str(exc)
        return summary

    unhandled = []
    for record in records:
        handled_value = record.get("handled") if isinstance(record, dict) else False
        if handled_value in (True, "true", "handled", "resolved"):
            continue
        if isinstance(record, dict) and record.get("status") in {"handled", "resolved", "closed"}:
            continue
        unhandled.append(record)
    summary["unhandled_count"] = len(unhandled)
    summary["status"] = "ok" if not unhandled else "stale"
    return summary


def main() -> int:
    args = _parse_args()
    try:
        lines = _load_crontab()
        jobs = _iter_rainevo_jobs(lines, args)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "jobs": jobs,
        "pending_fusion_write": _jsonl_summary(PENDING_QUEUE),
        "legacy_pending_fusion_write": _jsonl_summary(LEGACY_PENDING_QUEUE),
        "alerts": _alerts_summary(ALERTS_FILE),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
