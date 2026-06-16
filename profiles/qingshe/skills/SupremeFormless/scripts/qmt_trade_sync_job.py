#!/usr/bin/env python3
"""QMT 成交记录独立同步 cron 入口（QMT 实盘已下线 → 模拟盘模式）。"""

from __future__ import annotations

import sys


def main() -> int:
    print("QMT 实盘已下线（2026-05-21），SSH 成交记录同步不可用。当前仅支持模拟盘模式。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
