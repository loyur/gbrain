#!/usr/bin/env python3
"""Compatibility entrypoint for the hindsight cron."""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.scripts.hindsight_cron import *  # noqa: F401,F403
from skills.SupremeFormless.scripts.hindsight_cron import main


if __name__ == "__main__":
    raise SystemExit(main())
