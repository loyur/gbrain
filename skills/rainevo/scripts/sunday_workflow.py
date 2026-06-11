#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Sunday rainevo workflow: cognitive profile generation -> promote weekly."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]


def _profile_python() -> str:
    return sys.executable


def _promote_python() -> str:
    return sys.executable


def run_step(name: str, cmd: list[str]) -> int:
    print(f"[RUN] {name}")
    started = time.time()
    result = subprocess.run(
        cmd,
        cwd=str(WORKSPACE_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    elapsed = time.time() - started

    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")

    if result.returncode == 0:
        print(f"[OK] {name} ({elapsed:.1f}s)")
    else:
        print(f"[FAIL] {name} rc={result.returncode} ({elapsed:.1f}s)", file=sys.stderr)
    return int(result.returncode)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sunday rainevo workflow: cognitive profile generation -> promote weekly."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the commands without executing them.",
    )
    args = parser.parse_args(argv)

    profile_script = WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / "memory_consolidation" / "generate_profile.py"
    promote_script = Path.home() / ".hermes" / "scripts" / "promote_weekly.py"
    profile_python = _profile_python()
    promote_python = _promote_python()

    for required in (profile_script, promote_script):
        if not required.exists():
            print(f"[ERROR] missing required script: {required}", file=sys.stderr)
            return 2

    steps = [
        (
            "cognitive-profile",
            [profile_python, str(profile_script), "--json"],
        ),
        (
            "promote-weekly",
            [promote_python, str(promote_script)],
        ),
    ]

    if args.dry_run:
        for name, cmd in steps:
            print(f"[DRY-RUN] {name}: {' '.join(cmd)}")
        return 0

    for name, cmd in steps:
        rc = run_step(name, cmd)
        if rc != 0:
            return rc

    print("[DONE] sunday workflow completed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
