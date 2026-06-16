"""Tests for alpha_zoo base operators."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from analysis.factor_lab.alpha_zoo.base import (
    rank,
    scale,
    ts_rank,
    ts_corr,
    ts_cov,
    ts_mean,
    ts_std,
    ts_max,
    ts_min,
    ts_argmax,
    ts_argmin,
    delta,
    decay_linear,
    signed_power,
    safe_div,
    vwap,
    Market,
)


@pytest.fixture
def sample_panel() -> dict[str, pd.DataFrame]:
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    codes = ["A", "B", "C"]
    np.random.seed(42)
    data = np.random.randn(10, 3)
    return {
        "open": pd.DataFrame(data, index=dates, columns=codes),
        "high": pd.DataFrame(data + 0.1, index=dates, columns=codes),
        "low": pd.DataFrame(data - 0.1, index=dates, columns=codes),
        "close": pd.DataFrame(data + 0.2, index=dates, columns=codes),
        "volume": pd.DataFrame(np.abs(data) * 1000, index=dates, columns=codes),
        "vwap": pd.DataFrame(data + 0.05, index=dates, columns=codes),
        "amount": pd.DataFrame(np.abs(data) * 1e6, index=dates, columns=codes),
    }


class TestRank:
    def test_rank_basic(self):
        # DataFrame with 2 columns → rank gives [0.5, 0.5] for tie, or [0.25, 0.75]
        # With 2 items: min pct=0.5 with ties=average, so (3,1) → rank(average)=1.5/2=0.75
        df = pd.DataFrame({"A": [1.0, 2.0], "B": [3.0, 4.0]})
        r = rank(df)
        # Row 0: values(1,3) → ranks(0.25, 0.75) with pct=True
        # Actually rank(axis=1) ranks each row: rank(1,3)=[0.5,1.0] with pct=True
        # With pct=True: rank(0)=0.5, rank(1)=1.0
        # But with method=average and 2 values: rank 1→1.0 avg, 2→2.0 avg, pct=1/2=0.5, 2/2=1.0
        assert abs(r.iloc[0, 0] - 0.5) < 1e-10

    def test_rank_nan(self):
        df = pd.DataFrame({"A": [np.nan, 2.0], "B": [3.0, np.nan]})
        r = rank(df)
        assert np.isnan(r.iloc[0, 0])

    def test_rank_constant(self):
        df = pd.DataFrame({"A": [5.0, 5.0], "B": [5.0, 5.0]})
        r = rank(df)
        # Ties → average rank (1+2)/2 = 1.5 → pct=1.5/2=0.75
        assert abs(r.iloc[0, 0] - 0.75) < 1e-10


class TestScale:
    def test_scale_basic(self):
        df = pd.DataFrame({"A": [1.0, -2.0], "B": [3.0, 4.0]})
        s = scale(df, a=1.0)
        row0_abs_sum = s.iloc[0].abs().sum()
        assert abs(row0_abs_sum - 1.0) < 1e-10

    def test_scale_all_nan(self):
        df = pd.DataFrame({"A": [np.nan], "B": [np.nan]})
        s = scale(df)
        assert np.isnan(s.iloc[0, 0])

    def test_scale_zero_row(self):
        df = pd.DataFrame({"A": [0.0], "B": [0.0]})
        s = scale(df)
        assert np.isnan(s.iloc[0, 0])


class TestTsRank:
    def test_ts_rank_basic(self):
        df = pd.DataFrame({"A": [1.0, 2.0, 3.0, 4.0, 5.0], "B": [5.0, 4.0, 3.0, 2.0, 1.0]})
        tr = ts_rank(df, 3)
        assert np.isnan(tr.iloc[0, 0])
        assert np.isnan(tr.iloc[1, 0])
        assert not np.isnan(tr.iloc[2, 0])
        assert abs(tr.iloc[2, 0] - 1.0) < 1e-10  # last=3 > all prior


class TestTsCorr:
    def test_ts_corr_basic(self):
        df1 = pd.DataFrame({"A": [1.0, 2.0, 3.0, 4.0, 5.0], "B": [5.0, 4.0, 3.0, 2.0, 1.0]})
        df2 = pd.DataFrame({"A": [2.0, 4.0, 6.0, 8.0, 10.0], "B": [10.0, 8.0, 6.0, 4.0, 2.0]})
        tc = ts_corr(df1, df2, 3)
        assert np.isnan(tc.iloc[0, 0])
        assert np.isnan(tc.iloc[1, 0])
        assert abs(tc.iloc[2, 0] - 1.0) < 1e-6

    def test_ts_corr_short_window_raises(self):
        df = pd.DataFrame({"A": [1.0, 2.0]})
        with pytest.raises(ValueError, match="window must be >= 2"):
            ts_corr(df, df, 1)


class TestTsMean:
    def test_ts_mean_basic(self):
        df = pd.DataFrame({"A": [1.0, 2.0, 3.0, 4.0], "B": [5.0, 6.0, 7.0, 8.0]})
        tm = ts_mean(df, 2)
        assert np.isnan(tm.iloc[0, 0])
        assert abs(tm.iloc[1, 0] - 1.5) < 1e-10


class TestDelta:
    def test_delta_basic(self):
        df = pd.DataFrame({"A": [1.0, 3.0, 6.0]})
        d = delta(df, 1)
        # delta = df - df.shift(1), so first row = 1 - NaN = NaN
        assert np.isnan(d.iloc[0, 0])
        assert abs(d.iloc[1, 0] - 2.0) < 1e-10

    def test_delta_negative_lag_raises(self):
        df = pd.DataFrame({"A": [1.0, 2.0]})
        with pytest.raises(ValueError, match="lag must be >= 1"):
            delta(df, -1)


class TestDecayLinear:
    def test_decay_linear_basic(self):
        df = pd.DataFrame({"A": [1.0, 2.0, 3.0, 4.0], "B": [5.0, 6.0, 7.0, 8.0]})
        dl = decay_linear(df, 3)
        assert np.isnan(dl.iloc[0, 0])
        assert np.isnan(dl.iloc[1, 0])
        # weights [3, 2, 1] / 6 applied chronologically to [1, 2, 3]:
        # 1*3/6 + 2*2/6 + 3*1/6 = (3+4+3)/6 = 10/6 ≈ 1.6667
        assert abs(dl.iloc[2, 0] - 10.0/6.0) < 1e-10


class TestSignedPower:
    def test_signed_power(self):
        df = pd.DataFrame({"A": [-2.0, 0.0, 3.0]})
        sp = signed_power(df, 2)
        assert sp.iloc[0, 0] == -4.0
        assert sp.iloc[1, 0] == 0.0
        assert sp.iloc[2, 0] == 9.0


class TestSafeDiv:
    def test_safe_div_normal(self):
        a = pd.DataFrame({"A": [10.0]})
        b = pd.DataFrame({"A": [2.0]})
        result = safe_div(a, b)
        # safe_div adds eps*sign(b) to denominator
        assert abs(result.iloc[0, 0] - 5.0) < 1e-6

    def test_safe_div_zero(self):
        a = pd.DataFrame({"A": [10.0]})
        b = pd.DataFrame({"A": [0.0]})
        result = safe_div(a, b)
        assert np.isnan(result.iloc[0, 0])


class TestVwap:
    def test_vwap_equity_cn(self, sample_panel):
        vw = vwap(sample_panel, Market.EQUITY_CN)
        assert not vw.empty

    def test_vwap_equity_us(self, sample_panel):
        vw = vwap(sample_panel, Market.EQUITY_US)
        assert not vw.empty
