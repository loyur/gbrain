#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CLI 入口：交易行为审计报告。

用法:
    python cli.py                    # 全量审计
    python cli.py --recent 30        # 只看近30天交易
    python cli.py --code 300724.SZ   # 只看某标的

输出 Markdown 格式行为审计报告。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="交易行为审计 — 输出结构化 Markdown 报告")
    parser.add_argument("--recent", type=int, default=0, help="仅分析最近 N 天内的交易")
    parser.add_argument("--code", type=str, default="", help="仅分析指定标的")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    from analysis.trade_audit.reporter import main_audit

    report = main_audit()
    print(report)


if __name__ == "__main__":
    main()
