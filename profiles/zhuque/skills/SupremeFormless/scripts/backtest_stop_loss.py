#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A 股中线止盈止损参数回测。

目标：
1. 对沪深300（000300.SH）和上证指数（000001.SH）进行固定止损 + 动态止盈回撤回测；
2. 评估每组参数的总收益率、夏普比率、最大回撤、交易次数；
3. 输出不同市场环境（上涨月 / 下跌月 / 震荡月）下的表现；
4. 生成 CSV 汇总，并打印推荐参数与数据完整性报告。

重要实现说明：
- 本地库中，两只指数实际存放在 `public.stock_index_daily`；
  `public.stock_daily` 中没有这两只指数的历史数据。
- 脚本会按 `stock_index_daily -> index_daily -> stock_daily` 顺序自动探测并读取。
- 回测假设：
  1) 在样本起始可用交易日收盘买入；
  2) 触发止损/止盈后，于触发当日按“阈值价 / 开盘跳空价（二者较差者）”离场；
  3) 离场后下一个交易日收盘再买回（因为题目只给了退出规则，没有单独的再入场信号）；
  4) 不计手续费与滑点，便于比较参数相对优劣。
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd
import psycopg


WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

try:
    from skills.SupremeFormless.core.settings import get_db_config  # type: ignore
except Exception:
    get_db_config = None


START_DATE = "20251001"
END_DATE = "20260407"
DEFAULT_OUTPUT = WORKSPACE_ROOT / "skills" / "SupremeFormless" / "outputs" / "backtest_results.csv"

SYMBOLS = {
    "000300.SH": "沪深300",
    "000001.SH": "上证指数",
}

FIXED_STOP_LOSS_LIST = [0.05, 0.07, 0.10]
TAKE_PROFIT_ACTIVATION_LIST = [0.05, 0.08, 0.10, 0.15]
TRAILING_DRAWDOWN_LIST = [0.04, 0.06, 0.08, 0.10]

TABLE_CANDIDATES = ["stock_index_daily", "index_daily", "stock_daily"]
ENV_UP_THRESHOLD = 0.02
ENV_DOWN_THRESHOLD = -0.02
TRADING_DAYS = 252


@dataclass
class StrategyResult:
    symbol: str
    name: str
    stop_loss_pct: float
    activation_pct: float
    drawdown_pct: float
    total_return: float
    sharpe: float
    max_drawdown: float
    trade_count: int
    win_rate: float
    benchmark_total_return: float
    benchmark_sharpe: float
    benchmark_max_drawdown: float
    excess_return: float
    source_table: str
    first_trade_date: str
    last_trade_date: str
    rows: int
    env_up_return: float
    env_down_return: float
    env_range_return: float
    env_up_days: int
    env_down_days: int
    env_range_days: int


@dataclass
class DataIntegrityReport:
    symbol: str
    name: str
    source_table: Optional[str]
    requested_start: str
    requested_end: str
    first_available: Optional[str]
    last_available: Optional[str]
    rows: int
    missing_head_range: Optional[str]
    long_gaps: List[str]
    daily_basic_rows: int
    notes: List[str]


class BacktestError(RuntimeError):
    pass


def pct_to_str(x: float) -> str:
    return f"{x * 100:.2f}%"


def get_conn() -> psycopg.Connection:
    if get_db_config is not None:
        cfg = get_db_config()
        return psycopg.connect(**cfg)
    raise RuntimeError("get_db_config 不可用，无法获取数据库配置")


def table_exists(conn: psycopg.Connection, table_name: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"public.{table_name}",))
        return cur.fetchone()[0] is not None


def fetch_price_data(
    conn: psycopg.Connection,
    symbol: str,
    start_date: str,
    end_date: str,
) -> Tuple[pd.DataFrame, str]:
    for table_name in TABLE_CANDIDATES:
        if not table_exists(conn, table_name):
            continue
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT trade_date, open, high, low, close, pre_close, change, pct_chg, vol, amount
                FROM public.{table_name}
                WHERE ts_code = %s
                  AND trade_date BETWEEN %s AND %s
                ORDER BY trade_date ASC
                """,
                (symbol, start_date, end_date),
            )
            rows = cur.fetchall()
        if rows:
            df = pd.DataFrame(
                rows,
                columns=[
                    "trade_date",
                    "open",
                    "high",
                    "low",
                    "close",
                    "pre_close",
                    "change",
                    "pct_chg",
                    "vol",
                    "amount",
                ],
            )
            for col in ["open", "high", "low", "close", "pre_close", "change", "pct_chg", "vol", "amount"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df["trade_date"] = pd.to_datetime(df["trade_date"].astype(str), format="%Y%m%d")
            df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
            return df, table_name
    raise BacktestError(f"{symbol} 在 {TABLE_CANDIDATES} 中均未找到可用日线数据")


def fetch_daily_basic_count(conn: psycopg.Connection, symbol: str, start_date: str, end_date: str) -> int:
    if not table_exists(conn, "stock_daily_basic"):
        return 0
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*)
            FROM public.stock_daily_basic
            WHERE ts_code = %s
              AND trade_date BETWEEN %s AND %s
            """,
            (symbol, start_date, end_date),
        )
        return int(cur.fetchone()[0] or 0)


def build_integrity_report(
    conn: psycopg.Connection,
    symbol: str,
    name: str,
    start_date: str,
    end_date: str,
) -> Tuple[pd.DataFrame, DataIntegrityReport]:
    df, source_table = fetch_price_data(conn, symbol, start_date, end_date)
    daily_basic_rows = fetch_daily_basic_count(conn, symbol, start_date, end_date)

    notes: List[str] = []
    first_available = df["trade_date"].min().strftime("%Y%m%d") if not df.empty else None
    last_available = df["trade_date"].max().strftime("%Y%m%d") if not df.empty else None

    missing_head_range: Optional[str] = None
    if first_available and first_available > start_date:
        first_dt = pd.to_datetime(first_available)
        start_dt = pd.to_datetime(start_date)
        prev_dt = first_dt - pd.Timedelta(days=1)
        missing_head_range = f"{start_dt.strftime('%Y-%m-%d')} ~ {prev_dt.strftime('%Y-%m-%d')}"
        notes.append("样本起始日前段在本地缓存中缺失，回测从首个可用交易日开始。")

    calendar_gap_days = df["trade_date"].diff().dt.days.fillna(1)
    long_gaps: List[str] = []
    for idx, gap in enumerate(calendar_gap_days):
        if gap > 7:
            prev_date = df.loc[idx - 1, "trade_date"].strftime("%Y-%m-%d")
            curr_date = df.loc[idx, "trade_date"].strftime("%Y-%m-%d")
            long_gaps.append(f"{prev_date} -> {curr_date}（间隔 {int(gap)} 天，可能含节假日）")

    if daily_basic_rows == 0:
        notes.append("stock_daily_basic 对这两只指数无覆盖，回测未使用估值/换手字段。")
    if source_table != "stock_daily":
        notes.append(f"实际数据来源为 {source_table}，因为 stock_daily 中无该指数数据。")

    report = DataIntegrityReport(
        symbol=symbol,
        name=name,
        source_table=source_table,
        requested_start=start_date,
        requested_end=end_date,
        first_available=first_available,
        last_available=last_available,
        rows=len(df),
        missing_head_range=missing_head_range,
        long_gaps=long_gaps,
        daily_basic_rows=daily_basic_rows,
        notes=notes,
    )
    return df, report


def classify_environment(month_return: float) -> str:
    if month_return > ENV_UP_THRESHOLD:
        return "上涨月"
    if month_return < ENV_DOWN_THRESHOLD:
        return "下跌月"
    return "震荡月"


def build_environment_map(df: pd.DataFrame) -> pd.DataFrame:
    tmp = df[["trade_date", "close"]].copy()
    tmp["month"] = tmp["trade_date"].dt.to_period("M")
    env_rows = []
    for month, grp in tmp.groupby("month"):
        grp = grp.sort_values("trade_date")
        first_close = float(grp.iloc[0]["close"])
        last_close = float(grp.iloc[-1]["close"])
        month_return = last_close / first_close - 1 if first_close else 0.0
        env_rows.append(
            {
                "month": month,
                "month_return": month_return,
                "environment": classify_environment(month_return),
            }
        )
    env_df = pd.DataFrame(env_rows)
    tmp = tmp.merge(env_df, on="month", how="left")
    return tmp[["trade_date", "month", "month_return", "environment"]]


def calc_max_drawdown(equity: pd.Series) -> float:
    running_max = equity.cummax()
    drawdown = equity / running_max - 1.0
    return float(drawdown.min())


def calc_sharpe(returns: pd.Series) -> float:
    std = float(returns.std(ddof=0))
    if std == 0 or math.isnan(std):
        return 0.0
    mean = float(returns.mean())
    return mean / std * math.sqrt(TRADING_DAYS)


def calc_env_metrics(daily_df: pd.DataFrame) -> Dict[str, Any]:
    """按“月份环境”聚合策略表现。

    不能直接对按环境筛出来的日收益做连乘，
    因为不同月份之间会夹着别的环境，下一段的首日收益会包含跨月跳变，
    造成环境收益被错误放大。

    这里改为：
    1) 先计算每个月的策略月收益；
    2) 再按上涨月/下跌月/震荡月分别做月收益连乘。
    """
    tmp = daily_df[["trade_date", "equity", "environment"]].copy().sort_values("trade_date")
    tmp["month"] = tmp["trade_date"].dt.to_period("M")

    month_rows: List[Dict[str, Any]] = []
    prev_month_last_equity: Optional[float] = None

    for month, grp in tmp.groupby("month"):
        grp = grp.sort_values("trade_date")
        first_equity = float(grp.iloc[0]["equity"])
        last_equity = float(grp.iloc[-1]["equity"])
        environment = str(grp.iloc[0]["environment"])

        if prev_month_last_equity is not None and prev_month_last_equity != 0:
            month_return = last_equity / prev_month_last_equity - 1.0
        else:
            month_return = last_equity / first_equity - 1.0 if first_equity else 0.0

        month_rows.append(
            {
                "month": month,
                "environment": environment,
                "month_return": month_return,
                "days": int(len(grp)),
            }
        )
        prev_month_last_equity = last_equity

    month_df = pd.DataFrame(month_rows)
    result: Dict[str, Any] = {}
    for env in ["上涨月", "下跌月", "震荡月"]:
        subset = month_df[month_df["environment"] == env]
        if subset.empty:
            result[f"{env}_return"] = 0.0
            result[f"{env}_days"] = 0
        else:
            result[f"{env}_return"] = float((1.0 + subset["month_return"]).prod() - 1.0)
            result[f"{env}_days"] = int(subset["days"].sum())
    return {
        "env_up_return": result["上涨月_return"],
        "env_down_return": result["下跌月_return"],
        "env_range_return": result["震荡月_return"],
        "env_up_days": result["上涨月_days"],
        "env_down_days": result["下跌月_days"],
        "env_range_days": result["震荡月_days"],
    }


def build_benchmark(df: pd.DataFrame, env_map: pd.DataFrame) -> Dict[str, Any]:
    bench = df[["trade_date", "close"]].copy().sort_values("trade_date")
    bench["equity"] = bench["close"] / float(bench.iloc[0]["close"])
    bench["daily_return"] = bench["equity"].pct_change().fillna(0.0)
    bench = bench.merge(env_map[["trade_date", "environment"]], on="trade_date", how="left")
    metrics = calc_env_metrics(bench)
    return {
        "total_return": float(bench.iloc[-1]["equity"] - 1.0),
        "sharpe": calc_sharpe(bench["daily_return"]),
        "max_drawdown": calc_max_drawdown(bench["equity"]),
        "equity_df": bench,
        **metrics,
    }


def resolve_long_stop_exit_price(open_price: float, threshold_price: float) -> float:
    # 向下止损/止盈跟踪：若开盘已跳空跌破阈值，则按更差的开盘价离场；否则按阈值价离场。
    return open_price if open_price <= threshold_price else threshold_price


def simulate_strategy(
    df: pd.DataFrame,
    env_map: pd.DataFrame,
    symbol: str,
    name: str,
    source_table: str,
    stop_loss_pct: float,
    activation_pct: float,
    drawdown_pct: float,
) -> Tuple[StrategyResult, pd.DataFrame, List[Dict[str, Any]]]:
    data = df.copy().sort_values("trade_date").reset_index(drop=True)
    if data.empty:
        raise BacktestError(f"{symbol} 无可用数据，无法回测")

    benchmark = build_benchmark(data, env_map)

    capital = 1.0
    in_position = True
    entry_date = data.loc[0, "trade_date"]
    entry_price = float(data.loc[0, "close"])
    entry_capital = capital
    units = capital / entry_price
    peak_price = entry_price
    reenter_at_next_close = False

    trade_logs: List[Dict[str, Any]] = []
    daily_records: List[Dict[str, Any]] = [
        {
            "trade_date": data.loc[0, "trade_date"],
            "equity": capital,
            "position": 1,
            "entry_price": entry_price,
            "peak_price": peak_price,
            "event": "buy_initial",
            "daily_return": 0.0,
        }
    ]

    for idx in range(1, len(data)):
        row = data.loc[idx]
        event = "hold_cash"
        exit_today = False

        open_price = float(row["open"])
        high_price = float(row["high"])
        low_price = float(row["low"])
        close_price = float(row["close"])
        trade_date = row["trade_date"]

        if in_position:
            peak_candidate = max(peak_price, high_price)
            stop_loss_price = entry_price * (1.0 - stop_loss_pct)
            activated = peak_candidate >= entry_price * (1.0 + activation_pct)
            trailing_price = peak_candidate * (1.0 - drawdown_pct) if activated else None

            stop_hit = low_price <= stop_loss_price
            trailing_hit = trailing_price is not None and low_price <= trailing_price

            if stop_hit or trailing_hit:
                candidates: List[Tuple[str, float]] = []
                if stop_hit:
                    candidates.append(("fixed_stop_loss", stop_loss_price))
                if trailing_hit and trailing_price is not None:
                    candidates.append(("dynamic_trailing_take_profit", trailing_price))

                exit_reason, threshold_price = min(candidates, key=lambda x: x[1])
                exit_price = resolve_long_stop_exit_price(open_price, threshold_price)
                capital = units * exit_price
                event = exit_reason
                hold_days = int((trade_date - entry_date).days)
                trade_return = capital / entry_capital - 1.0
                trade_logs.append(
                    {
                        "symbol": symbol,
                        "name": name,
                        "stop_loss_pct": stop_loss_pct,
                        "activation_pct": activation_pct,
                        "drawdown_pct": drawdown_pct,
                        "entry_date": entry_date.strftime("%Y-%m-%d"),
                        "entry_price": entry_price,
                        "exit_date": trade_date.strftime("%Y-%m-%d"),
                        "exit_price": exit_price,
                        "exit_reason": exit_reason,
                        "peak_price": peak_candidate,
                        "return_pct": trade_return,
                        "hold_days": hold_days,
                    }
                )
                in_position = False
                units = 0.0
                peak_price = peak_candidate
                exit_today = True
                equity = capital
            else:
                peak_price = peak_candidate
                equity = units * close_price
                capital = equity
                event = "hold_position"
        else:
            equity = capital

        prev_equity = daily_records[-1]["equity"]
        daily_return = equity / prev_equity - 1.0 if prev_equity else 0.0
        daily_records.append(
            {
                "trade_date": trade_date,
                "equity": equity,
                "position": 1 if in_position else 0,
                "entry_price": entry_price if in_position else np.nan,
                "peak_price": peak_price if in_position else np.nan,
                "event": event,
                "daily_return": daily_return,
            }
        )

        if (not in_position) and reenter_at_next_close:
            in_position = True
            entry_date = trade_date
            entry_price = close_price
            entry_capital = capital
            units = capital / entry_price if entry_price else 0.0
            peak_price = entry_price
            reenter_at_next_close = False
            daily_records[-1]["position"] = 1
            daily_records[-1]["entry_price"] = entry_price
            daily_records[-1]["peak_price"] = peak_price
            daily_records[-1]["event"] = "reenter_at_close"

        if exit_today and idx < len(data) - 1:
            reenter_at_next_close = True

    if in_position:
        final_row = data.iloc[-1]
        final_price = float(final_row["close"])
        final_date = final_row["trade_date"]
        final_capital = units * final_price
        capital = final_capital
        trade_logs.append(
            {
                "symbol": symbol,
                "name": name,
                "stop_loss_pct": stop_loss_pct,
                "activation_pct": activation_pct,
                "drawdown_pct": drawdown_pct,
                "entry_date": entry_date.strftime("%Y-%m-%d"),
                "entry_price": entry_price,
                "exit_date": final_date.strftime("%Y-%m-%d"),
                "exit_price": final_price,
                "exit_reason": "period_end",
                "peak_price": peak_price,
                "return_pct": capital / entry_capital - 1.0,
                "hold_days": int((final_date - entry_date).days),
            }
        )
        daily_records[-1]["equity"] = capital
        if len(daily_records) >= 2:
            prev_equity = daily_records[-2]["equity"]
            daily_records[-1]["daily_return"] = capital / prev_equity - 1.0 if prev_equity else 0.0

    daily_df = pd.DataFrame(daily_records)
    daily_df = daily_df.merge(env_map[["trade_date", "environment"]], on="trade_date", how="left")

    total_return = float(daily_df.iloc[-1]["equity"] - 1.0)
    sharpe = calc_sharpe(daily_df["daily_return"])
    max_drawdown = calc_max_drawdown(daily_df["equity"])
    trade_returns = [t["return_pct"] for t in trade_logs]
    trade_count = len(trade_logs)
    win_rate = float(sum(1 for x in trade_returns if x > 0) / trade_count) if trade_count else 0.0

    env_metrics = calc_env_metrics(daily_df)

    result = StrategyResult(
        symbol=symbol,
        name=name,
        stop_loss_pct=stop_loss_pct,
        activation_pct=activation_pct,
        drawdown_pct=drawdown_pct,
        total_return=total_return,
        sharpe=sharpe,
        max_drawdown=max_drawdown,
        trade_count=trade_count,
        win_rate=win_rate,
        benchmark_total_return=float(benchmark["total_return"]),
        benchmark_sharpe=float(benchmark["sharpe"]),
        benchmark_max_drawdown=float(benchmark["max_drawdown"]),
        excess_return=total_return - float(benchmark["total_return"]),
        source_table=source_table,
        first_trade_date=data.iloc[0]["trade_date"].strftime("%Y%m%d"),
        last_trade_date=data.iloc[-1]["trade_date"].strftime("%Y%m%d"),
        rows=len(data),
        env_up_return=float(env_metrics["env_up_return"]),
        env_down_return=float(env_metrics["env_down_return"]),
        env_range_return=float(env_metrics["env_range_return"]),
        env_up_days=int(env_metrics["env_up_days"]),
        env_down_days=int(env_metrics["env_down_days"]),
        env_range_days=int(env_metrics["env_range_days"]),
    )
    return result, daily_df, trade_logs


def aggregate_portfolio_results(
    combo_results: List[Tuple[StrategyResult, pd.DataFrame]],
    stop_loss_pct: float,
    activation_pct: float,
    drawdown_pct: float,
) -> Dict[str, Any]:
    if not combo_results:
        raise BacktestError("组合聚合失败：没有可用结果")

    merged: Optional[pd.DataFrame] = None
    bench_merged: Optional[pd.DataFrame] = None

    for result, daily_df in combo_results:
        part = daily_df[["trade_date", "equity", "daily_return", "environment"]].copy()
        part = part.rename(columns={"equity": f"equity_{result.symbol}", "daily_return": f"ret_{result.symbol}"})
        if merged is None:
            merged = part
        else:
            merged = merged.merge(part, on=["trade_date", "environment"], how="outer")

        bench = pd.DataFrame(
            {
                "trade_date": daily_df["trade_date"],
                f"bench_equity_{result.symbol}": (1.0 + daily_df["daily_return"] * 0.0),
            }
        )
        # bench 数据直接来自 StrategyResult 对应标的的 buy-and-hold 指标不好逐日重构，故用结果外部另算更稳妥。
        # 此处占位不会参与最终结果。
        if bench_merged is None:
            bench_merged = bench
        else:
            bench_merged = bench_merged.merge(bench, on="trade_date", how="outer")

    assert merged is not None
    merged = merged.sort_values("trade_date").reset_index(drop=True)
    equity_cols = [c for c in merged.columns if c.startswith("equity_")]
    merged["portfolio_equity"] = merged[equity_cols].mean(axis=1)
    merged["daily_return"] = merged["portfolio_equity"].pct_change().fillna(0.0)

    env_metrics = calc_env_metrics(merged[["trade_date", "portfolio_equity", "daily_return", "environment"]].rename(columns={"portfolio_equity": "equity"}))

    total_return = float(merged.iloc[-1]["portfolio_equity"] - 1.0)
    sharpe = calc_sharpe(merged["daily_return"])
    max_drawdown = calc_max_drawdown(merged["portfolio_equity"])

    avg_trade_count = float(np.mean([r.trade_count for r, _ in combo_results]))
    avg_win_rate = float(np.mean([r.win_rate for r, _ in combo_results]))
    benchmark_total_return = float(np.mean([r.benchmark_total_return for r, _ in combo_results]))
    benchmark_sharpe = float(np.mean([r.benchmark_sharpe for r, _ in combo_results]))
    benchmark_max_drawdown = float(np.mean([r.benchmark_max_drawdown for r, _ in combo_results]))

    return {
        "symbol": "ALL",
        "name": "等权组合",
        "stop_loss_pct": stop_loss_pct,
        "activation_pct": activation_pct,
        "drawdown_pct": drawdown_pct,
        "total_return": total_return,
        "sharpe": sharpe,
        "max_drawdown": max_drawdown,
        "trade_count": avg_trade_count,
        "win_rate": avg_win_rate,
        "benchmark_total_return": benchmark_total_return,
        "benchmark_sharpe": benchmark_sharpe,
        "benchmark_max_drawdown": benchmark_max_drawdown,
        "excess_return": total_return - benchmark_total_return,
        "source_table": "mixed",
        "first_trade_date": min(r.first_trade_date for r, _ in combo_results),
        "last_trade_date": max(r.last_trade_date for r, _ in combo_results),
        "rows": int(len(merged)),
        **env_metrics,
    }


def choose_recommended_combo(all_df: pd.DataFrame) -> pd.Series:
    portfolio_df = all_df[all_df["symbol"] == "ALL"].copy()
    if portfolio_df.empty:
        raise BacktestError("没有 ALL 组合结果，无法选取推荐参数")

    filtered = portfolio_df[
        (portfolio_df["total_return"] >= portfolio_df["benchmark_total_return"]) &
        (portfolio_df["max_drawdown"] >= portfolio_df["benchmark_max_drawdown"])
    ].copy()

    if filtered.empty:
        filtered = portfolio_df.copy()

    filtered = filtered.sort_values(
        by=["sharpe", "total_return", "max_drawdown", "excess_return"],
        ascending=[False, False, False, False],
    )
    return filtered.iloc[0]


def run_backtest(start_date: str, end_date: str, output_path: Path) -> Tuple[pd.DataFrame, List[DataIntegrityReport], pd.Series]:
    results_rows: List[Dict[str, Any]] = []
    integrity_reports: List[DataIntegrityReport] = []
    price_data_map: Dict[str, Tuple[pd.DataFrame, str, pd.DataFrame]] = {}

    with get_conn() as conn:
        for symbol, name in SYMBOLS.items():
            df, report = build_integrity_report(conn, symbol, name, start_date, end_date)
            env_map = build_environment_map(df)
            integrity_reports.append(report)
            price_data_map[symbol] = (df, report.source_table or "unknown", env_map)

        for stop_loss_pct in FIXED_STOP_LOSS_LIST:
            for activation_pct in TAKE_PROFIT_ACTIVATION_LIST:
                for drawdown_pct in TRAILING_DRAWDOWN_LIST:
                    combo_daily: List[Tuple[StrategyResult, pd.DataFrame]] = []
                    for symbol, name in SYMBOLS.items():
                        df, source_table, env_map = price_data_map[symbol]
                        result, daily_df, _trade_logs = simulate_strategy(
                            df=df,
                            env_map=env_map,
                            symbol=symbol,
                            name=name,
                            source_table=source_table,
                            stop_loss_pct=stop_loss_pct,
                            activation_pct=activation_pct,
                            drawdown_pct=drawdown_pct,
                        )
                        results_rows.append(result.__dict__)
                        combo_daily.append((result, daily_df))

                    portfolio_row = aggregate_portfolio_results(
                        combo_results=combo_daily,
                        stop_loss_pct=stop_loss_pct,
                        activation_pct=activation_pct,
                        drawdown_pct=drawdown_pct,
                    )
                    results_rows.append(portfolio_row)

    results_df = pd.DataFrame(results_rows)
    results_df = results_df.sort_values(
        by=["symbol", "total_return", "sharpe", "max_drawdown"],
        ascending=[True, False, False, False],
    ).reset_index(drop=True)
    results_df["stop_loss"] = results_df["stop_loss_pct"].map(pct_to_str)
    results_df["activation"] = results_df["activation_pct"].map(pct_to_str)
    results_df["drawdown"] = results_df["drawdown_pct"].map(pct_to_str)

    recommended = choose_recommended_combo(results_df)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    export_cols = [
        "symbol", "name", "stop_loss", "activation", "drawdown",
        "total_return", "sharpe", "max_drawdown", "trade_count", "win_rate",
        "benchmark_total_return", "benchmark_sharpe", "benchmark_max_drawdown", "excess_return",
        "env_up_return", "env_down_return", "env_range_return",
        "env_up_days", "env_down_days", "env_range_days",
        "source_table", "first_trade_date", "last_trade_date", "rows",
        "stop_loss_pct", "activation_pct", "drawdown_pct",
    ]
    results_df.to_csv(output_path, index=False, columns=export_cols, encoding="utf-8-sig")
    return results_df, integrity_reports, recommended


def print_top_table(results_df: pd.DataFrame, symbol: str, top_n: int = 5) -> None:
    sub = results_df[results_df["symbol"] == symbol].copy()
    cols = ["stop_loss", "activation", "drawdown", "total_return", "sharpe", "max_drawdown", "trade_count", "excess_return"]
    print(f"\n=== {symbol} Top {top_n} ===")
    if sub.empty:
        print("无结果")
        return
    show = sub.sort_values(by=["sharpe", "total_return", "max_drawdown"], ascending=[False, False, False]).head(top_n)[cols]
    print(show.to_string(index=False, justify="center"))


def print_integrity_reports(reports: Iterable[DataIntegrityReport]) -> None:
    print("\n=== 数据完整性报告 ===")
    for report in reports:
        print(f"\n[{report.name} {report.symbol}]")
        print(f"- 数据来源表: {report.source_table}")
        print(f"- 请求区间: {report.requested_start} ~ {report.requested_end}")
        print(f"- 实际覆盖: {report.first_available} ~ {report.last_available}，共 {report.rows} 条")
        if report.missing_head_range:
            print(f"- 起始缺失: {report.missing_head_range}")
        else:
            print("- 起始缺失: 无")
        print(f"- stock_daily_basic 覆盖条数: {report.daily_basic_rows}")
        if report.long_gaps:
            print("- 长间隔:")
            for item in report.long_gaps[:5]:
                print(f"  * {item}")
            if len(report.long_gaps) > 5:
                print(f"  * ... 另有 {len(report.long_gaps) - 5} 处")
        else:
            print("- 长间隔: 无明显 >7 天间隔")
        if report.notes:
            for note in report.notes:
                print(f"- 备注: {note}")


def print_key_conclusions(results_df: pd.DataFrame, recommended: pd.Series, output_path: Path) -> None:
    portfolio_top = recommended
    hs300_best = results_df[results_df["symbol"] == "000300.SH"].sort_values(
        by=["sharpe", "total_return", "max_drawdown"], ascending=[False, False, False]
    ).iloc[0]
    sse_best = results_df[results_df["symbol"] == "000001.SH"].sort_values(
        by=["sharpe", "total_return", "max_drawdown"], ascending=[False, False, False]
    ).iloc[0]

    print("\n=== 推荐参数（综合稳健优先）===")
    print(
        f"推荐组合：固定止损 {portfolio_top['stop_loss']} / 动态止盈激活 {portfolio_top['activation']} / 峰值回撤 {portfolio_top['drawdown']}"
    )
    print(
        f"组合表现：总收益 {pct_to_str(float(portfolio_top['total_return']))}，"
        f"夏普 {float(portfolio_top['sharpe']):.3f}，"
        f"最大回撤 {pct_to_str(float(portfolio_top['max_drawdown']))}，"
        f"相对基准超额 {pct_to_str(float(portfolio_top['excess_return']))}"
    )

    print("\n=== 关键结论 ===")
    print(
        f"1. 等权组合最优参数为 止损 {portfolio_top['stop_loss']} / 激活 {portfolio_top['activation']} / 回撤 {portfolio_top['drawdown']}，"
        f"在样本区间实现 {pct_to_str(float(portfolio_top['total_return']))} 收益。"
    )
    print(
        f"2. 沪深300 最优单标参数为 止损 {hs300_best['stop_loss']} / 激活 {hs300_best['activation']} / 回撤 {hs300_best['drawdown']}，"
        f"收益 {pct_to_str(float(hs300_best['total_return']))}，最大回撤 {pct_to_str(float(hs300_best['max_drawdown']))}。"
    )
    print(
        f"3. 上证指数 最优单标参数为 止损 {sse_best['stop_loss']} / 激活 {sse_best['activation']} / 回撤 {sse_best['drawdown']}，"
        f"收益 {pct_to_str(float(sse_best['total_return']))}，最大回撤 {pct_to_str(float(sse_best['max_drawdown']))}。"
    )
    print(
        f"4. 推荐组合在上涨月 / 下跌月 / 震荡月的收益分别为 "
        f"{pct_to_str(float(portfolio_top['env_up_return']))} / {pct_to_str(float(portfolio_top['env_down_return']))} / {pct_to_str(float(portfolio_top['env_range_return']))}。"
    )
    print(
        f"5. 汇总结果已写入：{output_path}"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="回测 A 股中线止盈止损参数")
    parser.add_argument("--start-date", default=START_DATE, help="开始日期，格式 YYYYMMDD")
    parser.add_argument("--end-date", default=END_DATE, help="结束日期，格式 YYYYMMDD")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="输出 CSV 路径")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_path = Path(args.output).expanduser().resolve()
    results_df, integrity_reports, recommended = run_backtest(args.start_date, args.end_date, output_path)
    print_top_table(results_df, "000300.SH")
    print_top_table(results_df, "000001.SH")
    print_top_table(results_df, "ALL")
    print_key_conclusions(results_df, recommended, output_path)
    print_integrity_reports(integrity_reports)


if __name__ == "__main__":
    main()
