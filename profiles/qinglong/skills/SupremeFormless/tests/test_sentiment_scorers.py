from __future__ import annotations

import json

from skills.SupremeFormless.sentiment.scorers import (
    EnsembleScorer,
    LLMScorer,
    RuleScorer,
    ScoreResult,
)
from skills.SupremeFormless.sentiment.scorers.base import BaseScorer
import skills.SupremeFormless.sentiment.scorers.llm_scorer as llm_scorer
from skills.SupremeFormless.sentiment import xueqiu_sentiment as xueqiu


def test_rule_scorer_matches_keyword_direction():
    scorer = RuleScorer(vader_fn=lambda text: None)

    results = scorer.score(["突破新高 看好", "利空 暴跌 快跑", "今天讨论很多"])

    assert [result.label for result in results] == ["positive", "negative", "neutral"]
    assert [result.score for result in results] == [1.0, -1.0, 0.0]
    assert results[0].model_name == "keyword_rule"


def test_llm_scorer_batches_at_twenty_and_parses_json(monkeypatch):
    calls: list[str] = []
    sleeps: list[float] = []

    def fake_call_llm(prompt, **kwargs):
        calls.append(prompt)
        payload = json.loads(prompt.split("文本：", 1)[1])
        return {
            "ok": True,
            "model": "fake/model-v1",
            "content": json.dumps({
                "items": [
                    {
                        "index": item["index"],
                        "score": 0.8,
                        "label": "positive",
                        "confidence": 0.9,
                    }
                    for item in payload
                ]
            }),
        }

    monkeypatch.setattr(llm_scorer, "call_llm", fake_call_llm)
    monkeypatch.setattr(llm_scorer.time, "sleep", lambda seconds: sleeps.append(seconds))
    scorer = LLMScorer(model="fake/model-v1", batch_size=20)

    results = scorer.score([f"text {idx}" for idx in range(21)])

    assert len(calls) == 2
    assert sleeps == [llm_scorer.BATCH_DELAY_SECONDS]
    assert len(results) == 21
    assert all(result.label == "positive" for result in results)
    assert all(result.model_version == "fake/model-v1" for result in results)


def test_llm_scorer_returns_neutral_when_call_llm_fails(monkeypatch):
    monkeypatch.setattr(
        llm_scorer,
        "call_llm",
        lambda *_args, **_kwargs: {"ok": False, "model": "fake/model-error", "content": ""},
    )
    scorer = LLMScorer(model="fake/model-error", batch_size=20)

    results = scorer.score(["样本1", "样本2"])

    assert len(results) == 2
    assert all(result.label == "neutral" for result in results)
    assert all(result.score == 0.0 for result in results)
    assert all(result.confidence == 0.0 for result in results)
    assert all(result.model_version == "fake/model-error" for result in results)


def test_llm_scorer_returns_neutral_when_response_count_mismatches(monkeypatch):
    monkeypatch.setattr(
        llm_scorer,
        "call_llm",
        lambda *_args, **_kwargs: {
            "ok": True,
            "model": "fake/model-v1",
            "content": json.dumps({"items": [{"index": 0, "score": 0.8, "label": "positive", "confidence": 0.9}]}),
        },
    )
    scorer = LLMScorer(model="fake/model-v1", batch_size=20)

    results = scorer.score(["样本1", "样本2"])

    assert len(results) == 2
    assert all(result.label == "neutral" for result in results)
    assert all(result.model_version == "fake/model-v1" for result in results)


class StaticScorer(BaseScorer):
    def __init__(self, model_name: str, result: ScoreResult) -> None:
        self.model_name = model_name
        self.model_version = result.model_version
        self._result = result

    def score(self, texts: list[str]) -> list[ScoreResult]:
        return [self._result for _ in texts]


def test_ensemble_weights_scores_and_marks_disagreement_as_observation():
    rule = StaticScorer(
        "rule",
        ScoreResult(1.0, "positive", 0.9, "rule", "rule-v1"),
    )
    llm = StaticScorer(
        "llm",
        ScoreResult(-1.0, "negative", 0.9, "llm", "llm-v1"),
    )
    scorer = EnsembleScorer([(rule, 0.7), (llm, 0.3)], high_disagreement_threshold=1.5)

    [result] = scorer.score(["分歧样本"])

    assert result.score == 0.4
    assert result.label == "neutral"
    assert result.is_observation is True
    assert result.disagreement == 2.0
    assert result.model_versions == {"rule": "rule-v1", "llm": "llm-v1"}


def test_single_scorer_ensemble_preserves_score_without_disagreement():
    rule = StaticScorer(
        "rule",
        ScoreResult(0.8, "positive", 0.9, "rule", "rule-v1"),
    )
    scorer = EnsembleScorer([(rule, 1.0)])

    [result] = scorer.score(["单模型样本"])

    assert result.score == 0.8
    assert result.label == "positive"
    assert result.confidence == 0.9
    assert result.disagreement == 0.0
    assert result.is_observation is False
    assert result.model_versions == {"rule": "rule-v1"}


def test_xueqiu_analyze_sentiment_can_use_injected_ensemble():
    rule = StaticScorer(
        "rule",
        ScoreResult(1.0, "positive", 0.8, "rule", "rule-v1"),
    )
    llm = StaticScorer(
        "llm",
        ScoreResult(0.0, "neutral", 0.0, "llm", "llm-unavailable"),
    )
    scorer = EnsembleScorer([(rule, 0.7), (llm, 0.3)])

    result = xueqiu.analyze_sentiment(
        "SZ000001",
        "平安银行",
        [xueqiu.FeedItem(user="u", content="平安银行 看好突破", time_str="刚刚")],
        scorer=scorer,
    )

    assert result.bullish == 1
    assert result.bearish == 0
    assert result.score == 100.0
    assert result.label == "strongly_bullish"
    assert result.confidence == 0.56
    assert result.model_scores["summary"]["rule"]["positive"] == 1
    assert "llm=llm-unavailable" in result.model_version


def test_xueqiu_sentiment_llm_env_defaults_to_disabled():
    assert xueqiu._env_flag("XUEQIU_SENTIMENT_ENABLE_LLM", False) is False
