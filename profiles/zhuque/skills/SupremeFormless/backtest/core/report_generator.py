# -*- coding: utf-8 -*-
"""报告输出统一入口。"""

from __future__ import annotations

from typing import Callable

from ..reports.json_report import generate_json_report
from ..reports.markdown_report import generate_markdown_report
from .backtest_engine import BacktestResult


class ReportGenerator:
    """回测报告分发器。"""

    def __init__(self) -> None:
        self._renderers: dict[str, Callable[[BacktestResult], str]] = {
            "markdown": generate_markdown_report,
            "md": generate_markdown_report,
            "json": generate_json_report,
        }

    def generate(self, result: BacktestResult, report_type: str = "markdown") -> str:
        renderer = self._renderers.get(report_type.lower())
        if renderer is None:
            raise ValueError(f"unsupported report type: {report_type}")
        return renderer(result)
