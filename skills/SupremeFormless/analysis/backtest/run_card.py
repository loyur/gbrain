"""Run card writer for SupremeFormless backtests."""

from __future__ import annotations

import csv
import hashlib
import json
import inspect
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from skills.SupremeFormless.backtest.core.backtest_engine import BacktestResult


SCHEMA_VERSION = "0.1"


def create_run_card(
    result: BacktestResult,
    config: Mapping[str, Any],
    strategy: Any,
    run_dir: Path | str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Create a run card directory for one backtest run."""
    run_dir = _resolve_run_dir(strategy, run_dir, run_id)
    run_dir.mkdir(parents=True, exist_ok=True)

    config_path = run_dir / "config.json"
    config_path.write_text(
        _dumps_json(dict(config)),
        encoding="utf-8",
    )

    _copy_signal_source(strategy, run_dir)
    run_id = run_id or _resolve_run_id(strategy)
    metrics_path = run_dir / "metrics.json"
    metrics_payload = _prepare_metrics(result, run_id)
    metrics_path.write_text(_dumps_json(metrics_payload), encoding="utf-8")

    equity_path = run_dir / "equity.csv"
    _write_equity_csv(equity_path, result.net_value_curve)

    trades_path = run_dir / "trades.csv"
    _write_trades_csv(trades_path, result.trade_records)

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata = {
        "run_id": run_id,
        "timestamp": timestamp,
        "strategy_name": result.strategy_name,
        "run_dir": str(run_dir),
        "config": dict(config),
        "schema_version": SCHEMA_VERSION,
        "metrics_path": str(metrics_path.name),
        "equity_path": str(equity_path.name),
        "trades_path": str(trades_path.name),
        "signal_engine_path": "signal_engine.py",
        "artifacts": [
            _artifact(run_dir / "config.json"),
            _artifact(run_dir / "signal_engine.py"),
            _artifact(run_dir / "metrics.json"),
            _artifact(run_dir / "equity.csv"),
            _artifact(run_dir / "trades.csv"),
        ],
    }
    metadata_path = run_dir / "metadata.json"
    metadata_path.write_text(_dumps_json(metadata), encoding="utf-8")
    return metadata


def _resolve_run_id(strategy: Any, stamp: str | None = None) -> str:
    strategy_name = _safe_name(getattr(strategy, "get_name", lambda: "strategy")())
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"{stamp}_{strategy_name}_001"


def _resolve_run_dir(
    strategy: Any,
    run_dir: Path | str | None,
    run_id: str | None,
) -> Path:
    if run_dir is not None:
        return Path(run_dir)
    root = Path(__file__).resolve().parents[1] / "runs"
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    base_run_id = run_id or _resolve_run_id(strategy, stamp=stamp)
    candidate = root / base_run_id
    if not candidate.exists():
        return candidate
    for index in range(2, 1000):
        suffix = f"{base_run_id}_{index:03d}"
        path = root / suffix
        if not path.exists():
            return path
    raise RuntimeError("unable to generate unique run directory")


def _resolve_signal_path(strategy: Any) -> Path | None:
    source_file = inspect.getsourcefile(strategy)
    if source_file is None:
        source_file = inspect.getsourcefile(strategy.__class__)
    if source_file is None:
        return None
    source_path = Path(source_file)
    return source_path if source_path.is_file() else None


def _copy_signal_source(strategy: Any, run_dir: Path) -> None:
    target = run_dir / "signal_engine.py"
    source = _resolve_signal_path(strategy)
    if source is None:
        target.write_text("# signal engine source unavailable\n", encoding="utf-8")
        return
    try:
        shutil.copy2(source, target)
    except OSError:
        target.write_text(f"# copy failed: {source}\n", encoding="utf-8")


def _prepare_metrics(result: BacktestResult, run_id: str) -> dict[str, Any]:
    payload = dict(result.metrics)
    payload.update(
        {
            "strategy_name": result.strategy_name,
            "start_date": result.start_date,
            "end_date": result.end_date,
            "initial_capital": result.initial_capital,
            "final_value": result.final_value,
            "total_return": result.total_return,
            "annualized_return": result.annualized_return,
            "max_drawdown": result.max_drawdown,
            "win_rate": result.win_rate,
            "trade_count": result.trade_count,
            "run_id": run_id,
        }
    )
    return payload


def _artifact(path: Path) -> dict[str, Any]:
    return {
        "path": path.name,
        "size_bytes": path.stat().st_size,
        "sha256": _sha256(path),
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_equity_csv(path: Path, net_value_curve: list[dict[str, float | str]]) -> None:
    if not net_value_curve:
        path.write_text("trade_date,net_value,cash\n", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["trade_date", "net_value", "cash"], extrasaction="ignore"
        )
        writer.writeheader()
        writer.writerows(_normalised_curve_rows(net_value_curve))


def _write_trades_csv(path: Path, trade_records: list[Any]) -> None:
    frame = pd.DataFrame([_record_to_dict(item) for item in trade_records])
    if frame.empty:
        frame = pd.DataFrame(columns=["trade_date", "action", "symbol", "price", "shares", "amount", "fee", "cash_after", "reason", "pnl"])
        frame.to_csv(path, index=False)
        return
    frame.to_csv(path, index=False)


def _record_to_dict(item: Any) -> dict[str, Any]:
    if hasattr(item, "__dict__"):
        data = dict(item.__dict__)
    else:
        data = {}
    if "reason" not in data and hasattr(item, "reason"):
        data["reason"] = getattr(item, "reason")
    return data


def _normalised_curve_rows(rows: list[dict[str, float | str]]) -> list[dict[str, str]]:
    return [
        {
            "trade_date": str(item.get("trade_date", "")),
            "net_value": item.get("net_value", 0),
            "cash": item.get("cash", 0),
        }
        for item in rows
    ]


def _safe_name(value: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "_" for ch in str(value)).strip("_")[:48] or "strategy"


def _dumps_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n"
