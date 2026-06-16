"""sf.core.models — 基础 domain model（dataclass）。

提供全系统共用的 Stock / Quote / Holding / ScoreResult 等数据结构。
字段命名尽量对齐数据库列名，减少转换开销。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from typing import Any


# ---------------------------------------------------------------------------
# 股票基础信息
# ---------------------------------------------------------------------------
@dataclass
class Stock:
    """一只股票的基础元数据。"""

    ts_code: str  # e.g. "600519.SH"
    name: str = ""
    exchange: str = ""  # SH / SZ
    industry: str = ""
    list_date: str = ""  # YYYYMMDD or empty

    def __post_init__(self) -> None:
        if self.ts_code and not self.exchange:
            parts = self.ts_code.split(".")
            if len(parts) == 2:
                self.exchange = parts[1]


# ---------------------------------------------------------------------------
# 行情快照
# ---------------------------------------------------------------------------
@dataclass
class Quote:
    """某只股票在某时刻的行情快照。"""

    ts_code: str
    trade_date: str  # YYYYMMDD
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0
    volume: float = 0.0
    amount: float = 0.0
    pct_chg: float = 0.0


# ---------------------------------------------------------------------------
# 持仓
# ---------------------------------------------------------------------------
@dataclass
class Holding:
    """一条持仓记录。"""

    ts_code: str
    name: str = ""
    volume: int = 0
    cost_price: float = 0.0
    market_price: float = 0.0
    market_value: float = 0.0
    profit: float = 0.0
    profit_pct: float = 0.0
    pool_type: str = ""  # 持仓 / 推荐 / 备选

    @property
    def is_profitable(self) -> bool:
        return self.profit >= 0


# ---------------------------------------------------------------------------
# 评分结果
# ---------------------------------------------------------------------------
@dataclass
class ScoreResult:
    """通用评分结果。"""

    ts_code: str
    name: str = ""
    tech_score: float = 50.0
    news_score: float = 50.0
    data_score: float = 50.0
    fund_score: float = 50.0
    market_sentiment: float = 50.0
    trending_score: float = 50.0
    total_score: float = 50.0
    rank: int = 0
    error: str | None = None
    scored_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# 爬虫结果
# ---------------------------------------------------------------------------
@dataclass
class NewsItem:
    """一条标准化的新闻/消息项。"""

    msg_id: str
    title: str
    content: str = ""
    pub_date: datetime | None = None
    source: str = ""
    category: str = ""
    author: str = ""
    url: str = ""
    stock_codes: list[str] = field(default_factory=list)
    title_hash: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CrawlerResult:
    """爬虫执行结果的容器。"""

    status: str  # success / error / partial
    items_crawled: int = 0
    items: list[NewsItem] = field(default_factory=list)
    error: str | None = None
    source_name: str = ""
    duration_sec: float = 0.0
    # P1: PDF / content quality metrics (eastmoney_report_crawler)
    pdf_failed_count: int = 0
    short_content_count: int = 0


# ---------------------------------------------------------------------------
# 通用分页结果
# ---------------------------------------------------------------------------
@dataclass
class PageResult:
    """分页查询的通用包装。"""

    items: list[Any] = field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20

    @property
    def has_next(self) -> bool:
        return self.page * self.page_size < self.total


__all__ = [
    "Stock",
    "Quote",
    "Holding",
    "ScoreResult",
    "NewsItem",
    "CrawlerResult",
    "PageResult",
]
