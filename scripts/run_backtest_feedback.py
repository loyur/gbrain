#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闭环回望统一运行脚本。

用法：
    skills/SupremeFormless/venv/bin/python scripts/run_backtest_feedback.py --all
    skills/SupremeFormless/venv/bin/python scripts/run_backtest_feedback.py --module qmt_buy
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.backtest.feedback_loop import (  # noqa: E402
    MODULE_VALIDATORS,
    get_optimization_report,
    run_full_feedback,
)

MODULE_ALIASES = {
    "qmt_buy": "qmt_buy",
    "qmt_stop": "qmt_stop",
    "qmt_capital": "qmt_capital",
    "scoring_four": "scoring_four",
    "four_dimension": "scoring_four",
    "scoring_trending": "scoring_trending",
    "trending": "scoring_trending",
    "scoring_pnl": "scoring_pnl",
    "pnl": "scoring_pnl",
    "pool_rules": "pool_rules",
    "pattern": "pattern",
}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="评分→回望→反馈→优化闭环入口")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="运行全部模块回望")
    group.add_argument("--module", choices=sorted(MODULE_ALIASES), help="运行单模块回望")
    parser.add_argument("--json", action="store_true", help="输出 JSON；默认输出 Markdown 报告")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    targets = None if args.all else [MODULE_ALIASES[args.module]]
    results = run_full_feedback(targets)
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    else:
        print(get_optimization_report(results))
    # 脚本本身运行成功即返回 0；单模块数据/依赖异常已在报告中结构化展示。
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
