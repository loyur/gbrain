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

try:
    from skills.SupremeFormless import qmt as qmt
    from skills.SupremeFormless.qmt import QMTTrader, sync_qmt_cash, sync_qmt_positions
except ModuleNotFoundError:
    try:
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from skills.SupremeFormless import qmt as qmt
        from skills.SupremeFormless.qmt import QMTTrader, sync_qmt_cash, sync_qmt_positions
    except ModuleNotFoundError:
        qmt = None  # type: ignore[assignment]
        QMTTrader = None  # type: ignore[assignment]
        sync_qmt_positions = None  # type: ignore[assignment]
        sync_qmt_cash = None  # type: ignore[assignment]

__all__ = [
    "qmt",
    "NewsAIScorer",
    "news",
    "operations",
    "pnl",
    "strategies",
    "QMTTrader",
    "sync_qmt_positions",
    "sync_qmt_cash",
]
