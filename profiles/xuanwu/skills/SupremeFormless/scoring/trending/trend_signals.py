#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""趋势信号生成。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .trending_score import TrendScoreResult

SignalType = Literal["buy", "hold", "sell"]


@dataclass
class TrendSignal:
    ts_code: str
    name: str
    signal: SignalType
    score: float
    reason: str


def generate_signal(result: TrendScoreResult) -> TrendSignal:
    score = result.score

    if score >= 80 and result.momentum_5d > 0 and result.trend_strength > 0:
        return TrendSignal(
            ts_code=result.ts_code,
            name=result.name,
            signal="buy",
            score=score,
            reason="短线强势：趋势分>=80，5日动量为正，上涨天数占优",
        )

    if score <= 35 and result.momentum_5d < 0:
        return TrendSignal(
            ts_code=result.ts_code,
            name=result.name,
            signal="sell",
            score=score,
            reason="短线转弱：趋势分<=35，5日动量转负",
        )

    return TrendSignal(
        ts_code=result.ts_code,
        name=result.name,
        signal="hold",
        score=score,
        reason="趋势中性或观望区间",
    )


def batch_generate_signals(results: list[TrendScoreResult]) -> list[TrendSignal]:
    return [generate_signal(item) for item in results]
