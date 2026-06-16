#!/usr/bin/env python3
"""Rainevo agent_ops command helpers."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Sequence

MODULE_ROOT = Path(__file__).resolve().parent
WORKSPACE_ROOT = MODULE_ROOT.parents[2]
INTERFACE = MODULE_ROOT / "references" / "interface.md"
CHECKLIST = MODULE_ROOT / "references" / "checklist.md"


def print_file(path: Path) -> int:
    print(path.read_text(encoding="utf-8"), end="")
    return 0


def run_doctor(*, json_output: bool) -> int:
    checks = [
        ("agent_consistency", [sys.executable, "scripts/agents_consistency_check.py", "--json"]),
        ("cron_health", [sys.executable, "scripts/cron_health_report.py"]),
    ]
    results = []
    ok = True
    for name, cmd in checks:
        proc = subprocess.run(cmd, cwd=WORKSPACE_ROOT, capture_output=True, text=True, check=False, timeout=60)
        ok = ok and proc.returncode == 0
        results.append(
            {
                "name": name,
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": proc.stdout.strip()[:8000],
                "stderr": proc.stderr.strip()[:2000],
            }
        )
    if json_output:
        print(json.dumps({"ok": ok, "checks": results}, ensure_ascii=False, indent=2))
    else:
        for item in results:
            status = "ok" if item["ok"] else "failed"
            print(f"{item['name']}: {status}")
    return 0 if ok else 1


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rainevo agent_ops module")
    sub = parser.add_subparsers(dest="command", required=True)

    interface = sub.add_parser("interface", help="Print canonical interface table")
    interface.set_defaults(func=lambda _args: print_file(INTERFACE))

    checklist = sub.add_parser("checklist", help="Print ops consistency checklist")
    checklist.set_defaults(func=lambda _args: print_file(CHECKLIST))

    doctor = sub.add_parser("doctor", help="Run ops-level checks")
    doctor.add_argument("--json", action="store_true")
    doctor.set_defaults(func=lambda args: run_doctor(json_output=args.json))

    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
