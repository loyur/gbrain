#!/usr/bin/env python3
"""
盘中检查脚本（QMT 实盘已下线 → 模拟盘模式）。

QMT SSH/xtquant 实盘连接已移除（2026-05-21）。
"""

from __future__ import annotations

import sys


def main() -> int:
    print("QMT 实盘已下线（2026-05-21），盘中 SSH 检查不可用。当前仅支持模拟盘模式。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
