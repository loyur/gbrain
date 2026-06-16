#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cron entry for SupremeFormless intraday EastMoney kuaixun monitor."""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.monitor.kuaixun_monitor import IntradayKuaixunMonitor

LOCK_DIR = PROJECT_ROOT / "run" / "locks" / "intraday_kuaixun_monitor.lock"
STALE_SECONDS = 15 * 60


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SupremeFormless intraday kuaixun monitor")
    parser.add_argument("--dry-run", action="store_true", help="run without Feishu push or state write")
    parser.add_argument("--ignore-time", action="store_true", help="bypass workday/trading-window guard")
    parser.add_argument("--page-size", type=int, default=50)
    parser.add_argument("--state-path", default="")
    parser.add_argument("--log-level", default=os.environ.get("KUAIXUN_MONITOR_LOG_LEVEL", "INFO"))
    return parser.parse_args()


@contextmanager
def acquire_lock(path: Path = LOCK_DIR, stale_seconds: int = STALE_SECONDS) -> Iterator[bool]:
    path.parent.mkdir(parents=True, exist_ok=True)
    acquired = False
    try:
        try:
            path.mkdir()
            acquired = True
        except FileExistsError:
            if _is_stale(path, stale_seconds):
                shutil.rmtree(path, ignore_errors=True)
                path.mkdir()
                acquired = True
            else:
                yield False
                return
        (path / "pid").write_text(str(os.getpid()), encoding="utf-8")
        (path / "started_at").write_text(str(int(time.time())), encoding="utf-8")
        yield True
    finally:
        if acquired:
            shutil.rmtree(path, ignore_errors=True)


def _is_stale(path: Path, stale_seconds: int) -> bool:
    try:
        age = time.time() - path.stat().st_mtime
    except FileNotFoundError:
        return False
    return age > stale_seconds


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    with acquire_lock() as locked:
        if not locked:
            print(json.dumps({"status": "skipped", "reason": "locked"}, ensure_ascii=False))
            return 0
        kwargs = {
            "dry_run": args.dry_run,
            "page_size": max(1, args.page_size),
        }
        if args.state_path:
            kwargs["state_path"] = Path(args.state_path)
        summary = IntradayKuaixunMonitor(**kwargs).run_once(ignore_time=args.ignore_time)
        print(json.dumps(summary.__dict__, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
