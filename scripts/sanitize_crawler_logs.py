#!/usr/bin/env python3
"""Detect and optionally remove NUL bytes from crawler logs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def sanitize_one(path: Path, *, write: bool) -> dict[str, object]:
    data = path.read_bytes()
    nul_count = data.count(b"\x00")
    result: dict[str, object] = {
        "path": path.as_posix(),
        "size_bytes": len(data),
        "nul_count": nul_count,
        "changed": False,
    }
    if nul_count and write:
        cleaned = data.replace(b"\x00", b"")
        tmp = path.with_suffix(path.suffix + ".sanitize_tmp")
        tmp.write_bytes(cleaned)
        tmp.replace(path)
        result["changed"] = True
        result["new_size_bytes"] = len(cleaned)
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Detect or repair NUL bytes in crawler logs")
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=WORKSPACE_ROOT / "logs" / "system_crontab",
    )
    parser.add_argument("--glob", default="crawl-*.log")
    parser.add_argument("--write", action="store_true", help="Rewrite affected logs after removing NUL bytes")
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    paths = sorted(args.log_dir.glob(args.glob)) if args.log_dir.exists() else []
    records = [sanitize_one(path, write=args.write) for path in paths if path.is_file()]
    report = {
        "schema_version": 1,
        "mode": "write" if args.write else "dry_run",
        "log_dir": args.log_dir.as_posix(),
        "records": records,
        "affected_count": sum(1 for record in records if int(record["nul_count"]) > 0),
        "changed_count": sum(1 for record in records if record["changed"]),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
