# -*- coding: utf-8 -*-
"""
报告生成 — 将 fetcher + metrics + behaviors 数据组装为结构化 Markdown 审计报告。
"""

from __future__ import annotations

import logging
from datetime import datetime as dt
from typing import Any

logger = logging.getLogger(__name__)

from . import fetcher
from . import metrics as m
from . import behaviors as b


def _fmt(v: Any, decimals: int = 2) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):.{decimals}f}"
    except (ValueError, TypeError):
        return str(v)


def _score_badge(score: int, max_score: int = 10) -> str:
    """评分徽章。"""
    if score >= 8:
        return f"🟢 {score}/{max_score}"
    if score >= 5:
        return f"🟡 {score}/{max_score}"
    return f"🔴 {score}/{max_score}"


def main_audit() -> str:
    """生成交易行为审计报告。"""
    now = dt.now().strftime("%Y-%m-%d %H:%M")

    # ── 获取数据 ──
    trades = fetcher.fetch_trades()
    holdings = fetcher.fetch_current_holdings()
    history = fetcher.fetch_historical_holdings()
    wisdom = fetcher.fetch_wisdom_trades()

    # ── 计算指标 ──
    metrics = m.compute_metrics(trades, holdings, history)
    behaviors = b.run_all_detections(trades, holdings, history)

    lines = []
    lines.append("# 📋 交易行为审计报告")
    lines.append(f"> 生成时间：{now}")
    lines.append("")

    # ═══ 1. 概览 ═══
    lines.append("## 1️⃣ 概览")
    lines.append(f"| 指标 | 数值 |")
    lines.append(f"|---|---|")
    lines.append(f"| 总交易笔数 | {metrics.get('total_trades', '—')} |")
    lines.append(f"| 交易标的数量 | {metrics.get('total_stocks', '—')} |")
    lines.append(f"| 统计周期 | {metrics.get('earliest_date', '—')} ~ {metrics.get('latest_date', '—')} |")
    lines.append(f"| 日均交易 | {metrics.get('avg_daily_trades', '—')} 笔 |")
    if "trade_type_distribution" in metrics:
        dist = metrics["trade_type_distribution"]
        lines.append(f"| 交易类型分布 | {', '.join(f'{k}:{v}' for k,v in sorted(dist.items(), key=lambda x:-x[1])[:5])} |")
    lines.append("")

    # ═══ 2. 盈亏表现 ═══
    lines.append("## 2️⃣ 盈亏表现")
    lines.append(f"| 指标 | 数值 |")
    lines.append(f"|---|---|")
    lines.append(f"| 已平仓笔数 | {metrics.get('closed_trades', '—')} |")
    lines.append(f"| 盈利笔数 | {metrics.get('wins', '—')} |")
    lines.append(f"| 亏损笔数 | {metrics.get('losses', '—')} |")
    lines.append(f"| **胜率** | **{metrics.get('win_rate', '—')}%** |")
    lines.append(f"| 平均盈利 | {metrics.get('avg_win_pct', '—')}% |")
    lines.append(f"| 平均亏损 | {metrics.get('avg_loss_pct', '—')}% |")
    lines.append(f"| **盈亏比** | **{metrics.get('profit_loss_ratio', '—')}** |")
    lines.append("")

    # ═══ 3. 持仓周期 ═══
    lines.append("## 3️⃣ 持仓周期")
    if "avg_holding_days" in metrics:
        lines.append(f"- **平均持仓**：{metrics['avg_holding_days']} 天")
        lines.append(f"- **中位数持仓**：{metrics['median_holding_days']} 天")
        lines.append(f"- **持仓分布**：")
        if "holding_days_distribution" in metrics:
            for label, count in metrics["holding_days_distribution"].items():
                if count > 0:
                    bar = "█" * min(count, 20)
                    lines.append(f"  - {label}：{count}笔 {bar}")
    else:
        lines.append("（配对数据不足）")
    lines.append("")

    # ═══ 4. 行为偏差分析 ═══
    lines.append("## 4️⃣ 行为偏差分析")

    for key, label in [
        ("disposition_effect", "### 处置效应"),
        ("overtrading", "### 过度交易"),
        ("chasing", "### 追涨杀跌"),
        ("concentration", "### 集中度风险"),
    ]:
        be = behaviors.get(key, {})
        lines.append(f"{label}")
        lines.append(f"评分：{_score_badge(be.get('score', 5))}")
        details = be.get("details", {})
        for dk, dv in details.items():
            if dk == "judgment":
                lines.append(f"判断：{dv}")
            elif dk == "risk_stocks":
                for rs in dv:
                    lines.append(f"- {rs.get('name','')}（{rs.get('code','')}）亏损 {_fmt(rs.get('pnl_pct'))}%")
            elif dk == "large_position":
                for lp in dv:
                    lines.append(f"- {lp.get('name','')}（{lp.get('code','')}）持仓 {lp.get('shares')} 股")
            elif dk not in ("note",):
                lines.append(f"- {dk}：{dv}")
        lines.append("")

    # ═══ 5. 当前持仓 ═══
    lines.append("## 5️⃣ 当前持仓")
    if holdings:
        lines.append(f"| 标的 | 持仓 | 成本 | 现价 | 盈亏 | 占比 |")
        lines.append(f"|---|---|---|---|---|---|")
        total_shares = sum(float(h.get("shares", 0) or 0) for h in holdings)
        for h in holdings:
            shares = float(h.get("shares", 0) or 0)
            pct = shares / max(total_shares, 1) * 100
            pnl = h.get("pnl_pct")
            arrow = "🟢" if pnl is not None and float(pnl) > 0 else "🔴" if pnl is not None and float(pnl) < 0 else "⚪"
            lines.append(f"| {h.get('name','')}（{h.get('ts_code','')}） | {shares:.0f} | {_fmt(h.get('cost_price'))} | {_fmt(h.get('current_price'))} | {arrow} {_fmt(pnl)}% | {pct:.1f}% |")

        # 集中度
        if "top3_concentration_pct" in metrics:
            lines.append(f"\n前3持仓集中度：**{metrics['top3_concentration_pct']}%**")
    else:
        lines.append("（暂无持仓）")
    lines.append("")

    # ═══ 6. 综合评估 ═══
    lines.append("## 6️⃣ 综合评估")

    # 总行为评分
    total_score = sum(be.get("score", 5) for be in behaviors.values())
    max_score = len(behaviors) * 10
    lines.append(f"**行为综合评分**：{_score_badge(total_score, max_score)}")

    # 核心问题
    issues = []
    for key, label in [("disposition_effect", "处置效应"), ("overtrading", "过度交易"), ("chasing", "追涨杀跌"), ("concentration", "集中度风险")]:
        if behaviors.get(key, {}).get("detected"):
            issues.append(label)
    if issues:
        lines.append(f"\n⚠️ **主要问题**：{'、'.join(issues)}")
    else:
        lines.append("\n✅ **主要问题**：行为偏差控制良好")

    # 改进建议
    lines.append("\n### 改进建议")
    suggestions = []
    if behaviors.get("disposition_effect", {}).get("detected"):
        suggestions.append("- **处置效应**：设定期望的止盈/止损规则，避免过早止盈或过晚止损")
    if behaviors.get("overtrading", {}).get("detected"):
        suggestions.append("- **过度交易**：控制每日交易次数上限，提高出手质量")
    if behaviors.get("chasing", {}).get("detected"):
        suggestions.append("- **追涨杀跌**：制定明确的入场/出场标准，不凭情绪操作")
    if behaviors.get("concentration", {}).get("detected"):
        suggestions.append("- **集中度风险**：单票持仓建议不超过总仓位20%，做好分散")
    if not suggestions:
        suggestions.append("- 当前行为模式健康，持续保持")
    lines.extend(suggestions)

    lines.append("")
    lines.append("---")
    lines.append("*本报告基于交易记录自动生成，仅作为行为参考，不构成投资建议。*")
    lines.append("")

    return "\n".join(lines)
