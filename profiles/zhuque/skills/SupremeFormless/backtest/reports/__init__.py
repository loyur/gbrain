# -*- coding: utf-8 -*-
"""报告格式实现。"""

from .json_report import generate_json_report
from .markdown_report import generate_markdown_report

__all__ = ["generate_json_report", "generate_markdown_report"]
