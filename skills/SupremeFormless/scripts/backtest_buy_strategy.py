#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""买入策略 6 个月回测。

回测区间：2025-10-08 ~ 2026-04-08

实现要点：
1. 候选池：默认使用沪深300最新成分股（截至回测结束日前最近一期 index_weight）。
2. 信号生成：
   - 优先复用 BuyStrategy.generate_buy_signals() 的市场环境过滤与排除逻辑；
   - 候选池改为纯趋势评分驱动：
       * 趋势分：sf.trending.compute_trend_score()
       * 趋势阈值：trend_score >= 74
       * 保留量能过滤与技术面二次确认
3. 买入执行：按“前一交易日收盘生成信号，下一交易日开盘买入”模拟，
   使用 CapitalManagement 进行 10 万账户、单股 20%、总仓位 80% 的仓位分配。
4. 卖出执行：按 StopLossProfitStrategy 参数模拟：
   - 固定止损 -7%
   - 浮盈达到 +10% 后激活追踪止盈
   - 从峰值回撤 6% 止盈（不低于成本价）
5. 市场环境：使用上证指数日线构造简化情绪分；若 BuyStrategy 判定 weak，则跳过新增买入。
6. 基准：同期沪深300收益率。

数据源说明：
- 优先读取本地数据库中的 Tushare 日线镜像（public.stock_daily / public.stock_index_daily）；
- 若本地缺少个别标的数据，则回退到 sf.update_tushare.call_tushare() 直接请求 Tushare。

输出：
- 终端打印完整回测报告
- JSON 报告：skills/SupremeFormless/outputs/backtest_buy_strategy_report.json
- 交易明细：skills/SupremeFormless/outputs/backtest_buy_strategy_trades.csv
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd
import psycopg

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.settings import get_db_url  # noqa: E402
from skills.SupremeFormless.scoring.trending.trending_score import compute_trend_score  # noqa: E402
from skills.SupremeFormless.data.pipeline.update_tushare import call_tushare  # noqa: E402

# 模拟盘(qmt)模块已退役（2026-06-16），买入策略回测依赖的 qmt.strategies 不再可用。
# 持仓股票池的回测分析请使用 backtest/ 目录下的回测引擎。
try:
    from skills.SupremeFormless.qmt.strategies.buy_strategy import BuyStrategy  # noqa: E402
    from skills.SupremeFormless.qmt.strategies.capital_management import CapitalManagement  # noqa: E402
    from skills.SupremeFormless.qmt.strategies.stop_loss_profit import StopLossProfitStrategy  # noqa: E402
    _QMT_STRATEGIES_AVAILABLE = True
except ImportError:
    _QMT_STRATEGIES_AVAILABLE = False
    BuyStrategy = None  # type: ignore[assignment,misc]
    CapitalManagement = None  # type: ignore[assignment,misc]
    StopLossProfitStrategy = None  # type: ignore[assignment,misc]


START_DATE = "20251008"
END_DATE = "20260408"
PRELOAD_START = "20250701"  # 预加载更长周期，供 MA60 / RSI / 趋势分计算
INITIAL_CAPITAL = 100_000.0
POOL_INDEX = "000300.SH"  # 沪深300 成分股
MARKET_INDEX = "000001.SH"  # 上证指数，用于市场环境判断
BENCHMARK_INDEX = "000300.SH"
TRADING_DAYS_PER_YEAR = 252
TREND_SCORE_MIN = 74

OUTPUT_DIR = WORKSPACE_ROOT / "skills" / "SupremeFormless" / "outputs"
REPORT_PATH = OUTPUT_DIR / "backtest_buy_strategy_report.json"
TRADES_PATH = OUTPUT_DIR / "backtest_buy_strategy_trades.csv"
EQUITY_PATH = OUTPUT_DIR / "backtest_buy_strategy_equity.csv"


@dataclass
class TradeRecord:
    ts_code: str
    name: str
    buy_date: str
    sell_date: str
    buy_price: float
    sell_price: float
    shares: int
    hold_days: int
    pnl: float
    pnl_pct: float
    exit_reason: str


@dataclass
class Position:
    ts_code: str
    name: str
    shares: int
    cost_price: float
    entry_date: pd.Timestamp
    peak_price: float
    last_close: float


class BacktestError(RuntimeError):
    pass


class BuyStrategyBacktester:
    def __init__(
        self,
        start_date: str = START_DATE,
        end_date: str = END_DATE,
        initial_capital: float = INITIAL_CAPITAL,
        pool_index: str = POOL_INDEX,
        benchmark_index: str = BENCHMARK_INDEX,
        market_index: str = MARKET_INDEX,
    ):
        self.start_date = start_date
        self.end_date = end_date
        self.preload_start = PRELOAD_START
        self.initial_capital = float(initial_capital)
        self.pool_index = pool_index
        self.benchmark_index = benchmark_index
        self.market_index = market_index

        if not _QMT_STRATEGIES_AVAILABLE:
            raise RuntimeError(
                "买入策略回测已退役：模拟盘(qmt)模块于 2026-06-16 移除，"
                "qmt.strategies 不再可用。持仓股票池回测请使用 backtest/ 目录下的引擎。"
            )

        self.buy_strategy = BuyStrategy()
        self.capital_management = CapitalManagement()
        self.stop_strategy = StopLossProfitStrategy()

        self.conn: Optional[psycopg.Connection] = None
        self.member_codes: list[str] = []
        self.name_map: dict[str, str] = {}
        self.stock_map: dict[str, pd.DataFrame] = {}
        self.market_df: pd.DataFrame = pd.DataFrame()
        self.benchmark_df: pd.DataFrame = pd.DataFrame()
        self.trading_days: list[pd.Timestamp] = []
        self.trade_day_index: dict[pd.Timestamp, int] = {}
        self.data_source_summary: dict[str, Any] = {
            "stock_daily_db_rows": 0,
            "stock_daily_tushare_symbols": [],
            "index_daily_tushare_symbols": [],
        }

    # ---------- 数据加载 ----------

    def connect(self) -> psycopg.Connection:
        if self.conn is None or self.conn.closed:
            self.conn = psycopg.connect(get_db_url())
        return self.conn

    def fetch_pool_members(self) -> list[str]:
        conn = self.connect()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT max(trade_date)
                FROM public.index_weight
                WHERE index_code = %s AND trade_date <= %s
                """,
                (self.pool_index, self.end_date),
            )
            latest_weight_date = cur.fetchone()[0]
            if not latest_weight_date:
                raise BacktestError(f"未找到 {self.pool_index} 成分股数据")

            cur.execute(
                """
                SELECT w.con_code, COALESCE(b.name, w.con_code) AS name
                FROM public.index_weight w
                LEFT JOIN public.stock_basic b ON b.ts_code = w.con_code
                WHERE w.index_code = %s AND w.trade_date = %s
                ORDER BY w.weight DESC, w.con_code ASC
                """,
                (self.pool_index, latest_weight_date),
            )
            rows = cur.fetchall()

        if not rows:
            raise BacktestError(f"{self.pool_index} 在 {latest_weight_date} 无成分股")

        self.member_codes = [r[0] for r in rows]
        self.name_map = {r[0]: r[1] for r in rows}
        return self.member_codes

    def _normalize_daily_df(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        out = df.copy()
        out["trade_date"] = pd.to_datetime(out["trade_date"].astype(str), format="%Y%m%d", errors="coerce")
        for col in ["open", "high", "low", "close"]:
            out[col] = pd.to_numeric(out[col], errors="coerce")
        out = out.dropna(subset=["trade_date", "open", "high", "low", "close"]).sort_values("trade_date")
        out = out.drop_duplicates(subset=["trade_date"], keep="last").reset_index(drop=True)
        return out

    def _apply_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        close = out["close"]
        out["ma5"] = close.rolling(5).mean()
        out["ma10"] = close.rolling(10).mean()
        out["ma20"] = close.rolling(20).mean()
        out["ma60"] = close.rolling(60).mean()

        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        out["macd"] = ema12 - ema26
        out["macd_signal"] = out["macd"].ewm(span=9, adjust=False).mean()
        out["macd_hist"] = out["macd"] - out["macd_signal"]

        delta = close.diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, np.nan)
        out["rsi14"] = 100 - (100 / (1 + rs))

        out["bias_pct"] = (out["close"] / out["ma20"] - 1) * 100

        # 量能指标
        if "vol" in out.columns:
            out["vol_ma20"] = out["vol"].rolling(20).mean()
            out["vol_ratio"] = out["vol"] / out["vol_ma20"].replace(0, np.nan)
        return out

    def _fetch_db_stock_daily(self, codes: list[str]) -> dict[str, pd.DataFrame]:
        if not codes:
            return {}
        conn = self.connect()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ts_code, trade_date, open, high, low, close, vol
                FROM public.stock_daily
                WHERE ts_code = ANY(%s)
                  AND trade_date BETWEEN %s AND %s
                ORDER BY ts_code, trade_date
                """,
                (codes, self.preload_start, self.end_date),
            )
            rows = cur.fetchall()

        grouped: dict[str, list[tuple[Any, ...]]] = {code: [] for code in codes}
        for row in rows:
            grouped[row[0]].append(row[1:])

        self.data_source_summary["stock_daily_db_rows"] = len(rows)

        result: dict[str, pd.DataFrame] = {}
        for code, items in grouped.items():
            if not items:
                continue
            df = pd.DataFrame(items, columns=["trade_date", "open", "high", "low", "close", "vol"])
            df = self._normalize_daily_df(df)
            if len(df) >= 40:
                result[code] = self._apply_indicators(df)
        return result

    def _fetch_tushare_daily(self, ts_code: str, is_index: bool = False) -> pd.DataFrame:
        api_name = "index_daily" if is_index else "daily"
        items = call_tushare(api_name, ts_code=ts_code, start_date=self.preload_start, end_date=self.end_date)
        df = pd.DataFrame(items)
        df = self._normalize_daily_df(df)
        if not df.empty:
            if is_index:
                self.data_source_summary["index_daily_tushare_symbols"].append(ts_code)
            else:
                self.data_source_summary["stock_daily_tushare_symbols"].append(ts_code)
        return self._apply_indicators(df) if not df.empty else df

    def _fetch_index_df(self, ts_code: str) -> pd.DataFrame:
        conn = self.connect()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT trade_date, open, high, low, close
                FROM public.stock_index_daily
                WHERE ts_code = %s
                  AND trade_date BETWEEN %s AND %s
                ORDER BY trade_date ASC
                """,
                (ts_code, self.preload_start, self.end_date),
            )
            rows = cur.fetchall()
        if rows:
            df = pd.DataFrame(rows, columns=["trade_date", "open", "high", "low", "close"])
            return self._apply_indicators(self._normalize_daily_df(df))
        return self._fetch_tushare_daily(ts_code, is_index=True)

    def load_data(self) -> None:
        self.fetch_pool_members()
        self.stock_map = self._fetch_db_stock_daily(self.member_codes)

        missing = [code for code in self.member_codes if code not in self.stock_map]
        for code in missing:
            df = self._fetch_tushare_daily(code, is_index=False)
            if len(df) >= 40:
                self.stock_map[code] = df

        self.market_df = self._fetch_index_df(self.market_index)
        self.benchmark_df = self._fetch_index_df(self.benchmark_index)

        if self.market_df.empty:
            raise BacktestError("未找到上证指数日线数据")
        if self.benchmark_df.empty:
            raise BacktestError("未找到沪深300基准日线数据")

        start_ts = pd.to_datetime(self.start_date)
        end_ts = pd.to_datetime(self.end_date)
        self.trading_days = [d for d in self.market_df["trade_date"].tolist() if start_ts <= d <= end_ts]
        self.trade_day_index = {d: i for i, d in enumerate(self.trading_days)}

        if not self.trading_days:
            raise BacktestError("回测区间内无交易日")

    # ---------- 信号与市场环境 ----------

    @staticmethod
    def _safe_float(value: Any, default: float = 0.0) -> float:
        try:
            if value is None or (isinstance(value, float) and math.isnan(value)):
                return default
            return float(value)
        except Exception:
            return default

    def build_market_data(self, day: pd.Timestamp) -> dict[str, Any]:
        market_map = self.market_df.set_index("trade_date")
        idx = market_map.index.get_loc(day)
        row = market_map.iloc[idx]

        index_3d_change = 0.0
        if idx >= 3:
            prev_close = self._safe_float(market_map.iloc[idx - 3]["close"])
            if prev_close > 0:
                index_3d_change = (self._safe_float(row["close"]) / prev_close - 1.0) * 100

        score = 50.0
        close = self._safe_float(row["close"])
        ma20 = self._safe_float(row.get("ma20"), close)
        ma60 = self._safe_float(row.get("ma60"), close)

        score += 10 if close > ma20 else -10
        score += 10 if close > ma60 else -10
        score += max(-20, min(20, index_3d_change * 4))
        score = max(0.0, min(100.0, score))

        if score < 35:
            sentiment = "恐慌"
        elif score < 45:
            sentiment = "偏空"
        elif score > 65:
            sentiment = "偏多"
        else:
            sentiment = "中性"

        return {
            "sentiment": sentiment,
            "sentiment_score": round(score, 2),
            "index_3d_change": round(index_3d_change, 2),
            "limit_up_count": 0,
            "limit_down_count": 0,
            "total_stock_count": 5000,
        }

    def calc_tech_score(self, row: pd.Series) -> float:
        score = 0.0
        close = self._safe_float(row.get("close"))
        ma5 = self._safe_float(row.get("ma5"), np.nan)
        ma10 = self._safe_float(row.get("ma10"), np.nan)
        ma20 = self._safe_float(row.get("ma20"), np.nan)
        ma60 = self._safe_float(row.get("ma60"), np.nan)
        macd = self._safe_float(row.get("macd"), np.nan)
        macd_signal = self._safe_float(row.get("macd_signal"), np.nan)
        rsi14 = self._safe_float(row.get("rsi14"), np.nan)

        if not np.isnan(ma20) and close > ma20:
            score += 20
        if not np.isnan(ma60) and close > ma60:
            score += 10

        if not np.isnan(ma5) and not np.isnan(ma10) and not np.isnan(ma20):
            if ma5 > ma10 > ma20:
                score += 30
            elif ma5 > ma20:
                score += 15

        if not np.isnan(macd) and not np.isnan(macd_signal):
            if macd > macd_signal and macd > 0:
                score += 25
            elif macd > macd_signal:
                score += 15

        if not np.isnan(rsi14):
            if 50 <= rsi14 <= 70:
                score += 15
            elif 40 <= rsi14 < 50:
                score += 8
            elif 70 < rsi14 <= 80:
                score += 8
            elif 30 <= rsi14 < 40:
                score += 3

        return round(min(score, 100.0), 2)

    def build_pool_snapshot(self, day: pd.Timestamp) -> list[dict[str, Any]]:
        pool: list[dict[str, Any]] = []
        for code, df in self.stock_map.items():
            if day not in df["trade_date"].values:
                continue
            hist = df[df["trade_date"] <= day].copy()
            if len(hist) < 60:
                continue
            row = hist.iloc[-1]
            tech_score = self.calc_tech_score(row)
            trend_score, _ = compute_trend_score(hist["close"].tolist())
            total_score = round(tech_score * 0.60 + trend_score * 0.40, 2)
            if trend_score < TREND_SCORE_MIN:
                continue

            # R1: vol_ratio >= 1.2
            vol_ratio = self._safe_float(row.get("vol_ratio"), 1.0)
            if vol_ratio < 1.2:
                continue
            # 
            # R1: close > MA20 > MA60
            ma20 = self._safe_float(row.get("ma20"), np.nan)
            ma60 = self._safe_float(row.get("ma60"), np.nan)
            if np.isnan(ma20) or np.isnan(ma60):
                continue
            if not (self._safe_float(row["close"]) > ma20 > ma60):
                continue

            # R1: MACD hist improving 2 days
            macd_hist = self._safe_float(row.get("macd_hist"), np.nan)
            prev_macd_hist = np.nan
            if len(hist) >= 2:
                prev_macd_hist = self._safe_float(hist.iloc[-2].get("macd_hist"), np.nan)
                if np.isnan(macd_hist) or np.isnan(prev_macd_hist):
                    continue
                if not (macd_hist > prev_macd_hist and macd_hist > 0):
                    continue
            pool.append(
                {
                    "ts_code": code,
                    "name": self.name_map.get(code, code),
                    "current_price": self._safe_float(row["close"]),
                    "bias_pct": self._safe_float(row.get("bias_pct")),
                    "total_score": total_score,
                    "tech_score": tech_score,
                    "trend_score": trend_score,
                    "vol_ratio": round(vol_ratio, 2),
                    "close": self._safe_float(row["close"]),
                    "ma20": ma20,
                    "ma60": ma60,
                    "macd_hist": macd_hist,
                    "prev_macd_hist": prev_macd_hist,
                }
            )
        return pool

    # ---------- 回测主循环 ----------

    def run(self) -> dict[str, Any]:
        self.load_data()

        market_map = self.market_df.set_index("trade_date")
        positions: dict[str, Position] = {}
        closed_trades: list[TradeRecord] = []
        equity_curve: list[dict[str, Any]] = []
        pending_buy_signals: list[dict[str, Any]] = []

        cash = self.initial_capital
        peak_equity = self.initial_capital
        weak_days = 0
        allow_buy_days = 0
        signal_days = 0
        signal_count = 0

        for day in self.trading_days:
            # 1) 次日开盘执行上一交易日生成的买入信号
            executable: list[dict[str, Any]] = []
            for sig in pending_buy_signals:
                code = sig["ts_code"]
                if code in positions:
                    continue
                df = self.stock_map.get(code)
                if df is None:
                    continue
                day_rows = df[df["trade_date"] == day]
                if day_rows.empty:
                    continue
                open_price = self._safe_float(day_rows.iloc[0]["open"])
                if open_price <= 0:
                    continue
                executable.append({**sig, "price": open_price, "shares": 0})

            if executable:
                positions_value_prev = sum(pos.shares * pos.last_close for pos in positions.values())
                total_asset_prev = cash + positions_value_prev
                max_drawdown_pct = (total_asset_prev / peak_equity - 1.0) * 100 if peak_equity > 0 else 0.0
                market_environment = "neutral"
                if equity_curve:
                    market_environment = equity_curve[-1].get("market_environment", "neutral")

                sized_signals = self.capital_management.calculate_position_sizes(
                    buy_signals=executable,
                    available_cash=cash,
                    current_positions=[asdict(p) for p in positions.values()],
                    account_state={
                        "total_asset": total_asset_prev,
                        "cash": cash,
                        "positions_value": positions_value_prev,
                        "max_drawdown_pct": max_drawdown_pct,
                        "holding_count": len(positions),
                    },
                    market_environment=market_environment,
                )

                for sig in sized_signals:
                    cost = self._safe_float(sig["price"]) * int(sig["shares"])
                    if cost <= 0 or cost > cash:
                        continue
                    cash -= cost
                    positions[sig["ts_code"]] = Position(
                        ts_code=sig["ts_code"],
                        name=sig["name"],
                        shares=int(sig["shares"]),
                        cost_price=self._safe_float(sig["price"]),
                        entry_date=day,
                        peak_price=self._safe_float(sig["price"]),
                        last_close=self._safe_float(sig["price"]),
                    )

            pending_buy_signals = []

            # 2) 日内检查止损 / 止盈
            to_remove: list[str] = []
            for code, pos in list(positions.items()):
                df = self.stock_map.get(code)
                if df is None:
                    continue
                day_rows = df[df["trade_date"] == day]
                if day_rows.empty:
                    continue
                row = day_rows.iloc[0]
                open_price = self._safe_float(row["open"])
                high_price = self._safe_float(row["high"])
                low_price = self._safe_float(row["low"])
                close_price = self._safe_float(row["close"])
                pos.last_close = close_price

                hard_stop_price = round(pos.cost_price * (1 - self.stop_strategy.hard_stop_pct), 2)
                exit_price: Optional[float] = None
                exit_reason: Optional[str] = None

                # 先处理固定止损
                if open_price <= hard_stop_price:
                    exit_price = open_price
                    exit_reason = "hard_stop_gap"
                elif low_price <= hard_stop_price:
                    exit_price = hard_stop_price
                    exit_reason = "hard_stop"
                else:
                    # 日内创新高后更新 peak，再判断追踪止盈
                    pos.peak_price = max(pos.peak_price, high_price)
                    if pos.peak_price >= pos.cost_price * (1 + self.stop_strategy.trail_activate_pct):
                        trail_stop_price = max(
                            round(pos.peak_price * (1 - self.stop_strategy.trail_drawdown_pct), 2),
                            pos.cost_price,
                        )
                        if open_price <= trail_stop_price:
                            exit_price = open_price
                            exit_reason = "trailing_stop_gap"
                        elif low_price <= trail_stop_price:
                            exit_price = trail_stop_price
                            exit_reason = "trailing_stop"

                if exit_price is not None and exit_reason is not None:
                    proceeds = exit_price * pos.shares
                    cost_value = pos.cost_price * pos.shares
                    pnl = proceeds - cost_value
                    hold_days = self.trade_day_index[day] - self.trade_day_index.get(pos.entry_date, self.trade_day_index[day])
                    cash += proceeds
                    closed_trades.append(
                        TradeRecord(
                            ts_code=code,
                            name=pos.name,
                            buy_date=pos.entry_date.strftime("%Y-%m-%d"),
                            sell_date=day.strftime("%Y-%m-%d"),
                            buy_price=round(pos.cost_price, 2),
                            sell_price=round(exit_price, 2),
                            shares=pos.shares,
                            hold_days=int(hold_days),
                            pnl=round(pnl, 2),
                            pnl_pct=round(pnl / cost_value * 100, 2) if cost_value else 0.0,
                            exit_reason=exit_reason,
                        )
                    )
                    to_remove.append(code)
                else:
                    pos.peak_price = max(pos.peak_price, high_price)

            for code in to_remove:
                positions.pop(code, None)

            # 3) 收盘记权益
            positions_value = 0.0
            for pos in positions.values():
                df = self.stock_map.get(pos.ts_code)
                if df is None:
                    continue
                day_rows = df[df["trade_date"] == day]
                if not day_rows.empty:
                    pos.last_close = self._safe_float(day_rows.iloc[0]["close"])
                positions_value += pos.shares * pos.last_close

            total_equity = cash + positions_value
            peak_equity = max(peak_equity, total_equity)

            # 4) 收盘后生成下一交易日买入信号
            market_data = self.build_market_data(day)
            env = self.buy_strategy.assess_market_environment(market_data)
            if env["environment"] == "weak":
                weak_days += 1
            else:
                allow_buy_days += 1

            account_state = {
                "total_asset": total_equity,
                "cash": cash,
                "positions_value": positions_value,
                "max_drawdown_pct": round((total_equity / peak_equity - 1.0) * 100, 2) if peak_equity else 0.0,
                "holding_count": len(positions),
            }
            market_data["account_state"] = account_state

            pool_snapshot = self.build_pool_snapshot(day)
            generated_signals = self.buy_strategy.generate_buy_signals(
                market_data=market_data,
                pool_stocks=pool_snapshot,
                current_positions=[asdict(p) for p in positions.values()],
                available_cash=cash,
                include_learning_insights=False,
            )

            if generated_signals:
                signal_days += 1
                signal_count += len(generated_signals)
            max_signals = 6 if env["environment"] == "neutral" else 12
            pending_buy_signals = generated_signals[:max_signals]

            equity_curve.append(
                {
                    "date": day.strftime("%Y-%m-%d"),
                    "equity": round(total_equity, 2),
                    "cash": round(cash, 2),
                    "positions_value": round(positions_value, 2),
                    "holding_count": len(positions),
                    "market_environment": env["environment"],
                    "allow_buy": bool(env["allow_buy"]),
                }
            )

        report = self.build_report(closed_trades, equity_curve, positions, weak_days, allow_buy_days, signal_days, signal_count)
        self.persist_outputs(report, closed_trades, equity_curve)
        return report

    # ---------- 报告 ----------

    def build_report(
        self,
        closed_trades: list[TradeRecord],
        equity_curve: list[dict[str, Any]],
        positions: dict[str, Position],
        weak_days: int,
        allow_buy_days: int,
        signal_days: int,
        signal_count: int,
    ) -> dict[str, Any]:
        if not equity_curve:
            raise BacktestError("权益曲线为空")

        equity_df = pd.DataFrame(equity_curve)
        equity_df["equity"] = pd.to_numeric(equity_df["equity"])
        equity_df["peak"] = equity_df["equity"].cummax()
        equity_df["drawdown"] = equity_df["equity"] / equity_df["peak"] - 1.0

        total_return = equity_df.iloc[-1]["equity"] / self.initial_capital - 1.0
        periods = max(len(equity_df), 1)
        annualized_return = (equity_df.iloc[-1]["equity"] / self.initial_capital) ** (TRADING_DAYS_PER_YEAR / periods) - 1.0
        max_drawdown = equity_df["drawdown"].min()

        trades = pd.DataFrame([asdict(t) for t in closed_trades]) if closed_trades else pd.DataFrame()
        if trades.empty:
            win_rate = 0.0
            profit_loss_ratio = 0.0
            avg_hold_days = 0.0
            trade_count = 0
            avg_win = 0.0
            avg_loss = 0.0
        else:
            trade_count = int(len(trades))
            winners = trades[trades["pnl"] > 0]
            losers = trades[trades["pnl"] < 0]
            win_rate = len(winners) / trade_count if trade_count else 0.0
            avg_hold_days = float(trades["hold_days"].mean()) if trade_count else 0.0
            avg_win = float(winners["pnl"].mean()) if not winners.empty else 0.0
            avg_loss = float(losers["pnl"].mean()) if not losers.empty else 0.0
            profit_loss_ratio = avg_win / abs(avg_loss) if avg_loss < 0 else 0.0

        benchmark_slice = self.benchmark_df[
            (self.benchmark_df["trade_date"] >= pd.to_datetime(self.start_date))
            & (self.benchmark_df["trade_date"] <= pd.to_datetime(self.end_date))
        ].copy()
        if benchmark_slice.empty:
            benchmark_return = 0.0
        else:
            benchmark_return = benchmark_slice.iloc[-1]["close"] / benchmark_slice.iloc[0]["close"] - 1.0

        open_positions = [
            {
                "ts_code": p.ts_code,
                "name": p.name,
                "shares": p.shares,
                "cost_price": round(p.cost_price, 2),
                "last_close": round(p.last_close, 2),
                "unrealized_pnl": round((p.last_close - p.cost_price) * p.shares, 2),
                "entry_date": p.entry_date.strftime("%Y-%m-%d"),
            }
            for p in positions.values()
        ]

        exit_reason_stats: dict[str, int] = {}
        if not trades.empty:
            exit_reason_stats = trades["exit_reason"].value_counts().to_dict()

        verdict = "PASS" if total_return > 0 else "FAIL"
        suggestions = []
        if verdict == "FAIL":
            suggestions = [
                "提高入选门槛：将综合分阈值从 65 提升到 70~75，并要求趋势分 >= 85，减少弱趋势标的误入。",
                "增加成交量确认：仅在量比/成交量站上 20 日均量时开仓，过滤无量反弹。",
                "对中性市进一步降风险：neutral 环境下把单股上限从 20% 降到 10%~15%，或只允许 2~3 只持仓。",
                "优化卖出参数：将追踪止盈激活从 +10% 下调到 +8%，缩短盈利回撤等待时间，减少盈利回吐。",
                "增加趋势二次确认：要求 close > MA20 > MA60 且 MACD 柱体连续 2~3 日走强，再放行买入。",
            ]

        report = {
            "period": {
                "start_date": self.start_date,
                "end_date": self.end_date,
                "trading_days": len(self.trading_days),
                "first_trade_day": self.trading_days[0].strftime("%Y-%m-%d"),
                "last_trade_day": self.trading_days[-1].strftime("%Y-%m-%d"),
            },
            "strategy": {
                "initial_capital": self.initial_capital,
                "single_position_limit": 0.20,
                "max_total_position": 0.80,
                "hard_stop_pct": self.stop_strategy.hard_stop_pct,
                "trail_activate_pct": self.stop_strategy.trail_activate_pct,
                "trail_drawdown_pct": self.stop_strategy.trail_drawdown_pct,
                "candidate_pool": f"{self.pool_index} 成分股（最近一期权重快照）",
                "signal_fallback": "纯趋势评分驱动（trend_score >= 74）+ 量能/MA/MACD 二次确认",
            },
            "data_source": self.data_source_summary,
            "market_filter": {
                "weak_days": weak_days,
                "allow_buy_days": allow_buy_days,
                "signal_days": signal_days,
                "signal_count": signal_count,
            },
            "performance": {
                "final_equity": round(float(equity_df.iloc[-1]["equity"]), 2),
                "total_return": round(total_return, 6),
                "annualized_return": round(float(annualized_return), 6),
                "max_drawdown": round(float(max_drawdown), 6),
                "win_rate": round(float(win_rate), 6),
                "profit_loss_ratio": round(float(profit_loss_ratio), 6),
                "trade_count": trade_count,
                "avg_hold_days": round(float(avg_hold_days), 2),
                "avg_win": round(float(avg_win), 2),
                "avg_loss": round(float(avg_loss), 2),
                "benchmark_return_hs300": round(float(benchmark_return), 6),
                "excess_return_vs_hs300": round(float(total_return - benchmark_return), 6),
            },
            "risk_stats": {
                "exit_reason_distribution": exit_reason_stats,
            },
            "open_positions": open_positions,
            "top_trades": {
                "best": [] if trades.empty else trades.sort_values("pnl", ascending=False).head(5).to_dict("records"),
                "worst": [] if trades.empty else trades.sort_values("pnl", ascending=True).head(5).to_dict("records"),
            },
            "verdict": verdict,
            "optimization_suggestions": suggestions,
        }
        return report

    def persist_outputs(
        self,
        report: dict[str, Any],
        closed_trades: list[TradeRecord],
        equity_curve: list[dict[str, Any]],
    ) -> None:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        trades_df = pd.DataFrame([asdict(t) for t in closed_trades]) if closed_trades else pd.DataFrame()
        trades_df.to_csv(TRADES_PATH, index=False, encoding="utf-8-sig")

        equity_df = pd.DataFrame(equity_curve)
        equity_df.to_csv(EQUITY_PATH, index=False, encoding="utf-8-sig")

    # ---------- 展示 ----------

    @staticmethod
    def pct(x: float) -> str:
        return f"{x * 100:.2f}%"

    def format_report(self, report: dict[str, Any]) -> str:
        perf = report["performance"]
        market_filter = report["market_filter"]
        lines = [
            "=" * 72,
            "买入策略 6 个月回测报告",
            "=" * 72,
            f"区间: {report['period']['start_date']} ~ {report['period']['end_date']}（{report['period']['trading_days']} 个交易日）",
            f"股票池: {report['strategy']['candidate_pool']}",
            f"信号: {report['strategy']['signal_fallback']}",
            "",
            "[绩效指标]",
            f"- 总收益率: {self.pct(perf['total_return'])}",
            f"- 年化收益率: {self.pct(perf['annualized_return'])}",
            f"- 最大回撤: {self.pct(perf['max_drawdown'])}",
            f"- 胜率: {self.pct(perf['win_rate'])}",
            f"- 盈亏比: {perf['profit_loss_ratio']:.2f}",
            f"- 交易次数: {perf['trade_count']}",
            f"- 平均持有天数: {perf['avg_hold_days']:.2f}",
            f"- 同期沪深300收益率: {self.pct(perf['benchmark_return_hs300'])}",
            f"- 超额收益: {self.pct(perf['excess_return_vs_hs300'])}",
            f"- 期末权益: {perf['final_equity']:.2f}",
            "",
            "[市场过滤]",
            f"- 弱市跳过天数: {market_filter['weak_days']}",
            f"- 允许买入天数: {market_filter['allow_buy_days']}",
            f"- 产生信号天数: {market_filter['signal_days']}",
            f"- 累计原始信号数: {market_filter['signal_count']}",
            "",
            f"结论: {report['verdict']}",
        ]
        if report["optimization_suggestions"]:
            lines.extend(["", "[优化建议]"] + [f"- {s}" for s in report["optimization_suggestions"]])
        lines.extend(
            [
                "",
                f"报告已保存: {REPORT_PATH}",
                f"交易明细已保存: {TRADES_PATH}",
                f"权益曲线已保存: {EQUITY_PATH}",
            ]
        )
        return "\n".join(lines)


def run_backtest() -> dict[str, Any]:
    runner = BuyStrategyBacktester()
    report = runner.run()
    print(runner.format_report(report))
    return report


def main() -> None:
    if not _QMT_STRATEGIES_AVAILABLE:
        print(
            "⏭️ 买入策略回测已退役：模拟盘(qmt)模块于 2026-06-16 移除。"
            "持仓股票池回测请使用 backtest/ 目录下的引擎。",
            flush=True,
        )
        raise SystemExit(0)

    parser = argparse.ArgumentParser(description="买入策略 6 个月回测")
    parser.add_argument("--start-date", default=START_DATE, help="回测开始日期 YYYYMMDD")
    parser.add_argument("--end-date", default=END_DATE, help="回测结束日期 YYYYMMDD")
    parser.add_argument("--initial-capital", type=float, default=INITIAL_CAPITAL, help="初始资金")
    args = parser.parse_args()

    runner = BuyStrategyBacktester(
        start_date=args.start_date,
        end_date=args.end_date,
        initial_capital=args.initial_capital,
    )
    report = runner.run()
    print(runner.format_report(report))


if __name__ == "__main__":
    main()
