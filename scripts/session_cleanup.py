#!/usr/bin/env python3
"""Session file cleanup - keep only N most recent per agent"""
import subprocess
from pathlib import Path

AGENTS = ["main", "xiangyu", "zhangliang", "baiqi"]
KEEP = {"main": 30, "xiangyu": 20, "zhangliang": 20, "baiqi": 20}

for agent in AGENTS:
    sessions_dir = Path.home() / ".hermes" / "agents" / agent / "sessions"
    if not sessions_dir.exists():
        continue
    files = sorted(sessions_dir.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
    removed = 0
    for f in files[KEEP[agent]:]:
        f.unlink()
        removed += 1
    print(f"{agent}: kept {min(KEEP[agent], len(files))}, removed {removed}")
