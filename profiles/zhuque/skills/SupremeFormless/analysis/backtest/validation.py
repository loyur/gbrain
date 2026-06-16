"""Validation helpers for SupremeFormless backtest runs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd


def monte_carlo_test(
    trades: Sequence[Any],
    initial_capital: float,
    n_simulations: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Permutation test by shuffling closed-trade PnL order."""
    pnls = _extract_trade_pnls(trades)
    if len(pnls) < 3:
        return {"error": "need at least 3 closed trades"}

    actual = _path_metrics(pnls, initial_capital)
    rng = np.random.default_rng(seed)
    simulated_sharpes: list[float] = []
    simulated_maxdd: list[float] = []
    for _ in range(int(n_simulations)):
        shuffled = rng.permutation(pnls)
        metrics = _path_metrics(shuffled, initial_capital)
        simulated_sharpes.append(float(metrics["sharpe"]))
        simulated_maxdd.append(float(metrics["max_drawdown"]))
    sim_sharpes = np.array(simulated_sharpes, dtype=float)
    sim_maxdd = np.array(simulated_maxdd, dtype=float)
    return {
        "actual_sharpe": round(float(actual["sharpe"]), 6),
        "actual_max_drawdown": round(float(actual["max_drawdown"]), 6),
        "p_value_sharpe": round(float((sim_sharpes <= actual["sharpe"]).mean()), 6),
        "p_value_max_drawdown": round(float((sim_maxdd >= actual["max_drawdown"]).mean()), 6),
        "simulated_sharpe_mean": round(float(sim_sharpes.mean()), 6),
        "simulated_sharpe_std": round(float(sim_sharpes.std(ddof=0)), 6),
        "simulated_sharpe_p05": round(float(np.percentile(sim_sharpes, 5)), 6),
        "simulated_sharpe_p95": round(float(np.percentile(sim_sharpes, 95)), 6),
        "n_simulations": int(n_simulations),
        "n_trades": len(pnls),
    }


def bootstrap_ci(
    equity_curve: Sequence[Any] | pd.Series,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Bootstrap CI for Sharpe / Calmar / Max Drawdown."""
    returns = _equity_returns(equity_curve)
    if len(returns) < 5:
        return {"error": "need at least 5 return observations"}

    observed = _metrics_from_returns(returns)
    rng = np.random.default_rng(seed)
    samples = {"sharpe": [], "calmar": [], "max_drawdown": []}
    for _ in range(int(n_bootstrap)):
        sample = rng.choice(returns, size=len(returns), replace=True)
        metrics = _metrics_from_returns(sample)
        for key in samples:
            samples[key].append(float(metrics[key]))
    result = {}
    for key, values in samples.items():
        arr = np.array(values, dtype=float)
        result[f"{key}_ci_90"] = _percentile_ci(arr, 0.90)
        result[f"{key}_ci_95"] = _percentile_ci(arr, 0.95)
        result[f"{key}_median"] = float(np.median(arr))
    result.update(
        {
            "observed": {key: float(value) for key, value in observed.items()},
            "n_bootstrap": int(n_bootstrap),
            "bootstrap_seed": int(seed),
        }
    )
    return result


def walk_forward_analysis(
    equity_curve: Sequence[Any] | pd.Series,
    trades: Sequence[Any] | None = None,
    train_window: int = 252,
    test_window: int = 63,
    sharpe_std_threshold: float = 0.5,
) -> dict[str, Any]:
    """Rolling walk-forward windows with stability diagnostics."""
    curve = _to_equity_series(equity_curve)
    if len(curve) < train_window + test_window:
        return {"error": f"need at least {train_window + test_window} bars"}

    metrics_by_window = []
    cursor = 0
    while cursor + train_window + test_window <= len(curve):
        train_start = max(0, cursor)
        train_end = train_start + train_window
        test_start = train_end
        test_end = min(test_start + test_window, len(curve))
        if test_end <= test_start:
            break
        train_slice = curve.iloc[train_start:train_end]
        test_slice = curve.iloc[test_start:test_end]
        if len(test_slice) < 2:
            break
        test_metrics = _window_metrics(test_slice)
        test_metrics.update(
            {
                "window": len(metrics_by_window) + 1,
                "train_start": train_slice.index[0].strftime("%Y-%m-%d"),
                "train_end": train_slice.index[-1].strftime("%Y-%m-%d"),
                "test_start": test_slice.index[0].strftime("%Y-%m-%d"),
                "test_end": test_slice.index[-1].strftime("%Y-%m-%d"),
                "trade_count": _count_trades_in_window(trades, test_slice.index[0], test_slice.index[-1]),
            }
        )
        metrics_by_window.append(test_metrics)
        cursor += test_window

    if not metrics_by_window:
        return {"error": "not enough bars for walk-forward slicing"}

    sharpe_values = np.array([item["sharpe"] for item in metrics_by_window], dtype=float)
    maxdd_values = np.array([item["max_drawdown"] for item in metrics_by_window], dtype=float)
    stability = bool(np.all(~np.isnan(sharpe_values)) and (np.std(sharpe_values, ddof=0) <= sharpe_std_threshold))
    return {
        "n_windows": len(metrics_by_window),
        "sharpe_std": float(np.std(sharpe_values, ddof=0)),
        "max_drawdown_std": float(np.std(maxdd_values, ddof=0)),
        "is_stable": stability,
        "volatility_flag": "信号不稳定" if not stability else "稳定",
        "windows": metrics_by_window,
    }


def run_validation(
    result: Any,
    *,
    monte_carlo: Mapping[str, Any] | bool = True,
    bootstrap: Mapping[str, Any] | bool = True,
    walk_forward: Mapping[str, Any] | bool = True,
) -> dict[str, Any]:
    """Run optional validation set by a config map or booleans."""
    output: dict[str, Any] = {}
    equity = _extract_equity_from_result(result)

    if monte_carlo:
        mc_cfg = monte_carlo if isinstance(monte_carlo, Mapping) else {}
        output["monte_carlo"] = monte_carlo_test(
            result.trade_records,
            float(result.initial_capital),
            n_simulations=int(mc_cfg.get("n_simulations", 1000)),
            seed=int(mc_cfg.get("seed", 42)),
        )
    if bootstrap:
        bs_cfg = bootstrap if isinstance(bootstrap, Mapping) else {}
        output["bootstrap"] = bootstrap_ci(
            equity,
            n_bootstrap=int(bs_cfg.get("n_bootstrap", 1000)),
            seed=int(bs_cfg.get("seed", 42)),
        )
    if walk_forward:
        wf_cfg = walk_forward if isinstance(walk_forward, Mapping) else {}
        output["walk_forward"] = walk_forward_analysis(
            equity,
            trades=result.trade_records,
            train_window=int(wf_cfg.get("train_window", 252)),
            test_window=int(wf_cfg.get("test_window", 63)),
            sharpe_std_threshold=float(wf_cfg.get("sharpe_std_threshold", 0.5)),
        )
    output["validated_at"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    return output


def _extract_trade_pnls(trades: Sequence[Any]) -> np.ndarray:
    values = []
    for row in trades:
        pnl = getattr(row, "pnl", None)
        if pnl is None:
            continue
        try:
            values.append(float(pnl))
        except (TypeError, ValueError):
            continue
    return np.array(values, dtype=float)


def _path_metrics(pnls: np.ndarray, initial_capital: float) -> dict[str, float]:
    equity = np.array([float(initial_capital)], dtype=float)
    for pnl in pnls:
        equity = np.append(equity, equity[-1] + float(pnl))
    returns = np.diff(equity) / np.where(np.array(equity[:-1]) == 0, 1.0, equity[:-1])
    sharpe = _annualized_sharpe(returns)
    max_dd = _max_drawdown(equity)
    calmar = (equity[-1] / equity[0] - 1.0) / abs(max_dd) if max_dd != 0 else 0.0
    return {
        "sharpe": float(sharpe),
        "max_drawdown": float(max_dd),
        "calmar": float(calmar),
    }


def _metrics_from_returns(returns: np.ndarray) -> dict[str, float]:
    sharpe = _annualized_sharpe(returns)
    curve = _returns_to_equity(returns, 1.0)
    max_dd = _max_drawdown(curve)
    calmar = (curve[-1] - 1.0) / abs(max_dd) if max_dd != 0 else 0.0
    return {
        "sharpe": float(sharpe),
        "max_drawdown": float(max_dd),
        "calmar": float(calmar),
    }


def _equity_returns(equity_curve: Sequence[Any] | pd.Series) -> np.ndarray:
    curve = _to_equity_series(equity_curve)
    returns = curve.pct_change().dropna().to_numpy(dtype=float)
    if returns.size == 0:
        return np.array([], dtype=float)
    return returns


def _to_equity_series(values: Sequence[Any] | pd.Series) -> pd.Series:
    if isinstance(values, pd.Series):
        return pd.Series(values).sort_index()
    if isinstance(values, list) and values and isinstance(values[0], dict):
        frame = pd.DataFrame(values)
        if "trade_date" in frame.columns and "net_value" in frame.columns:
            frame = frame[["trade_date", "net_value"]].copy()
            frame["trade_date"] = pd.to_datetime(frame["trade_date"])
            frame = frame.set_index("trade_date")
            return pd.Series(frame["net_value"].astype(float)).sort_index()
    if isinstance(values, list) and len(values) > 0:
        return pd.Series(values).astype(float)
    return pd.Series(dtype=float)


def _returns_to_equity(returns: np.ndarray, initial_capital: float = 1.0) -> np.ndarray:
    equity = np.array([float(initial_capital)], dtype=float)
    for value in returns:
        equity = np.append(equity, equity[-1] * (1.0 + float(value)))
    return equity


def _annualized_sharpe(returns: np.ndarray, bars_per_year: int = 252) -> float:
    if returns.size <= 1:
        return 0.0
    std = returns.std(ddof=0)
    if std <= 0:
        return 0.0
    return float(np.mean(returns) / std * (bars_per_year ** 0.5))


def _max_drawdown(equity: np.ndarray) -> float:
    if equity.size == 0:
        return 0.0
    peaks = np.maximum.accumulate(equity)
    return float(np.min((equity - peaks) / np.where(peaks == 0, 1.0, peaks)))


def _percentile_ci(values: np.ndarray, confidence: float) -> list[float]:
    alpha = 1 - confidence
    lower = float(np.percentile(values, (alpha / 2) * 100))
    upper = float(np.percentile(values, (1 - alpha / 2) * 100))
    return [round(lower, 6), round(upper, 6)]


def _window_metrics(curve: pd.Series) -> dict[str, float]:
    returns = curve.pct_change().dropna().to_numpy(dtype=float)
    metrics = _metrics_from_returns(returns)
    return {
        "sharpe": round(metrics["sharpe"], 6),
        "max_drawdown": round(metrics["max_drawdown"], 6),
        "calmar": round(metrics["calmar"], 6),
        "return": round(float(curve.iloc[-1] / curve.iloc[0] - 1.0), 6),
    }


def _count_trades_in_window(
    trades: Sequence[Any] | None,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> int:
    if not trades:
        return 0
    total = 0
    start_value = start.date()
    end_value = end.date()
    for trade in trades:
        trade_date = getattr(trade, "trade_date", "")
        if not trade_date:
            continue
        try:
            parsed = pd.to_datetime(trade_date).date()
        except (TypeError, ValueError):
            continue
        if start_value <= parsed <= end_value and getattr(trade, "pnl", None) is not None:
            total += 1
        elif start_value <= parsed <= end_value:
            total += 1
    return total


def _extract_equity_from_result(result: Any) -> pd.Series:
    curve = getattr(result, "net_value_curve", [])
    return _to_equity_series(curve)
