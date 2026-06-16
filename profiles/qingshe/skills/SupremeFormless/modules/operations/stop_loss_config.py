"""Shared stop-loss / trailing-profit parameter source.

The weekly backtest writes recommended parameters to ``config/stop_loss_config.json``.
Runtime strategy modules import this helper instead of carrying duplicated hard-coded
stop-loss constants.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

SUPREMEFORMLESS_ROOT = Path(__file__).resolve().parents[2]
STOP_LOSS_CONFIG_PATH = SUPREMEFORMLESS_ROOT / "config" / "stop_loss_config.json"

DEFAULT_STOP_LOSS_PARAMS: dict[str, float] = {
    "hard_stop_pct": 0.05,
    "trail_activate_pct": 0.08,
    "trail_drawdown_pct": 0.03,
}
STOP_LOSS_PARAM_KEYS = tuple(DEFAULT_STOP_LOSS_PARAMS.keys())


class StopLossConfigError(ValueError):
    """Raised when shared stop-loss config is malformed."""


def _coerce_pct(value: Any, key: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise StopLossConfigError(f"{key} must be a number, got {value!r}") from exc
    if not 0 < number < 1:
        raise StopLossConfigError(f"{key} must be between 0 and 1, got {number!r}")
    return round(number, 6)


def normalize_stop_loss_params(params: dict[str, Any]) -> dict[str, float]:
    """Return validated canonical stop-loss parameters."""
    normalized: dict[str, float] = {}
    for key in STOP_LOSS_PARAM_KEYS:
        source_value = params.get(key, DEFAULT_STOP_LOSS_PARAMS[key])
        normalized[key] = _coerce_pct(source_value, key)
    return normalized


def load_stop_loss_config(config_path: Path = STOP_LOSS_CONFIG_PATH) -> dict[str, float]:
    """Load shared stop-loss parameters, falling back to safe defaults if absent."""
    if not config_path.exists():
        return dict(DEFAULT_STOP_LOSS_PARAMS)
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise StopLossConfigError(f"Invalid JSON in {config_path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise StopLossConfigError(f"{config_path} must contain a JSON object")
    return normalize_stop_loss_params(payload)


def write_stop_loss_config(
    params: dict[str, Any],
    *,
    config_path: Path = STOP_LOSS_CONFIG_PATH,
    source: str = "backtest",
    updated_by: str = "run_all_strategies",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist validated stop-loss parameters to the shared JSON config."""
    normalized = normalize_stop_loss_params(params)
    payload: dict[str, Any] = {
        **normalized,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "updated_by": updated_by,
        "source": source,
    }
    if extra:
        payload.update(extra)

    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_suffix(f"{config_path.suffix}.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(config_path)
    return payload
