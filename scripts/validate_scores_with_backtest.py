#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""评分回望验证脚本。

用法：
    skills/SupremeFormless/venv/bin/python scripts/validate_scores_with_backtest.py --score four_dimension
    skills/SupremeFormless/venv/bin/python scripts/validate_scores_with_backtest.py --score trending
    skills/SupremeFormless/venv/bin/python scripts/validate_scores_with_backtest.py --score pnl
    skills/SupremeFormless/venv/bin/python scripts/validate_scores_with_backtest.py --all
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

Validator = Callable[[], dict[str, Any]]
SCORE_TYPES = ("four_dimension", "trending", "pnl")


def _load_validator(name: str) -> Validator:
    """按需加载验证函数，避免未选模块的重依赖影响单项验证。"""
    if name == "four_dimension":
        from skills.SupremeFormless.scoring.four_dimension.batch_scoring import (
            validate_with_backtest,
        )
    elif name == "trending":
        from skills.SupremeFormless.scoring.trending.trending_score import (
            validate_with_backtest,
        )
    elif name == "pnl":
        from skills.SupremeFormless.scoring.pnl.pnl_score import validate_with_backtest
    else:
        raise ValueError(f"未知评分体系: {name}")
    return validate_with_backtest


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="评分模块 → 回望模块验证入口")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--score",
        choices=SCORE_TYPES,
        help="指定单个评分体系：four_dimension / trending / pnl",
    )
    group.add_argument("--all", action="store_true", help="验证全部评分体系")
    return parser


def main(argv: list[str] | None = None) -> int:
    """执行评分回望验证并输出 JSON 结果。"""
    args = _build_parser().parse_args(argv)
    targets = list(SCORE_TYPES) if args.all else [args.score]
    results: dict[str, Any] = {}
    exit_code = 0

    for target in targets:
        try:
            # 单个验证内部只读数据库，不写入评分表或回望模块。
            results[target] = _load_validator(target)()
        except Exception as exc:  # noqa: BLE001 - CLI 需要保留每个评分体系的失败原因
            exit_code = 1
            results[target] = {
                "score": target,
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
            }

    print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
