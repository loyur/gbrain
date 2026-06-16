"""Shared path discovery for rainevo and memory consolidation scripts."""

from __future__ import annotations

import os
from pathlib import Path


def discover_workspace_root(start: Path | None = None) -> Path:
    current = (start or Path(__file__)).resolve()
    if current.is_file():
        current = current.parent

    # Collect all candidates that contain skills/rainevo, then pick the
    # best one (highest ancestor with a root marker file).
    # This avoids a spurious skills/skills/rainevo shadow directory causing
    # WORKSPACE_ROOT to resolve one level too low.
    _ROOT_MARKERS = ("AGENTS.md", "openclaw.json")
    candidates: list[Path] = []
    for candidate in [current, *current.parents]:
        if (candidate / "skills" / "rainevo").is_dir():
            candidates.append(candidate)

    if candidates:
        # Prefer the highest candidate that also has a root marker file.
        for c in reversed(candidates):
            if any((c / marker).is_file() for marker in _ROOT_MARKERS):
                return c
        # Fallback: return the highest candidate (last = most ancestral).
        return candidates[-1]

    env_root = os.environ.get("WORKSPACE_ROOT", "").strip()
    if env_root:
        candidate = Path(env_root).expanduser().resolve()
        if (candidate / "skills" / "rainevo").is_dir():
            return candidate

    raise RuntimeError("Unable to discover workspace root; set WORKSPACE_ROOT")


WORKSPACE_ROOT = discover_workspace_root()
MEMORY_DIR = WORKSPACE_ROOT / "memory"
