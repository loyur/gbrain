"""Tests for the bench runner."""

from __future__ import annotations

import pandas as pd
import pytest

from analysis.factor_lab.alpha_zoo.bench_runner import (
    categorise,
    t_stat,
    theme_breakdown,
    run_bench,
    Registry,
)


class TestTStat:
    def test_basic(self):
        t = t_stat(0.03, 0.01, 100)
        assert t > 0

    def test_zero_std(self):
        t = t_stat(0.03, 0.0, 100)
        assert t == 0.0

    def test_zero_n(self):
        t = t_stat(0.03, 0.01, 0)
        assert t == 0.0


class TestCategorise:
    def test_alive(self):
        row = {"ic_mean": 0.03, "ic_positive_ratio": 0.60, "ic_std": 0.01, "ic_count": 200}
        assert categorise(row) == "alive"

    def test_reversed(self):
        row = {"ic_mean": -0.03, "ic_positive_ratio": 0.30, "ic_std": 0.01, "ic_count": 200}
        assert categorise(row) == "reversed"

    def test_dead(self):
        row = {"ic_mean": 0.01, "ic_positive_ratio": 0.50, "ic_std": 0.02, "ic_count": 200}
        assert categorise(row) == "dead"


class TestThemeBreakdown:
    def test_breakdown(self):
        rows = [
            {"_category": "alive", "theme": ["momentum", "volume"]},
            {"_category": "dead", "theme": ["momentum"]},
        ]
        bd = theme_breakdown(rows)
        assert bd["momentum"]["alive"] == 1
        assert bd["momentum"]["dead"] == 1
        assert bd["momentum"]["count"] == 2
        assert bd["volume"]["alive"] == 1


class TestRunBench:
    def test_run_bench_empty_zoo(self):
        reg = Registry()
        result = run_bench("nonexistent_zoo", "test_univ", "2024/2024", registry=reg)
        assert result["status"] == "error"

    def test_run_bench_with_registry(self):
        reg = Registry()
        result = run_bench("gtja191", "test", "2024/2024", registry=reg)
        assert result["status"] == "error"  # No panel loader — expected
