# -*- coding: utf-8 -*-
"""
stock_report — 个股投资研究报告生成模块。

四层架构：Data Layer → Signal Layer → Decision Layer → Report Layer。
对标 vibe-trading report-generate 专业投研报告标准。

用法：
    from analysis.stock_report.reporter import main_analyze
    report = main_analyze("300724.SZ")
"""

from __future__ import annotations

from .reporter import main_analyze
from . import technical_engine
from . import candlestick
from . import fundamental_quality
from . import valuation
from . import indicators
from . import fetcher

__all__ = [
    "main_analyze",
    "technical_engine",
    "candlestick",
    "fundamental_quality",
    "valuation",
    "indicators",
    "fetcher",
]
