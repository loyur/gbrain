#!/usr/bin/env python3
"""Deprecated shim — delegates to skills.rainevo.wiki_manager.daily_info_compile.

This file is kept for backward compatibility.  Use the canonical invocation:
    python3 -m skills.rainevo.wiki_manager daily-info [OPTIONS]
"""

from __future__ import annotations

import sys
from pathlib import Path

_workspace = str(Path(__file__).resolve().parents[1])
if _workspace not in sys.path:
    sys.path.insert(0, _workspace)

from skills.rainevo.wiki_manager.daily_info_compile import main  # type: ignore[import]

if __name__ == "__main__":
    raise SystemExit(main())
