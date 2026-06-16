"""Daily sector recommendation report builder."""

from __future__ import annotations

import json
from typing import Any

from .models import SectorRecommendation, SectorScore
from .sector_analyzer import SectorAnalyzer
from .sector_fetcher import SectorFetcher


class SectorReporter:
    """Build JSON and Feishu-friendly text reports."""

    def __init__(self, fetcher: SectorFetcher | None = None, analyzer: SectorAnalyzer | None = None):
        self.fetcher = fetcher or SectorFetcher()
        self.analyzer = analyzer or SectorAnalyzer()

    def build(self, trade_date: str | None = None) -> tuple[dict[str, Any], str]:
        datasets = self.fetcher.fetch(trade_date=trade_date)
        recommendation = self.analyzer.recommend(datasets, trade_date=trade_date)
        payload = recommendation.to_dict()
        payload["universe_size"] = len(datasets)
        return payload, self.format_text(recommendation, universe_size=len(datasets))

    def build_json(self, trade_date: str | None = None) -> str:
        payload, _ = self.build(trade_date=trade_date)
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def format_text(self, recommendation: SectorRecommendation, universe_size: int = 0) -> str:
        lines = [
            f"板块题材辅助报告 {recommendation.trade_date or 'N/A'}",
            recommendation.disclaimer,
            f"覆盖板块: {universe_size}",
            "",
            "Top 3 推荐观察:",
        ]
        lines.extend(self._score_lines(recommendation.top, empty_text="无满足综合分>=70且资金正常的板块"))
        lines.extend(["", "Bottom 3 规避观察:"])
        lines.extend(self._score_lines(recommendation.avoid, empty_text="无满足低分或破位流出条件的板块"))
        return "\n".join(lines)

    @staticmethod
    def _score_lines(scores: list[SectorScore], empty_text: str) -> list[str]:
        if not scores:
            return [f"- {empty_text}"]
        lines = []
        for idx, score in enumerate(scores, start=1):
            flags = "、".join(score.flags) if score.flags else "无"
            lines.append(
                "- {idx}. {name}({code}) 总分 {total:.1f} | 技术 {tech:.1f} "
                "资金 {flow:.1f} 题材 {topic:.1f} | {flags}".format(
                    idx=idx,
                    name=score.identity.name,
                    code=score.identity.code,
                    total=score.total_score,
                    tech=score.technical_score,
                    flow=score.moneyflow_score,
                    topic=score.topic_score,
                    flags=flags,
                )
            )
        return lines
