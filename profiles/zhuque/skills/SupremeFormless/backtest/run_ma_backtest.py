# -*- coding: utf-8 -*-
"""均线止盈止损策略回测主脚本。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.backtest.core.backtest_engine import BacktestEngine
from skills.SupremeFormless.backtest.core.data_fetcher import BacktestDataFetcher
from skills.SupremeFormless.backtest.core.report_generator import ReportGenerator
from skills.SupremeFormless.backtest.strategies.ma_stop_loss_profit import MAStopLossProfitStrategy
from skills.SupremeFormless.backtest.strategies.fixed_stop_only import FixedStopLossOnlyStrategy
from skills.SupremeFormless.backtest.strategies.simple_buy import SimpleBuyAndHoldStrategy
from skills.SupremeFormless.backtest.reports.markdown_report import generate_markdown_report


def fetch_price_data(symbols: list[str], start_date: str, end_date: str) -> dict[str, dict[str, dict[str, float]]]:
    """从 PostgreSQL 拉取复权收盘价数据，构建 price_data 字典。"""
    conn = psycopg.connect(get_db_url(), row_factory=dict_row)
    try:
        price_data = {}
        all_dates = set()

        for ts_code in symbols:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT
                        d.trade_date AS trade_date,
                        d.open * COALESCE(a.adj_factor, 1.0) AS open,
                        d.close * COALESCE(a.adj_factor, 1.0) AS close,
                        d.high * COALESCE(a.adj_factor, 1.0) AS high,
                        d.low * COALESCE(a.adj_factor, 1.0) AS low
                    FROM public.stock_daily d
                    LEFT JOIN public.stock_adj_factor a
                        ON a.ts_code = d.ts_code
                       AND a.trade_date = d.trade_date
                    WHERE d.ts_code = %s
                      AND d.trade_date BETWEEN %s AND %s
                    ORDER BY trade_date ASC
                """, (ts_code, start_date.replace("-", ""), end_date.replace("-", "")))
                rows = cur.fetchall()

            symbol_data = {}
            for row in rows:
                td = row["trade_date"]
                all_dates.add(td)
                symbol_data[td] = {
                    "open": float(row["open"]) if row["open"] is not None else None,
                    "close": float(row["close"]) if row["close"] is not None else None,
                    "high": float(row["high"]) if row["high"] is not None else None,
                    "low": float(row["low"]) if row["low"] is not None else None,
                }
            if symbol_data:
                price_data[ts_code] = symbol_data

        return price_data
    finally:
        conn.close()


def _calc_trade_stats(trade_records: list, symbol: str | None = None) -> dict:
    """计算单只股票或整体的详细交易统计。"""
    if symbol:
        sell_records = [r for r in trade_records if r.action == "sell" and r.symbol == symbol and r.pnl is not None]
    else:
        sell_records = [r for r in trade_records if r.action == "sell" and r.pnl is not None]

    if not sell_records:
        return {
            "trade_count": 0,
            "win_count": 0,
            "loss_count": 0,
            "win_rate": 0.0,
            "avg_profit": 0.0,
            "avg_loss": 0.0,
            "profit_loss_ratio": 0.0,
            "total_pnl": 0.0,
        }

    profits = [r.pnl for r in sell_records if r.pnl > 0]
    losses = [r.pnl for r in sell_records if r.pnl < 0]

    win_count = len(profits)
    loss_count = len(losses)
    trade_count = win_count + loss_count
    win_rate = win_count / trade_count if trade_count > 0 else 0.0
    avg_profit = sum(profits) / win_count if win_count > 0 else 0.0
    avg_loss = sum(losses) / loss_count if loss_count > 0 else 0.0
    profit_loss_ratio = abs(avg_profit / avg_loss) if avg_loss != 0 else float('inf') if avg_profit > 0 else 0.0
    total_pnl = sum(r.pnl for r in sell_records)

    return {
        "trade_count": trade_count,
        "win_count": win_count,
        "loss_count": loss_count,
        "win_rate": win_rate,
        "avg_profit": avg_profit,
        "avg_loss": avg_loss,
        "profit_loss_ratio": profit_loss_ratio,
        "total_pnl": total_pnl,
    }


def run_backtest(
    symbols: list[str],
    start_date: str,
    end_date: str,
    strategy_name: str,
    stop_strategy,
) -> tuple:
    """运行回测并返回结果。"""
    price_data = fetch_price_data(symbols, start_date, end_date)
    if not price_data:
        raise ValueError("No price data fetched")

    # 构建 trading_dates（所有有数据的交易日并集，排序）
    all_dates = set()
    for symbol, data in price_data.items():
        all_dates.update(data.keys())
    trading_dates = sorted(all_dates)

    # 统一日期格式为 YYYY-MM-DD
    trading_dates = [f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in trading_dates]
    # 转换 price_data 的键为统一格式
    price_data_normalized = {}
    for symbol, data in price_data.items():
        price_data_normalized[symbol] = {}
        for d, row in data.items():
            normalized = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            price_data_normalized[symbol][normalized] = row

    data_fetcher = BacktestDataFetcher(
        price_data=price_data_normalized,
        trading_dates=trading_dates,
    )

    buy_strategy = SimpleBuyAndHoldStrategy(symbols=symbols, allocation_pct=1.0 / len(symbols))

    # 组合策略
    class _Composite:
        def __init__(self, *strategies):
            self.strategies = strategies

        def get_name(self):
            return strategy_name

        def generate_signals(self, trade_date, state):
            signals = []
            for s in self.strategies:
                signals.extend(s.generate_signals(trade_date, state))
            return signals

    composite = _Composite(buy_strategy, stop_strategy)

    engine = BacktestEngine(
        strategy=composite,
        data_fetcher=data_fetcher,
        initial_capital=100000.0,
        fee_rate=0.0003,
    )
    result = engine.run(start_date=start_date, end_date=end_date)
    return result, data_fetcher


def main():
    symbols = [
        "600276.SH",
        "603716.SH",
        "000032.SZ",
        "002180.SZ",
        "002960.SZ",
        "688777.SH",
    ]
    # 301579.SZ 芯动联科无数据，跳过

    start_date = "2025-10-21"
    end_date = "2026-04-21"

    print("=" * 60)
    print(f"回测标的: {symbols}")
    print(f"回测周期: {start_date} ~ {end_date}")
    print("=" * 60)

    # === 均线策略 ===
    ma_strategy = MAStopLossProfitStrategy()
    ma_result, _ = run_backtest(symbols, start_date, end_date, "均线止盈止损策略", ma_strategy)

    # === 基准策略（仅固定止损-5%）===
    fixed_strategy = FixedStopLossOnlyStrategy()
    fixed_result, _ = run_backtest(symbols, start_date, end_date, "纯固定止损基准", fixed_strategy)

    # === 生成报告 ===
    lines = []
    lines.append(f"# 均线止盈止损策略回测报告")
    lines.append("")
    lines.append(f"**回测周期**: {start_date} ~ {end_date}")
    lines.append(f"**回测标的**: {', '.join(symbols)}")
    lines.append(f"**初始资金**: 100,000")
    lines.append("")
    lines.append("---")
    lines.append("")

    # 汇总对比
    lines.append("## 策略汇总对比")
    lines.append("")
    lines.append("| 指标 | 均线止盈止损策略 | 纯固定止损基准 |")
    lines.append("|------|------------------|----------------|")
    lines.append(f"| 最终市值 | {ma_result.final_value:,.2f} | {fixed_result.final_value:,.2f} |")
    lines.append(f"| 总收益率 | {ma_result.total_return*100:.2f}% | {fixed_result.total_return*100:.2f}% |")
    lines.append(f"| 年化收益率 | {ma_result.annualized_return*100:.2f}% | {fixed_result.annualized_return*100:.2f}% |")
    lines.append(f"| 最大回撤 | {ma_result.max_drawdown*100:.2f}% | {fixed_result.max_drawdown*100:.2f}% |")
    lines.append(f"| 胜率 | {ma_result.win_rate*100:.2f}% | {fixed_result.win_rate*100:.2f}% |")
    lines.append(f"| 交易次数 | {ma_result.trade_count} | {fixed_result.trade_count} |")
    lines.append("")

    for label, result in [("均线止盈止损策略", ma_result), ("纯固定止损基准", fixed_result)]:
        lines.append(f"## {label} 详细统计")
        lines.append("")
        lines.append("### 整体指标")
        lines.append("")
        lines.append("| 指标 | 值 |")
        lines.append("|------|-----|")
        stats = _calc_trade_stats(result.trade_records)
        lines.append(f"| 交易次数（卖出） | {stats['trade_count']} |")
        lines.append(f"| 盈利次数 | {stats['win_count']} |")
        lines.append(f"| 亏损次数 | {stats['loss_count']} |")
        lines.append(f"| 胜率 | {stats['win_rate']*100:.2f}% |")
        lines.append(f"| 平均盈利 | {stats['avg_profit']:.2f} |")
        lines.append(f"| 平均亏损 | {stats['avg_loss']:.2f} |")
        lines.append(f"| 盈亏比 | {stats['profit_loss_ratio']:.2f} |")
        lines.append(f"| 总盈亏 | {stats['total_pnl']:.2f} |")
        lines.append(f"| 总收益率 | {result.total_return*100:.2f}% |")
        lines.append(f"| 最大回撤 | {result.max_drawdown*100:.2f}% |")
        lines.append("")

        lines.append("### 单只股票统计")
        lines.append("")
        lines.append("| 标的 | 交易次数 | 胜率 | 平均盈利 | 平均亏损 | 盈亏比 | 总盈亏 | 总收益率 |")
        lines.append("|------|---------|------|---------|---------|--------|--------|---------|")

        for symbol in symbols:
            symbol_buys = [r for r in result.trade_records if r.action == "buy" and r.symbol == symbol]
            symbol_sells = [r for r in result.trade_records if r.action == "sell" and r.symbol == symbol]

            stats_s = _calc_trade_stats(result.trade_records, symbol)
            
            # 计算单只股票总收益率：总买入金额 vs 总卖出金额（含未清仓的期末市值）
            total_buy = sum(r.amount + r.fee for r in symbol_buys)
            total_sell = sum(r.amount - r.fee for r in symbol_sells)
            symbol_return = ((total_sell / total_buy) - 1.0) * 100.0 if total_buy > 0 else 0.0
            
            lines.append(
                f"| {symbol} | {stats_s['trade_count']} | {stats_s['win_rate']*100:.2f}% | "
                f"{stats_s['avg_profit']:.2f} | {stats_s['avg_loss']:.2f} | "
                f"{stats_s['profit_loss_ratio']:.2f} | {stats_s['total_pnl']:.2f} | "
                f"{symbol_return:.2f}% |"
            )

        lines.append("")

    # 交易明细
    lines.append("## 均线策略交易明细")
    lines.append("")
    lines.append("| 日期 | 操作 | 标的 | 价格 | 股数 | 盈亏 | 原因 |")
    lines.append("|------|------|------|------|------|------|------|")
    for r in ma_result.trade_records:
        pnl_str = f"{r.pnl:.2f}" if r.pnl is not None else "-"
        lines.append(
            f"| {r.trade_date} | {r.action} | {r.symbol} | {r.price:.2f} | {r.shares} | {pnl_str} | {r.reason} |"
        )

    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("*报告生成时间: 2026-04-21*")

    report_text = "\n".join(lines)
    print(report_text)

    # 保存到文件
    report_dir = Path(__file__).resolve().parent / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / "ma_stop_loss_profit_report.md"
    report_path.write_text(report_text, encoding="utf-8")
    print(f"\n报告已保存到: {report_path}")


if __name__ == "__main__":
    main()
