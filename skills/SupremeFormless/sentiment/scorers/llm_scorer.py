"""LLM-backed sentiment scorer."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from skills.SupremeFormless.core.llm.caller import call_llm
from skills.SupremeFormless.sentiment.scorers.base import BaseScorer, ScoreResult

_SYSTEM_PROMPT = (
    "你是A股社交媒体情绪评分器。只判断文本对对应股票的短线情绪。"
    "输出JSON数组，不要输出解释。label只能是positive、negative、neutral；"
    "score范围-1到1；confidence范围0到1。"
)
BATCH_DELAY_SECONDS = 1.0


def _neutral_result(model_name: str, model_version: str) -> ScoreResult:
    return ScoreResult(
        score=0.0,
        label="neutral",
        confidence=0.0,
        model_name=model_name,
        model_version=model_version,
    )


class LLMScorer(BaseScorer):
    """Score text batches through the shared SupremeFormless LLM caller."""

    model_name = "llm"

    def __init__(self, *, model: str | None = None, batch_size: int = 20) -> None:
        self.model = model
        self.batch_size = max(1, min(int(batch_size), 20))
        self.model_version = model or "default"

    def score(self, texts: list[str]) -> list[ScoreResult]:
        results: list[ScoreResult] = []
        for start in range(0, len(texts), self.batch_size):
            if start > 0:
                time.sleep(BATCH_DELAY_SECONDS)
            chunk = texts[start:start + self.batch_size]
            results.extend(self._score_chunk(chunk))
        return results

    def _score_chunk(self, texts: list[str]) -> list[ScoreResult]:
        if not texts:
            return []

        prompt = self._build_prompt(texts)
        response = call_llm(
            prompt,
            system_prompt=_SYSTEM_PROMPT,
            max_tokens=1600,
            temperature=0.0,
            model=self.model,
            response_format={"type": "json_object"},
        )
        if not response.get("ok"):
            return [_neutral_result(self.model_name, self._response_model(response)) for _ in texts]

        parsed = self._parse_response(str(response.get("content") or ""))
        model_version = self._response_model(response)
        if len(parsed) != len(texts):
            return [_neutral_result(self.model_name, model_version) for _ in texts]

        return [self._coerce_result(item, model_version) for item in parsed]

    def _response_model(self, response: dict[str, Any]) -> str:
        return str(response.get("model") or self.model_version)

    def _build_prompt(self, texts: list[str]) -> str:
        payload = [{"index": idx, "text": text[:500]} for idx, text in enumerate(texts)]
        return (
            "请逐条给出情绪评分，返回格式："
            '{"items":[{"index":0,"score":0.0,"label":"neutral","confidence":0.0}]}。'
            f"\n文本：{json.dumps(payload, ensure_ascii=False)}"
        )

    def _parse_response(self, content: str) -> list[dict[str, Any]]:
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", content, flags=re.S)
            if not match:
                return []
            try:
                payload = json.loads(match.group(0))
            except json.JSONDecodeError:
                return []

        if isinstance(payload, dict):
            items = payload.get("items", [])
        else:
            items = payload
        return items if isinstance(items, list) else []

    def _coerce_result(self, item: dict[str, Any], model_version: str) -> ScoreResult:
        raw_score = item.get("score", 0.0)
        raw_confidence = item.get("confidence", 0.0)
        try:
            score = max(-1.0, min(1.0, float(raw_score)))
        except (TypeError, ValueError):
            score = 0.0
        try:
            confidence = max(0.0, min(1.0, float(raw_confidence)))
        except (TypeError, ValueError):
            confidence = 0.0

        label = str(item.get("label") or "").strip().lower()
        if label not in {"positive", "negative", "neutral"}:
            if score >= 0.15:
                label = "positive"
            elif score <= -0.15:
                label = "negative"
            else:
                label = "neutral"

        return ScoreResult(
            score=round(score, 4),
            label=label,  # type: ignore[arg-type]
            confidence=round(confidence, 3),
            model_name=self.model_name,
            model_version=model_version,
        )
