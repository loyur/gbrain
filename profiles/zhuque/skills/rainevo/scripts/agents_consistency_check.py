#!/usr/bin/env python3
"""Entrypoint for the Hermes workspace consistency checker."""

from __future__ import annotations

import sys
from pathlib import Path


WORKSPACE = Path(__file__).resolve().parents[3]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from scripts.agents_consistency_check import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
