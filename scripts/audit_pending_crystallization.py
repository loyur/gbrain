#!/usr/bin/env python3
"""Audit stale Rainevo pending crystallization claims.

Read-only: this script never confirms, deletes, or rewrites queue entries.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_QUEUE = Path.home() / ".hermes" / "state" / "rainevo" / "pending_fusion_write.jsonl"


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def load_entries(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except json.JSONDecodeError as exc:
            entries.append({"line": line_no, "parse_error": str(exc), "raw": stripped[:500]})
            continue
        if isinstance(item, dict):
            item.setdefault("line", line_no)
            entries.append(item)
    return entries


def entry_text(entry: dict[str, Any]) -> str:
    return json.dumps(entry, ensure_ascii=False, sort_keys=True)


def audit_entries(entries: list[dict[str, Any]], *, now: datetime, stale_hours: float) -> dict[str, Any]:
    stale: list[dict[str, Any]] = []
    commit_pending: list[dict[str, Any]] = []
    parse_errors = [entry for entry in entries if "parse_error" in entry]
    for entry in entries:
        claim_time = parse_time(entry.get("claim_time"))
        age_hours = None
        if claim_time:
            age_hours = round((now - claim_time).total_seconds() / 3600, 2)
        text = entry_text(entry)
        record = {
            "line": entry.get("line"),
            "task": entry.get("task") or "",
            "status": entry.get("status") or "",
            "claim_time": entry.get("claim_time") or "",
            "age_hours": age_hours,
        }
        if "commit=pending" in text:
            commit_pending.append(record)
        if age_hours is not None and age_hours >= stale_hours:
            stale.append(record)

    return {
        "ok": not stale and not parse_errors,
        "entry_count": len(entries),
        "parse_error_count": len(parse_errors),
        "stale_threshold_hours": stale_hours,
        "stale_count": len(stale),
        "commit_pending_count": len(commit_pending),
        "stale": stale,
        "commit_pending": commit_pending,
        "parse_errors": parse_errors,
    }


def render_text(report: dict[str, Any]) -> str:
    lines = [
        f"entries={report['entry_count']} stale={report['stale_count']} "
        f"commit_pending={report['commit_pending_count']} parse_errors={report['parse_error_count']}"
    ]
    for item in report["stale"]:
        lines.append(
            f"- stale line={item['line']} age_hours={item['age_hours']} "
            f"status={item['status']} task={item['task']}"
        )
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit stale pending Rainevo crystallization claims.")
    parser.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    parser.add_argument("--stale-hours", type=float, default=6)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = audit_entries(
        load_entries(args.queue.expanduser()),
        now=datetime.now(timezone.utc),
        stale_hours=max(0, args.stale_hours),
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report), end="")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
