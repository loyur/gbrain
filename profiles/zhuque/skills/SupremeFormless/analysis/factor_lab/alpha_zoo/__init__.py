"""Alpha Zoo: 4 zoos (alpha101 / gtja191 / qlib158 / academic) × ~450 alphas.

See the registry module for discovery and the base module for operator semantics.
"""

from __future__ import annotations

from typing import Any

from .base import (
    Alpha,
    AlphaCompute,
    Market,
    decay_linear,
    delta,
    rank,
    safe_div,
    scale,
    signed_power,
    ts_argmax,
    ts_argmin,
    ts_corr,
    ts_cov,
    ts_max,
    ts_mean,
    ts_min,
    ts_rank,
    ts_std,
    vwap,
)

from .registry import (
    Registry,
    AlphaMeta,
    RegistryError,
    SkipAlpha,
    get_default_registry,
)
from .factor_analysis_core import compute_ic_series

import pandas as pd


def _as_panel(alpha_id: str, panel: dict[str, pd.DataFrame] | None, kwargs: dict[str, Any]) -> dict[str, pd.DataFrame]:
    merged: dict[str, pd.DataFrame] = {}
    if panel:
        merged.update(panel)
    for key, value in kwargs.items():
        if isinstance(value, pd.DataFrame):
            merged[key] = value
    if not merged:
        raise ValueError(f"{alpha_id}: panel must contain at least one DataFrame")
    return merged


def compute_alpha(
    alpha_id: str,
    panel: dict[str, pd.DataFrame] | None = None,
    *,
    registry: Registry | None = None,
    **kwargs: Any,
) -> pd.DataFrame:
    """Compute one alpha and return a standardised signal in [-1, 1]."""
    reg = registry or get_default_registry()
    signal = reg.compute(alpha_id, panel=_as_panel(alpha_id, panel, kwargs))

    # Per-date cross-sectional percentile rank => [0,1], then shift to [-1,1]
    return (signal.rank(axis=1, method="average", pct=True, na_option="keep") * 2 - 1).clip(
        -1.0,
        1.0,
    )


def list_alphas(
    zoo: str | None = None,
    theme: str | None = None,
    universe: str | None = None,
    *,
    registry: Registry | None = None,
) -> list[str]:
    """List all available alphas (compatibility wrapper for old user-facing API)."""
    reg = registry or get_default_registry()
    return reg.list_alphas(zoo=zoo, theme=theme, universe=universe)


def evaluate_factor(
    alpha_id: str,
    data: dict[str, pd.DataFrame],
    *,
    registry: Registry | None = None,
    returns_col: str = "close",
) -> dict[str, Any]:
    """Simple factor health summary: IC stats + signal volatility/direction."""
    reg = registry or get_default_registry()
    signal = compute_alpha(alpha_id, panel=data, registry=reg)
    if returns_col not in data:
        raise ValueError(f"{alpha_id}: data missing returns column {returns_col!r}")
    returns = data[returns_col].pct_change().shift(-1)
    if returns.empty:
        return {
            "alpha_id": alpha_id,
            "ic_mean": None,
            "ic_std": None,
            "ic_count": 0,
            "ic_positive_ratio": None,
            "direction": "neutral",
            "volatility": None,
        }

    ic = compute_ic_series(signal, returns)
    if ic.empty:
        mean_ic = None
        std_ic = None
        positive_ratio = None
    else:
        mean_ic = float(ic.mean())
        std_ic = float(ic.std())
        positive_ratio = float((ic > 0).mean())

    signal_series = signal.to_numpy(dtype="float64").ravel()
    valid_signal = signal_series[~pd.isna(signal_series)]
    volatility = float(valid_signal.std()) if valid_signal.size else None
    direction = "neutral"
    if mean_ic is not None:
        direction = "positive" if mean_ic > 0 else "negative" if mean_ic < 0 else "neutral"

    return {
        "alpha_id": alpha_id,
        "ic_mean": mean_ic,
        "ic_std": std_ic,
        "ic_count": int(ic.size),
        "ic_positive_ratio": positive_ratio,
        "direction": direction,
        "volatility": volatility,
    }


__all__ = [
    "Alpha",
    "AlphaCompute",
    "Market",
    "AlphaMeta",
    "Registry",
    "RegistryError",
    "SkipAlpha",
    "get_default_registry",
    "decay_linear",
    "delta",
    "rank",
    "safe_div",
    "scale",
    "signed_power",
    "ts_argmax",
    "ts_argmin",
    "ts_corr",
    "ts_cov",
    "ts_max",
    "ts_mean",
    "ts_min",
    "ts_rank",
    "ts_std",
    "vwap",
    "compute_alpha",
    "list_alphas",
    "evaluate_factor",
]
