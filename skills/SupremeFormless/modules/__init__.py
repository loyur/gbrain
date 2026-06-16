"""SupremeFormless modular package exports."""

from __future__ import annotations

try:
    from . import news
    from .news import NewsAIScorer
except ModuleNotFoundError:
    news = None  # type: ignore[assignment]
    NewsAIScorer = None  # type: ignore[assignment]

try:
    from . import operations
except ModuleNotFoundError:
    operations = None  # type: ignore[assignment]

try:
    from . import pnl
except ModuleNotFoundError:
    pnl = None  # type: ignore[assignment]

try:
    from . import strategies
except ModuleNotFoundError:
    strategies = None  # type: ignore[assignment]

# 模拟盘(qmt)模块已退役（2026-06-16），见 references/sim-trading-retired
qmt = None  # type: ignore[assignment]
QMTTrader = None  # type: ignore[assignment]
sync_qmt_positions = None  # type: ignore[assignment]
sync_qmt_cash = None  # type: ignore[assignment]

__all__ = [
    "NewsAIScorer",
    "news",
    "operations",
    "pnl",
    "strategies",
]
