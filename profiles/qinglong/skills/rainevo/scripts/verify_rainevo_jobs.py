#!/Users/loyuruan/.hermes/workspace/.venv/bin/python
"""Run rainevo cron flows with strict machine-checkable success criteria."""

from __future__ import annotations

import os
import sys

# Ensure workspace root is on sys.path so cron/direct execution can resolve workspace imports.
_BOOTSTRAP_WORKSPACE_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
if _BOOTSTRAP_WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _BOOTSTRAP_WORKSPACE_ROOT)
del _BOOTSTRAP_WORKSPACE_ROOT

import argparse
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from skills.rainevo.scripts.memory_consolidation.interface_paths import get_fusion_pending_queue, get_rainevo_state_dir

WORKSPACE_ROOT = Path("/Users/loyuruan/.hermes/workspace")
MEM0_PYTHON = WORKSPACE_ROOT / "skills" / "rainevo" / "mem0" / ".venv" / "bin" / "python3"
MEMORY_FILE = WORKSPACE_ROOT / "MEMORY.md"
DREAMS_FILE = WORKSPACE_ROOT / "DREAMS.md"


@dataclass
class RunResult:
    name: str
    rc: int
    stdout: str
    stderr: str
    cmd: List[str]


def _python_bin() -> str:
    return sys.executable


def _run(name: str, cmd: List[str], timeout: int) -> RunResult:
    proc = subprocess.run(
        cmd,
        cwd=str(WORKSPACE_ROOT),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    return RunResult(name=name, rc=int(proc.returncode), stdout=proc.stdout or "", stderr=proc.stderr or "", cmd=cmd)


def _contains_error_text(text: str) -> bool:
    lowered = text.lower()
    markers = [
        "traceback",
        "[error]",
        "runtimeerror",
        "exception",
        "timed out",
    ]
    return any(m in lowered for m in markers)


def _readable_file_details(path: Path, *, required: bool) -> dict:
    details = {
        "path": path.relative_to(WORKSPACE_ROOT).as_posix() if path.is_absolute() and path.is_relative_to(WORKSPACE_ROOT) else str(path),
        "exists": path.exists(),
        "readable": False,
        "ok": False,
    }
    if not path.exists():
        details["ok"] = not required
        if not required:
            details["status"] = "absent_optional"
        return details
    try:
        with path.open("r", encoding="utf-8") as handle:
            handle.read(1)
        details["readable"] = True
        details["ok"] = True
    except Exception as exc:
        details["error"] = str(exc)
    return details


def _count_backlog(path: Path) -> dict:
    details = {
        "path": path.relative_to(WORKSPACE_ROOT).as_posix() if path.is_absolute() and path.is_relative_to(WORKSPACE_ROOT) else str(path),
        "exists": path.exists(),
        "backlog_count": 0,
        "warning": False,
        "ok": True,
    }
    if not path.exists():
        return details
    try:
        with path.open("r", encoding="utf-8") as handle:
            details["backlog_count"] = sum(1 for line in handle if line.strip())
    except Exception as exc:
        details["ok"] = False
        details["error"] = str(exc)
        return details
    if details["backlog_count"] > 100:
        details["warning"] = True
    return details


def run_weekly_distill(timeout: int, domain: str = "finance") -> int:
    cmd = [_python_bin(), "scripts/distill_weekly.py", "--domain", domain]
    result = _run("weekly-distill", cmd, timeout=timeout)
    merged = f"{result.stdout}\n{result.stderr}"

    ok_marker = "[OK] component=distill_weekly_wrapper"
    ok = (
        result.rc == 0
        and ok_marker in merged
        and not _contains_error_text(merged)
    )
    payload = {
        "job": result.name,
        "ok": ok,
        "rc": result.rc,
        "cmd": result.cmd,
    }
    print(json.dumps(payload, ensure_ascii=False))
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return 0 if ok else 2


def run_public_boundary_health(recent_days: int) -> int:
    state_dir = get_rainevo_state_dir()
    pending_queue = get_fusion_pending_queue()

    checks = {
        "memory_md": _readable_file_details(MEMORY_FILE, required=True),
        "dreams_md": _readable_file_details(DREAMS_FILE, required=False),
        "rainevo_state_dir": {
            "path": state_dir.relative_to(WORKSPACE_ROOT).as_posix(),
            "exists": state_dir.exists(),
            "ok": state_dir.is_dir(),
        },
        "pending_queue_backlog": _count_backlog(pending_queue),
    }

    ok = all(
        checks[name].get("ok", False)
        for name in ("memory_md", "dreams_md", "rainevo_state_dir", "pending_queue_backlog")
    )
    warnings = []
    backlog = checks["pending_queue_backlog"]
    if backlog.get("warning"):
        warnings.append(f"pending_fusion_write backlog is {backlog.get('backlog_count')}, above warning threshold 100")

    payload = {
        "job": "public-boundary-health",
        "ok": ok,
        "status": "warn" if ok and warnings else ("ok" if ok else "fail"),
        "checks": checks,
        "warnings": warnings,
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if ok else 2


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Strict verifier wrapper for rainevo cron jobs")
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("weekly-distill", help="Run weekly distill with strict success criteria")
    p1.add_argument("--timeout-seconds", type=int, default=1200)
    p1.add_argument("--domain", choices=("finance", "ai"), default="finance", help="Wiki domain, default finance")

    p3 = sub.add_parser("public-health", help="Check rainevo public boundaries")
    p3.add_argument("--recent-days", type=int, default=7)

    args = parser.parse_args(argv)
    if args.command == "weekly-distill":
        return run_weekly_distill(timeout=int(args.timeout_seconds), domain=args.domain)
    if args.command == "public-health":
        return run_public_boundary_health(recent_days=int(args.recent_days))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
