# -*- coding: utf-8 -*-
"""Markdown 报告生成器。"""

from __future__ import annotations

from ..core.backtest_engine import BacktestResult


def _format_pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def generate_markdown_report(result: BacktestResult) -> str:
    """生成 markdown 回测报告。"""

    conclusion = "策略表现稳定" if result.total_return > 0 and result.max_drawdown > -0.15 else "策略需继续校准"
    metrics = [
        ("初始资金", f"{result.initial_capital:.2f}"),
        ("最终市值", f"{result.final_value:.2f}"),
        ("年化收益", _format_pct(result.annualized_return)),
        ("总收益", _format_pct(result.total_return)),
        ("最大回撤", _format_pct(result.max_drawdown)),
        ("胜率", _format_pct(result.win_rate)),
        ("交易次数", str(result.trade_count)),
    ]
    metric_table = ["| 指标 | 值 |", "|------|-----|"] + [
        f"| {name} | {value} |" for name, value in metrics
    ]
    return "\n".join(
        [
            f"# {result.strategy_name} 回测报告",
            "",
            f"## {result.strategy_name} 回测报告",
            f"分析区间: {result.start_date} - {result.end_date}",
            f"初始资金: {result.initial_capital:.2f}",
            f"最终市值: {result.final_value:.2f}",
            f"年化收益: {_format_pct(result.annualized_return)}",
            f"最大回撤: {_format_pct(result.max_drawdown)}",
            f"胜率: {_format_pct(result.win_rate)}",
            f"交易次数: {result.trade_count}",
            "",
            "### 关键指标",
            *metric_table,
            "",
            "### 结论",
            conclusion,
        ]
    )
