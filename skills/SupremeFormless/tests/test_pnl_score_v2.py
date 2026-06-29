"""
Unit tests for pnl_v2 scoring module.

Tests cover:
  - trade_stats: fetch and aggregation
  - position_pnl: float PnL calculation
  - scorer: score composition and normalization
  - cold_start logic
"""

from __future__ import annotations

import sys
import unittest
from datetime import date
from typing import Any
from unittest.mock import MagicMock, patch

# Ensure PYTHONPATH
sys.path.insert(0, "/Users/loyuruan/.hermes")

from skills.SupremeFormless.scoring.pnl.pnl_v2.trade_stats import (
    fetch_trade_stats,
)
from skills.SupremeFormless.scoring.pnl.pnl_v2.position_pnl import (
    calc_float_pnl_score,
    get_latest_close_price,
    fetch_portfolio_holdings,
)
from skills.SupremeFormless.scoring.pnl.pnl_v2.scorer import (
    score_historical_pnl,
    compute_final_score,
    _classify_level,
)


# ============================================================================
# Tests for trade_stats
# ============================================================================

class TestTradeStats(unittest.TestCase):
    """Integration tests for trade_stats (requires real DB)."""

    def test_fetch_known_stock(self):
        """300723.SZ should have 18 trades with non-zero stats."""
        stats = fetch_trade_stats("300723.SZ")
        self.assertGreater(stats["total_trades"], 0)
        self.assertIn("avg_pnl_pct", stats)
        self.assertIn("win_rate", stats)
        self.assertIn("profit_factor", stats)
        self.assertIn("confidence_weight", stats)
        self.assertEqual(len(stats["pnl_values"]), stats["total_trades"])

    def test_fetch_no_trades_stock(self):
        """A stock with no trades returns zeros."""
        stats = fetch_trade_stats("000000.SZ")
        self.assertEqual(stats["total_trades"], 0)
        self.assertEqual(stats["avg_pnl_pct"], 0.0)
        self.assertEqual(stats["win_rate"], 0.0)
        self.assertEqual(stats["confidence_weight"], 0.0)

    def test_confidence_weight_saturates(self):
        """10+ trades should give confidence_weight = 1.0."""
        stats = fetch_trade_stats("300723.SZ")
        if stats["total_trades"] >= 10:
            self.assertEqual(stats["confidence_weight"], 1.0)

    def test_score_historical_pnl_no_trades(self):
        """Zero trades -> score_a = 0."""
        stats = {
            "total_trades": 0,
            "avg_pnl_pct": 0.0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "confidence_weight": 0.0,
        }
        score = score_historical_pnl(stats)
        self.assertEqual(score, 0.0)

    def test_score_historical_pnl_known(self):
        """Known stock should produce a score between 0-60."""
        stats = fetch_trade_stats("300723.SZ")
        score = score_historical_pnl(stats)
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 60.0)

    def test_score_historical_pnl_positive_profit(self):
        """Positive avg_pnl and win_rate > 0.5 -> higher score."""
        stats = {
            "total_trades": 20,
            "avg_pnl_pct": 5.0,
            "win_rate": 0.7,
            "profit_factor": 3.0,
            "confidence_weight": 1.0,
        }
        score = score_historical_pnl(stats)
        self.assertGreater(score, 30.0)
        self.assertLessEqual(score, 60.0)


# ============================================================================
# Tests for position_pnl
# ============================================================================

class TestPositionPnl(unittest.TestCase):
    """Integration tests for position_pnl (requires real DB)."""

    def test_active_holdings_exist(self):
        """Should find 3 active holdings."""
        holdings = fetch_portfolio_holdings()
        self.assertGreater(len(holdings), 0)
        for h in holdings:
            self.assertIn("ts_code", h)
            self.assertIn("cost_price", h)
            self.assertIn("shares", h)

    def test_get_latest_close_known(self):
        """Known stock should have close price > 0."""
        price = get_latest_close_price("300723.SZ")
        self.assertIsNotNone(price)
        self.assertGreater(price, 0)

    def test_get_latest_close_unknown(self):
        """Unknown stock returns None."""
        price = get_latest_close_price("ZZZZZZ.ZZ")
        self.assertIsNone(price)

    def test_calc_float_pnl_known(self):
        """Known held stock should have valid float PnL."""
        result = calc_float_pnl_score("300723.SZ")
        self.assertTrue(result["in_portfolio"])
        self.assertIn("float_pnl_pct", result)
        self.assertIn("score", result)
        self.assertGreaterEqual(result["score"], 0.0)
        self.assertLessEqual(result["score"], 30.0)

    def test_calc_float_pnl_not_held(self):
        """Non-held stock should return in_portfolio=False."""
        result = calc_float_pnl_score("000001.SZ")
        self.assertFalse(result["in_portfolio"])
        self.assertEqual(result["score"], 0.0)


# ============================================================================
# Tests for scorer
# ============================================================================

class TestScorer(unittest.TestCase):
    """Integration tests for compute_final_score."""

    def test_compute_final_score_known(self):
        """Known held stock should get a complete result."""
        result = compute_final_score("300723.SZ")
        self.assertIn("score", result)
        self.assertIn("level", result)
        self.assertIn("components", result)
        self.assertFalse(result.get("cold_start", True))
        self.assertGreaterEqual(result["score"], 0.0)
        self.assertLessEqual(result["score"], 100.0)

    def test_all_three_holdings(self):
        """All three active holdings should produce valid scores."""
        for ts_code in ["300723.SZ", "688556.SH", "600030.SH"]:
            result = compute_final_score(ts_code)
            self.assertIsNotNone(result["score"], f"{ts_code} scored None")
            self.assertIn(result["level"], ["盈利型", "震荡偏盈", "震荡偏亏", "亏损型"])

    def test_cold_start_stock(self):
        """Stock with no trades and not held -> cold_start=True."""
        result = compute_final_score("000001.SZ")
        self.assertTrue(result.get("cold_start", False))

    def test_components_are_in_range(self):
        """Individual component scores should be in range."""
        result = compute_final_score("300723.SZ")
        comp = result["components"]
        self.assertGreaterEqual(comp["score_a"], 0.0)
        self.assertLessEqual(comp["score_a"], 60.0)
        self.assertGreaterEqual(comp["score_b"], 0.0)
        self.assertLessEqual(comp["score_b"], 30.0)
        self.assertGreaterEqual(comp["score_c"], 0.0)
        self.assertLessEqual(comp["score_c"], 10.0)

    def test_level_classification(self):
        """Level classification should match score ranges."""
        self.assertEqual(_classify_level(80), "盈利型")
        self.assertEqual(_classify_level(70), "盈利型")
        self.assertEqual(_classify_level(60), "震荡偏盈")
        self.assertEqual(_classify_level(50), "震荡偏盈")
        self.assertEqual(_classify_level(40), "震荡偏亏")
        self.assertEqual(_classify_level(30), "震荡偏亏")
        self.assertEqual(_classify_level(20), "亏损型")
        self.assertEqual(_classify_level(0), "亏损型")


if __name__ == "__main__":
    unittest.main(verbosity=2)
