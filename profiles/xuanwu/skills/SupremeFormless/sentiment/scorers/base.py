"""Base contracts for sentiment scorers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

SentimentLabel = Literal["positive", "negative", "neutral"]


@dataclass(frozen=True)
class ScoreResult:
    """Single-text sentiment score normalized to -1.0..1.0."""

    score: float
    label: SentimentLabel
    confidence: float
    model_name: str
    model_version: str


class BaseScorer(ABC):
    """Abstract sentiment scorer interface."""

    model_name: str
    model_version: str

    @abstractmethod
    def score(self, texts: list[str]) -> list[ScoreResult]:
        """Score each text and return one result per input text."""
