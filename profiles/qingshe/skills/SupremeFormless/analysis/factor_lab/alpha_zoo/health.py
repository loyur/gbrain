"""Factor health diagnostics: lookahead detection, purity tests, coverage, IC significance.

These checks are run post-computation on the factor DataFrame and can be used
in CI/CD gate pipelines to flag regressions.

All functions operate on **wide** factor DataFrames (index=date, columns=codes).
"""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from .factor_analysis_core import compute_ic_series

logger = logging.getLogger(__name__)


_MIN_OBS_FOR_STAT = 30


def check_lookahead(
    factor_df: pd.DataFrame,
    price_df: pd.DataFrame,
    lookahead_col: str = "close",
    threshold_spearman: float = 0.95,
) -> dict[str, Any]:
    """Check if factor values are suspiciously correlated with future prices.

    A factor that uses future information will have an anomalously high
    correlation with the *shifted* price series (i.e. today's factor
    correlated with today's close, when it should have been built from
    yesterday's close). This is a heuristic, not a proof.

    Args:
        factor_df: Factor values, wide format.
        price_df: Price series (same shape), typically ``panel["close"]``.
        lookahead_col: Name for diagnostic output.
        threshold_spearman: Absolute Spearman correlation threshold.

    Returns:
        Dict with ``passed``, ``max_abs_spearman``, ``pct_over_threshold``,
        ``details``.
    """
    common_dates = factor_df.index.intersection(price_df.index)
    common_codes = factor_df.columns.intersection(price_df.columns)
    if len(common_dates) == 0 or len(common_codes) == 0:
        return {"passed": True, "error": "no overlapping data"}

    f = factor_df.loc[common_dates, common_codes]
    p = price_df.loc[common_dates, common_codes]

    # Cross-sectional spearman per date
    spearman_series = f.rank(axis=1).corrwith(p.rank(axis=1), axis=1).dropna()
    if spearman_series.empty:
        return {"passed": True, "error": "no valid correlation computed"}

    max_abs = float(spearman_series.abs().max())
    pct_over = float((spearman_series.abs() > threshold_spearman).mean())

    details = {
        "max_abs_spearman": round(max_abs, 4),
        "pct_over_threshold": round(pct_over, 4),
        "threshold_spearman": threshold_spearman,
    }

    passed = max_abs < threshold_spearman
    return {"passed": passed, **details}


def purity_test(
    factor_df: pd.DataFrame,
    return_df: pd.DataFrame,
    max_allowed_corr: float = 0.15,
) -> dict[str, Any]:
    """Check that factor-forward-return correlation is not too high.

    If a factor shows a very strong correlation with *next-period* returns,
    it may be overfitted or contaminated by lookahead. A moderate correlation
    (IC ~ 0.02-0.10) is expected; > 0.15 is suspicious on daily cross-section.

    Args:
        factor_df: Factor values.
        return_df: Forward returns (same shape, t+1 returns).
        max_allowed_corr: Absolute Spearman threshold.

    Returns:
        Dict with ``passed``, ``max_abs_ic``, ``mean_ic``, ``ic_std``.
    """
    ic = compute_ic_series(factor_df, return_df)
    if ic.empty:
        return {"passed": True, "error": "empty IC series"}

    mean_ic = float(ic.mean())
    ic_std = float(ic.std())
    max_abs_ic = float(ic.abs().max())

    # Use t-stat for significance
    n = len(ic)
    if n > 1 and ic_std > 0:
        t_val = mean_ic / (ic_std / math.sqrt(n))
        p_val = 2.0 * (1.0 - scipy_stats.t.cdf(abs(t_val), df=n - 1))
    else:
        t_val = 0.0
        p_val = 1.0

    details = {
        "mean_ic": round(mean_ic, 6),
        "ic_std": round(ic_std, 6),
        "max_abs_ic": round(max_abs_ic, 6),
        "t_stat": round(t_val, 4),
        "p_value": round(p_val, 6),
        "n_obs": n,
    }

    passed = max_abs_ic < max_allowed_corr
    return {"passed": passed, **details}


def coverage_metrics(
    factor_df: pd.DataFrame,
    min_valid_codes_pct: float = 0.3,
    min_valid_dates_pct: float = 0.3,
) -> dict[str, Any]:
    """Compute factor coverage: % of codes and dates with valid (non-NaN) values.

    Args:
        factor_df: Factor values, wide format.
        min_valid_codes_pct: Minimum fraction of codes with > 0 valid dates.
        min_valid_dates_pct: Minimum fraction of dates with > 0 valid codes.

    Returns:
        Dict with coverage metrics and passed/failed status.
    """
    if factor_df.empty:
        return {"passed": False, "error": "empty factor DataFrame", "coverage_pct": 0.0}

    total_codes = len(factor_df.columns)
    total_dates = len(factor_df.index)

    valid_mask = factor_df.notna()
    codes_with_data = (valid_mask.sum(axis=0) > 0).sum()
    dates_with_data = (valid_mask.sum(axis=1) > 0).sum()

    code_coverage = codes_with_data / total_codes if total_codes > 0 else 0.0
    date_coverage = dates_with_data / total_dates if total_dates > 0 else 0.0
    overall = float(valid_mask.values.mean())

    passed = (
        code_coverage >= min_valid_codes_pct
        and date_coverage >= min_valid_dates_pct
    )

    return {
        "passed": passed,
        "overall_coverage": round(overall, 4),
        "code_coverage": round(code_coverage, 4),
        "date_coverage": round(date_coverage, 4),
        "codes_with_data": int(codes_with_data),
        "dates_with_data": int(dates_with_data),
        "total_codes": int(total_codes),
        "total_dates": int(total_dates),
    }


def ic_significance_test(
    factor_df: pd.DataFrame,
    return_df: pd.DataFrame,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Test whether the factor's IC is statistically significantly different from zero.

    Uses a one-sample t-test on the daily IC series.

    Args:
        factor_df: Factor values.
        return_df: Forward returns.
        alpha: Significance level.

    Returns:
        Dict with ``passed`` (H0 rejected), ``mean_ic``, ``t_stat``,
        ``p_value``, ``n_obs``.
    """
    ic = compute_ic_series(factor_df, return_df)
    if ic.empty:
        return {"passed": False, "error": "empty IC series"}

    n = len(ic)
    mean_ic = float(ic.mean())
    ic_std = float(ic.std())

    if n < _MIN_OBS_FOR_STAT or ic_std == 0:
        return {
            "passed": False,
            "error": f"insufficient obs (n={n}) or zero variance",
            "mean_ic": round(mean_ic, 6),
            "n_obs": n,
        }

    t_val = mean_ic / (ic_std / math.sqrt(n))
    p_val = 2.0 * (1.0 - scipy_stats.t.cdf(abs(t_val), df=n - 1))
    passed = p_val < alpha

    return {
        "passed": passed,
        "mean_ic": round(mean_ic, 6),
        "t_stat": round(t_val, 4),
        "p_value": round(p_val, 6),
        "n_obs": n,
        "alpha": alpha,
    }


def run_all_health_checks(
    factor_df: pd.DataFrame,
    panel: dict[str, pd.DataFrame],
    return_df: pd.DataFrame,
) -> dict[str, dict[str, Any]]:
    """Run all health checks against a factor.

    Args:
        factor_df: Factor values.
        panel: Full panel dict (must contain at least "close").
        return_df: Forward returns.

    Returns:
        Dict keyed by check name.
    """
    results: dict[str, dict[str, Any]] = {}

    # Lookahead
    price_df = panel.get("close")
    if price_df is not None:
        results["lookahead"] = check_lookahead(factor_df, price_df)
    else:
        results["lookahead"] = {"passed": True, "error": "no close in panel"}

    # Purity
    results["purity"] = purity_test(factor_df, return_df)

    # Coverage
    results["coverage"] = coverage_metrics(factor_df)

    # IC significance
    results["ic_significance"] = ic_significance_test(factor_df, return_df)

    return results
