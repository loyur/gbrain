from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location(
    "agent_capability_tracker",
    ROOT / "scripts" / "infra" / "agent_capability_tracker.py",
)
assert spec and spec.loader
tracker = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tracker
spec.loader.exec_module(tracker)


def test_records_new_baiqi_outcome(tmp_path: Path) -> None:
    original_db_path = tracker.DB_PATH
    tracker.DB_PATH = tmp_path / "agent_metrics.db"
    try:
        record_id = tracker.record_task_completion(
            "baiqi",
            "review",
            "risk audit",
            verdict="clear",
        )
        assert record_id == 1

        conn = sqlite3.connect(tracker.DB_PATH)
        try:
            conn.execute(
                "INSERT INTO task_records (task_id, agent_id, task_type, status, verdict) "
                "VALUES ('bad', 'baiqi', 'review', 'completed', 'invalid')"
            )
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("invalid verdict bypassed the database CHECK constraint")
        finally:
            conn.close()
    finally:
        tracker.DB_PATH = original_db_path
