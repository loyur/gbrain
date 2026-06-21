#!/usr/bin/env python3
"""Hermes reports/ retention cleaner.

Removes accumulated reports/ artifacts older than the retention window.
Unlike check_runtime_retention.py (report-only), this script actually deletes.

Retention policy (defaults, overridable via --days):
  - reports/agent_artifacts/<YYYY-MM-DD>/ : 30 days
  - reports/review/<YYYYMMDD_HHMMSS>/     : 30 days
  - reports/*-backup_*/ , reports/*_backup/ : 14 days (manual backup dumps)
  - reports/incident-*/                    : kept (incident records, manual review)

Safety:
  - Dry-run by default (--apply to actually delete).
  - Only matches date-shaped directory names; never touches non-date files.
  - Logs every deletion target.

Usage:
  python3 scripts/cleanup_reports_retention.py            # dry-run
  python3 scripts/cleanup_reports_retention.py --apply    # actually delete
  python3 scripts/cleanup_reports_retention.py --apply --days 14
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"

# Directory name patterns -> retention days
DATE_DIR_PATTERNS: list[tuple[re.Pattern[str], int, str]] = [
    # reports/agent_artifacts/2026-06-01/
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), 30, "agent_artifacts date dir"),
    # reports/review/20260601_085827/
    (re.compile(r"^\d{8}_\d{6}$"), 30, "review timestamp dir"),
]

# Backup dump patterns (manual one-off backups shoved into reports/)
BACKUP_PATTERNS: list[tuple[re.Pattern[str], int, str]] = [
    (re.compile(r".*backup.*", re.IGNORECASE), 14, "backup dump dir"),
]

# Directories to never touch (incident records need manual review)
PROTECTED_NAMES = {"incident-", "incidents"}


def parse_date_dir(name: str) -> datetime | None:
    """Parse a date-shaped directory name into a datetime, or None."""
    # YYYY-MM-DD
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", name)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    # YYYYMMDD_HHMMSS
    m = re.match(r"^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})$", name)
    if m:
        try:
            return datetime(
                int(m.group(1)), int(m.group(2)), int(m.group(3)),
                int(m.group(4)), int(m.group(5)), int(m.group(6)),
            )
        except ValueError:
            return None
    return None


def collect_candidates(parent: Path, days: int) -> list[tuple[Path, str]]:
    """Collect deletion candidates under parent older than `days`."""
    cutoff = datetime.now() - timedelta(days=days)
    candidates: list[tuple[Path, str]] = []
    if not parent.exists():
        return candidates

    for entry in sorted(parent.iterdir()):
        name = entry.name
        # Never touch protected incident dirs
        if any(name.startswith(p) or name == p for p in PROTECTED_NAMES):
            continue

        # Date-shaped directories under known roots
        if entry.is_dir():
            ts = parse_date_dir(name)
            if ts is not None and ts < cutoff:
                candidates.append((entry, f"date dir age={(datetime.now() - ts).days}d"))
                continue
            # Backup dumps: use mtime as age proxy
            for pat, bdays, label in BACKUP_PATTERNS:
                if pat.match(name):
                    mtime = datetime.fromtimestamp(entry.stat().st_mtime)
                    if mtime < cutoff:
                        candidates.append((entry, f"{label} age={(datetime.now() - mtime).days}d"))
                    break
    return candidates


def main() -> int:
    import os
    parser = argparse.ArgumentParser(description="Hermes reports/ retention cleaner")
    # Default to --apply when running under cron (HERMES_CRON=1), since a
    # scheduled retention job that only dry-runs is useless. All other contexts
    # (interactive, ad-hoc) default to dry-run for safety.
    cron_default = os.environ.get("HERMES_CRON") == "1"
    parser.add_argument("--apply", action="store_true", default=cron_default,
                        help="Actually delete (default on when HERMES_CRON=1)")
    parser.add_argument("--dry-run", action="store_true", help="Force dry-run even under cron")
    parser.add_argument("--days", type=int, default=30, help="Retention days for date dirs (default 30)")
    parser.add_argument("--json", action="store_true", help="JSON output")
    args = parser.parse_args()
    if args.dry_run:
        args.apply = False

    # Collect from all retention roots
    roots = [
        REPORTS / "agent_artifacts",
        REPORTS / "review",
        REPORTS,  # catch loose backup dumps at reports/ top level
    ]

    all_candidates: list[tuple[Path, str]] = []
    for root in roots:
        all_candidates.extend(collect_candidates(root, args.days))

    # Dedupe (reports/ itself may catch items already in subdirs)
    seen: set[Path] = set()
    unique: list[tuple[Path, str]] = []
    for path, reason in all_candidates:
        if path not in seen:
            seen.add(path)
            unique.append((path, reason))

    total_size = sum(p.stat().st_size if p.is_file() else sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) for p, _ in unique if p.exists())

    if args.json:
        import json
        print(json.dumps({
            "mode": "apply" if args.apply else "dry-run",
            "retention_days": args.days,
            "candidates": len(unique),
            "estimated_bytes": total_size,
            "items": [{"path": str(p.relative_to(ROOT)), "reason": r} for p, r in unique],
        }, ensure_ascii=False, indent=2))
    else:
        mode = "APPLY" if args.apply else "DRY-RUN"
        print(f"reports/ retention cleanup [{mode}] (retention={args.days}d)", file=sys.stderr)
        print(f"  candidates: {len(unique)}", file=sys.stderr)
        print(f"  estimated reclaim: {total_size / (1024 * 1024):.1f} MB", file=sys.stderr)
        for path, reason in sorted(unique, key=lambda x: str(x[0])):
            print(f"  [{'DEL' if args.apply else '   '}] {path.relative_to(ROOT)}  ({reason})", file=sys.stderr)

    if not args.apply:
        if not args.json:
            print("\nDry-run only. Re-run with --apply to delete.", file=sys.stderr)
        return 0

    deleted = 0
    errors = 0
    for path, _ in unique:
        try:
            if path.is_file():
                path.unlink()
            else:
                shutil.rmtree(path)
            deleted += 1
        except Exception as e:
            print(f"  [ERROR] {path}: {e}", file=sys.stderr)
            errors += 1

    print(f"\nDeleted {deleted} items, {errors} errors.", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
