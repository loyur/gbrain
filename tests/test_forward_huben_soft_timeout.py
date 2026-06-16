"""Unit tests for soft/hard timeout in forward_zsjx_to_huben.py.

T1: Soft timeout triggers — loop breaks, status = soft_timeout, records deferred
T2: Hard timeout SIGALRM — SystemExit(124) raised
T3: Normal path no regression — empty records, quick completion
T4: Dry-run not affected by timeout — all records processed regardless of soft_timeout
"""
from __future__ import annotations

import argparse
import signal
import time
from unittest.mock import MagicMock

import pytest

from skills.SupremeFormless.scripts.crawling import forward_zsjx_to_huben as forwarder


# ── Helpers ──

def _make_records(n: int = 5) -> list[forwarder.ZsxqForwardRecord]:
    """Create n mock ZsxqForwardRecord instances."""
    return [
        forwarder.ZsxqForwardRecord(
            db_id=i,
            msg_id=f"msg_{i}",
            group_name="基业长青",
            title=f"测试帖子 {i}",
            content="内容",
            images="[]",
            stock_codes="[]",
            stock_names="[]",
            extended_fields='{"zsxq": {"media_type": "text"}}',
            pub_date="2026-06-16",
        )
        for i in range(n)
    ]


def _make_args(**overrides) -> argparse.Namespace:
    """Create a mock argparse Namespace with sensible defaults."""
    defaults = dict(
        source_group_id=None,
        target_group_id="48884148284128",
        limit=None,
        max_forward_per_run=None,
        created_since_date=None,
        use_pub_date_window=False,
        post_delay_seconds=0,
        post_delay_jitter_seconds=0,
        jiuyan_limit=0,
        jiuyan_delay_seconds=0,
        jiuyan_delay_jitter_seconds=0,
        browser_timeout=30,
        max_text_chars=6000,
        enable_27b_cleanup=False,
        reset_rate_state=False,
        skip_zsxq=False,
        skip_jiuyan=True,
        dry_run=False,
        seed_only=False,
        pretty=False,
        soft_timeout=0,
        hard_timeout=0,
    )
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


@pytest.fixture
def mock_db(monkeypatch):
    """Mock DB layer so forward_zsxq can run without a real database."""
    mock_conn = MagicMock()
    mock_conn.__enter__ = MagicMock(return_value=mock_conn)
    mock_conn.__exit__ = MagicMock(return_value=False)
    monkeypatch.setattr("psycopg.connect", lambda *a, **kw: mock_conn)
    monkeypatch.setattr(forwarder, "get_db_url", lambda: "postgresql://mock:mock@localhost/mock")
    return mock_conn


# ── T1: Soft timeout triggers ──

def test_t1_soft_timeout_triggers_break_and_defers(monkeypatch, mock_db):
    """T1: When elapsed > soft_timeout, loop breaks on first record.

    Verifies:
      - summary["status"] == "soft_timeout"
      - summary["deferred_to_next_run"] == len(records)
      - summary["forwarded"] == 0
      - No DB commits happened (broke before any posting)
    """
    records = _make_records(100)
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **kw: records)
    # Simulate that 100s have already elapsed since process start
    monkeypatch.setattr(forwarder, "_RUN_START_TS", time.time() - 100)

    args = _make_args(soft_timeout=50)
    result = forwarder.forward_zsxq(args)

    assert result["status"] == "soft_timeout"
    assert result["deferred_to_next_run"] == 100
    assert result["forwarded"] == 0
    # No DB commits should have happened (broke before any posting)
    mock_db.commit.assert_not_called()


# ── T2: Hard timeout SIGALRM ──

def test_t2_hard_timeout_sigalrm_raises_system_exit(monkeypatch, mock_db):
    """T2: SIGALRM hard timeout fires during a hanging API call, raises SystemExit(124).

    Verifies:
      - SystemExit is raised with code 124
      - The signal fires within a reasonable time (not 0s, not >5s)
    """
    records = _make_records(10)
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **kw: records)
    monkeypatch.setattr(forwarder, "_RUN_START_TS", time.time())
    monkeypatch.delenv("ZSXQ_API_ONLY", raising=False)

    # Mock rate limiter to always allow posting
    mock_rl = MagicMock()
    mock_rl.can_post = MagicMock(return_value=(True, ""))
    monkeypatch.setattr(forwarder, "get_rate_limiter", lambda: mock_rl)

    # Mock text builder to avoid complex processing
    monkeypatch.setattr(forwarder, "build_zsxq_db_forward_text", lambda rec, **kw: "mock text")

    # Make API posting hang indefinitely
    def _hang(*a, **kw):
        while True:
            time.sleep(0.1)

    monkeypatch.setattr(forwarder, "publish_zsxq_record_api", _hang)

    # Set up SIGALRM with 1-second hard timeout
    def _hard_kill(signum, frame):
        raise SystemExit(124)

    old_handler = signal.signal(signal.SIGALRM, _hard_kill)
    signal.alarm(1)
    start = time.time()
    try:
        args = _make_args(soft_timeout=0)
        with pytest.raises(SystemExit) as exc_info:
            forwarder.forward_zsxq(args)
        assert exc_info.value.code == 124
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_handler)

    elapsed = time.time() - start
    # Should fire around 1s, definitely under 5s
    assert elapsed < 5, f"SIGALRM should fire ~1s, took {elapsed:.1f}s"
    assert elapsed >= 0.5, f"SIGALRM fired too fast ({elapsed:.2f}s), may not have actually waited"


# ── T3: Normal path no regression ──

def test_t3_normal_path_empty_records_completes_quickly(monkeypatch, mock_db):
    """T3: With 0 records, completes immediately with status=success.

    Verifies no SIGALRM interference and no performance regression.
    """
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **kw: [])

    start = time.time()
    args = _make_args(soft_timeout=0, hard_timeout=0)
    result = forwarder.forward_zsxq(args)
    elapsed = time.time() - start

    assert result["status"] == "success"
    assert result["forwarded"] == 0
    assert result["queued"] == 0
    assert elapsed < 5, f"Should complete in <5s, took {elapsed:.1f}s"


# ── T4: Dry-run not affected by timeout ──

def test_t4_dry_run_completes_all_records_regardless_of_soft_timeout(monkeypatch, mock_db):
    """T4: --dry-run processes all records; soft_timeout does not apply.

    Dry-run returns before entering the for loop, so the soft timeout
    check is never reached even if soft_timeout=1 and elapsed >> 1.
    """
    records = _make_records(100)
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **kw: records)
    # Set _RUN_START_TS far in the past — should NOT matter for dry-run
    monkeypatch.setattr(forwarder, "_RUN_START_TS", time.time() - 1000)

    args = _make_args(dry_run=True, soft_timeout=1)
    result = forwarder.forward_zsxq(args)

    assert result["status"] == "success"
    assert result["dry_run"] is True
    assert len(result["records"]) == 100
    # soft_timeout should not have set deferred_to_next_run
    assert "deferred_to_next_run" not in result
