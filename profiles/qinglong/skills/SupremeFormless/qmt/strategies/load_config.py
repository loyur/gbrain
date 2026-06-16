"""Shared strategy config loader for QMT modules."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_qmt_strategy_config() -> dict[str, Any]:
    path = Path(__file__).resolve().parent.parent / "config" / "qmt_strategy_config.json"
    if not path.exists():
        alt = Path(__file__).resolve().parents[2] / "config" / "qmt_strategy_config.json"
        if alt.exists():
            path = alt
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}
