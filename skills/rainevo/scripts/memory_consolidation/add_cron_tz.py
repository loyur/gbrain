#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
# DETERMINISTIC: true
"""Add timezone metadata to Hermes cron jobs, with optional stagger offsets."""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_TARGET = Path("/Users/loyuruan/.hermes/cron/jobs.json")
DEFAULT_TZ = "Asia/Shanghai"
RANDOM_STAGGER_RANGE_SECONDS = (0, 300)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Add tz to cron jobs and optionally set stagger offsets")
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET, help=f"jobs.json path (default: {DEFAULT_TARGET})")
    parser.add_argument("--tz", default=DEFAULT_TZ, help=f"timezone to set for cron jobs (default: {DEFAULT_TZ})")
    parser.add_argument(
        "--stagger-offset",
        nargs="?",
        const="random",
        default=None,
        help="optional stagger offset in seconds; omit value to use random 0-300 seconds",
    )
    parser.add_argument(
        "--overwrite-stagger",
        action="store_true",
        help="overwrite existing schedule.staggerMs values when --stagger-offset is supplied",
    )
    parser.add_argument("--dry-run", action="store_true", help="print summary without writing jobs.json")
    return parser.parse_args()


def _load_jobs(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"target not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    jobs = payload.get("jobs")
    if not isinstance(jobs, list):
        raise ValueError("invalid jobs.json: top-level jobs is not a list")
    return payload


def _resolve_stagger_mode(raw: str | None) -> str | int | None:
    if raw is None:
        return None
    if raw == "random":
        return raw
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("--stagger-offset must be an integer number of seconds") from exc
    if value < 0:
        raise ValueError("--stagger-offset must be >= 0")
    return value


def _job_name(job: dict[str, Any]) -> str:
    return str(job.get("id") or job.get("name") or "<unknown>")


def main() -> int:
    args = _parse_args()
    try:
        data = _load_jobs(args.target)
        stagger_mode = _resolve_stagger_mode(args.stagger_offset)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1

    updated_tz: list[str] = []
    updated_stagger: list[dict[str, Any]] = []
    skipped_existing_stagger: list[str] = []

    for job in data.get("jobs", []):
        if not isinstance(job, dict):
            continue
        schedule = job.get("schedule")
        if not isinstance(schedule, dict) or schedule.get("kind") != "cron":
            continue

        if schedule.get("tz") != args.tz:
            schedule["tz"] = args.tz
            updated_tz.append(_job_name(job))

        if stagger_mode is None:
            continue

        if "staggerMs" in schedule and not args.overwrite_stagger:
            skipped_existing_stagger.append(_job_name(job))
            continue

        stagger_seconds = (
            random.SystemRandom().randint(*RANDOM_STAGGER_RANGE_SECONDS)
            if stagger_mode == "random"
            else int(stagger_mode)
        )
        schedule["staggerMs"] = int(stagger_seconds) * 1000
        updated_stagger.append(
            {
                "job": _job_name(job),
                "staggerSeconds": int(stagger_seconds),
                "staggerMs": int(stagger_seconds) * 1000,
            }
        )

    payload = {
        "target": str(args.target),
        "tz": args.tz,
        "dry_run": bool(args.dry_run),
        "updated_tz_count": len(updated_tz),
        "updated_tz": updated_tz,
        "updated_stagger_count": len(updated_stagger),
        "updated_stagger": updated_stagger,
        "skipped_existing_stagger_count": len(skipped_existing_stagger),
        "skipped_existing_stagger": skipped_existing_stagger,
    }

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = args.target.with_name(f"{args.target.name}.bak.{timestamp}")
    shutil.copy2(args.target, backup)
    args.target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    json.loads(args.target.read_text(encoding="utf-8"))

    payload["backup"] = str(backup)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
