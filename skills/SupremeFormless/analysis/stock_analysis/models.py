from dataclasses import dataclass, field
from typing import List, Optional
from datetime import datetime


@dataclass
class PartResult:
    """单个分析段落的结果。"""
    phase: str            # "industry_concept" | "fundamental" | "technical"
    title: str            # 段落标题，如 "## 行业概念分析"
    markdown: str         # 该段 Markdown 内容
    meta: dict = field(default_factory=dict)  # 额外元信息


@dataclass
class StockReport:
    """完整股票分析报告。"""
    code: str
    created_at: str
    parts: List[PartResult]
