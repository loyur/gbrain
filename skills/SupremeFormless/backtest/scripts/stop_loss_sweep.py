#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stop Loss Parameter Sweep Backtest for SupremeFormless.

Implements the 17-step execution checklist from
stop_loss_sweep_design_2026-06-19.md §11.

Read-only: only SELECT queries against the database. Does not modify
backtest/strategies/ constants or any live accounting tables.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Literal

import numpy as np
import pandas as pd
import psycopg

# ── Path setup ──────────────────────────────────────────────────
_SKILL_ROOT = Path(__file__).resolve().parents[2]   # skills/SupremeFormless
_WORKSPACE = _SKILL_ROOT.parents[1]                  # skills/
for _p in (str(_WORKSPACE), str(_SKILL_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from skills.SupremeFormless.core.settings import get_db_url  # noqa: E402

# ── Constants (DO NOT import from strategies/) ──────────────────
BUY_TYPES = {"买入", "buy", "融资买入"}
SELL_TYPES = {"卖出", "sell", "卖出（还款）"}

TRADE_FEE_RATE = 0.000135   # 0.0135%, buy + sell
STAMP_TAX_RATE = 0.0005     # 0.05%, sell only
DEFAULT_SLIPPAGE_RATE = 0.0005  # 5 bp

FIXED_STOP_GRID = [0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10, 0.12, 0.15, 0.20]
ATR_STOP_GRID = [1.0, 1.5, 2.0, 2.5, 3.0, 3.5]
SLIPPAGE_GRID = [0.0, 0.0005, 0.0010]  # 0 / 5bp / 10bp

# 8 codes excluded: OHLC / adj_factor missing from stock_daily / stock_adj_factor
EXCLUDED_TS_CODES: set[str] = {
    "159850.SZ",  # H股50 ETF
    "513330.SH",  # 恒生互联 ETF
    "513120.SH",  # HK创新药 ETF
    "835305.BJ",  # 云创数据
    "873576.BJ",  # 天力复合
    "159920.SZ",  # 恒生ETF
    "835640.BJ",  # 富士达
    "118027.SH",  # 宏图转债
}

TriggerMode = Literal["close_next_open", "low_touch"]
StopMode = Literal["fixed", "atr"]

REPORT_DIR = Path("/Users/loyuruan/.hermes/skills/SupremeFormless/backtest/reports")


# ── Data structures ─────────────────────────────────────────────

@dataclass
class SweepParams:
    stop_mode: StopMode = "fixed"
    hard_stop_pct: float | None = None
    atr_multiple: float | None = None
    trigger_mode: TriggerMode = "close_next_open"
    slippage_rate: float = DEFAULT_SLIPPAGE_RATE
    label: str = ""

    def key(self) -> str:
        if self.stop_mode == "fixed":
            pct = f"{self.hard_stop_pct:.2%}" if self.hard_stop_pct else "none"
            return f"fixed_{pct}_{self.trigger_mode}_{self.slippage_rate:.4f}"
        return f"atr_{self.atr_multiple}_{self.trigger_mode}_{self.slippage_rate:.4f}"


@dataclass
class LotEpisode:
    lot_id: str
    ts_code: str
    name: str | None
    entry_dt: datetime
    entry_price_raw: float
    shares: int
    buy_fee: float
    gross_buy_cost: float          # entry_price_raw * shares + buy_fee
    actual_exit_dt: datetime | None = None
    actual_exit_price_raw: float | None = None
    actual_exit_shares: int | None = None
    status: str = "open"           # open / closed
    source_trade_id: str | None = None
    # internal fields set during attach
    _entry_idx: int | None = field(default=None, repr=False)
    _adj_factor_entry: float | None = field(default=None, repr=False)


@dataclass
class SimResult:
    lot_id: str
    ts_code: str
    name: str | None
    entry_dt: datetime
    exit_dt: datetime | None
    shares: int
    entry_price_raw: float
    exit_price_raw: float | None
    gross_buy: float
    gross_sell: float | None
    net_proceeds: float | None
    net_pnl: float | None
    return_pct: float | None
    holding_days: int | None
    stop_trigger_days: int | None
    exit_reason: str
    stop_line_adj: float | None
    trigger_date: str | None
    execution_price: float | None
    # group keys
    holding_bucket: str = ""
    vol_bucket: str = ""
    actual_pnl_bucket: str = ""
    year: int = 0
    atr14_pct_at_entry: float | None = None
    # params
    stop_pct: float | None = None
    trigger_mode: str = ""
    slippage_rate: float = 0.0
    stop_mode: str = "fixed"


# ── DB functions (read-only) ────────────────────────────────────

def open_conn() -> psycopg.Connection:
    return psycopg.connect(get_db_url())


def load_stock_trades(conn: psycopg.Connection, start_date: str, end_date: str) -> pd.DataFrame:
    sql = """
        SELECT id, ts_code, name, trade_type, price, quantity, trade_date
        FROM public.stock_trades
        WHERE trade_date::date BETWEEN %s::date AND %s::date
          AND trade_type IN ('买入','卖出','buy','sell','融资买入','卖出（还款）')
        ORDER BY trade_date ASC, id ASC;
    """
    return pd.read_sql(sql, conn, params=(start_date, end_date))


def load_portfolio_holding(conn: psycopg.Connection) -> pd.DataFrame:
    sql = """
        SELECT id, ts_code, name, shares, cost_price, buy_date, sell_date, status, update_time
        FROM public.portfolio_holding
        WHERE status IN ('active','closed','pending_close')
        ORDER BY ts_code, buy_date NULLS LAST, id;
    """
    return pd.read_sql(sql, conn)


# ── Trade normalisation ─────────────────────────────────────────

def normalize_trades(trades: pd.DataFrame) -> pd.DataFrame:
    df = trades.copy()
    df["side"] = df["trade_type"].map(
        lambda x: "buy" if x in BUY_TYPES else "sell" if x in SELL_TYPES else None
    )
    unknown = df.loc[df["side"].isna(), "trade_type"].drop_duplicates().tolist()
    if unknown:
        raise ValueError(f"unknown trade_type values: {unknown}")
    df["trade_dt"] = pd.to_datetime(df["trade_date"])
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").astype(int).abs()
    df = df[df["quantity"] > 0]
    df = df[df["price"] > 0]
    return df.sort_values(["trade_dt", "id"]).reset_index(drop=True)


# ── FIFO lot construction ───────────────────────────────────────

def build_fifo_lots(trades: pd.DataFrame) -> tuple[list[LotEpisode], list[dict]]:
    """Build FIFO lots from trades.
    Returns (episodes, anomalies).
    Anomalies are sells that exceed available open lots (data quality issues).
    These are logged but don't block the sweep.
    """
    open_queues: dict[str, list[LotEpisode]] = defaultdict(list)
    episodes: list[LotEpisode] = []
    anomalies: list[dict] = []

    for row in trades.itertuples(index=False):
        ts_code = row.ts_code
        side = row.side
        qty = int(row.quantity)
        price = float(row.price)
        trade_dt = row.trade_dt.to_pydatetime() if hasattr(row.trade_dt, "to_pydatetime") else row.trade_dt

        if side == "buy":
            gross = price * qty
            buy_fee = gross * TRADE_FEE_RATE
            lot = LotEpisode(
                lot_id=f"{ts_code}-{row.id}",
                ts_code=ts_code,
                name=getattr(row, "name", None),
                entry_dt=trade_dt,
                entry_price_raw=price,
                shares=qty,
                buy_fee=buy_fee,
                gross_buy_cost=gross + buy_fee,
                source_trade_id=str(row.id),
            )
            open_queues[ts_code].append(lot)
            episodes.append(lot)
            continue

        # sell — FIFO consume
        remaining = qty
        queue = open_queues.setdefault(ts_code, [])
        while remaining > 0 and queue:
            lot = queue[0]
            matched = min(lot.shares, remaining)
            if matched < lot.shares:
                ratio_closed = matched / lot.shares
                closed_fee = lot.buy_fee * ratio_closed
                closed_cost = lot.gross_buy_cost * ratio_closed
                closed = LotEpisode(
                    lot_id=f"{lot.lot_id}-part-{matched}",
                    ts_code=lot.ts_code,
                    name=lot.name,
                    entry_dt=lot.entry_dt,
                    entry_price_raw=lot.entry_price_raw,
                    shares=matched,
                    buy_fee=closed_fee,
                    gross_buy_cost=closed_cost,
                    source_trade_id=lot.source_trade_id,
                )
                lot.shares -= matched
                lot.buy_fee = lot.buy_fee * (1 - ratio_closed)
                lot.gross_buy_cost = lot.gross_buy_cost * (1 - ratio_closed)
                episodes.append(closed)
                target = closed
            else:
                target = lot
                queue.pop(0)

            target.actual_exit_dt = trade_dt
            target.actual_exit_price_raw = price
            target.actual_exit_shares = matched
            target.status = "closed"
            remaining -= matched

        if remaining > 0:
            # Sell exceeds available open lots — pre-window position or data anomaly.
            # Record anomaly; do NOT crash.
            anomalies.append({
                "ts_code": ts_code,
                "sell_id": int(row.id),
                "sell_qty": qty,
                "unmatched_qty": remaining,
                "trade_dt": str(trade_dt),
            })

    return episodes, anomalies


def validate_fifo_vs_holdings(
    lots: list[LotEpisode], holdings: pd.DataFrame
) -> dict[str, Any]:
    """Compare FIFO remaining shares with portfolio_holding active/pending_close."""
    fifo_open: dict[str, int] = defaultdict(int)
    for lot in lots:
        if lot.status == "open":
            fifo_open[lot.ts_code] += lot.shares

    ho = holdings[holdings["status"].isin(["active", "pending_close"])].copy()
    ho["shares"] = pd.to_numeric(ho["shares"], errors="coerce").fillna(0).astype(int)
    ho_by_code = ho.groupby("ts_code")["shares"].sum().to_dict()

    all_codes = sorted(set(fifo_open) | set(ho_by_code))
    mismatches = []
    for code in all_codes:
        f = fifo_open.get(code, 0)
        h = ho_by_code.get(code, 0)
        if f != h:
            mismatches.append({"ts_code": code, "fifo_open": f, "holdings": h, "diff": f - h})

    return {
        "total_open_codes_fifo": len(fifo_open),
        "total_open_codes_holdings": len(ho_by_code),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:50],
    }


# ── Market data ─────────────────────────────────────────────────

def fetch_ohlcv(
    conn: psycopg.Connection,
    ts_codes: list[str],
    start_date: str,
    end_date: str,
    warmup_days: int = 60,
) -> pd.DataFrame:
    # warmup_days is a safe integer constant, not user input — inline it
    sql = f"""
        SELECT
            d.ts_code,
            d.trade_date::date AS trade_date,
            d.open::float  AS open_raw,
            d.high::float  AS high_raw,
            d.low::float   AS low_raw,
            d.close::float AS close_raw,
            COALESCE(a.adj_factor::float, 1.0) AS adj_factor,
            d.vol::float   AS volume
        FROM public.stock_daily d
        LEFT JOIN public.stock_adj_factor a
          ON a.ts_code = d.ts_code
         AND REPLACE(a.trade_date::text, '-', '') = REPLACE(d.trade_date::text, '-', '')
        WHERE d.ts_code = ANY(%s)
          AND d.trade_date::date BETWEEN (%s::date - INTERVAL '{int(warmup_days)} days') AND %s::date
        ORDER BY d.ts_code, d.trade_date;
    """
    return pd.read_sql(sql, conn, params=(ts_codes, start_date, end_date))


def _to_date(v) -> date:
    """Normalize various date representations to a date object."""
    if isinstance(v, date) and not isinstance(v, datetime):
        return v
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, str):
        return datetime.strptime(v[:10], "%Y-%m-%d").date()
    return v


def build_bars_index(bars: pd.DataFrame) -> dict[str, dict]:
    """Pre-index bars per ts_code for fast lookup."""
    result: dict[str, dict] = {}
    for ts_code, grp in bars.groupby("ts_code"):
        grp = grp.sort_values("trade_date").reset_index(drop=True)
        dates = np.array([_to_date(v) for v in grp["trade_date"].values])
        result[ts_code] = {
            "dates": dates,
            "date_to_idx": {d: i for i, d in enumerate(dates)},
            "open_raw": grp["open_raw"].values.astype(float),
            "high_raw": grp["high_raw"].values.astype(float),
            "low_raw": grp["low_raw"].values.astype(float),
            "close_raw": grp["close_raw"].values.astype(float),
            "adj_factor": grp["adj_factor"].values.astype(float),
        }
    return result


def attach_entry_adjusted_price(lots: list[LotEpisode], bars_index: dict[str, dict]) -> None:
    """For each lot, find adj_factor at entry date and entry_idx in the bars array."""
    for lot in lots:
        bi = bars_index.get(lot.ts_code)
        if bi is None:
            continue
        entry_date = lot.entry_dt.date()
        idx = bi["date_to_idx"].get(entry_date)
        if idx is None:
            dates = bi["dates"]
            valid = [i for i, d in enumerate(dates) if d <= entry_date]
            idx = valid[-1] if valid else None
        lot._entry_idx = idx
        if idx is not None:
            lot._adj_factor_entry = float(bi["adj_factor"][idx])
        else:
            lot._adj_factor_entry = None


def add_atr_and_vol_features(bars_index: dict[str, dict]) -> None:
    """Compute ATR14, ATR14/pct, rv20 per symbol. Mutates bars_index in place."""
    for ts_code, bi in bars_index.items():
        close = bi["close_raw"]
        high = bi["high_raw"]
        low = bi["low_raw"]
        n = len(close)
        if n < 2:
            bi["atr14"] = np.full(n, np.nan)
            bi["atr14_pct"] = np.full(n, np.nan)
            bi["rv20"] = np.full(n, np.nan)
            continue

        prev_close = np.empty(n)
        prev_close[0] = close[0]
        prev_close[1:] = close[:-1]

        tr = np.maximum.reduce([
            np.abs(high - low),
            np.abs(high - prev_close),
            np.abs(low - prev_close),
        ])
        atr14 = _rolling_mean(tr, 14, min_periods=5)
        atr14_pct = np.where(close > 0, atr14 / close, np.nan)

        rets = np.empty(n)
        rets[0] = 0.0
        rets[1:] = np.where(close[:-1] > 0,
                            (close[1:] - close[:-1]) / close[:-1], 0.0)
        rv20 = _rolling_std(rets, 20, min_periods=10)

        bi["atr14"] = atr14
        bi["atr14_pct"] = atr14_pct
        bi["rv20"] = rv20


def _rolling_mean(arr: np.ndarray, window: int, min_periods: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan)
    cumsum = np.cumsum(np.nan_to_num(arr, nan=0.0))
    for i in range(n):
        lo = max(0, i - window + 1)
        cnt = i - lo + 1
        if cnt >= min_periods:
            s = cumsum[i] - (cumsum[lo - 1] if lo > 0 else 0.0)
            out[i] = s / cnt
    return out


def _rolling_std(arr: np.ndarray, window: int, min_periods: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan)
    for i in range(min_periods - 1, n):
        lo = max(0, i - window + 1)
        chunk = arr[lo:i + 1]
        if len(chunk) >= min_periods:
            out[i] = np.std(chunk, ddof=1) if len(chunk) > 1 else 0.0
    return out


def get_entry_features(lot: LotEpisode, bars_index: dict[str, dict]) -> dict[str, Any]:
    bi = bars_index.get(lot.ts_code)
    if bi is None or lot._entry_idx is None:
        return {"atr14_pct_at_entry": None, "rv20_at_entry": None, "vol_bucket": "unknown"}
    idx = lot._entry_idx
    if idx >= len(bi["atr14_pct"]):
        return {"atr14_pct_at_entry": None, "rv20_at_entry": None, "vol_bucket": "unknown"}
    atr14_pct = float(bi["atr14_pct"][idx])
    if math.isnan(atr14_pct):
        vol_bucket = "unknown"
    elif atr14_pct < 0.02:
        vol_bucket = "low_vol"
    elif atr14_pct < 0.04:
        vol_bucket = "mid_vol"
    else:
        vol_bucket = "high_vol"
    rv20_val = float(bi["rv20"][idx]) if idx < len(bi["rv20"]) else None
    return {
        "atr14_pct_at_entry": atr14_pct if not math.isnan(atr14_pct) else None,
        "rv20_at_entry": rv20_val,
        "vol_bucket": vol_bucket,
    }


# ── Stop detection ──────────────────────────────────────────────

def detect_stop_event(
    lot: LotEpisode,
    bi: dict,
    params: SweepParams,
) -> dict | None:
    """Detect earliest stop trigger within the lot's holding window.
    T+1: detection starts from entry_idx + 1.
    """
    entry_idx = lot._entry_idx
    if entry_idx is None:
        return None

    adj_entry = lot._adj_factor_entry
    if adj_entry is None or adj_entry <= 0:
        return None

    dates = bi["dates"]
    open_raw = bi["open_raw"]
    low_raw = bi["low_raw"]
    close_raw = bi["close_raw"]
    adj_factor = bi["adj_factor"]
    n = len(dates)

    actual_exit_date = lot.actual_exit_dt.date() if lot.actual_exit_dt else None
    end_idx = n
    if actual_exit_date is not None:
        ae_idx = bi["date_to_idx"].get(actual_exit_date)
        if ae_idx is not None:
            end_idx = ae_idx + 1

    if params.stop_mode == "fixed":
        stop_line_adj = lot.entry_price_raw * (1.0 - params.hard_stop_pct)
    elif params.stop_mode == "atr":
        atr14_at_entry = float(bi["atr14"][entry_idx]) if entry_idx < n else None
        if atr14_at_entry is None or math.isnan(atr14_at_entry) or atr14_at_entry <= 0:
            return None
        stop_line_adj = lot.entry_price_raw - params.atr_multiple * atr14_at_entry
    else:
        return None

    if stop_line_adj <= 0:
        return None

    for i in range(entry_idx + 1, min(end_idx, n)):
        af_t = adj_factor[i]
        if af_t <= 0:
            continue
        ratio_t = af_t / adj_entry
        close_adj = close_raw[i] * ratio_t
        low_adj = low_raw[i] * ratio_t
        open_adj = open_raw[i] * ratio_t

        if params.trigger_mode == "close_next_open":
            if close_adj <= stop_line_adj:
                exec_idx = i + 1
                if exec_idx >= n:
                    return None
                exec_price_raw = float(open_raw[exec_idx])
                if exec_price_raw <= 0:
                    return None
                return {
                    "trigger_date": dates[i],
                    "execution_date": dates[exec_idx],
                    "trigger_price_adj": close_adj,
                    "stop_line_adj": stop_line_adj,
                    "execution_price_raw": exec_price_raw,
                    "days_to_trigger": i - entry_idx,
                    "exec_idx": exec_idx,
                }

        elif params.trigger_mode == "low_touch":
            if low_adj <= stop_line_adj:
                if open_adj <= stop_line_adj:
                    exec_price_raw = float(open_raw[i])
                else:
                    exec_price_raw = stop_line_adj / ratio_t
                if exec_price_raw <= 0:
                    return None
                return {
                    "trigger_date": dates[i],
                    "execution_date": dates[i],
                    "trigger_price_adj": close_adj,
                    "stop_line_adj": stop_line_adj,
                    "execution_price_raw": exec_price_raw,
                    "days_to_trigger": i - entry_idx,
                    "exec_idx": i,
                }

    return None


# ── Simulation ──────────────────────────────────────────────────

def simulate_lot(
    lot: LotEpisode,
    bi: dict | None,
    params: SweepParams,
    cutoff_date: date,
) -> SimResult:
    if bi is None or lot._entry_idx is None:
        return _make_result(lot, "missing_data", params)

    stop_event = detect_stop_event(lot, bi, params)

    actual_dt = lot.actual_exit_dt
    stop_exec_date = stop_event["execution_date"] if stop_event else None

    if actual_dt is not None:
        actual_date = actual_dt.date()
        if stop_exec_date is None or actual_date <= stop_event["trigger_date"]:
            return _make_actual_exit_result(lot, bi, params, cutoff_date)

    if stop_event is not None:
        return _make_stop_result(lot, stop_event, params, cutoff_date)

    return _make_censored_result(lot, bi, params, cutoff_date)


def _make_result(
    lot: LotEpisode,
    exit_reason: str,
    params: SweepParams,
    exit_dt: datetime | None = None,
    exit_price_raw: float | None = None,
    gross_sell: float | None = None,
    net_proceeds: float | None = None,
    net_pnl: float | None = None,
    return_pct: float | None = None,
    holding_days: int | None = None,
    stop_trigger_days: int | None = None,
    stop_line_adj: float | None = None,
    trigger_date: str | None = None,
    execution_price: float | None = None,
) -> SimResult:
    return SimResult(
        lot_id=lot.lot_id, ts_code=lot.ts_code, name=lot.name,
        entry_dt=lot.entry_dt, exit_dt=exit_dt, shares=lot.shares,
        entry_price_raw=lot.entry_price_raw, exit_price_raw=exit_price_raw,
        gross_buy=lot.gross_buy_cost, gross_sell=gross_sell,
        net_proceeds=net_proceeds, net_pnl=net_pnl,
        return_pct=return_pct, holding_days=holding_days,
        stop_trigger_days=stop_trigger_days, exit_reason=exit_reason,
        stop_line_adj=stop_line_adj, trigger_date=trigger_date,
        execution_price=execution_price,
        stop_pct=params.hard_stop_pct, trigger_mode=params.trigger_mode,
        slippage_rate=params.slippage_rate, stop_mode=params.stop_mode,
    )


def _make_actual_exit_result(lot, bi, params, cutoff_date):
    exit_price = lot.actual_exit_price_raw
    gross_sell = exit_price * lot.shares
    fee = gross_sell * TRADE_FEE_RATE
    stamp = gross_sell * STAMP_TAX_RATE
    net_proceeds = gross_sell - fee - stamp
    net_pnl = net_proceeds - lot.gross_buy_cost
    ret = net_pnl / lot.gross_buy_cost if lot.gross_buy_cost else None
    hd = _holding_days(lot.entry_dt.date(), lot.actual_exit_dt.date(), bi)
    return _make_result(
        lot, "actual_exit_before_stop", params,
        exit_dt=lot.actual_exit_dt, exit_price_raw=exit_price,
        gross_sell=gross_sell, net_proceeds=net_proceeds, net_pnl=net_pnl,
        return_pct=ret, holding_days=hd,
    )


def _make_stop_result(lot, stop_event, params, cutoff_date):
    exec_price_raw = stop_event["execution_price_raw"]
    exec_price_adj = exec_price_raw * (1.0 - params.slippage_rate)
    gross_sell = exec_price_adj * lot.shares
    fee = gross_sell * TRADE_FEE_RATE
    stamp = gross_sell * STAMP_TAX_RATE
    net_proceeds = gross_sell - fee - stamp
    net_pnl = net_proceeds - lot.gross_buy_cost
    ret = net_pnl / lot.gross_buy_cost if lot.gross_buy_cost else None
    exec_dt = datetime.combine(stop_event["execution_date"], datetime.min.time())
    hd = _holding_days(lot.entry_dt.date(), stop_event["execution_date"], None)
    return _make_result(
        lot, "stop_loss", params,
        exit_dt=exec_dt, exit_price_raw=exec_price_raw,
        gross_sell=gross_sell, net_proceeds=net_proceeds, net_pnl=net_pnl,
        return_pct=ret, holding_days=hd,
        stop_trigger_days=stop_event["days_to_trigger"],
        stop_line_adj=stop_event["stop_line_adj"],
        trigger_date=str(stop_event["trigger_date"]),
        execution_price=exec_price_adj,
    )


def _make_censored_result(lot, bi, params, cutoff_date):
    last_close = None
    if bi is not None and len(bi["close_raw"]) > 0:
        last_close = float(bi["close_raw"][-1])
    gross_sell = last_close * lot.shares if last_close else None
    net_proceeds = None
    net_pnl = None
    ret = None
    if gross_sell is not None:
        fee = gross_sell * TRADE_FEE_RATE
        stamp = gross_sell * STAMP_TAX_RATE
        net_proceeds = gross_sell - fee - stamp
        net_pnl = net_proceeds - lot.gross_buy_cost
        ret = net_pnl / lot.gross_buy_cost if lot.gross_buy_cost else None
    return _make_result(
        lot, "censored_open", params,
        exit_dt=None, exit_price_raw=last_close,
        gross_sell=gross_sell, net_proceeds=net_proceeds, net_pnl=net_pnl,
        return_pct=ret, holding_days=None,
    )


def _holding_days(entry_date: date, exit_date: date, bi) -> int | None:
    if bi is not None:
        ei = bi["date_to_idx"].get(entry_date)
        xi = bi["date_to_idx"].get(exit_date)
        if ei is not None and xi is not None:
            return xi - ei
    return (exit_date - entry_date).days


# ── Metrics ─────────────────────────────────────────────────────

def build_daily_equity_curve(
    results: list[SimResult],
    bars_index: dict[str, dict],
    all_dates_list: list,
    initial_capital: float,
) -> pd.Series:
    """Daily equity = initial_capital + cumulative_realized + unrealized_open."""
    n = len(all_dates_list)
    date_to_idx = {d: i for i, d in enumerate(all_dates_list)}

    # realized PnL by exit date
    realized_daily = np.zeros(n)
    for r in results:
        if r.net_pnl is not None and r.exit_reason in ("stop_loss", "actual_exit_before_stop") and r.exit_dt:
            idx = date_to_idx.get(r.exit_dt.date())
            if idx is not None:
                realized_daily[idx] += r.net_pnl
    realized_cumsum = np.cumsum(realized_daily)

    # unrealized for open positions
    unrealized = np.zeros(n)
    for r in results:
        if r.exit_reason == "missing_data":
            continue
        bi = bars_index.get(r.ts_code)
        if bi is None:
            continue
        close_arr = bi["close_raw"]
        dates_arr = bi["dates"]
        sym_d2i = bi["date_to_idx"]

        entry_idx = sym_d2i.get(r.entry_dt.date())
        if entry_idx is None:
            continue

        if r.exit_dt is not None:
            exit_idx_sym = sym_d2i.get(r.exit_dt.date(), len(dates_arr))
        else:
            exit_idx_sym = len(dates_arr)

        for si in range(entry_idx, min(exit_idx_sym, len(dates_arr))):
            d = dates_arr[si]
            gi = date_to_idx.get(d)
            if gi is not None and gi < n:
                cv = float(close_arr[si])
                if cv > 0:
                    unrealized[gi] += r.shares * cv - r.gross_buy

    equity = initial_capital + realized_cumsum + unrealized
    return pd.Series(equity, index=list(all_dates_list))


def calc_annualized_return(equity: pd.Series) -> float:
    if len(equity) < 2:
        return 0.0
    start = equity.iloc[0]
    end = equity.iloc[-1]
    if start <= 0:
        return 0.0
    n_days = len(equity)
    return (end / start) ** (252.0 / n_days) - 1.0


def calc_max_drawdown(equity: pd.Series) -> float:
    peak = equity.cummax()
    dd = (equity - peak) / peak
    return float(dd.min()) if len(dd) > 0 else 0.0


def calc_sharpe(equity: pd.Series) -> float:
    if len(equity) < 2:
        return 0.0
    rets = equity.pct_change().dropna()
    if len(rets) < 2 or rets.std() == 0:
        return 0.0
    return float(rets.mean() / rets.std() * math.sqrt(252))


def calc_metrics(results: list[SimResult], equity: pd.Series) -> dict[str, Any]:
    closed = [r for r in results if r.exit_reason in ("stop_loss", "actual_exit_before_stop")]
    wins = [r for r in closed if r.net_pnl is not None and r.net_pnl > 0]
    losses = [r for r in closed if r.net_pnl is not None and r.net_pnl <= 0]

    avg_win = np.mean([r.net_pnl for r in wins]) if wins else 0.0
    avg_loss = np.mean([abs(r.net_pnl) for r in losses]) if losses else 0.0
    gross_profit = sum(r.net_pnl for r in wins)
    gross_loss = abs(sum(r.net_pnl for r in losses))

    stop_loss_lots = [r for r in closed if r.exit_reason == "stop_loss"]
    hd_vals = [r.holding_days for r in closed if r.holding_days is not None]
    std_vals = [r.stop_trigger_days for r in stop_loss_lots if r.stop_trigger_days is not None]

    return {
        "annualized_return": calc_annualized_return(equity),
        "max_drawdown": calc_max_drawdown(equity),
        "sharpe_ratio": calc_sharpe(equity),
        "win_rate": len(wins) / len(closed) if closed else None,
        "payoff_ratio": avg_win / avg_loss if avg_loss > 0 else None,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else None,
        "avg_holding_days": float(np.mean(hd_vals)) if hd_vals else None,
        "median_holding_days": float(np.median(hd_vals)) if hd_vals else None,
        "avg_stop_trigger_days": float(np.mean(std_vals)) if std_vals else None,
        "median_stop_trigger_days": float(np.median(std_vals)) if std_vals else None,
        "trade_count": len(closed),
        "stop_hit_rate": len(stop_loss_lots) / len(closed) if closed else None,
        "censored_count": sum(1 for r in results if r.exit_reason == "censored_open"),
        "missing_count": sum(1 for r in results if r.exit_reason == "missing_data"),
        "total_net_pnl": float(sum(r.net_pnl for r in closed if r.net_pnl is not None)),
        "avg_net_pnl": float(np.mean([r.net_pnl for r in closed if r.net_pnl is not None])) if closed else None,
        "median_net_pnl": float(np.median([r.net_pnl for r in closed if r.net_pnl is not None])) if closed else None,
    }


# ── Grouping ────────────────────────────────────────────────────

def assign_groups(
    lots: list[LotEpisode],
    results: list[SimResult],
    bars_index: dict[str, dict],
) -> None:
    lot_map = {l.lot_id: l for l in lots}
    for r in results:
        lot = lot_map.get(r.lot_id)
        if lot is None:
            continue
        if lot.actual_exit_dt is not None:
            bi = bars_index.get(lot.ts_code)
            actual_hd = _holding_days(lot.entry_dt.date(), lot.actual_exit_dt.date(), bi)
            if actual_hd is None:
                r.holding_bucket = "unknown"
            elif actual_hd < 5:
                r.holding_bucket = "short_lt_5d"
            elif actual_hd <= 20:
                r.holding_bucket = "mid_5_20d"
            else:
                r.holding_bucket = "long_gt_20d"
        else:
            r.holding_bucket = "censored_open"

        feats = get_entry_features(lot, bars_index)
        r.vol_bucket = feats["vol_bucket"]
        r.atr14_pct_at_entry = feats["atr14_pct_at_entry"]

        if lot.actual_exit_dt is not None and lot.actual_exit_price_raw is not None:
            ag = lot.actual_exit_price_raw * lot.shares
            af = ag * TRADE_FEE_RATE
            astamp = ag * STAMP_TAX_RATE
            anet = (ag - af - astamp) - lot.gross_buy_cost
            r.actual_pnl_bucket = "actual_winner" if anet > 0 else "actual_loser"
        else:
            r.actual_pnl_bucket = "censored_open"

        r.year = lot.entry_dt.year


def aggregate_by_groups(results: list[SimResult], group_col: str) -> list[dict]:
    groups: dict[Any, list[SimResult]] = defaultdict(list)
    for r in results:
        groups[getattr(r, group_col)].append(r)

    rows = []
    for key, grp in sorted(groups.items(), key=lambda x: str(x[0])):
        closed = [r for r in grp if r.exit_reason in ("stop_loss", "actual_exit_before_stop")]
        wins = [r for r in closed if r.net_pnl is not None and r.net_pnl > 0]
        losses = [r for r in closed if r.net_pnl is not None and r.net_pnl <= 0]
        avg_win = np.mean([r.net_pnl for r in wins]) if wins else 0.0
        avg_loss = np.mean([abs(r.net_pnl) for r in losses]) if losses else 0.0
        stop_lots = [r for r in closed if r.exit_reason == "stop_loss"]
        std_vals = [r.stop_trigger_days for r in stop_lots if r.stop_trigger_days is not None]
        rows.append({
            group_col: key,
            "trade_count": len(closed),
            "win_rate": len(wins) / len(closed) if closed else None,
            "payoff_ratio": avg_win / avg_loss if avg_loss > 0 else None,
            "avg_net_pnl": float(np.mean([r.net_pnl for r in closed if r.net_pnl is not None])) if closed else None,
            "stop_hit_rate": len(stop_lots) / len(closed) if closed else None,
            "avg_stop_trigger_days": float(np.mean(std_vals)) if std_vals else None,
            "total_net_pnl": float(sum(r.net_pnl for r in closed if r.net_pnl is not None)),
        })
    return rows


# ── Validation ──────────────────────────────────────────────────

def validate_trade_inputs(trades: pd.DataFrame) -> list[str]:
    errors = []
    if trades.empty:
        errors.append("stock_trades is empty")
    if not trades["ts_code"].str.contains(r"\.(SH|SZ|BJ)$", regex=True).all():
        bad = trades.loc[~trades["ts_code"].str.contains(r"\.(SH|SZ|BJ)$", regex=True), "ts_code"].unique()
        errors.append(f"bad ts_code suffix: {list(bad)[:10]}")
    if not ((trades["price"] > 0) & (trades["quantity"] > 0)).all():
        errors.append("non-positive price/quantity detected")
    sell_count = (trades["side"] == "sell").sum()
    buy_count = (trades["side"] == "buy").sum()
    if sell_count < 500:
        errors.append(f"unexpectedly low sell_count={sell_count}")
    if buy_count < 500:
        errors.append(f"unexpectedly low buy_count={buy_count}")
    return errors


def validate_market_coverage(
    lots: list[LotEpisode], bars_index: dict[str, dict], excluded_info: dict
) -> dict[str, Any]:
    missing_entry = []
    missing_data_codes = set()
    for lot in lots:
        bi = bars_index.get(lot.ts_code)
        if bi is None:
            missing_data_codes.add(lot.ts_code)
            missing_entry.append(lot.lot_id)
            continue
        if lot._entry_idx is None:
            missing_entry.append(lot.lot_id)
            missing_data_codes.add(lot.ts_code)

    total_lots = len(lots)
    covered = total_lots - len(missing_entry)
    return {
        "total_lots": total_lots,
        "lots_with_full_coverage": covered,
        "lots_missing_data": len(missing_entry),
        "coverage_ratio": covered / total_lots if total_lots else 0,
        "missing_ts_codes": sorted(missing_data_codes),
        "excluded_info": excluded_info,
    }


def run_validation(
    conn: psycopg.Connection,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    report: dict[str, Any] = {}

    raw_trades = load_stock_trades(conn, start_date, end_date)
    trades_all = normalize_trades(raw_trades)
    report["total_trades"] = len(trades_all)
    report["buy_count"] = int((trades_all["side"] == "buy").sum())
    report["sell_count"] = int((trades_all["side"] == "sell").sum())
    report["unique_ts_codes"] = int(trades_all["ts_code"].nunique())
    report["trade_type_values"] = sorted(trades_all["trade_type"].unique().tolist())

    report["trade_errors"] = validate_trade_inputs(trades_all)

    excluded_mask = trades_all["ts_code"].isin(EXCLUDED_TS_CODES)
    excluded_trades = trades_all[excluded_mask]
    trades = trades_all[~excluded_mask].copy()

    excluded_detail = []
    for code in sorted(EXCLUDED_TS_CODES):
        n = int((excluded_trades["ts_code"] == code).sum())
        names = excluded_trades.loc[excluded_trades["ts_code"] == code, "name"].drop_duplicates().tolist()
        excluded_detail.append({"ts_code": code, "name": names[0] if names else "", "trade_count": n})

    report["excluded"] = {
        "codes": sorted(EXCLUDED_TS_CODES),
        "total_excluded_trades": int(len(excluded_trades)),
        "pct_of_total": len(excluded_trades) / len(trades_all) if len(trades_all) else 0,
        "detail": excluded_detail,
    }

    verify_sql = """
        SELECT ts_code, COUNT(*) AS n
        FROM public.stock_daily
        WHERE ts_code = ANY(%s)
        GROUP BY ts_code;
    """
    with conn.cursor() as cur:
        cur.execute(verify_sql, (sorted(EXCLUDED_TS_CODES),))
        rows = cur.fetchall()
    found_in_daily = {r[0]: r[1] for r in rows}
    report["excluded"]["found_in_stock_daily"] = {
        k: found_in_daily.get(k, 0) for k in sorted(EXCLUDED_TS_CODES)
    }

    lots, fifo_anomalies = build_fifo_lots(trades)
    report["fifo_total_lots"] = len(lots)
    report["fifo_closed_lots"] = sum(1 for l in lots if l.status == "closed")
    report["fifo_open_lots"] = sum(1 for l in lots if l.status == "open")
    report["fifo_anomalies"] = fifo_anomalies

    holdings = load_portfolio_holding(conn)
    fifo_check = validate_fifo_vs_holdings(lots, holdings)
    report["fifo_vs_holdings"] = fifo_check

    ts_codes = sorted({l.ts_code for l in lots})
    bars = fetch_ohlcv(conn, ts_codes, start_date, end_date)
    bars_index = build_bars_index(bars)
    attach_entry_adjusted_price(lots, bars_index)
    add_atr_and_vol_features(bars_index)

    coverage = validate_market_coverage(lots, bars_index, report["excluded"])
    report["market_coverage"] = coverage

    atr_available = sum(
        1 for l in lots
        if l._entry_idx is not None
        and l.ts_code in bars_index
        and l._entry_idx < len(bars_index[l.ts_code]["atr14_pct"])
        and not math.isnan(bars_index[l.ts_code]["atr14_pct"][l._entry_idx])
    )
    report["atr_coverage"] = {
        "lots_with_atr": atr_available,
        "total_lots": len(lots),
        "ratio": atr_available / len(lots) if lots else 0,
    }

    report["_lots"] = lots
    report["_bars_index"] = bars_index
    report["_bars"] = bars
    report["_trades"] = trades

    return report


# ── Sweep runner ────────────────────────────────────────────────

def run_parameter_set(
    lots: list[LotEpisode],
    bars_index: dict[str, dict],
    all_dates_list: list,
    params: SweepParams,
    initial_capital: float,
    cutoff_date: date,
    assign_groups_flag: bool = True,
) -> tuple[list[SimResult], pd.Series, dict]:
    results: list[SimResult] = []
    for lot in lots:
        bi = bars_index.get(lot.ts_code)
        r = simulate_lot(lot, bi, params, cutoff_date)
        results.append(r)

    if assign_groups_flag:
        assign_groups(lots, results, bars_index)

    equity = build_daily_equity_curve(results, bars_index, all_dates_list, initial_capital)
    metrics = calc_metrics(results, equity)
    return results, equity, metrics


def make_main_grid() -> list[SweepParams]:
    return [
        SweepParams(
            stop_mode="fixed",
            hard_stop_pct=x,
            trigger_mode="close_next_open",
            slippage_rate=DEFAULT_SLIPPAGE_RATE,
            label=f"main_fixed_{x:.0%}",
        )
        for x in FIXED_STOP_GRID
    ]


# ── Output writers ──────────────────────────────────────────────

def fmt_pct(x, digits=2):
    if x is None:
        return "N/A"
    return f"{x * 100:.{digits}f}%"


def fmt_num(x, digits=2):
    if x is None:
        return "N/A"
    return f"{x:.{digits}f}"


def write_markdown_report(
    path, validation, overall, grouped, robustness, run_card, interpretation, active_distances
):
    lines = []
    w = lines.append

    w("# Stop Loss Sweep Report")
    w("")
    w(f"Generated: {run_card['run_time']}")
    w("")

    w("## 1. Run Card")
    w("")
    for k, v in run_card.items():
        w(f"- **{k}**: {v}")
    w("")

    w("## 2. Data Validation")
    w("")
    w(f"- Total trades (raw): {validation['total_trades']}")
    w(f"- Buy count: {validation['buy_count']}")
    w(f"- Sell count: {validation['sell_count']}")
    w(f"- Unique ts_codes (raw): {validation['unique_ts_codes']}")
    w(f"- trade_type values: {', '.join(validation['trade_type_values'])}")
    w("")
    excl = validation["excluded"]
    w(f"- **Excluded codes**: {len(excl['codes'])} codes, {excl['total_excluded_trades']} trades "
      f"({fmt_pct(excl['pct_of_total'])} of total)")
    for d in excl["detail"]:
        found = excl["found_in_stock_daily"].get(d["ts_code"], 0)
        w(f"  - {d['ts_code']} {d['name']}: {d['trade_count']} trades, stock_daily rows={found}")
    w("")
    w(f"- FIFO total lots: {validation['fifo_total_lots']}")
    w(f"- FIFO closed: {validation['fifo_closed_lots']}, open: {validation['fifo_open_lots']}")
    fc = validation["fifo_vs_holdings"]
    w(f"- FIFO vs holdings mismatches: {fc['mismatch_count']}")
    if fc["mismatch_count"] > 0:
        for m in fc["mismatches"][:10]:
            w(f"  - {m['ts_code']}: FIFO={m['fifo_open']}, holdings={m['holdings']}, diff={m['diff']}")
    w("")
    mc = validation["market_coverage"]
    w(f"- Market coverage: {mc['lots_with_full_coverage']}/{mc['total_lots']} lots ({fmt_pct(mc['coverage_ratio'])})")
    if mc["missing_ts_codes"]:
        w(f"  - Missing ts_codes: {', '.join(mc['missing_ts_codes'][:20])}")
    ac = validation["atr_coverage"]
    w(f"- ATR coverage: {ac['lots_with_atr']}/{ac['total_lots']} ({fmt_pct(ac['ratio'])})")
    if validation["trade_errors"]:
        w(f"- ⚠️ Trade errors: {validation['trade_errors']}")
    else:
        w("- ✅ No trade input errors")
    w("")

    w("## 3. Parameter Grid")
    w("")
    w(f"- Fixed stop grid: {', '.join(fmt_pct(x) for x in FIXED_STOP_GRID)}")
    w(f"- ATR stop grid: {', '.join(str(x) for x in ATR_STOP_GRID)}")
    w(f"- Slippage grid: {', '.join(fmt_pct(x) for x in SLIPPAGE_GRID)}")
    w("")

    w("## 4. Overall Results")
    w("")
    w("| stop_pct | annualized | max_dd | sharpe | win_rate | payoff | profit_factor | avg_hold_d | avg_stop_d | stop_hit_rate | trades |")
    w("|----------|-----------|--------|--------|----------|--------|---------------|-----------|-----------|---------------|--------|")
    for row in sorted(overall, key=lambda x: x.get("stop_pct", 0) or 0):
        w(
            f"| {fmt_pct(row['stop_pct'])} "
            f"| {fmt_pct(row['annualized_return'])} "
            f"| {fmt_pct(row['max_drawdown'])} "
            f"| {fmt_num(row['sharpe_ratio'])} "
            f"| {fmt_pct(row['win_rate'])} "
            f"| {fmt_num(row['payoff_ratio'])} "
            f"| {fmt_num(row['profit_factor'])} "
            f"| {fmt_num(row['avg_holding_days'])} "
            f"| {fmt_num(row['avg_stop_trigger_days'])} "
            f"| {fmt_pct(row['stop_hit_rate'])} "
            f"| {row['trade_count']} |"
        )
    w("")

    w("## 5. Grouped Results")
    w("")
    w("> Using reference params: fixed 7% stop, close_next_open, 5bp slippage")
    w("")
    for group_name, group_label in [
        ("holding_bucket", "Holding Period"),
        ("vol_bucket", "Volatility"),
        ("actual_pnl_bucket", "Actual PnL (ex-post diagnostic)"),
        ("year", "Year"),
    ]:
        rows = grouped.get(group_name, [])
        if not rows:
            continue
        w(f"### {group_label} ({group_name})")
        w("")
        w(f"| {group_name} | trades | win_rate | payoff | avg_pnl | stop_hit | avg_stop_d | total_pnl |")
        w("|------------|--------|----------|--------|---------|----------|-----------|-----------|")
        for r in rows:
            w(
                f"| {r[group_name]} "
                f"| {r['trade_count']} "
                f"| {fmt_pct(r['win_rate'])} "
                f"| {fmt_num(r['payoff_ratio'])} "
                f"| {fmt_num(r['avg_net_pnl'])} "
                f"| {fmt_pct(r['stop_hit_rate'])} "
                f"| {fmt_num(r['avg_stop_trigger_days'])} "
                f"| {fmt_num(r['total_net_pnl'])} |"
            )
        if group_name == "actual_pnl_bucket":
            w("")
            w("> ⚠️ Actual PnL grouping uses future outcomes — diagnostic only, "
              "NOT a valid pre-entry parameter selection condition.")
        w("")

    w("## 6. Robustness Checks")
    w("")
    w("### Slippage Sensitivity (close_next_open, fixed 7%)")
    w("")
    w("| slippage | annualized | max_dd | sharpe | win_rate | stop_hit_rate |")
    w("|----------|-----------|--------|--------|----------|---------------|")
    for r in robustness.get("slippage_sweep", []):
        w(
            f"| {fmt_pct(r['slippage_rate'])} "
            f"| {fmt_pct(r['annualized_return'])} "
            f"| {fmt_pct(r['max_drawdown'])} "
            f"| {fmt_num(r['sharpe_ratio'])} "
            f"| {fmt_pct(r['win_rate'])} "
            f"| {fmt_pct(r['stop_hit_rate'])} |"
        )
    w("")

    w("### Trigger Mode Comparison (fixed grid, 5bp)")
    w("")
    w("| stop_pct | cn_open_ann | cn_open_mdd | cn_open_sharpe | low_touch_ann | low_touch_mdd | low_touch_sharpe |")
    w("|----------|-------------|------------|----------------|---------------|---------------|------------------|")
    for r in robustness.get("trigger_comparison", []):
        w(
            f"| {fmt_pct(r['stop_pct'])} "
            f"| {fmt_pct(r.get('cn_open_annualized'))} "
            f"| {fmt_pct(r.get('cn_open_mdd'))} "
            f"| {fmt_num(r.get('cn_open_sharpe'))} "
            f"| {fmt_pct(r.get('lt_annualized'))} "
            f"| {fmt_pct(r.get('lt_mdd'))} "
            f"| {fmt_num(r.get('lt_sharpe'))} |"
        )
    w("")

    w("### ATR Stop Grid (close_next_open, 5bp)")
    w("")
    w("| atr_mult | avg_eff_pct | annualized | max_dd | sharpe | win_rate | stop_hit_rate |")
    w("|----------|-------------|-----------|--------|--------|----------|---------------|")
    for r in robustness.get("atr_grid", []):
        w(
            f"| {r['atr_multiple']} "
            f"| {fmt_pct(r.get('avg_effective_pct'))} "
            f"| {fmt_pct(r['annualized_return'])} "
            f"| {fmt_pct(r['max_drawdown'])} "
            f"| {fmt_num(r['sharpe_ratio'])} "
            f"| {fmt_pct(r['win_rate'])} "
            f"| {fmt_pct(r['stop_hit_rate'])} |"
        )
    w("")

    w("## 7. Interpretation")
    w("")
    for k, v in interpretation.items():
        w(f"- **{k}**: {v}")
    w("")

    w("## 8. Active Positions — Distance to Stop Lines")
    w("")
    if active_distances:
        w("| ts_code | name | cost_price | last_close | dist_to_5% | dist_to_7% | dist_to_10% | realtime? |")
        w("|---------|------|-----------|-----------|-----------|-----------|------------|----------|")
        for a in active_distances:
            w(
                f"| {a['ts_code']} "
                f"| {a['name']} "
                f"| {fmt_num(a['cost_price'])} "
                f"| {fmt_num(a['last_close'])} "
                f"| {fmt_pct(a.get('dist_5pct'))} "
                f"| {fmt_pct(a.get('dist_7pct'))} "
                f"| {fmt_pct(a.get('dist_10pct'))} "
                f"| {'✅' if a.get('realtime_ok') else '⚠️ daily'} |"
            )
    else:
        w("No active/pending_close positions.")
    w("")

    w("## 9. Limitations")
    w("")
    w("- **Daily bar only**: cannot reconstruct intraday price paths; `low_touch` is a sensitivity proxy.")
    w("- **Gap risk**: A-share overnight gaps can cause execution prices to differ significantly from stop lines.")
    w("- **Right censoring**: active/pending_close lots are marked `censored_open`, not counted in closed-trade win rate.")
    w("- **Look-ahead bias**: `actual_pnl_bucket` grouping uses future trade outcomes — diagnostic only.")
    w("- **Excluded codes**: 8 ETF/convertible/BJ codes lack OHLC/adj_factor data; "
      f"{validation['excluded']['total_excluded_trades']} trades excluded "
      f"({fmt_pct(validation['excluded']['pct_of_total'])}).")
    w("- **Market regime**: sample spans 3.6 years across varying conditions; see year grouping.")
    w("- **No reinvestment**: freed capital from early stop exits is NOT redeployed.")
    w("")

    w("## 10. Next Steps")
    w("")
    w("- Review the stable optimal range in Interpretation above.")
    w("- If the optimum is stable across slippage/trigger modes, consider a second-stage fine grid.")
    w("- If high-vol lots behave very differently, consider ATR-based stops as a complementary layer.")
    w("- **Do NOT directly change live risk parameters based on this report alone** — "
      "discuss with 主公 and validate with analysis module.")
    w("")

    path.write_text("\n".join(lines), encoding="utf-8")


def write_json_report(path, data):
    def _default(o):
        if isinstance(o, (datetime, date)):
            return o.isoformat()
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return float(o)
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, set):
            return sorted(o)
        raise TypeError(f"Not serializable: {type(o)}")

    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=_default), encoding="utf-8")


def write_trades_csv(path, results):
    cols = [
        "stop_mode", "stop_pct", "trigger_mode", "slippage_rate",
        "lot_id", "ts_code", "name", "entry_dt", "exit_dt", "shares",
        "entry_price_raw", "exit_price_raw", "gross_buy", "gross_sell",
        "net_proceeds", "net_pnl", "return_pct", "holding_days",
        "stop_trigger_days", "exit_reason", "stop_line_adj",
        "trigger_date", "execution_price",
        "holding_bucket", "vol_bucket", "actual_pnl_bucket", "year",
        "atr14_pct_at_entry",
    ]
    rows = []
    for r in results:
        d = {c: getattr(r, c, None) for c in cols}
        if d.get("entry_dt"):
            d["entry_dt"] = d["entry_dt"].strftime("%Y-%m-%d %H:%M:%S")
        if d.get("exit_dt"):
            d["exit_dt"] = d["exit_dt"].strftime("%Y-%m-%d %H:%M:%S")
        rows.append(d)
    df = pd.DataFrame(rows, columns=cols)
    df.to_csv(path, index=False, float_format="%.6f")


# ── Realtime quotes for active positions ────────────────────────

def get_active_distances(lots, bars_index):
    try:
        from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes
    except Exception:
        get_realtime_quotes = None

    open_lots = [l for l in lots if l.status == "open"]
    if not open_lots:
        return []

    by_code = defaultdict(list)
    for l in open_lots:
        by_code[l.ts_code].append(l)

    realtime_prices = {}
    realtime_ok = False
    if get_realtime_quotes:
        codes_no_suffix = [c.split(".")[0] for c in by_code]
        try:
            quotes = get_realtime_quotes(codes_no_suffix)
            for q in quotes:
                code = q.get("code", "")
                price = q.get("price", 0)
                if price > 0:
                    realtime_prices[code] = float(price)
            realtime_ok = len(realtime_prices) > 0
        except Exception:
            realtime_ok = False

    results = []
    for ts_code, code_lots in by_code.items():
        code_no_suffix = ts_code.split(".")[0]
        bi = bars_index.get(ts_code)
        last_close = None
        if ts_code in realtime_prices:
            last_close = realtime_prices[ts_code]
        elif code_no_suffix in realtime_prices:
            last_close = realtime_prices[code_no_suffix]
        elif bi is not None and len(bi["close_raw"]) > 0:
            last_close = float(bi["close_raw"][-1])

        if last_close is None or last_close <= 0:
            continue

        for lot in code_lots:
            cost = lot.entry_price_raw
            def dist(pct):
                if cost <= 0:
                    return None
                stop_line = cost * (1 - pct)
                return (last_close - stop_line) / stop_line if stop_line > 0 else None
            results.append({
                "ts_code": ts_code,
                "name": lot.name,
                "cost_price": cost,
                "last_close": last_close,
                "dist_5pct": dist(0.05),
                "dist_7pct": dist(0.07),
                "dist_10pct": dist(0.10),
                "realtime_ok": realtime_ok,
            })
    return results


# ── Interpretation ──────────────────────────────────────────────

def _build_interpretation(overall, slippage, trigger_cmp, atr_grid):
    valid = [r for r in overall if r.get("annualized_return") is not None]
    if not valid:
        return {"error": "No valid results"}

    best_ann = max(valid, key=lambda x: x["annualized_return"])
    best_sharpe = max(valid, key=lambda x: x.get("sharpe_ratio", -999))
    best_mdd = max(valid, key=lambda x: x["max_drawdown"])
    best_winrate = max(valid, key=lambda x: x.get("win_rate", 0) or 0)

    best_ann_val = best_ann["annualized_return"]
    threshold = best_ann_val * 0.90 if best_ann_val > 0 else best_ann_val * 1.10
    if best_ann_val > 0:
        stable = [r for r in valid if r["annualized_return"] >= threshold]
    else:
        stable = [r for r in valid if r["annualized_return"] <= threshold]
    stable_pcts = sorted([r["stop_pct"] for r in stable])
    if len(stable_pcts) >= 2:
        stable_range = f"[{stable_pcts[0]:.0%}, {stable_pcts[-1]:.0%}]"
    else:
        stable_range = f"{best_ann['stop_pct']:.0%} (single point)"

    slip_anns = [r["annualized_return"] for r in slippage if r.get("annualized_return") is not None]
    slip_spread = max(slip_anns) - min(slip_anns) if slip_anns else 0

    trigger_divergence = "low"
    if trigger_cmp:
        max_diff = max(
            abs(r.get("cn_open_annualized", 0) - r.get("lt_annualized", 0))
            for r in trigger_cmp
        )
        trigger_divergence = "high" if max_diff > 0.02 else "moderate" if max_diff > 0.005 else "low"

    atr_anns = [r.get("annualized_return") for r in atr_grid if r.get("annualized_return") is not None]
    best_atr_ann = max(atr_anns) if atr_anns else None
    atr_worth = "inconclusive"
    if best_atr_ann is not None and best_ann_val > 0:
        if best_atr_ann > best_ann_val * 1.05:
            atr_worth = "yes — ATR outperforms fixed by >5%"
        elif best_atr_ann > best_ann_val * 0.95:
            atr_worth = "maybe — comparable performance, consider second-stage"
        else:
            atr_worth = "no — fixed percentage is sufficient"

    return {
        "best_annualized_return": f"{best_ann['stop_pct']:.0%} -> {best_ann['annualized_return']:.2%}",
        "best_sharpe": f"{best_sharpe['stop_pct']:.0%} -> {best_sharpe['sharpe_ratio']:.2f}",
        "best_max_drawdown": f"{best_mdd['stop_pct']:.0%} -> {best_mdd['max_drawdown']:.2%}",
        "best_win_rate": f"{best_winrate['stop_pct']:.0%} -> {best_winrate.get('win_rate', 0):.1%}",
        "stable_range": stable_range,
        "slippage_sensitivity": f"annualized spread across 0/5/10bp = {slip_spread:.2%}",
        "trigger_mode_divergence": trigger_divergence,
        "atr_second_stage_worth": atr_worth,
        "boundary_note": (
            "Optimum at grid boundary — consider fine grid."
            if best_ann["stop_pct"] in (0.03, 0.20) else "Optimum is interior — no fine grid needed."
        ),
    }


# ── Main pipeline ───────────────────────────────────────────────

def run_sweep(start_date, end_date, validate_only=False):
    today_str = datetime.now().strftime("%Y%m%d")
    cutoff_date = datetime.strptime(end_date, "%Y-%m-%d").date()

    print("[1/4] Connecting to DB and running validation...")
    with open_conn() as conn:
        validation = run_validation(conn, start_date, end_date)

    lots = validation["_lots"]
    bars_index = validation["_bars_index"]
    bars = validation["_bars"]

    if validation["trade_errors"]:
        print("⚠️  Trade validation errors detected:")
        for e in validation["trade_errors"]:
            print(f"  - {e}")

    print(f"  Total trades: {validation['total_trades']}")
    print(f"  Excluded: {validation['excluded']['total_excluded_trades']} trades "
          f"({validation['excluded']['pct_of_total']:.1%})")
    print(f"  FIFO lots: {validation['fifo_total_lots']} "
          f"(closed={validation['fifo_closed_lots']}, open={validation['fifo_open_lots']})")
    print(f"  Market coverage: {validation['market_coverage']['coverage_ratio']:.1%}")
    print(f"  FIFO vs holdings mismatches: {validation['fifo_vs_holdings']['mismatch_count']}")
    print(f"  ATR coverage: {validation['atr_coverage']['ratio']:.1%}")

    if validate_only:
        print("\n✅ Validation complete. No sweep run (--validate-only).")
        _print_validation_summary(validation)
        return

    print(f"\n[2/4] Running main sweep (fixed grid, close_next_open, 5bp)...")
    all_dates_list = sorted(set(_to_date(v) for v in bars["trade_date"].values))
    initial_capital = sum(l.gross_buy_cost for l in lots)
    print(f"  Initial capital (total deployed): ¥{initial_capital:,.0f}")
    print(f"  Trading dates: {len(all_dates_list)}")
    print(f"  Lots to simulate: {len(lots)}")

    main_grid = make_main_grid()
    overall_results = []
    all_trade_results = []

    for params in main_grid:
        results, equity, metrics = run_parameter_set(
            lots, bars_index, all_dates_list, params, initial_capital, cutoff_date
        )
        row = {"stop_pct": params.hard_stop_pct, **metrics}
        overall_results.append(row)
        all_trade_results.extend(results)
        print(f"  stop={params.hard_stop_pct:.0%}: ann={metrics['annualized_return']:.2%} "
              f"mdd={metrics['max_drawdown']:.2%} sharpe={metrics['sharpe_ratio']:.2f} "
              f"wr={metrics['win_rate']:.1%} stop_hit={metrics['stop_hit_rate']:.1%}")

    ref_idx = FIXED_STOP_GRID.index(0.07)
    ref_params = main_grid[ref_idx]
    ref_results, _, _ = run_parameter_set(
        lots, bars_index, all_dates_list, ref_params, initial_capital, cutoff_date
    )
    grouped = {}
    for gc in ["holding_bucket", "vol_bucket", "actual_pnl_bucket", "year"]:
        grouped[gc] = aggregate_by_groups(ref_results, gc)

    print(f"\n[3/4] Running sensitivity analyses...")

    slippage_results = []
    for slip in SLIPPAGE_GRID:
        sp = SweepParams(stop_mode="fixed", hard_stop_pct=0.07,
                         trigger_mode="close_next_open", slippage_rate=slip)
        _, _, m = run_parameter_set(lots, bars_index, all_dates_list, sp, initial_capital, cutoff_date,
                                    assign_groups_flag=False)
        slippage_results.append({"slippage_rate": slip, **m})
        print(f"  slippage={slip:.4f}: ann={m['annualized_return']:.2%} mdd={m['max_drawdown']:.2%}")

    trigger_comparison = []
    cn_open_cache = {r["stop_pct"]: r for r in overall_results}
    for pct in FIXED_STOP_GRID:
        sp_lt = SweepParams(stop_mode="fixed", hard_stop_pct=pct,
                            trigger_mode="low_touch", slippage_rate=DEFAULT_SLIPPAGE_RATE)
        _, _, m_lt = run_parameter_set(lots, bars_index, all_dates_list, sp_lt, initial_capital, cutoff_date,
                                       assign_groups_flag=False)
        cn = cn_open_cache[pct]
        trigger_comparison.append({
            "stop_pct": pct,
            "cn_open_annualized": cn["annualized_return"],
            "cn_open_mdd": cn["max_drawdown"],
            "cn_open_sharpe": cn["sharpe_ratio"],
            "lt_annualized": m_lt["annualized_return"],
            "lt_mdd": m_lt["max_drawdown"],
            "lt_sharpe": m_lt["sharpe_ratio"],
        })
    print(f"  Trigger mode comparison done for {len(FIXED_STOP_GRID)} stop levels")

    atr_results = []
    for k in ATR_STOP_GRID:
        sp_atr = SweepParams(stop_mode="atr", atr_multiple=k,
                             trigger_mode="close_next_open", slippage_rate=DEFAULT_SLIPPAGE_RATE)
        atr_lots_res, _, m_atr = run_parameter_set(lots, bars_index, all_dates_list, sp_atr, initial_capital, cutoff_date,
                                               assign_groups_flag=False)
        eff_pcts = []
        for r in atr_lots_res:
            if r.exit_reason == "stop_loss" and r.atr14_pct_at_entry:
                eff_pcts.append(k * r.atr14_pct_at_entry)
        avg_eff = float(np.mean(eff_pcts)) if eff_pcts else None
        atr_results.append({
            "atr_multiple": k,
            "avg_effective_pct": avg_eff,
            **m_atr,
        })
        print(f"  ATR k={k}: ann={m_atr['annualized_return']:.2%} stop_hit={m_atr['stop_hit_rate']:.1%}")

    active_distances = get_active_distances(lots, bars_index)
    interpretation = _build_interpretation(overall_results, slippage_results, trigger_comparison, atr_results)

    print(f"\n[4/4] Writing outputs...")
    md_path = REPORT_DIR / f"stop_loss_sweep_{today_str}.md"
    json_path = REPORT_DIR / f"stop_loss_sweep_{today_str}.json"
    csv_path = REPORT_DIR / f"stop_loss_sweep_{today_str}_trades.csv"

    run_card = {
        "run_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data_window": f"{start_date} ~ {end_date}",
        "account": "supremeformless 主公持仓",
        "cost_assumptions": f"fee={TRADE_FEE_RATE}, stamp={STAMP_TAX_RATE}",
        "default_slippage": DEFAULT_SLIPPAGE_RATE,
        "trigger_mode": "close_next_open",
        "adjustment_mode": "front_adjusted_entry_anchored",
        "initial_capital": initial_capital,
        "total_lots": len(lots),
    }

    write_markdown_report(
        md_path, validation, overall_results, grouped,
        {"slippage_sweep": slippage_results,
         "trigger_comparison": trigger_comparison,
         "atr_grid": atr_results},
        run_card, interpretation, active_distances,
    )

    val_clean = {}
    for k, v in validation.items():
        if k.startswith("_"):
            continue
        val_clean[k] = v

    write_json_report(json_path, {
        "run_card": run_card,
        "data_validation": val_clean,
        "overall_results": overall_results,
        "grouped_results": grouped,
        "robustness": {
            "slippage_sweep": slippage_results,
            "trigger_comparison": trigger_comparison,
            "atr_grid": atr_results,
        },
        "interpretation": interpretation,
        "active_distances": active_distances,
    })

    write_trades_csv(csv_path, all_trade_results)

    print(f"\n✅ Outputs written:")
    print(f"  MD:   {md_path}")
    print(f"  JSON: {json_path}")
    print(f"  CSV:  {csv_path}")

    _print_interpretation_summary(interpretation)
    return validation, overall_results, all_trade_results


def _print_validation_summary(validation):
    print("\n" + "=" * 60)
    print("VALIDATION SUMMARY")
    print("=" * 60)
    print(f"  Total trades:       {validation['total_trades']}")
    print(f"  Buy / Sell:         {validation['buy_count']} / {validation['sell_count']}")
    print(f"  Unique codes:       {validation['unique_ts_codes']}")
    print(f"  Excluded trades:    {validation['excluded']['total_excluded_trades']}")
    print(f"  FIFO lots:          {validation['fifo_total_lots']}")
    print(f"  Market coverage:    {validation['market_coverage']['coverage_ratio']:.1%}")
    print(f"  ATR coverage:       {validation['atr_coverage']['ratio']:.1%}")
    print(f"  FIFO mismatches:    {validation['fifo_vs_holdings']['mismatch_count']}")
    if validation.get("fifo_anomalies"):
        print(f"  FIFO anomalies:     {len(validation['fifo_anomalies'])} sells exceed open lots")
        for a in validation["fifo_anomalies"][:10]:
            print(f"    {a['ts_code']}: sell_id={a['sell_id']} unmatched={a['unmatched_qty']}/{a['sell_qty']}")
    fc = validation["fifo_vs_holdings"]
    if fc["mismatch_count"] > 0:
        print("\n  ⚠️  FIFO vs Holdings Mismatches:")
        for m in fc["mismatches"][:15]:
            print(f"    {m['ts_code']}: FIFO open={m['fifo_open']}, "
                  f"holdings={m['holdings']}, diff={m['diff']}")
    print("=" * 60)


def _print_interpretation_summary(interp):
    print("\n" + "=" * 60)
    print("KEY CONCLUSIONS")
    print("=" * 60)
    for k, v in interp.items():
        print(f"  {k}: {v}")
    print("=" * 60)


# ── CLI ─────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Stop Loss Parameter Sweep")
    parser.add_argument("--start-date", default="2022-10-31")
    parser.add_argument("--end-date", default="2026-06-18")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    run_sweep(args.start_date, args.end_date, validate_only=args.validate_only)


if __name__ == "__main__":
    main()
