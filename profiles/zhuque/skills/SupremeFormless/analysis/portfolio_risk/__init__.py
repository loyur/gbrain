# -*- coding: utf-8 -*-
"""portfolio_risk 模块 — 持仓组合风险分析。

聚合 risk_metrics / correlation / attribution / allocation 四个子模块。
"""

from __future__ import annotations

from .risk_metrics import analyze_portfolio_risk
from .correlation import analyze_holding_correlation
from .attribution import analyze_attribution
from .allocation import suggest_allocation

__all__ = [
    "main_analysis",
    "analyze_portfolio_risk",
    "analyze_holding_correlation",
    "analyze_attribution",
    "suggest_allocation",
]


def main_analysis(holdings: list[dict] | None = None) -> str:
    """组合报告 — 聚合所有分析生成结构化 Markdown。"""
    risk = analyze_portfolio_risk(holdings)
    corr = analyze_holding_correlation(holdings)
    attr = analyze_attribution(holdings)
    alloc = suggest_allocation(holdings)

    lines = []
    lines.append("# 📊 投资组合风险评估报告")
    lines.append("")

    # ─── 1. 概览 ───
    lines.append("## 1️⃣ 组合概览")
    lines.append("")
    if risk["holding_count"] == 0:
        lines.append("当前无活跃持仓。")
        lines.append("")
        return "\n".join(lines)

    lines.append(f"- **持仓数量**: {risk['holding_count']}")
    lines.append(f"- **总市值**: ¥{risk['total_market_value']:,.2f}")
    lines.append(f"- **总浮动盈亏**: ¥{risk['total_pnl']:+,.2f}")
    lines.append(f"- **估算日波动率 (σ)**: {risk['estimated_volatility']}%")
    lines.append("")

    # ─── 2. 集中度 ───
    lines.append("## 2️⃣ 集中度分析")
    lines.append("")
    lines.append(f"- **前 3 大持仓占比**: {risk['top3_concentration']}%")
    lines.append(f"- **前 5 大持仓占比**: {risk['top5_concentration']}%")
    sd = risk["sector_concentration"]
    if sd:
        lines.append("- **行业分布**:")
        for sector, pct in sd.items():
            bar = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
            lines.append(f"  - {sector}: {pct}% {bar}")
    if risk["max_drawdown_single"]:
        md = risk["max_drawdown_single"]
        lines.append(f"- **最大浮亏标的**: {md.get('name','')}({md.get('code','')}) {md.get('pnl_pct','')}%")
    lines.append("")

    # ─── 3. 收益归因 ───
    lines.append("## 3️⃣ 收益归因")
    lines.append("")
    lines.append(f"- **组合总收益率**: {attr['total_return']}%")
    lines.append(f"- **沪深300 同期**: {attr['benchmark_return']}%")
    lines.append("")
    if attr["sectors"]:
        lines.append("| 行业 | 权重 | 收益率 | 贡献度 | 代表标的 |")
        lines.append("|---|---|---|---|---|")
        for s in attr["sectors"]:
            lines.append(f"| {s['sector']} | {s['weight']}% | {s['return']}% | {s['contribution']}% | {s['codes']} |")
        lines.append("")

    # ─── 4. 相关性 ───
    lines.append("## 4️⃣ 持仓相关性")
    lines.append("")
    if corr["high_corr_pairs"]:
        lines.append(f"发现 {corr['pair_count']} 对高相关性组合 (|r| > 0.7)：")
        lines.append("")
        lines.append("| 标的 A | 标的 B | 相关系数 |")
        lines.append("|---|---|---|")
        for p in corr["high_corr_pairs"]:
            lines.append(f"| {p['name_a']}({p['code_a']}) | {p['name_b']}({p['code_b']}) | {p['correlation']} |")
        lines.append("")
        lines.append("⚠️ 高相关性对意味着同涨同跌风险，分散化效果有限。")
    else:
        lines.append("-（无高相关性组合，持仓分散度较好）")
    lines.append("")

    # ─── 5. 配置建议 ───
    lines.append("## 5️⃣ 配置建议")
    lines.append("")
    level_icon = {"high": "🔴", "medium": "🟡", "low": "🟢"}
    level = alloc.get("risk_level", "low")
    lines.append(f"**综合风险等级**: {level_icon.get(level, '🟢')} {level}")
    lines.append("")
    for w in alloc.get("warnings", []):
        lines.append(f"- ⚠️ {w}")
    for s in alloc.get("suggestions", []):
        lines.append(f"- 💡 {s}")
    if not alloc.get("warnings") and not alloc.get("suggestions"):
        lines.append("- 当前配置较为合理，无需调整。")
    lines.append("")

    return "\n".join(lines)
