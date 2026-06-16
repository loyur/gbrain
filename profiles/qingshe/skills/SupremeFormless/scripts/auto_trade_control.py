#!/usr/bin/env python3
"""Control switch for unattended QMT auto trading."""

from __future__ import annotations

import argparse
import os
from datetime import datetime
from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
PAUSE_FILE = WORKSPACE_ROOT / ".auto_trade_paused"


def parse_env_enabled() -> bool:
    raw = os.getenv("AUTO_TRADE_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def effective_enabled() -> tuple[bool, str]:
    env_enabled = parse_env_enabled()
    if not env_enabled:
        return False, "AUTO_TRADE_ENABLED=false"
    if PAUSE_FILE.exists():
        return False, f"pause file present: {PAUSE_FILE}"
    return True, "enabled"


def print_status() -> int:
    env_enabled = parse_env_enabled()
    enabled, reason = effective_enabled()
    print(f"AUTO_TRADE_ENABLED env: {env_enabled}")
    print(f"Pause file: {'present' if PAUSE_FILE.exists() else 'absent'}")
    print(f"Effective status: {'ENABLED' if enabled else 'PAUSED'} ({reason})")
    return 0


def pause_auto_trade() -> int:
    PAUSE_FILE.write_text(
        f"paused_at={datetime.now().isoformat(timespec='seconds')}\n",
        encoding="utf-8",
    )
    print(f"Auto trade paused: {PAUSE_FILE}")
    return print_status()


def resume_auto_trade() -> int:
    if PAUSE_FILE.exists():
        PAUSE_FILE.unlink()
    print("Auto trade resumed")
    return print_status()


def test_sell(ts_code: str) -> int:
    # The live trailing-stop monitor has been retired with QMT live trading.
    print(f"test-sell is deprecated; live monitor entry has been removed ({ts_code}).")
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Control unattended QMT auto trading")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("status", help="Show current auto-trade status")
    subparsers.add_parser("pause", help="Pause auto trading")
    subparsers.add_parser("resume", help="Resume auto trading")
    test_parser = subparsers.add_parser("test-sell", help="Deprecated live monitor dry-run")
    test_parser.add_argument("ts_code", help="Target ts_code, e.g. 600519.SH")

    args = parser.parse_args()
    if args.command == "status":
        return print_status()
    if args.command == "pause":
        return pause_auto_trade()
    if args.command == "resume":
        return resume_auto_trade()
    if args.command == "test-sell":
        return test_sell(args.ts_code)
    parser.error(f"Unsupported command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
