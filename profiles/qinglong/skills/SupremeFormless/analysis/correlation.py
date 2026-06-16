from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class CorrelationTopic:
    """A topic correlated with a set of stocks."""

    topic: str
    stocks: list[str]
    strength: float
    source: str


@dataclass
class EmergingPattern:
    """Detected emerging pattern across signals."""

    pattern_type: str
    description: str
    stocks: list[str]
    confidence: float


@dataclass
class MomentumSignal:
    """Momentum signal inferred for a stock."""

    ts_code: str
    name: str
    signal_type: str
    strength: float
    timeframe: str


@dataclass
class CrossSourceCorrelation:
    """Correlation observed between two sources."""

    source_a: str
    source_b: str
    correlation_score: float
    topics: list[str]


@dataclass
class PredictiveSignal:
    """Forward-looking signal discovered from correlations."""

    signal_type: str
    description: str
    confidence: float
    related_stocks: list[str]


@dataclass
class CorrelationResults:
    """Container for all correlation analysis outputs."""

    topics: list[CorrelationTopic]
    patterns: list[EmergingPattern]
    momentum_signals: list[MomentumSignal]
    cross_correlations: list[CrossSourceCorrelation]
    predictive_signals: list[PredictiveSignal]


def _collect_stock_codes(holdings: list[dict]) -> list[str]:
    codes: list[str] = []
    for item in holdings or []:
        code = str((item or {}).get('ts_code') or '').strip()
        if code and code not in codes:
            codes.append(code)
    return codes


def analyze_correlations(
    holdings: list[dict],
    news_items: list[dict],
    scores: dict[str, dict],
) -> CorrelationResults:
    """Analyze correlations between holdings, news, and market signals."""
    holding_codes = _collect_stock_codes(holdings)
    if not holding_codes:
        return CorrelationResults([], [], [], [], [])

    news_items = news_items or []
    scores = scores or {}

    topics: list[CorrelationTopic] = []
    patterns: list[EmergingPattern] = []
    momentum_signals: list[MomentumSignal] = []
    cross_correlations: list[CrossSourceCorrelation] = []
    predictive_signals: list[PredictiveSignal] = []

    by_source: dict[str, int] = {}
    mentions_by_code: dict[str, int] = {code: 0 for code in holding_codes}

    for news in news_items:
        source = str((news or {}).get('source') or 'unknown').strip() or 'unknown'
        by_source[source] = by_source.get(source, 0) + 1

        matched_codes = (news or {}).get('matched_codes')
        if isinstance(matched_codes, list):
            codes = [str(code) for code in matched_codes if str(code)]
        else:
            codes = []
        for code in codes:
            if code in mentions_by_code:
                mentions_by_code[code] += 1

    for source, count in sorted(by_source.items(), key=lambda item: item[1], reverse=True):
        related = [code for code, c in mentions_by_code.items() if c > 0]
        strength = min(1.0, count / max(len(news_items), 1))
        topics.append(
            CorrelationTopic(
                topic=f'{source}_news_flow',
                stocks=related[:10],
                strength=round(strength, 3),
                source=source,
            )
        )

    hot_codes = [code for code, count in mentions_by_code.items() if count >= 2]
    if hot_codes:
        patterns.append(
            EmergingPattern(
                pattern_type='news_cluster',
                description=f'{len(hot_codes)} 只股票在新闻中连续出现',
                stocks=hot_codes,
                confidence=round(min(1.0, len(hot_codes) / max(len(holding_codes), 1)), 3),
            )
        )

    for code in holding_codes:
        score = scores.get(code) or {}
        total_score = float(score.get('total_score') or 0.0)
        name = str(score.get('name') or code)

        if total_score >= 70:
            momentum_signals.append(MomentumSignal(code, name, 'bullish', min(1.0, total_score / 100.0), 'short'))
        elif total_score <= 45:
            momentum_signals.append(MomentumSignal(code, name, 'bearish', min(1.0, (100.0 - total_score) / 100.0), 'short'))

    sources = sorted(by_source.keys())
    if len(sources) >= 2:
        for idx, source_a in enumerate(sources):
            for source_b in sources[idx + 1 :]:
                score_val = min(by_source[source_a], by_source[source_b]) / max(by_source[source_a], by_source[source_b], 1)
                cross_correlations.append(
                    CrossSourceCorrelation(
                        source_a=source_a,
                        source_b=source_b,
                        correlation_score=round(float(score_val), 3),
                        topics=[topic.topic for topic in topics[:3]],
                    )
                )

    if momentum_signals and hot_codes:
        avg_strength = sum(signal.strength for signal in momentum_signals) / max(len(momentum_signals), 1)
        predictive_signals.append(
            PredictiveSignal(
                signal_type='combined_news_momentum',
                description='新闻密集度与评分动量同向，短期波动概率上升',
                confidence=round(float(avg_strength), 3),
                related_stocks=hot_codes[:10],
            )
        )

    return CorrelationResults(
        topics=topics,
        patterns=patterns,
        momentum_signals=momentum_signals,
        cross_correlations=cross_correlations,
        predictive_signals=predictive_signals,
    )
