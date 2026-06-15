from __future__ import annotations

import sys
from pathlib import Path
import pytest


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))


@pytest.fixture(autouse=True)
def _clean_supremeformless_sys_path():
    yield
    supremeformless_root = WORKSPACE_ROOT / "skills" / "SupremeFormless"
    while str(supremeformless_root) in sys.path:
        sys.path.remove(str(supremeformless_root))
