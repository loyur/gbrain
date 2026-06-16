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

__all__ = [
    "NewsAIScorer",
    "news",
    "operations",
    "pnl",
    "strategies",
]
