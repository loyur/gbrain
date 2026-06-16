#!/usr/bin/env python3
"""Confirm T+0 pending-close positions after the 15:00 buyback window."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

import psycopg

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
for _path in (WORKSPACE_ROOT, WORKSPACE_ROOT / "skills" / "SupremeFormless", WORKSPACE_ROOT / "skills"):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.modules.pnl.realized_pnl import finalize_pending_closes


def main() -> int:
    parser = argparse.ArgumentParser(description="确认 15:00 后仍未买回的 pending_close 持仓")
    parser.add_argument("--as-of", default=None, help="确认时间 YYYY-MM-DD HH:MM:SS；默认当前时间")
    args = parser.parse_args()

    as_of = datetime.strptime(args.as_of, "%Y-%m-%d %H:%M:%S") if args.as_of else datetime.now()
    with psycopg.connect(get_db_url()) as conn:
        result = finalize_pending_closes(conn, as_of=as_of, commit=True)

    print(f"pending_close finalized: {result['finalized']} (as_of={as_of:%Y-%m-%d %H:%M:%S})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
