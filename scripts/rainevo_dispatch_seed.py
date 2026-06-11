#!/usr/bin/env python3
"""Compatibility wrapper for the Rainevo dispatch seed command."""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.scripts.dispatch_seed import main


if __name__ == "__main__":
    raise SystemExit(main())
