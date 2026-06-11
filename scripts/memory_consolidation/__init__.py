"""Compatibility package for the Rainevo memory consolidation modules.

Implementations live under ``skills/rainevo/scripts/memory_consolidation``.
This package keeps old ``scripts.memory_consolidation`` imports working while
runtime entrypoints migrate to the skill path.
"""

from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_IMPL = _ROOT / "skills" / "rainevo" / "scripts" / "memory_consolidation"

__path__ = [str(_IMPL), str(Path(__file__).resolve().parent)]
