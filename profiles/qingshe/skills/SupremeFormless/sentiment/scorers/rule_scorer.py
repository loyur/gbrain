"""Keyword/VADER sentiment scorer used by Xueqiu social sentiment."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from skills.SupremeFormless.sentiment.scorers.base import BaseScorer, ScoreResult

BULLISH_WORDS = {
    "涨", "突破", "新高", "买入", "看好", "利好", "增长", "机会",
    "底部", "反弹", "起飞", "爆发", "重仓", "加仓", "建仓", "低吸",
    "拉升", "走强", "翻倍", "龙头", "吃肉", "价值", "低估", "反转",
    "启动", "向上", "加速", "介入", "进场", "抄底", "稳", "翻红",
    "主升", "放量", "涨停", "逼空", "大阳", "牛", "起飞了",
    "翻番", "起飞吧", "上攻", "稳了",
}

BEARISH_WORDS = {
    "跌", "套", "亏", "割肉", "止损", "暴雷", "利空", "风险",
    "远离", "出货", "跑路", "崩", "垃圾", "骗炮", "杀猪", "踩踏",
    "腰斩", "退市", "烂", "差", "完蛋", "废了", "凉凉", "阴跌",
    "下杀", "走弱", "恶庄", "坑人", "跑", "韭菜", "接盘", "站岗",
    "回撤", "被套", "跳水", "闷杀", "暴跌", "大阴", "绿",
    "跌停", "砸盘", "打压",
}

STRONG_BULLISH_PREFIX = {"强烈看好", "翻倍股", "十倍股", "必须买", "闭眼入", "无脑干"}
STRONG_BEARISH_PREFIX = {"必须卖", "快跑", "千万别碰", "坑死", "黑名单", "远离远离"}
VADER_POSITIVE_THRESHOLD = 0.2
VADER_NEGATIVE_THRESHOLD = -0.2

_VADER_ANALYZER: Any | None = None
_VADER_IMPORT_FAILED = False


def vader_compound(text: str) -> float | None:
    """Return optional VADER compound score when vaderSentiment is installed."""
    global _VADER_ANALYZER, _VADER_IMPORT_FAILED
    if _VADER_IMPORT_FAILED:
        return None
    if _VADER_ANALYZER is None:
        try:
            from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
        except Exception:
            _VADER_IMPORT_FAILED = True
            return None
        _VADER_ANALYZER = SentimentIntensityAnalyzer()
    try:
        return float(_VADER_ANALYZER.polarity_scores(text or "").get("compound", 0.0))
    except Exception:
        return None


class RuleScorer(BaseScorer):
    """Rule scorer matching the legacy Xueqiu keyword/VADER behavior."""

    model_name = "keyword_rule"
    model_version = "xueqiu-rule-v1"

    def __init__(self, vader_fn: Callable[[str], float | None] | None = None) -> None:
        self._vader_fn = vader_fn or vader_compound

    def score(self, texts: list[str]) -> list[ScoreResult]:
        return [self.score_one(text) for text in texts]

    def score_one(self, text: str) -> ScoreResult:
        bullish_score = sum(1 for word in BULLISH_WORDS if word in text)
        bearish_score = sum(1 for word in BEARISH_WORDS if word in text)

        for word in STRONG_BULLISH_PREFIX:
            if word in text:
                bullish_score += 2
        for word in STRONG_BEARISH_PREFIX:
            if word in text:
                bearish_score += 2

        vader = self._vader_fn(text)
        if vader is not None:
            if vader >= VADER_POSITIVE_THRESHOLD:
                bullish_score += 1
            elif vader <= VADER_NEGATIVE_THRESHOLD:
                bearish_score += 1

        if bullish_score > bearish_score:
            label = "positive"
            score = 1.0
        elif bearish_score > bullish_score:
            label = "negative"
            score = -1.0
        else:
            label = "neutral"
            score = 0.0

        evidence = bullish_score + bearish_score
        margin = abs(bullish_score - bearish_score)
        if evidence == 0:
            confidence = 0.45
        else:
            confidence = min(0.95, 0.55 + 0.12 * margin + 0.04 * min(evidence, 5))

        return ScoreResult(
            score=score,
            label=label,
            confidence=round(confidence, 3),
            model_name=self.model_name,
            model_version=self.model_version,
        )
