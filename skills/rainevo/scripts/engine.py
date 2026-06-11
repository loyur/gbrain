#!/usr/bin/env python3
"""Internal bridge to the installed Rainevo memory engine."""

from __future__ import annotations

from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
_ENGINE = WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / "gbrain_exec.sh"


def engine_bin() -> str:
    return str(_ENGINE) if _ENGINE.exists() else "gbrain"
