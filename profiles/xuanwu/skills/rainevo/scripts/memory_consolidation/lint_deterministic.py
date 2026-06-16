#!/Users/loyuruan/.hermes/workspace/.venv/bin/python
# DETERMINISTIC: true
"""Scan crontab-referenced scripts and report missing deterministic markers."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path("/Users/loyuruan/.hermes/workspace")
SCRIPT_RE = re.compile(r"(?P<path>(?:~|/|\.{1,2}/)?[^\s'\"]+\.(?:py|sh))")
CD_RE = re.compile(r"\bcd\s+(?P<path>(?:~|/|\.{1,2}/)?[^\s;&]+)")
MARKERS = ("# DETERMINISTIC: true", "# NO_LLM: true")


def _load_crontab() -> list[str]:
    proc = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip().lower()
        if "no crontab" in stderr:
            return []
        raise RuntimeError((proc.stderr or proc.stdout or "failed to read crontab").strip())
    return (proc.stdout or "").splitlines()


def _normalize_path(raw: str, cwd: Path | None) -> Path:
    expanded = os.path.expandvars(os.path.expanduser(raw))
    path = Path(expanded)
    if path.is_absolute():
        return path
    if cwd is not None:
        return (cwd / path).resolve()
    return (WORKSPACE_ROOT / path).resolve()


def _extract_cwd(command: str) -> Path | None:
    matches = CD_RE.findall(command)
    if not matches:
        return None
    return _normalize_path(matches[-1], None)


def _extract_script_paths(command: str, cwd: Path | None) -> list[Path]:
    seen: list[Path] = []
    for match in SCRIPT_RE.finditer(command):
        raw = match.group("path")
        if raw.endswith(".log"):
            continue
        path = _normalize_path(raw, cwd)
        if path not in seen:
            seen.append(path)
    return seen


def _has_marker(path: Path) -> tuple[bool, str | None]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            for _ in range(10):
                line = handle.readline()
                if not line:
                    break
                stripped = line.strip()
                for marker in MARKERS:
                    if stripped == marker:
                        return True, marker
    except Exception:
        return False, None
    return False, None


def main() -> int:
    try:
        lines = _load_crontab()
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1

    checked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        command = parts[5]
        cwd = _extract_cwd(command)
        for path in _extract_script_paths(command, cwd):
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            exists = path.exists()
            has_marker, marker = _has_marker(path) if exists else (False, None)
            checked.append(
                {
                    "path": str(path),
                    "exists": exists,
                    "marked": has_marker,
                    "marker": marker,
                }
            )

    missing = [item for item in checked if item["exists"] and not item["marked"]]
    missing_files = [item["path"] for item in missing]
    payload = {
        "checked_count": len(checked),
        "missing_count": len(missing_files),
        "missing": missing_files,
        "checked": checked,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if not any(not item["exists"] for item in checked) else 0


if __name__ == "__main__":
    raise SystemExit(main())
