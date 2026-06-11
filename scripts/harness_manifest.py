#!/usr/bin/env python3
"""Create and inspect Harness component change manifests.

Each manifest records why a core harness file (AGENTS.md/SKILL.md/SOUL.md,
etc.) changed, what the expected fix is, and which regressions to watch.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_DIR = WORKSPACE_ROOT / "state" / "harness_manifests"
VALID_VERDICTS = {"pending", "confirmed-effective", "reverted"}
LOCAL_TZ = ZoneInfo("Asia/Shanghai")


def now_stamp() -> tuple[str, str]:
    now = datetime.now(LOCAL_TZ)
    return now.strftime("%Y%m%dT%H%M%S%z"), now.isoformat(timespec="seconds")


def normalize_path(value: str) -> str:
    path = Path(value).expanduser()
    if path.is_absolute():
        try:
            return path.resolve().relative_to(WORKSPACE_ROOT).as_posix()
        except ValueError:
            return path.resolve().as_posix()
    return path.as_posix()


def split_values(values: list[str] | None) -> list[str]:
    if not values:
        return []
    items: list[str] = []
    for value in values:
        for part in str(value).split(";"):
            text = " ".join(part.strip().split())
            if text:
                items.append(text)
    return items


def manifest_path(manifest_id: str) -> Path:
    filename = manifest_id if manifest_id.endswith(".json") else f"{manifest_id}.json"
    if not filename.startswith("manifest_"):
        filename = f"manifest_{filename}"
    return MANIFEST_DIR / filename


def load_manifest(manifest_id: str) -> dict[str, Any]:
    path = manifest_path(manifest_id)
    if not path.exists():
        raise FileNotFoundError(f"manifest not found: {manifest_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(data: dict[str, Any]) -> Path:
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    path = MANIFEST_DIR / f"{data['id']}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def command_create(args: argparse.Namespace) -> int:
    stamp, timestamp = now_stamp()
    manifest_id = f"manifest_{stamp}"
    suffix = 2
    while (MANIFEST_DIR / f"{manifest_id}.json").exists():
        manifest_id = f"manifest_{stamp}-{suffix}"
        suffix += 1
    data: dict[str, Any] = {
        "id": manifest_id,
        "timestamp": timestamp,
        "file": normalize_path(args.file),
        "author": args.author,
        "evidence": args.evidence,
        "root_cause": args.root_cause,
        "fix": args.fix,
        "predicted_fix": split_values(args.predicted_fix),
        "predicted_regression": split_values(args.predicted_regression),
        "verdict": "pending",
    }
    path = write_manifest(data)
    print(json.dumps({"ok": True, "id": manifest_id, "path": str(path.relative_to(WORKSPACE_ROOT))}, ensure_ascii=False, indent=2))
    return 0


def iter_manifests() -> list[dict[str, Any]]:
    if not MANIFEST_DIR.exists():
        return []
    records: list[dict[str, Any]] = []
    for path in sorted(MANIFEST_DIR.glob("manifest_*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def command_list(args: argparse.Namespace) -> int:
    file_filter = normalize_path(args.file) if args.file else None
    records = iter_manifests()
    if file_filter:
        records = [item for item in records if item.get("file") == file_filter]
    if args.verdict:
        records = [item for item in records if item.get("verdict") == args.verdict]
    for item in records:
        print(f"{item.get('id')}\t{item.get('verdict')}\t{item.get('file')}\t{item.get('timestamp')}")
    return 0


def command_show(args: argparse.Namespace) -> int:
    print(json.dumps(load_manifest(args.id), ensure_ascii=False, indent=2))
    return 0


def command_update_verdict(args: argparse.Namespace) -> int:
    data = load_manifest(args.id)
    data["verdict"] = args.verdict
    path = write_manifest(data)
    print(json.dumps({"ok": True, "id": data["id"], "verdict": args.verdict, "path": str(path.relative_to(WORKSPACE_ROOT))}, ensure_ascii=False, indent=2))
    return 0


def command_diff(args: argparse.Namespace) -> int:
    data = load_manifest(args.id)
    target = data.get("file")
    if not target:
        raise ValueError("manifest has no file field")
    proc = subprocess.run(
        ["git", "diff", "--", str(target)],
        cwd=WORKSPACE_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.stdout:
        print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, file=sys.stderr, end="")
    if not proc.stdout and proc.returncode == 0:
        log_proc = subprocess.run(
            ["git", "log", "-p", "-1", "--", str(target)],
            cwd=WORKSPACE_ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        print(log_proc.stdout, end="")
        if log_proc.stderr:
            print(log_proc.stderr, file=sys.stderr, end="")
        return log_proc.returncode
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage Harness component change manifests")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="create a new manifest")
    create.add_argument("--file", required=True, help="changed file path")
    create.add_argument("--author", default="张良", choices=["卧龙", "张良", "项羽"], help="change author")
    create.add_argument("--evidence", required=True, help="failure evidence summary")
    create.add_argument("--root-cause", required=True, help="inferred root cause")
    create.add_argument("--fix", required=True, help="fix description")
    create.add_argument("--predicted-fix", action="append", help="expected fixed failure mode; repeat or separate by semicolon")
    create.add_argument("--predicted-regression", action="append", help="possible regression; repeat or separate by semicolon")
    create.set_defaults(func=command_create)

    list_cmd = sub.add_parser("list", help="list manifests")
    list_cmd.add_argument("--file", help="filter by file")
    list_cmd.add_argument("--verdict", choices=sorted(VALID_VERDICTS), help="filter by verdict")
    list_cmd.set_defaults(func=command_list)

    show = sub.add_parser("show", help="show one manifest")
    show.add_argument("id", help="manifest id")
    show.set_defaults(func=command_show)

    update = sub.add_parser("update-verdict", help="update manifest verdict")
    update.add_argument("id", help="manifest id")
    update.add_argument("verdict", choices=sorted(VALID_VERDICTS))
    update.set_defaults(func=command_update_verdict)

    diff = sub.add_parser("diff", help="show git diff for the manifest file")
    diff.add_argument("id", help="manifest id")
    diff.set_defaults(func=command_diff)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
