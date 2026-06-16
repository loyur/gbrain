#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import unittest

from skills.SupremeFormless.scoring.trending.trend_signals import generate_signal
from skills.SupremeFormless.scoring.trending.trending_score import TrendInput, TrendScoreResult, compute_trend_score, score_one_stock


class TestTrending(unittest.TestCase):
    def test_compute_trend_score_uptrend(self):
        closes = [10 + i * 0.2 for i in range(40)]
        score, details = compute_trend_score(closes)
        self.assertGreater(score, 55)
        self.assertGreater(details["momentum_5d"], 0)

    def test_compute_trend_score_downtrend(self):
        closes = [20 - i * 0.2 for i in range(40)]
        score, details = compute_trend_score(closes)
        self.assertLess(score, 40)
        self.assertLess(details["momentum_5d"], 0)

    def test_generate_signal_buy(self):
        result = TrendScoreResult(
            ts_code="000001.SZ",
            name="平安银行",
            score=85.0,
            momentum_5d=3.2,
            momentum_10d=5.1,
            momentum_20d=8.3,
            trend_strength=0.7,
        )
        signal = generate_signal(result)
        self.assertEqual(signal.signal, "buy")

    def test_generate_signal_sell(self):
        result = TrendScoreResult(
            ts_code="000001.SZ",
            name="平安银行",
            score=30.0,
            momentum_5d=-4.0,
            momentum_10d=-5.0,
            momentum_20d=-7.0,
            trend_strength=-0.8,
        )
        signal = generate_signal(result)
        self.assertEqual(signal.signal, "sell")

    def test_score_one_stock_extreme_rally_is_penalized(self):
        closes = [10 * (1.03 ** i) for i in range(40)]
        result = score_one_stock(TrendInput(ts_code="000001.SZ", name="平安银行", closes=closes))
        self.assertIsNotNone(result)
        self.assertGreater(result.base_score, result.score)
        self.assertGreater(result.deviation_penalty, 20)
        self.assertLess(result.score, 85)


if __name__ == "__main__":
    unittest.main()
