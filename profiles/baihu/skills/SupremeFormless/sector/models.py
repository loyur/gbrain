"""Data models for sector and theme analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class SectorIdentity:
    """Stable identity for an EastMoney industry/concept/region sector."""

    code: str
    name: str
    content_type: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "content_type": self.content_type,
        }


@dataclass(frozen=True)
class SectorDailySnapshot:
    """One day of sector market and money-flow observations."""

    trade_date: str
    close: float | None = None
    pct_change: float | None = None
    net_amount: float | None = None
    net_amount_rate: float | None = None
    buy_elg_amount: float | None = None
    buy_elg_amount_rate: float | None = None
    buy_lg_amount: float | None = None
    buy_lg_amount_rate: float | None = None
    buy_md_amount: float | None = None
    buy_sm_amount: float | None = None


@dataclass(frozen=True)
class SectorDataset:
    """Input bundle consumed by the analyzer."""

    identity: SectorIdentity
    trade_date: str
    daily: list[SectorDailySnapshot]
    topic: dict[str, float] = field(default_factory=dict)


@dataclass
class SectorScore:
    """Weighted sector score. It is advisory and must not drive trading directly."""

    identity: SectorIdentity
    trade_date: str
    technical_score: float
    moneyflow_score: float
    topic_score: float
    total_score: float
    moneyflow_normal: bool
    technical_breakdown: bool
    consecutive_inflow_days: int
    consecutive_outflow_days: int
    flags: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": self.identity.to_dict(),
            "trade_date": self.trade_date,
            "technical_score": round(self.technical_score, 2),
            "moneyflow_score": round(self.moneyflow_score, 2),
            "topic_score": round(self.topic_score, 2),
            "total_score": round(self.total_score, 2),
            "moneyflow_normal": self.moneyflow_normal,
            "technical_breakdown": self.technical_breakdown,
            "consecutive_inflow_days": self.consecutive_inflow_days,
            "consecutive_outflow_days": self.consecutive_outflow_days,
            "flags": list(self.flags),
            "metrics": self.metrics,
        }


@dataclass
class SectorRecommendation:
    """Daily recommended and avoided sector lists."""

    trade_date: str
    top: list[SectorScore]
    avoid: list[SectorScore]
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    disclaimer: str = "板块题材评分仅作辅助决策，不自动触发交易。"

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "generated_at": self.generated_at,
            "disclaimer": self.disclaimer,
            "top": [item.to_dict() for item in self.top],
            "avoid": [item.to_dict() for item in self.avoid],
        }
