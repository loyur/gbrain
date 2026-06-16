"""Weighted ensemble sentiment scorer."""

from __future__ import annotations

from dataclasses import dataclass, field

from skills.SupremeFormless.sentiment.scorers.base import BaseScorer, ScoreResult


@dataclass(frozen=True)
class EnsembleScoreResult(ScoreResult):
    model_scores: dict[str, ScoreResult] = field(default_factory=dict)
    model_versions: dict[str, str] = field(default_factory=dict)
    disagreement: float = 0.0
    is_observation: bool = False


class EnsembleScorer(BaseScorer):
    """Aggregate multiple scorers into one weighted sentiment result."""

    model_name = "ensemble"

    def __init__(
        self,
        scorers: list[tuple[BaseScorer, float]],
        *,
        model_version: str = "ensemble-v1",
        positive_threshold: float = 0.15,
        negative_threshold: float = -0.15,
        low_confidence_threshold: float = 0.35,
        high_disagreement_threshold: float = 0.75,
    ) -> None:
        if not scorers:
            raise ValueError("EnsembleScorer requires at least one scorer")
        total_weight = sum(max(0.0, float(weight)) for _, weight in scorers)
        if total_weight <= 0:
            raise ValueError("EnsembleScorer weights must sum to a positive value")

        self.scorers = [(scorer, max(0.0, float(weight)) / total_weight) for scorer, weight in scorers]
        self.model_version = model_version
        self.positive_threshold = positive_threshold
        self.negative_threshold = negative_threshold
        self.low_confidence_threshold = low_confidence_threshold
        self.high_disagreement_threshold = high_disagreement_threshold

    def score(self, texts: list[str]) -> list[EnsembleScoreResult]:
        per_model: list[tuple[BaseScorer, float, list[ScoreResult]]] = []
        for scorer, weight in self.scorers:
            results = scorer.score(texts)
            if len(results) != len(texts):
                raise ValueError(
                    f"{scorer.model_name} returned {len(results)} scores for {len(texts)} texts"
                )
            per_model.append((scorer, weight, results))

        ensemble_results: list[EnsembleScoreResult] = []
        for index in range(len(texts)):
            weighted_score = 0.0
            weighted_confidence = 0.0
            model_scores: dict[str, ScoreResult] = {}
            model_versions: dict[str, str] = {}
            confident_scores: list[float] = []

            for scorer, weight, results in per_model:
                result = results[index]
                weighted_score += result.score * weight
                weighted_confidence += result.confidence * weight
                model_scores[scorer.model_name] = result
                model_versions[scorer.model_name] = result.model_version
                if result.confidence > 0:
                    confident_scores.append(result.score)

            disagreement = self._disagreement(confident_scores)
            label = self._label(weighted_score)
            is_observation = (
                weighted_confidence < self.low_confidence_threshold
                or disagreement >= self.high_disagreement_threshold
            )
            if is_observation:
                label = "neutral"

            ensemble_results.append(
                EnsembleScoreResult(
                    score=round(weighted_score, 4),
                    label=label,
                    confidence=round(weighted_confidence, 3),
                    model_name=self.model_name,
                    model_version=self.model_version,
                    model_scores=model_scores,
                    model_versions=model_versions,
                    disagreement=round(disagreement, 4),
                    is_observation=is_observation,
                )
            )

        return ensemble_results

    def _label(self, score: float) -> str:
        if score >= self.positive_threshold:
            return "positive"
        if score <= self.negative_threshold:
            return "negative"
        return "neutral"

    @staticmethod
    def _disagreement(scores: list[float]) -> float:
        if len(scores) <= 1:
            return 0.0
        return max(scores) - min(scores)
