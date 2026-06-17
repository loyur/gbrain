# -*- coding: utf-8 -*-
"""wiki_context stub (临时) — Finance Wiki 上下文读取模块。

【性质】临时 workaround，**不 commit**。reporter.py 写死了
`from .wiki_context import FinanceWikiContext, load_finance_wiki_context`，
但 `analysis/stock_report/wiki_context.py` 缺失（git 历史也没有）。
本 stub 让 main_analyze 能正常返回报告，wiki_context 节点输出
「本地 Wiki 未找到该股票」的提示文本（与 reporter._render_finance_wiki_context
的 no-content 分支一致）。

【字段对齐依据】reporter.py 实际用到的字段：
- context.has_content（line 843、line 1426）
- context.stock_page（line 853+）
- context.related_pages（line 867+）
- WikiPage.{title, path, updated, summary, key_info, source_anchors}

【后续】派朱雀出方案（MacClaw 集成、缓存、字段扩展），青龙补完真实实现后删除本 stub。

【用法】复制到 `analysis/stock_report/wiki_context.py` 即可（不 commit）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class WikiPage:
    """个股 Wiki 页 / 相关概念页的统一结构（与 reporter 实际用法对齐）。"""
    title: str = ""
    path: str = ""
    updated: str = ""
    summary: str = ""
    key_info: str = ""
    source_anchors: List[str] = field(default_factory=list)


@dataclass
class FinanceWikiContext:
    """T0 Finance Wiki 上下文（reporter 用的 dataclass）。"""
    has_content: bool = False
    stock_name: Optional[str] = None
    stock_page: Optional[WikiPage] = None
    related_pages: List[WikiPage] = field(default_factory=list)
    concept_summaries: List[str] = field(default_factory=list)
    historical_events: List[str] = field(default_factory=list)
    source_paths: List[str] = field(default_factory=list)


def load_finance_wiki_context(code: str, stock_name: Optional[str] = None) -> FinanceWikiContext:
    """本地 stub：返回 has_content=False 的空 context。

    真实实现应读 `MacClaw/finance/compiled/个股分析/<CODE>-<名称>.md` 和
    相关概念/复盘页，构建 FinanceWikiContext 并设置 has_content=True。
    """
    return FinanceWikiContext(has_content=False, stock_name=stock_name)
