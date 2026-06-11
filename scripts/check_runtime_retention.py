#!/usr/bin/env python3
"""Audit Hermes runtime retention boundaries.

This script is intentionally conservative: by default it reports candidates only
and never deletes files. Use it before cleanup work to separate source changes
from runtime noise.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
NOW = time.time()

RETENTION_DAYS = {
    "logs": 14,
    "tmp": 7,
    "run": 7,
}

RUNTIME_DIRS = [
    ROOT / "logs",
    ROOT / "tmp",
    ROOT / "run",
    ROOT / "state",
    ROOT / ".opencode",
    ROOT / ".chrome-profile-zsxq",
]

TRACKED_IGNORED_PREFIXES = (
    "logs/",
    "tmp/",
    "run/",
    "state/",
    "execution_receipt/",
    ".opencode/",
    ".chrome-profile-zsxq/",
)


@dataclass
class Candidate:
    path: str
    reason: str
    size_bytes: int
    age_days: float


def run_git(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for item in path.rglob("*"):
        if item.is_file() and not item.is_symlink():
            total += file_size(item)
    return total


def age_days(path: Path) -> float:
    try:
        return max(0.0, (NOW - path.stat().st_mtime) / 86400)
    except OSError:
        return 0.0


def retention_candidates() -> list[Candidate]:
    candidates: list[Candidate] = []
    for dirname, days in RETENTION_DAYS.items():
        root = ROOT / dirname
        if not root.exists():
            continue
        for item in root.rglob("*"):
            if not item.is_file() or item.is_symlink():
                continue
            item_age = age_days(item)
            if item_age >= days:
                candidates.append(
                    Candidate(
                        path=str(item.relative_to(ROOT)),
                        reason=f"{dirname} older than {days}d",
                        size_bytes=file_size(item),
                        age_days=round(item_age, 2),
                    )
                )
    return sorted(candidates, key=lambda item: (-item.size_bytes, item.path))


def tracked_ignored_files() -> list[str]:
    result = run_git(["ls-files", "-ci", "--exclude-standard"])
    if result.returncode != 0:
        return []
    return [
        line
        for line in result.stdout.splitlines()
        if line.strip() and line.startswith(TRACKED_IGNORED_PREFIXES)
    ]


def git_object_health() -> dict[str, Any]:
    result = run_git(["count-objects", "-vH"])
    parsed: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        parsed[key.strip()] = value.strip()
    return {
        "ok": result.returncode == 0,
        "values": parsed,
        "stderr": result.stderr.strip(),
    }


def runtime_sizes() -> dict[str, int]:
    return {
        str(path.relative_to(ROOT)): dir_size(path)
        for path in RUNTIME_DIRS
        if path.exists()
    }


def build_report() -> dict[str, Any]:
    candidates = retention_candidates()
    return {
        "workspace": str(ROOT),
        "runtime_sizes": runtime_sizes(),
        "retention_candidates": [asdict(item) for item in candidates],
        "retention_candidate_count": len(candidates),
        "tracked_ignored_files": tracked_ignored_files(),
        "git_object_health": git_object_health(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Hermes runtime retention boundaries.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    args = parser.parse_args()

    report = build_report()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    print(f"workspace: {report['workspace']}")
    print("runtime sizes:")
    for path, size in sorted(report["runtime_sizes"].items()):
        print(f"  {path}: {size} bytes")
    print(f"retention candidates: {report['retention_candidate_count']}")
    for item in report["retention_candidates"][:20]:
        print(f"  {item['path']} ({item['reason']}, {item['size_bytes']} bytes)")
    tracked = report["tracked_ignored_files"]
    print(f"tracked ignored files: {len(tracked)}")
    for path in tracked[:20]:
        print(f"  {path}")
    git_health = report["git_object_health"]
    print("git objects:")
    for key, value in git_health["values"].items():
        print(f"  {key}: {value}")
    if git_health["stderr"]:
        print("git stderr:")
        print(git_health["stderr"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
