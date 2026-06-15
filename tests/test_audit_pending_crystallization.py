from __future__ import annotations

from datetime import datetime, timezone

from scripts import audit_pending_crystallization as audit


def test_audit_flags_stale_claim_and_commit_pending() -> None:
    entries = [
        {
            "line": 1,
            "task": "review gate",
            "status": "claim",
            "claim_time": "2026-06-15T00:00:00+00:00",
            "atoms": [{"content": "commit=pending"}],
        }
    ]

    report = audit.audit_entries(
        entries,
        now=datetime(2026, 6, 15, 8, 0, tzinfo=timezone.utc),
        stale_hours=6,
    )

    assert report["ok"] is False
    assert report["stale_count"] == 1
    assert report["commit_pending_count"] == 1
    assert report["stale"][0]["age_hours"] == 8.0


def test_audit_accepts_fresh_claim() -> None:
    entries = [
        {
            "line": 1,
            "task": "fresh",
            "status": "claim",
            "claim_time": "2026-06-15T07:30:00+00:00",
        }
    ]

    report = audit.audit_entries(
        entries,
        now=datetime(2026, 6, 15, 8, 0, tzinfo=timezone.utc),
        stale_hours=6,
    )

    assert report["ok"] is True
    assert report["stale_count"] == 0
    assert report["commit_pending_count"] == 0
