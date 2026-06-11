#!/usr/bin/env python3
"""Redirect to rainevo heal module — canonical location."""
from __future__ import annotations
import sys
from pathlib import Path
WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
from skills.rainevo.heal.cron_heal_watcher import main
if __name__ == "__main__":
    main()
