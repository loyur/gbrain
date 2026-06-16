"""Scoring integration: feed factor_lab signals into composite stock scoring.

1. Computes factor signals from the zoo for a given panel.
2. Selects optional top-N alphas by in-sample IC and blends them.
3. Merges factor scores with the three-dimension score with fixed weights:
   tech=0.20, fund=0.25, data=0.35, factor=0.20 when factor is available.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)


DEFAULT_FACTOR_WEIGHT = 0.20


@dataclass
class FactorSignalConfig:
    """Configuration for factor signal computation."""

    zoo_ids: list[str] = field(default_factory=lambda: ["gtja191", "alpha101", "qlib158"])
    alpha_filter: dict[str, Any] = field(default_factory=dict)
    # e.g. {"theme": "momentum"} to filter by theme, or {} for all
    combo_method: str = "equal_weight"
    # "equal_weight", "ic_weight" — "ml" not used in scoring fusion path.
    zscore_normalize: bool = True
    top_n: int = 0
    # 0 means keep all; >0 keeps top N by mean abs(IC).
    weight: float = DEFAULT_FACTOR_WEIGHT
    min_active_alphas: int = 5
    """Minimum number of successful alphas to produce a signal."""


_DEFAULT_CONFIG = FactorSignalConfig()


def _normalized_score_weights(factor_weight: float) -> tuple[float, float, float, float]:
    factor_w = float(factor_weight)
    if not 0.0 <= factor_w <= 1.0:
        raise ValueError("factor_weight must be between 0 and 1")
    tech_w = 0.20
    fund_w = 0.25
    val_w = 0.35
    total = tech_w + fund_w + val_w + factor_w
    return tech_w / total, fund_w / total, val_w / total, factor_w / total


def _select_top_n_alphas(
    signals: dict[str, pd.DataFrame],
    return_df: pd.DataFrame | None,
    top_n: int,
) -> dict[str, pd.DataFrame]:
    if top_n <= 0 or top_n >= len(signals):
        return signals
    if return_df is None:
        logger.warning("compute_factor_signal: return_df missing; top_n selection disabled")
        return signals

    ranked: list[tuple[float, str]] = []
    from ..factor_lab.alpha_zoo.factor_analysis_core import compute_ic_series

    for name, signal in signals.items():
        ic = compute_ic_series(signal, return_df)
        score = float(ic.abs().mean()) if not ic.empty else 0.0
        ranked.append((score, name))
    ranked.sort(key=lambda item: item[0], reverse=True)
    selected = [name for _, name in ranked[:top_n]]
    return {name: signals[name] for name in selected if name in signals}


def _factor_signal_to_score_latest(factor_signal: pd.DataFrame) -> dict[str, float]:
    if factor_signal.empty:
        return {}

    latest = factor_signal.iloc[-1].dropna()
    if latest.empty:
        return {}

    ranked = latest.rank(method="average", pct=True)
    return {
        str(code): round(float(pct_rank) * 100.0, 2)
        for code, pct_rank in ranked.items()
    }


def compute_factor_signal(
    panel: dict[str, pd.DataFrame],
    return_df: pd.DataFrame | None = None,
    config: FactorSignalConfig | None = None,
    registry: Any | None = None,
) -> pd.DataFrame | None:
    """Compute a composite factor signal from the alpha zoo.

    Returns:
        Composite factor signal DataFrame (same shape as panel["close"]),
        or ``None`` if insufficient alphas succeeded.
    """
    from ..factor_lab.alpha_zoo.combo import equal_weight_combo, ic_weight_combo
    from ..factor_lab.alpha_zoo.registry import (
        RegistryError,
        SkipAlpha,
        get_default_registry,
    )

    cfg = config or _DEFAULT_CONFIG
    reg = registry or get_default_registry()

    alpha_ids: list[str] = []
    for zoo_id in cfg.zoo_ids:
        alpha_ids.extend(reg.list(zoo=zoo_id, **cfg.alpha_filter))

    if not alpha_ids:
        logger.warning("compute_factor_signal: no alphas found for config %s", cfg)
        return None

    signals: dict[str, pd.DataFrame] = {}
    failures = 0
    for aid in alpha_ids:
        try:
            result = reg.compute(aid, panel)
            signals[aid] = result
        except (SkipAlpha, RegistryError, KeyError, ValueError) as exc:
            failures += 1
            if failures < 5 or failures % 50 == 0:
                logger.debug("compute_factor_signal: alpha %s skipped: %s", aid, exc)
        except Exception as exc:
            failures += 1
            logger.warning("compute_factor_signal: alpha %s failed: %s", aid, exc)

    if len(signals) < cfg.min_active_alphas:
        logger.warning(
            "compute_factor_signal: only %d/%d alphas succeeded (min=%d)",
            len(signals),
            len(alpha_ids),
            cfg.min_active_alphas,
        )
        return None

    selected_signals = _select_top_n_alphas(signals, return_df, cfg.top_n)
    if not selected_signals:
        return None

    if cfg.combo_method == "ic_weight" and return_df is not None:
        combo = ic_weight_combo(
            selected_signals,
            return_df,
            zscore_normalize=cfg.zscore_normalize,
        )
    else:
        # Equal weight blend => equivalent to averaging z-score after per-date normalization.
        combo = equal_weight_combo(
            selected_signals,
            zscore_normalize=cfg.zscore_normalize,
        )

    return combo


def factor_signal_to_score(factor_signal: pd.DataFrame) -> dict[str, float]:
    """Convert a composite factor signal to stock scores [0, 100]."""
    return _factor_signal_to_score_latest(factor_signal)


def merge_factor_into_composite_score(
    existing_scores: dict[str, dict[str, float]],
    factor_scores: dict[str, float],
    factor_weight: float = DEFAULT_FACTOR_WEIGHT,
) -> dict[str, dict[str, float]]:
    """Merge factor scores into existing tech/fund/data scores with fixed weights."""
    tech_w, fund_w, val_w, factor_w = _normalized_score_weights(factor_weight)

    updated: dict[str, dict[str, float]] = {}
    for ts_code, parts in existing_scores.items():
        tech = parts.get("tech_score", parts.get("tech", 0.0))
        fund = parts.get("fund_score", parts.get("fund", 0.0))
        val = parts.get("val_score", parts.get("val", parts.get("data_score", 0.0)))
        factor = factor_scores.get(ts_code, 50.0)  # neutral 50 if missing

        weighted_total = (
            tech * tech_w
            + fund * fund_w
            + val * val_w
            + factor * factor_w
        )

        updated[ts_code] = {
            "tech_score": tech,
            "fund_score": fund,
            "val_score": val,
            "factor_score": factor,
            "factor_weight": factor_weight,
            "total_score": round(weighted_total, 2),
        }

    return updated
