"""股票分析流水线：3 部分析（行业概念 → 基本面 → 技术面）。"""

from typing import Optional, List
from datetime import datetime

from .models import StockReport, PartResult


def run(code: str) -> StockReport:
    """执行完整 3 部分析，返回 StockReport。"""
    raise NotImplementedError("TODO")


def run_and_render(code: str, output_format: str = "markdown") -> str:
    """执行并渲染为 Markdown 或 HTML。"""
    raise NotImplementedError("TODO")
