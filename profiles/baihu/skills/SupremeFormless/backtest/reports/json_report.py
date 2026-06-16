# -*- coding: utf-8 -*-
"""JSON 报告生成器。"""

from __future__ import annotations

import json

from ..core.backtest_engine import BacktestResult


def generate_json_report(result: BacktestResult) -> str:
    """生成 JSON 报告。"""
    payload = result.to_dict()
    payload["conclusion"] = (
        "positive" if result.total_return > 0 and result.max_drawdown > -0.15 else "needs_review"
    )
    return json.dumps(payload, ensure_ascii=False, indent=2)
