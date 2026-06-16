"""Unit tests for HubenRateLimiter — global persistent rate limiter for Huben browser forwarding."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from skills.SupremeFormless.scripts.crawling import forward_zsjx_to_huben as forwarder


@pytest.fixture
def tmp_state(tmp_path: Path) -> Path:
    return tmp_path / "huben_forward_rate_state.json"


@pytest.fixture
def limiter(tmp_state: Path):
    """Return a fresh HubenRateLimiter pointing at a temp state file."""
    return forwarder.HubenRateLimiter(state_path=tmp_state)


@pytest.fixture(autouse=True)
def _reset_global_limiter(tmp_path: Path, monkeypatch):
    """Reset the singleton against a temp state file so tests never touch cron state."""
    monkeypatch.setattr(forwarder, "HUBEN_RATE_STATE_PATH", tmp_path / "global_rate_state.json")
    forwarder.reset_rate_limiter()
    yield
    forwarder.reset_rate_limiter()


# -- basic can_post / record_post -------------------------------------------

def test_parser_delay_defaults_match_browser_interval():
    args = forwarder.build_parser().parse_args([])
    assert args.post_delay_seconds == 5.0
    assert args.jiuyan_delay_seconds == 5.0


def test_can_post_true_fresh(limiter):
    allowed, reason = limiter.can_post(source="zsxq")
    assert allowed is True
    assert reason is None


def test_browser_interval_blocks(limiter):
    limiter.record_post(source="zsxq")
    allowed, reason = limiter.can_post(source="jiuyan")
    assert allowed is False
    assert reason is not None and "browser_interval" in reason


def test_record_post_then_wait_enough(limiter):
    limiter.record_post(source="zsxq")
    # Manually shift last_success_at far enough back
    limiter._state["last_success_at"] = time.time() - forwarder.BROWSER_MIN_INTERVAL_SECONDS - 1
    limiter._save()
    allowed, reason = limiter.can_post(source="jiuyan")
    assert allowed is True


# -- daily reset ------------------------------------------------------------

def test_daily_counter_resets(limiter):
    limiter._state["total_posts_today"] = 50
    limiter._state["total_posts_date"] = "2026-01-01"
    limiter._save()
    allowed, _ = limiter.can_post(source="zsxq")
    # Counter should be reset
    assert limiter._state["total_posts_date"] != "2026-01-01"
    assert limiter._state["total_posts_today"] == 0


# -- state_summary ----------------------------------------------------------

def test_state_summary(limiter):
    limiter.record_post(source="zsxq")
    s = limiter.state_summary()
    assert s["total_posts_today"] == 1
    assert s["last_success_at"] is not None


# -- state normalization & reset --------------------------------------------

def test_load_state_normalizes_missing_keys(tmp_state: Path):
    """Old/incomplete state files should be filled with defaults."""
    tmp_state.write_text('{"total_posts_today": 99}', encoding="utf-8")
    rl = forwarder.HubenRateLimiter(state_path=tmp_state)
    assert rl._state["total_posts_today"] == 99
    assert "last_success_at" in rl._state
    assert rl._state["last_success_at"] is None


def test_reset_rate_limiter_clears_file(tmp_state: Path):
    """reset_rate_limiter should write defaults to disk."""
    tmp_state.write_text('{"total_posts_today": 999, "last_success_at": 9999999}', encoding="utf-8")
    rl = forwarder.HubenRateLimiter(state_path=tmp_state)
    assert rl._state["total_posts_today"] == 999
    # Reset
    rl = forwarder.HubenRateLimiter(state_path=tmp_state)
    rl._state = rl._default_state()
    rl._save()
    rl2 = forwarder.HubenRateLimiter(state_path=tmp_state)
    assert rl2._state["total_posts_today"] == 0
    assert rl2._state["last_success_at"] is None


# -- _interval_wait_seconds ----------------------------------------------------

def test_interval_wait_seconds_parses_browser_interval():
    """Parse 'browser_interval: Ns remaining' from rate limiter reason."""
    assert forwarder._interval_wait_seconds("browser_interval: 4s remaining") == 4
    assert forwarder._interval_wait_seconds("browser_interval: 15s remaining") == 15
    assert forwarder._interval_wait_seconds("browser_interval: 0s remaining") == 0


def test_interval_wait_seconds_returns_none_for_other_reasons():
    """Non-interval rate limit reasons should return None."""
    assert forwarder._interval_wait_seconds(None) is None
    assert forwarder._interval_wait_seconds("") is None
    assert forwarder._interval_wait_seconds("rate limited: 429") is None
