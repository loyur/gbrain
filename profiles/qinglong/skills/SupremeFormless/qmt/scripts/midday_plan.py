#!/usr/bin/env python3
"""
午盘复盘任务（QMT 实盘已下线 → 模拟盘模式）。

QMT SSH/xtquant 实盘连接已移除（2026-05-21），午盘复盘数据改为从
本地 DB（sf.live_trading_pool / sf.trade_records）读取与计算。
"""

from __future__ import annotations

import sys


def main() -> int:
    print("QMT 实盘已下线（2026-05-21），午盘 SSH 复盘不可用。当前仅支持模拟盘模式。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
