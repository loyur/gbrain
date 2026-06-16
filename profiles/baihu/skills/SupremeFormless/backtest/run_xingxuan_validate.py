#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行星选推荐 T+10 效果评估。"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[2]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from skills.SupremeFormless.backtest.strategies.xingxuan_validate import (
    DEFAULT_REPORT_DIR,
    XingxuanValidateError,
    XingxuanValidateStrategy,
)

REPORT_OUTPUT_DIR = Path(__file__).resolve().parent / "reports"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="星选推荐 T+10 效果评估")
    parser.add_argument(
        "--days",
        type=int,
        default=5,
        help="读取最近 N 天的星选推荐报告，默认 5",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只输出评估结果，不写入 Markdown 报告文件",
    )
    return parser.parse_args()


def save_report(content: str) -> Path:
    REPORT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_OUTPUT_DIR / f"xingxuan_validate_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    path.write_text(content, encoding="utf-8")
    return path


def main() -> int:
    args = parse_args()
    strategy = XingxuanValidateStrategy(reports_dir=DEFAULT_REPORT_DIR)
    report_paths = strategy.list_report_paths(days=args.days)

    if not report_paths:
        print(f"未找到星选报告，目录: {DEFAULT_REPORT_DIR}")
        return 0

    summary = strategy.evaluate(report_paths=report_paths)
    report = strategy.render_markdown(summary)
    print(report)

    if args.dry_run:
        print("[dry-run] 未写入评估报告文件")
        return 0

    saved_path = save_report(report)
    print(f"评估报告已保存: {saved_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except XingxuanValidateError as exc:
        print(f"执行失败: {exc}", file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("执行中断", file=sys.stderr)
        raise SystemExit(130)
