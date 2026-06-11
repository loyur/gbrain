"""Scoring engine integration entrypoint."""

from .integration import (
    DEFAULT_FACTOR_WEIGHT,
    FactorSignalConfig,
    compute_factor_signal,
    factor_signal_to_score,
    merge_factor_into_composite_score,
)

__all__ = [
    "DEFAULT_FACTOR_WEIGHT",
    "FactorSignalConfig",
    "compute_factor_signal",
    "factor_signal_to_score",
    "merge_factor_into_composite_score",
]
