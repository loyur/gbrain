#!/usr/bin/env python3
"""Repair missing crawler pid completion fields from local exit markers."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
EXIT_RE = re.compile(r"HERMES_CRAWLER_EXIT\s+(?P<job_id>\S+)\s+rc=(?P<rc>\d+)\s+at=(?P<at>\S+)")


def parse_pid(path: Path) -> dict[str, str]:
    parsed: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return parsed
    for line in lines:
        key, sep, value = line.partition("=")
        if sep:
            parsed[key.strip()] = value.strip()
    return parsed


def latest_exit_marker(log_path: Path, job_id: str) -> dict[str, str] | None:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    latest: dict[str, str] | None = None
    for match in EXIT_RE.finditer(text):
        if match.group("job_id") == job_id:
            latest = {"rc": match.group("rc"), "finished_at": match.group("at")}
    return latest


def repair_one(pid_path: Path, *, log_dir: Path, write: bool) -> dict[str, object]:
    job_id = pid_path.stem
    parsed = parse_pid(pid_path)
    result: dict[str, object] = {
        "job_id": job_id,
        "pid_path": pid_path.as_posix(),
        "changed": False,
        "reason": "",
    }
    if parsed.get("rc") and parsed.get("finished_at"):
        result["reason"] = "already_complete"
        return result
    marker = latest_exit_marker(log_dir / f"{job_id}.log", job_id)
    if not marker:
        result["reason"] = "no_exit_marker"
        return result
    result["repair"] = marker
    if write:
        with pid_path.open("a", encoding="utf-8") as handle:
            if parsed.get("state") != "finished":
                handle.write("state=finished\n")
            handle.write(f"rc={marker['rc']}\n")
            handle.write(f"finished_at={marker['finished_at']}\n")
        result["changed"] = True
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Repair crawler pid completion from log exit markers")
    parser.add_argument("--pid-dir", type=Path, default=WORKSPACE_ROOT / "run" / "crawler_cron")
    parser.add_argument("--log-dir", type=Path, default=WORKSPACE_ROOT / "logs" / "system_crontab")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    records = [
        repair_one(path, log_dir=args.log_dir, write=args.write)
        for path in sorted(args.pid_dir.glob("crawl-*.pid"))
    ] if args.pid_dir.exists() else []
    report = {
        "schema_version": 1,
        "mode": "write" if args.write else "dry_run",
        "records": records,
        "changed_count": sum(1 for record in records if record["changed"]),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
