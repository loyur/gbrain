"""Factor combination & ensemble engines.

Combines multiple alpha signals into a single composite factor signal.
Supports equal-weight, IC-weight, and meta-model (ridge / lasso) blending.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge, Lasso

from .factor_analysis_core import compute_ic_series

logger = logging.getLogger(__name__)


def _zscore(df: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional z-score per row (axis=1)."""
    mu = df.mean(axis=1, skipna=True)
    sigma = df.std(axis=1, skipna=True, ddof=0)
    sigma = sigma.where(sigma > 1e-12)
    return df.sub(mu, axis=0).div(sigma, axis=0)


def _align(
    signals: dict[str, pd.DataFrame],
) -> tuple[list[str], list[pd.DataFrame]]:
    """Align all signals to a common date × code index."""
    names = list(signals.keys())
    dfs = list(signals.values())
    if not dfs:
        return names, dfs

    common_dates = dfs[0].index
    common_codes = dfs[0].columns
    for df in dfs[1:]:
        common_dates = common_dates.intersection(df.index)
        common_codes = common_codes.intersection(df.columns)
    if len(common_dates) == 0 or len(common_codes) == 0:
        return names, dfs

    aligned = [df.loc[common_dates, common_codes] for df in dfs]
    return names, aligned


def equal_weight_combo(
    signals: dict[str, pd.DataFrame],
    zscore_normalize: bool = True,
) -> pd.DataFrame:
    """Equally weighted ensemble: average all signals.

    Args:
        signals: Dict of ``{name: factor_df}``.
        zscore_normalize: If True, z-score each signal cross-sectionally first.

    Returns:
        Composite factor DataFrame (same shape as inputs).
    """
    names, aligned = _align(signals)
    if not aligned:
        return pd.DataFrame()

    if zscore_normalize:
        aligned = [_zscore(df) for df in aligned]

    stacked = np.stack([df.to_numpy(dtype=np.float64, na_value=np.nan) for df in aligned], axis=-1)
    # NaN-aware mean
    with np.errstate(invalid="ignore"):
        out = np.nanmean(stacked, axis=-1)

    return pd.DataFrame(out, index=aligned[0].index, columns=aligned[0].columns)


def ic_weight_combo(
    signals: dict[str, pd.DataFrame],
    return_df: pd.DataFrame,
    zscore_normalize: bool = True,
    min_ic: float = 0.0,
) -> pd.DataFrame:
    """IC-weighted ensemble: weight each signal by its in-sample IC.

    Args:
        signals: Dict of ``{name: factor_df}``.
        return_df: Forward returns for IC estimation.
        zscore_normalize: If True, z-score each signal first.
        min_ic: Minimum absolute IC to include a signal (filter near-zero).

    Returns:
        Composite factor DataFrame.
    """
    names, aligned = _align(signals)
    if not aligned:
        return pd.DataFrame()

    if zscore_normalize:
        aligned = [_zscore(df) for df in aligned]

    # Compute in-sample IC for each signal
    ic_vals: list[float] = []
    for i, df in enumerate(aligned):
        ic = compute_ic_series(df, return_df)
        if ic.empty:
            ic_vals.append(0.0)
        else:
            ic_vals.append(float(ic.mean()))

    # Filter by min_ic
    keep = [(ic, df) for ic, df in zip(ic_vals, aligned) if abs(ic) >= min_ic]
    if not keep:
        # Fall back to equal weight
        return equal_weight_combo({names[i]: aligned[i] for i in range(len(aligned))}, False)

    ics, filtered = zip(*keep)
    w = np.array(ics, dtype=np.float64)
    w = w / (np.abs(w).sum() + 1e-12)

    stacked = np.stack([df.to_numpy(dtype=np.float64, na_value=np.nan) for df in filtered], axis=-1)
    with np.errstate(invalid="ignore"):
        out = np.nansum(stacked * w[np.newaxis, np.newaxis, :], axis=-1)

    return pd.DataFrame(out, index=filtered[0].index, columns=filtered[0].columns)


def ml_combo(
    signals: dict[str, pd.DataFrame],
    return_df: pd.DataFrame,
    model_type: str = "ridge",
    alpha: float = 1.0,
    zscore_normalize: bool = True,
) -> pd.DataFrame:
    """Machine-learning weighted ensemble using linear models.

    Fits a regression of ``forward_returns ~ factor_signals`` on the
    time × code panel to learn optimal blend weights.

    Args:
        signals: Dict of ``{name: factor_df}``.
        return_df: Forward returns (target).
        model_type: ``"ridge"`` or ``"lasso"``.
        alpha: Regularisation strength (sklearn ``alpha``).
        zscore_normalize: If True, z-score each signal first.

    Returns:
        Composite factor DataFrame = ``X @ coef_``.
    """
    names, aligned = _align(signals)
    if not aligned:
        return pd.DataFrame()

    if zscore_normalize:
        aligned = [_zscore(df) for df in aligned]

    # Build panel: N_samples = N_dates * N_codes, P_features = N_signals
    n_dates, n_codes = aligned[0].shape
    X = np.column_stack([df.values.ravel() for df in aligned])  # (N, P)
    y = return_df.loc[aligned[0].index, aligned[0].columns].values.ravel()  # (N,)

    # Drop NaN rows
    valid = ~np.isnan(y)
    for i in range(X.shape[1]):
        valid = valid & ~np.isnan(X[:, i])
    X_clean = X[valid]
    y_clean = y[valid]

    if X_clean.shape[0] < 10 or X_clean.shape[1] == 0:
        logger.warning("ml_combo: insufficient clean samples (%d); falling back to equal weight", X_clean.shape[0])
        return equal_weight_combo(signals, zscore_normalize)

    if model_type == "ridge":
        model = Ridge(alpha=alpha, fit_intercept=False)
    elif model_type == "lasso":
        model = Lasso(alpha=alpha, fit_intercept=False, max_iter=5000)
    else:
        raise ValueError(f"unknown model_type: {model_type!r}")

    model.fit(X_clean, y_clean)
    coef = model.coef_

    # Composite = sum(signal_i * coef_i)
    stacked = np.stack([df.to_numpy(dtype=np.float64, na_value=np.nan) for df in aligned], axis=-1)
    with np.errstate(invalid="ignore"):
        out = np.nansum(stacked * coef[np.newaxis, np.newaxis, :], axis=-1)

    return pd.DataFrame(out, index=aligned[0].index, columns=aligned[0].columns)
