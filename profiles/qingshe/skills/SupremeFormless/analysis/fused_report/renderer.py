"""renderer.py — Markdown rendering for the 21:00 fused report.

Each ``_render_xxx_section`` loads the corresponding template, fills in variables
via simple ``str.replace`` (no Jinja2 dependency), and returns the rendered string.
Sections with empty data return ``""``.
"""

from __future__ import annotations

import os
from typing import Any

from skills.SupremeFormless.analysis.fused_report.fetcher import DailyFusedReportData


TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")


def _load_template(name: str) -> str:
    path = os.path.join(TEMPLATE_DIR, name)
    with open(path, encoding="utf-8") as f:
        return f.read()


def _fill(template: str, **kwargs: str) -> str:
    """Safe ``str.replace``-based template filling."""
    for key, value in kwargs.items():
        template = template.replace("{{ " + key + " }}", value)
    return template


# ------------------------------------------------------------------ public API


def render_daily_report(data: DailyFusedReportData) -> str:
    """Render the full fused daily report as Markdown."""
    parts: list[str] = []

    parts.append(_render_header(data))
    parts.append(_render_executive_summary(data))

    if data.market_strength:
        parts.append(_render_market_section(data))
    if data.sector:
        parts.append(_render_sector_section(data))
    if data.sentiment:
        parts.append(_render_sentiment_section(data))
    if data.portfolio:
        parts.append(_render_portfolio_section(data))
    if data.sim_trade:
        parts.append(_render_sim_trade_section(data))
    if data.news:
        parts.append(_render_news_section(data))

    if data.recommended_pool:
        parts.append(_render_recommended_pool_section(data))
    if data.stock_pool:
        parts.append(_render_stock_pool_section(data))
    if data.signals.get("shadow_signals"):
        parts.append(_render_signal_section(data))
    if data.stock_reports:
        parts.append(_render_stock_report_section(data))

    st_risks = data.portfolio.get("st_risk", [])
    if st_risks:
        parts.append(_render_risk_section(st_risks))

    if data.optional:
        parts.append(_render_optional_section(data))

    parts.append(_render_footer(data))
    return "\n\n".join(p for p in parts if p)


# -------------------------------------------------------------- section helpers


def _render_header(data: DailyFusedReportData) -> str:
    tpl = _load_template("header.md")
    return _fill(
        tpl,
        **{"meta.trade_date": data.meta.get("trade_date", ""),
           "meta.generated_at": data.meta.get("generated_at", ""),
           "meta.status_summary": data.meta.get("status_summary", "")},
    )


def _render_executive_summary(data: DailyFusedReportData) -> str:
    tpl = _load_template("executive_summary.md")
    ms = data.market_strength or {}
    level = ms.get("level", "N/A")
    action = ms.get("action", "N/A")
    score = ms.get("score", "N/A")

    top_sectors = data.sector.get("top", [])[:3] if isinstance(data.sector, dict) else []
    top_names = ", ".join(s.get("name", s.get("sector", "?")) for s in top_sectors) if top_sectors else "无"

    pnl_pct = data.sim_trade.get("total_pnl_pct", 0)
    asset = data.sim_trade.get("total_asset", 0)

    sim = data.sim_trade
    pos_count = len(sim.get("positions", []))

    # --- warnings ---
    warnings = data.meta.get("warnings", [])
    importants = data.news.get("important_news", [])
    st_risks = data.portfolio.get("st_risk", [])

    summary_lines = [
        f"**市场温度**: {level}（{score}分），建议仓位动作：{action}",
        f"**热点板块**: {top_names}",
        "",
    ]

    if asset:
        pnl_fmt = f"{pnl_pct:+.2f}%" if isinstance(pnl_pct, (int, float)) and pnl_pct != 0 else "N/A"
        summary_lines.append(f"**模拟盘**: 总资产 ¥{asset:,.2f}、{pos_count} 个持仓、浮动盈亏 {pnl_fmt}")
    else:
        summary_lines.append("**模拟盘**: 暂无数据")

    summary_lines.append("")

    if importants:
        summary_lines.append(f"**重要消息**: {len(importants)} 条（见消息板块）")
    if st_risks:
        summary_lines.append(f"**风险提示**: {len(st_risks)} 个标的存在 ST/退市风险")
    if warnings:
        summary_lines.append(f"**数据缺失**: {', '.join(warnings[:3])}")
    empty_sources = data.meta.get("empty_sources", [])
    if empty_sources:
        summary_lines.append(f"**内容为空**: {_format_source_names(empty_sources[:5])}")

    summary = "\n".join(summary_lines)
    return _fill(tpl, **{"executive_summary": summary})


def _format_source_names(source_names: list[str]) -> str:
    labels = {
        "market_strength": "市场温度",
        "sector": "行业板块",
        "sentiment": "情绪",
        "portfolio_risk": "实盘风险",
        "sim_trade": "模拟盘",
        "news": "新闻",
        "shadow_signals": "影子信号",
        "stock_pool": "形态选股池",
        "recommended_pool": "推荐股票池",
        "stock_reports": "个股研报",
    }
    return ", ".join(labels.get(name, name) for name in source_names)


def _render_market_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("market_section.md")
    ms = data.market_strength or {}

    # dimension table
    dims = ms.get("dimensions", [])
    if dims:
        dim_lines = ["| 维度 | 评分 | 信号 | 权重 |",
                     "|---|---|---|---|"]
        for d in dims:
            dim_lines.append(
                f"| {d.get('name','?')} | {d.get('score','N/A')} | {d.get('signal','')} | {d.get('weight','')} |"
            )
        dim_table = "\n".join(dim_lines)
    else:
        dim_table = "_无细分维度数据_"

    # sector tables
    sector = data.sector if isinstance(data.sector, dict) else {}
    top_table = _build_sector_table(sector.get("top", []), "top")
    avoid_table = _build_sector_table(sector.get("avoid", []), "avoid")

    return _fill(tpl,
        **{"market_strength.summary": ms.get("summary", "无数据"),
           "market_strength.dimension_table": dim_table,
           "sector.top_table": top_table,
           "sector.avoid_table": avoid_table})


def _build_sector_table(items: list[dict], kind: str) -> str:
    if not items:
        return "_无数据_"
    lines = ["| 行业 | 得分 | 理由 |",
             "|---|---|---|"]
    for item in items[:8]:
        name = item.get("name") or item.get("sector") or item.get("sector_name") or "?"
        score = item.get("score", item.get("strength", item.get("total_score", "N/A")))
        reason = item.get("reason") or item.get("rationale") or "、".join(item.get("flags", []) or [])
        lines.append(f"| {name} | {score} | {reason} |")
    return "\n".join(lines)


def _render_sector_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("sector_section.md")
    sector = data.sector if isinstance(data.sector, dict) else {}
    return _fill(tpl,
        **{"sector.top_table": _build_sector_table(sector.get("top", []), "top"),
           "sector.avoid_table": _build_sector_table(sector.get("avoid", []), "avoid")})


def _render_sentiment_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("sentiment_section.md")
    sent = data.sentiment or {}
    items = sent.get("items", [])
    if items:
        rows: list[str] = []
        for item in items:
            code = item.get("ts_code", item.get("code", "?"))
            name = item.get("name", code)
            score = item.get("score", item.get("sentiment_score", "N/A"))
            label = item.get("label", item.get("sentiment_label", ""))
            if label == "no_sample":
                label = "暂无样本"
            else:
                label = {
                    "strongly_bullish": "强烈看多",
                    "bullish": "偏多",
                    "neutral": "中性",
                    "bearish": "偏空",
                    "strongly_bearish": "强烈看空",
                }.get(label, label)
            topics = item.get("topics")
            topic = item.get("topic", item.get("hot_topic", ""))
            if not topic and isinstance(topics, list):
                topic = " ".join(str(t) for t in topics[:4])
            count = item.get("sample_count", item.get("count", item.get("total_posts")))
            if count in (None, ""):
                count = item.get("relevant_posts")
            if count in (None, ""):
                count = (
                    int(item.get("bullish", 0) or 0)
                    + int(item.get("bearish", 0) or 0)
                    + int(item.get("neutral", 0) or 0)
                )
            rows.append(f"| {name}({code}) | {score} | {label} | {topic} | {count} |")
        rows_str = "\n".join(rows)
    else:
        rows_str = "| _无持仓情绪数据_ | - | - | - | - |"

    return _fill(tpl,
        **{"sentiment.summary": sent.get("summary", "无数据"),
           "sentiment.rows": rows_str})


def _render_portfolio_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("portfolio_section.md")
    pf = data.portfolio or {}
    risk = pf.get("risk", {})
    corr = pf.get("correlation", {})
    attr = pf.get("attribution", {})
    alloc = pf.get("allocation", {})
    st_risk = pf.get("st_risk", [])

    # risk summary
    if risk:
        count = risk.get("holding_count", 0)
        mv = risk.get("total_market_value", 0)
        pnl = risk.get("total_pnl", 0)
        vol = risk.get("estimated_volatility", "N/A")
        top3 = risk.get("top3_concentration", "N/A")
        top5 = risk.get("top5_concentration", "N/A")

        risk_lines = [
            f"- 持仓数: {count} | 总市值: ¥{mv:,.2f} | 浮动盈亏: ¥{pnl:+,.2f}",
            f"- 日波动率(σ): {vol}% | 前３集中度: {top3}% | 前５集中度: {top5}%",
        ]

        sd = risk.get("sector_concentration", {})
        if sd:
            risk_lines.append("- 行业分布:")
            for sector_name, pct in sd.items():
                risk_lines.append(f"  - {sector_name}: {pct}%")

        md = risk.get("max_drawdown_single")
        if md:
            risk_lines.append(f"- 最大浮亏标的: {md.get('name','')}({md.get('code','')}) {md.get('pnl_pct','')}%")

        risk_summary = "\n".join(risk_lines)
    else:
        risk_summary = "_无持仓数据_"

    # sector distribution table
    sd = risk.get("sector_concentration", {})
    if sd:
        sd_lines = ["| 行业 | 占比 |",
                    "|---|---|"]
        for s, pct in sorted(sd.items(), key=lambda x: x[1], reverse=True):
            sd_lines.append(f"| {s} | {pct}% |")
        sector_dist = "\n".join(sd_lines)
    else:
        sector_dist = "_无数据_"

    # correlation table
    high_corr = corr.get("high_corr_pairs", [])
    if high_corr:
        corr_lines = ["| 标的一 | 标的二 | 相关系数 |",
                      "|---|---|---|"]
        for pair in high_corr:
            corr_lines.append(f"| {pair.get('code1','?')} | {pair.get('code2','?')} | {pair.get('corr','N/A')} |")
        corr_table = "\n".join(corr_lines)
    else:
        corr_table = "_无高相关对_"

    # attribution
    if attr:
        attr_lines = [
            f"- 组合收益率: {attr.get('total_return','N/A')}%",
            f"- 沪深300同期: {attr.get('benchmark_return','N/A')}%",
        ]
        sectors = attr.get("sectors", [])
        if sectors:
            attr_lines.append("")
            attr_lines.append("| 行业 | 权重 | 收益率 | 贡献度 | 代表标的 |")
            attr_lines.append("|---|---|---|---|---|")
            for s in sectors:
                attr_lines.append(f"| {s.get('sector','')} | {s.get('weight','')}% | "
                                  f"{s.get('return','')}% | {s.get('contribution','')}% | "
                                  f"{s.get('codes','')} |")
        attr_table = "\n".join(attr_lines)
    else:
        attr_table = "_无归因数据_"

    # allocation
    if alloc:
        alloc_lines = []
        if alloc.get("summary") or alloc.get("suggestion"):
            alloc_lines.append(alloc.get("summary", alloc.get("suggestion", "")))
        risk_level = alloc.get("risk_level")
        if risk_level:
            alloc_lines.append(f"- 风险等级: {risk_level}")
        for warning in alloc.get("warnings", []) or []:
            alloc_lines.append(f"- 警告: {warning}")
        for suggestion in alloc.get("suggestions", []) or []:
            alloc_lines.append(f"- 建议: {suggestion}")
        alloc_summary = "\n".join(line for line in alloc_lines if line)
        if not alloc_summary:
            alloc_summary = "_无配置建议_"
    else:
        alloc_summary = "_无配置建议_"

    # ST risk table
    st_risk_table = _build_st_risk_table(st_risk)

    return _fill(tpl,
        **{"portfolio.risk_summary": risk_summary,
           "portfolio.sector_distribution_table": sector_dist,
           "portfolio.correlation_table": corr_table,
           "portfolio.attribution_table": attr_table,
           "portfolio.allocation_summary": alloc_summary,
           "portfolio.st_risk_table": st_risk_table})


def _build_st_risk_table(st_risks: list[dict]) -> str:
    if not st_risks:
        return "_无 ST/退市风险_"
    lines = ["| 标的 | 风险等级 | 风险项 |",
             "|---|---|---|"]
    for r in st_risks:
        code = r.get("ts_code", r.get("code", "?"))
        level = r.get("risk_level", "?")
        items = r.get("risk_items", [])
        items_str = ", ".join(items) if items else "-"
        lines.append(f"| {code} | {level} | {items_str} |")
    return "\n".join(lines)


def _render_sim_trade_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("sim_trade_section.md")
    sim = data.sim_trade or {}

    cash = sim.get("cash", 0)
    mv = sim.get("market_value", 0)
    asset = sim.get("total_asset", 0)
    pnl = sim.get("total_pnl", 0)
    pnl_pct = sim.get("total_pnl_pct", 0)

    account_lines = [
        f"- 总资产: ¥{asset:,.2f} | 现金: ¥{cash:,.2f} | 持仓市值: ¥{mv:,.2f}",
        f"- 浮动盈亏: ¥{pnl:+,.2f} ({pnl_pct:+.2f}%)",
    ]

    # equity curve sparkline (text)
    curve = sim.get("equity_curve", [])
    if curve:
        assets = [d.get("total_asset", 0) for d in curve if isinstance(d, dict)]
        if assets:
            account_lines.append(f"- 近{len(assets)}日净值参考（可用）")

    account_summary = "\n".join(account_lines)

    # today trades table
    trades = sim.get("today_trades", [])
    if trades:
        trade_lines = ["| 时间 | 标的 | 方向 | 数量 | 价格 | 金额 |",
                       "|---|---|---|---|---|---|"]
        for t in trades:
            trade_lines.append(
                f"| {t.get('time','')} | {t.get('name','')}({t.get('ts_code','')}) | "
                f"{t.get('direction','')} | {t.get('quantity',0)} | {t.get('price',0)} | "
                f"{t.get('amount',0)} |"
            )
        today_trades_table = "\n".join(trade_lines)
    else:
        today_trades_table = "_今日无交易_"

    # positions table
    positions = sim.get("positions", [])
    if positions:
        pos_lines = ["| 标的 | 持仓量 | 成本 | 现价 | 市值 | 盈亏 | 盈亏% |",
                     "|---|---|---|---|---|---|---|"]
        for p in positions:
            pos_lines.append(
                f"| {p.get('name','')}({p.get('ts_code','')}) | {p.get('shares',0)} | "
                f"{p.get('cost_price',0)} | {p.get('current_price',0)} | "
                f"{p.get('market_value',0):,.2f} | {p.get('pnl',0):+,.2f} | "
                f"{p.get('pnl_pct',0):+.2f}% |"
            )
        positions_table = "\n".join(pos_lines)
    else:
        positions_table = "_无持仓数据_"

    return _fill(tpl,
        **{"sim_trade.account_summary": account_summary,
           "sim_trade.today_trades_table": today_trades_table,
           "sim_trade.positions_table": positions_table})


def _render_news_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("news_section.md")
    news = data.news or {}

    # stock hits table
    stock_hits = news.get("stock_hits", [])
    if stock_hits:
        sh_lines = ["| 时间 | 标题 | 相关标的 |",
                    "|---|---|---|"]
        for h in stock_hits[:10]:
            codes = ", ".join(h.get("matched_codes", []))
            names = ", ".join(h.get("matched_names", []))
            label = f"{names}({codes})" if names else codes
            sh_lines.append(f"| {h.get('time','')} | {h.get('title','')} | {label} |")
        stock_hits_table = "\n".join(sh_lines)
    else:
        stock_hits_table = "_无持仓相关快讯_"

    # important news bullets
    importants = news.get("important_news", [])
    llm_summary = str(news.get("llm_summary") or "").strip()
    if llm_summary:
        important_bullets = llm_summary
    elif importants:
        bullets: list[str] = []
        for n in importants[:15]:
            sev = n.get("severity", "")
            sev_icon = {"高": "🔴", "中": "🟡", "低": "🟢"}.get(sev, "⚪")
            summary = str(n.get("summary") or "").strip().replace("\n", " ")
            summary = f"：{summary[:120]}" if summary else ""
            bullets.append(f"- {sev_icon} **[{sev}]** {n.get('title','')}{summary}")
        important_bullets = "\n".join(bullets)
    else:
        important_bullets = "_无重要消息_"

    return _fill(tpl,
        **{"news.stock_hits_table": stock_hits_table,
           "news.important_news_bullets": important_bullets})


def _render_signal_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("signal_section.md")
    signals = data.signals or {}
    shadow = signals.get("shadow_signals", [])

    # shadow table
    if shadow:
        sh_lines = ["| 时间 | 标的 | 规则 | 方向 | 强度 |",
                    "|---|---|---|---|---|"]
        for s in shadow[:10]:
            code = s.get("ts_code") or s.get("symbol") or "?"
            name = s.get("name") or code
            label = f"{name}({code})" if name and name != code else code
            rule = s.get("rule_name") or s.get("rule") or s.get("rule_text") or s.get("rule_id") or ""
            direction = s.get("direction") or s.get("signal_direction") or s.get("side") or ""
            strength = s.get("strength", s.get("score", ""))
            sh_lines.append(
                f"| {s.get('time',s.get('signal_time',''))} | {label} | "
                f"{rule} | {direction} | {strength} |"
            )
        shadow_table = "\n".join(sh_lines)
    else:
        shadow_table = "_今日无影子信号_"

    return _fill(tpl, **{"signals.shadow_table": shadow_table})


def _render_recommended_pool_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("recommended_pool_section.md")
    rows: list[str] = []
    for i, item in enumerate((data.recommended_pool or [])[:10], 1):
        code = item.get("ts_code", item.get("code", "?"))
        name = item.get("name", code)
        total = item.get("total_score", "N/A")
        trend = item.get("trend_score", "N/A")
        pnl = item.get("pnl_score", "N/A")
        rows.append(f"| {i} | {name}({code}) | {total} | {trend} | {pnl} |")
    rows_str = "\n".join(rows) if rows else "| _无推荐池数据_ | - | - | - | - |"
    return _fill(tpl, **{"recommended_pool.rows": rows_str})


def _render_stock_pool_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("stock_pool_section.md")
    pool = data.stock_pool or []
    if pool:
        rows: list[str] = []
        for i, item in enumerate(pool[:15], 1):
            code = item.get("ts_code", item.get("code", "?"))
            name = item.get("name", code)
            score = item.get("profit_score", item.get("pnl_score", item.get("score", "N/A")))
            reason = item.get("pattern_reason", item.get("reason", ""))
            rows.append(f"| {i} | {name}({code}) | {score} | {reason} |")
        rows_str = "\n".join(rows)
    else:
        rows_str = "| _无选股池数据_ | - | - | - |"
    return _fill(tpl, **{"stock_pool.rows": rows_str})


def _render_stock_report_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("stock_report_section.md")
    reports = data.stock_reports or []

    cards: list[str] = []
    for r in reports:
        code = r.get("ts_code", "?")
        card_lines = [
            f"#### {r.get('name', code)} ({code})",
            f"- **评级**: {r.get('rating', 'N/A')}",
        ]
        for key, label in [("technical_signal", "技术面"), ("valuation", "估值"),
                           ("financial_quality", "财务质量"), ("risk", "风险"),
                           ("recommendation", "建议")]:
            val = r.get(key, "")
            if val:
                card_lines.append(f"- **{label}**: {val[:200]}")
        cards.append("\n".join(card_lines))

    return _fill(tpl, **{"stock_reports.cards": "\n\n".join(cards) if cards else "_无研报数据_"})


def _render_risk_section(st_risks: list[dict]) -> str:
    tpl = _load_template("risk_section.md")
    return _fill(tpl, **{"portfolio.st_risk_table": _build_st_risk_table(st_risks)})


def _render_optional_section(data: DailyFusedReportData) -> str:
    tpl = _load_template("optional_section.md")
    opt = data.optional or {}

    # hindsight
    hs = opt.get("hindsight")
    if hs:
        if isinstance(hs, dict):
            hs_text = hs.get("markdown", hs.get("summary", str(hs)))
        else:
            hs_text = str(hs)
    else:
        hs_text = "（模块状态暂停）"

    # factor_lab
    fl = opt.get("factor_lab")
    if fl:
        if isinstance(fl, dict):
            alphas = fl.get("alphas", [])
            if alphas:
                fl_lines = ["| Alpha | IC | IR | 样本数 |",
                            "|---|---|---|---|"]
                for a in alphas[:5]:
                    fl_lines.append(f"| {a.get('alpha_id','?')} | "
                                    f"{a.get('ic','N/A')} | {a.get('ir','N/A')} | "
                                    f"{a.get('sample_count','')} |")
                fl_text = "\n".join(fl_lines)
            else:
                fl_text = fl.get("summary", str(fl))
        else:
            fl_text = str(fl)
    else:
        fl_text = "（模块状态暂停）"

    # validation
    val = opt.get("validation")
    if val:
        if isinstance(val, dict):
            val_text = val.get("summary", val.get("markdown", str(val)))
        else:
            val_text = str(val)
    else:
        val_text = "（模块状态暂停）"

    return _fill(tpl,
        **{"optional.hindsight": hs_text,
           "optional.factor_lab": fl_text,
           "optional.validation": val_text})


def _render_footer(data: DailyFusedReportData) -> str:
    return _load_template("footer.md")
