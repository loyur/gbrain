# -*- coding: utf-8 -*-
"""Shadow Account data models used by trade_audit modules."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ShadowRule:
    """One distilled trading profile rule."""

    rule_id: str
    human_text: str
    entry_condition: dict[str, Any]
    exit_condition: dict[str, Any]
    holding_days_range: tuple[int, int]
    support_count: int
    coverage_rate: float
    weight: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ShadowProfile:
    """Shadow Account profile extracted from FIFO roundtrips."""

    shadow_id: str
    created_at: str
    profitable_roundtrips: int
    total_roundtrips: int
    date_range: tuple[str, str]
    rules: tuple[ShadowRule, ...]
    preferred_markets: tuple[str, ...]
    typical_holding_days: tuple[float, float]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AttributionBreakdown:
    """Delta-PnL decomposition components."""

    missed_signals_pnl: float
    noise_trades_pnl: float
    early_exit_pnl: float
    late_exit_pnl: float
    overtrading_pnl: float


@dataclass(frozen=True)
class ShadowBacktestResult:
    """Result contract for shadow profile replay backtest."""

    metrics: dict[str, float]
    equity_curves: dict[str, list[tuple[str, float]]]
    attribution: AttributionBreakdown
    delta_pnl: float
