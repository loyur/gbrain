from __future__ import annotations

from pathlib import Path
import sys

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
FINANCE_RAW_DIR = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "raw"
SUPREMEFORMLESS_ROOT = WORKSPACE_ROOT / "skills" / "SupremeFormless"
while str(SUPREMEFORMLESS_ROOT) in sys.path:
    sys.path.remove(str(SUPREMEFORMLESS_ROOT))


def safe_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
