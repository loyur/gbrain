"""Fetcher — aggregate data from all analysis modules for the 21:00 fused report.

Each module adapter is protected by try/except so a single failure never
blocks the whole report.  Every adapter that fails writes its error into
``meta.source_status``.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ dataclass


@dataclass
class DailyFusedReportData:
    """Structured payload consumed by the renderer and CLI entry point."""

    trade_date: date
    meta: dict[str, Any] = field(default_factory=dict)
    market_strength: dict[str, Any] = field(default_factory=dict)
    sector: dict[str, Any] = field(default_factory=dict)
    sentiment: dict[str, Any] = field(default_factory=dict)
    portfolio: dict[str, Any] = field(default_factory=dict)
    sim_trade: dict[str, Any] = field(default_factory=dict)
    news: dict[str, Any] = field(default_factory=dict)
    signals: dict[str, Any] = field(default_factory=dict)
    stock_pool: list[dict[str, Any]] = field(default_factory=list)
    recommended_pool: list[dict[str, Any]] = field(default_factory=list)
    stock_reports: list[dict[str, Any]] = field(default_factory=list)
    optional: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------- helper adapters


def _safe_call(
    source_status: dict[str, Any],
    module_name: str,
    fn,
    *args,
    **kwargs,
) -> Any:
    """Invoke *fn* and record outcome in *source_status*."""
    try:
        result = fn(*args, **kwargs)
        source_status[module_name] = {"ok": True}
        return result
    except Exception as exc:
        logger.warning("%s adapter failed: %s", module_name, exc, exc_info=True)
        source_status[module_name] = {"ok": False, "error": str(exc)}
        return None


# ------------------------------------------------------------- public entry


def fetch_daily_fused_data(
    trade_date: date | None = None,
    *,
    include_optional: bool = False,
) -> DailyFusedReportData:
    """Collect all data needed for the daily 21:00 fused report.

    Parameters
    ----------
    trade_date:
        Target trading day.  Defaults to today.
    include_optional:
        When ``True``, also fetch optional modules (hindsight, factor_lab,
        backtest validation).  Off by default to keep runtime low.
    """
    if trade_date is None:
        trade_date = date.today()

    data = DailyFusedReportData(trade_date=trade_date)
    meta: dict[str, Any] = {
        "trade_date": trade_date.isoformat(),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_status": {},
        "warnings": [],
    }

    # --- required adapters ---

    market = _safe_call(
        meta["source_status"],
        "market_strength",
        _fetch_market_strength,
        trade_date,
    )
    data.market_strength = market or {}

    sector_data = _safe_call(
        meta["source_status"],
        "sector",
        _fetch_sector,
        trade_date,
    )
    data.sector = sector_data or {"top": [], "avoid": []}

    sentiment_data = _safe_call(
        meta["source_status"],
        "sentiment",
        _fetch_sentiment,
    )
    data.sentiment = sentiment_data or {"items": [], "summary": ""}

    portfolio_data = _safe_call(
        meta["source_status"],
        "portfolio_risk",
        _fetch_portfolio_risk,
        trade_date,
    )
    data.portfolio = portfolio_data or {}

    sim_data = _safe_call(
        meta["source_status"],
        "sim_trade",
        _fetch_sim_trade,
        trade_date,
    )
    data.sim_trade = sim_data or {}

    news_data = _safe_call(
        meta["source_status"],
        "news",
        _fetch_news,
        trade_date,
    )
    data.news = news_data or {"important_news": [], "stock_hits": [], "counts": {}}

    signals_data = _safe_call(
        meta["source_status"],
        "shadow_signals",
        _fetch_shadow_signals,
        trade_date,
    )
    pool_data = _safe_call(
        meta["source_status"],
        "stock_pool",
        _fetch_stock_pool,
        trade_date,
    )
    data.signals = {"shadow_signals": signals_data or [], "stock_pool": pool_data or []}
    data.stock_pool = pool_data or []

    recommended_pool_data = _safe_call(
        meta["source_status"],
        "recommended_pool",
        _fetch_recommended_pool,
        trade_date,
    )
    data.recommended_pool = recommended_pool_data or []

    stock_reports_data = _safe_call(
        meta["source_status"],
        "stock_reports",
        _fetch_stock_reports,
        data.portfolio,
        data.sim_trade,
        data.signals,
    )
    data.stock_reports = stock_reports_data or []

    # --- optional adapters ---

    optional: dict[str, Any] = {}
    if include_optional:
        optional["hindsight"] = _safe_call(
            meta["source_status"],
            "hindsight",
            _fetch_hindsight,
            trade_date,
        )
        optional["factor_lab"] = _safe_call(
            meta["source_status"],
            "factor_lab",
            _fetch_factor_lab,
            trade_date,
        )
        optional["validation"] = _safe_call(
            meta["source_status"],
            "backtest_validation",
            _fetch_validation,
        )
    data.optional = optional

    # --- meta warnings and content availability ---

    for name, st in meta["source_status"].items():
        if not st.get("ok", False):
            meta["warnings"].append(f"{name}: {st.get('error', 'unknown error')}")

    meta["content_status"] = _build_content_status(data)
    meta["empty_sources"] = [
        name for name, st in meta["content_status"].items() if not st.get("has_content")
    ]
    meta["warning_count"] = len(meta["warnings"])
    meta["status_summary"] = _build_status_summary(meta["source_status"], meta["content_status"])

    data.meta = meta
    return data


def _build_status_summary(
    source_status: dict[str, Any],
    content_status: dict[str, Any] | None = None,
) -> str:
    total = len(source_status)
    ok = sum(1 for v in source_status.values() if v.get("ok"))
    failed = total - ok
    if content_status:
        content_total = len(content_status)
        with_content = sum(1 for v in content_status.values() if v.get("has_content"))
        empty = content_total - with_content
        if failed == 0:
            return f"{ok}/{total} 模块运行成功，{with_content}/{content_total} 有有效内容，{empty} 个为空"
        return f"{ok}/{total} 模块运行成功，{failed} 个暂不可用；{with_content}/{content_total} 有有效内容"
    if failed == 0:
        return f"全部 {total} 模块运行成功"
    return f"{ok}/{total} 模块运行成功，{failed} 个暂不可用"


def _build_content_status(data: DailyFusedReportData) -> dict[str, dict[str, Any]]:
    """Track whether each successful adapter produced reportable content."""
    news_counts = data.news.get("counts", {}) if isinstance(data.news, dict) else {}
    sim = data.sim_trade if isinstance(data.sim_trade, dict) else {}
    portfolio_risk = data.portfolio.get("risk", {}) if isinstance(data.portfolio, dict) else {}
    portfolio_alloc = data.portfolio.get("allocation", {}) if isinstance(data.portfolio, dict) else {}

    return {
        "market_strength": {
            "has_content": bool(
                data.market_strength.get("score") is not None
                or data.market_strength.get("dimensions")
            ),
        },
        "sector": {
            "has_content": bool(data.sector.get("top") or data.sector.get("avoid")),
        },
        "sentiment": {
            "has_content": bool(data.sentiment.get("items")),
        },
        "portfolio_risk": {
            "has_content": bool(
                portfolio_risk.get("holding_count")
                or portfolio_risk.get("sector_concentration")
                or portfolio_alloc.get("warnings")
                or portfolio_alloc.get("suggestions")
            ),
        },
        "sim_trade": {
            "has_content": bool(
                sim.get("positions")
                or sim.get("today_trades")
                or sim.get("equity_curve")
                or sim.get("total_asset")
                or sim.get("cash")
            ),
        },
        "news": {
            "has_content": bool(
                news_counts.get("fetched")
                or data.news.get("important_news")
                or data.news.get("stock_hits")
            ),
        },
        "shadow_signals": {
            "has_content": bool(data.signals.get("shadow_signals")),
        },
        "stock_pool": {
            "has_content": bool(data.stock_pool),
        },
        "recommended_pool": {
            "has_content": bool(data.recommended_pool),
        },
    }


# -------------------------------------------------------- concrete adapters


def _fetch_market_strength(trade_date: date) -> dict[str, Any]:
    """Fetch market-strength scores from ``scripts.market_strength``."""
    from skills.SupremeFormless.scripts.market_strength import get_market_strength

    raw = get_market_strength(trade_date=trade_date.isoformat())

    # normalize to a dict we can render
    if isinstance(raw, dict):
        return _normalize_market_strength(raw, trade_date)

    # some versions return a dataclass/object — convert to dict
    result: dict[str, Any] = {
        "trade_date": trade_date.isoformat(),
        "score": getattr(raw, "score", None),
        "level": getattr(raw, "level", None),
        "action": getattr(raw, "action", None),
        "dimensions": [],
        "summary": "",
    }

    dimensions = getattr(raw, "dimensions", []) or []
    for dim in dimensions:
        result["dimensions"].append(
            {
                "name": getattr(dim, "name", ""),
                "score": getattr(dim, "score", None),
                "signal": getattr(dim, "signal", ""),
                "weight": getattr(dim, "weight", None),
                "source": getattr(dim, "source", ""),
            }
        )

    score = result.get("score", "N/A")
    level = result.get("level", "N/A")
    action = result.get("action", "N/A")
    result["summary"] = f"综合分 {score} / 等级 {level} / 仓位动作 {action}"
    return result


def _normalize_market_strength(raw: dict[str, Any], trade_date: date) -> dict[str, Any]:
    """Normalize market strength payloads from older/newer implementations."""
    result = dict(raw)

    raw_dimensions = result.get("dimensions")
    if not raw_dimensions and isinstance(result.get("维度"), dict):
        raw_dimensions = [
            {"name": name, **value}
            for name, value in result["维度"].items()
            if isinstance(value, dict)
        ]
    elif isinstance(raw_dimensions, dict):
        raw_dimensions = [
            {"name": name, **value}
            for name, value in raw_dimensions.items()
            if isinstance(value, dict)
        ]

    if raw_dimensions:
        result["dimensions"] = raw_dimensions

    result.setdefault("trade_date", trade_date.isoformat())
    if not result.get("summary"):
        score = result.get("score", "N/A")
        level = result.get("level", "N/A")
        action = result.get("action", "N/A")
        result["summary"] = f"综合分 {score} / 等级 {level} / 仓位动作 {action}"

    return result


def _fetch_sector(trade_date: date) -> dict[str, Any]:
    """Fetch sector recommendations, preferring the daily table over live compute."""
    from skills.SupremeFormless.sector import SectorAnalyzer, SectorFetcher

    try:
        from skills.SupremeFormless.sentiment.evening_report_fused import (
            _fetch_sector_recommendation_daily,
        )

        rec = _normalize_sector_recommendation(_fetch_sector_recommendation_daily(trade_date))
        if rec.get("top") or rec.get("avoid"):
            return rec
    except Exception:
        logger.debug("sector DB daily table not available, trying public adapter")

    # Try to read the pre-computed daily table first
    try:
        from skills.SupremeFormless.public.sector_recommendation_daily import (
            get_daily_recommendation,
        )
        rec = get_daily_recommendation(trade_date.isoformat())
        if rec and rec.get("top"):
            return _normalize_sector_recommendation(rec)
    except Exception:
        logger.debug("sector daily table not available, falling back to live fetch")

    # Fallback: live sector fetch + analyze
    try:
        trade_date_str = trade_date.isoformat()
        datasets = SectorFetcher().fetch(trade_date=trade_date_str)
        recommendation = SectorAnalyzer().recommend(datasets, trade_date=trade_date_str)
        if recommendation:
            return _normalize_sector_recommendation(recommendation)
        return {"top": [], "avoid": []}
    except Exception as exc:
        logger.warning("sector live fetch failed: %s", exc)
        return {"top": [], "avoid": []}


def _normalize_sector_recommendation(raw: Any) -> dict[str, Any]:
    """Normalize dict/dataclass sector recommendation payloads."""
    if isinstance(raw, dict):
        rec = dict(raw)
    elif hasattr(raw, "to_dict"):
        rec = raw.to_dict()
    else:
        rec = {
            "trade_date": getattr(raw, "trade_date", ""),
            "top": getattr(raw, "top", []),
            "avoid": getattr(raw, "avoid", []),
            "generated_at": getattr(raw, "generated_at", ""),
            "disclaimer": getattr(raw, "disclaimer", ""),
        }

    def normalize_items(items: Any) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in items or []:
            if isinstance(item, dict):
                row = dict(item)
            elif hasattr(item, "to_dict"):
                row = item.to_dict()
            else:
                row = {
                    "name": getattr(item, "name", getattr(item, "sector", "")),
                    "sector": getattr(item, "sector", getattr(item, "name", "")),
                    "score": getattr(item, "score", None),
                    "reason": getattr(item, "reason", getattr(item, "rationale", "")),
                }
            row.setdefault("name", row.get("sector_name") or row.get("sector") or "")
            row.setdefault("score", row.get("total_score"))
            if not row.get("reason") and row.get("flags"):
                row["reason"] = "、".join(row.get("flags") or [])
            normalized.append(row)
        return normalized

    rec["top"] = normalize_items(rec.get("top") or rec.get("recommend") or [])
    rec["avoid"] = normalize_items(rec.get("avoid", []))
    return rec


def _fetch_sentiment() -> dict[str, Any]:
    """Fetch fused sentiment for current holdings only."""
    from skills.SupremeFormless.sentiment.fused_sentiment import (
        get_fused_portfolio_sentiments,
    )

    holdings: list[dict[str, Any]] = []
    try:
        from skills.SupremeFormless.scripts.scoring import three_dimension_report as fdr

        holdings = fdr._fetch_position_holdings()
    except Exception as exc:
        logger.debug("current holdings fetch for sentiment failed: %s", exc)

    raw = get_fused_portfolio_sentiments()
    sentiment_by_code = raw if isinstance(raw, dict) else {}

    if holdings:
        items: list[dict[str, Any]] = []
        for holding in holdings:
            code = str(holding.get("ts_code") or "")
            if not code:
                continue
            item = dict(sentiment_by_code.get(code) or {})
            item.setdefault("ts_code", code)
            item["name"] = holding.get("name") or item.get("name") or code
            item.setdefault("sentiment_score", 0.0)
            item.setdefault("sentiment_label", "no_sample")
            item.setdefault("topics", [])
            items.append(item)
    elif isinstance(raw, dict):
        items = list(raw.values())
    elif isinstance(raw, list):
        items = raw
    else:
        items = []

    bullish_count = sum(1 for it in items if (it.get("sentiment_score") or 0) > 0)
    bearish_count = sum(1 for it in items if (it.get("sentiment_score") or 0) < 0)
    no_sample_count = sum(1 for it in items if it.get("sentiment_label") == "no_sample")
    neutral_count = len(items) - bullish_count - bearish_count - no_sample_count
    summary_parts = []
    if bullish_count:
        summary_parts.append(f"{bullish_count} 只看多")
    if bearish_count:
        summary_parts.append(f"{bearish_count} 只看空")
    if neutral_count:
        summary_parts.append(f"{neutral_count} 只中性")
    if no_sample_count:
        summary_parts.append(f"{no_sample_count} 只暂无情绪样本")
    summary = (
        f"当前持仓共 {len(items)} 个标的：" + "，".join(summary_parts)
        if summary_parts
        else f"当前持仓共 {len(items)} 个标的，情绪中性"
    )
    return {"items": items, "summary": summary}


def _fetch_portfolio_risk(trade_date: date) -> dict[str, Any]:
    """Fetch portfolio risk analysis from the four structured functions."""
    from skills.SupremeFormless.analysis.portfolio_risk import (
        analyze_attribution,
        analyze_holding_correlation,
        analyze_portfolio_risk,
        suggest_allocation,
    )

    result: dict[str, Any] = {}

    risk = analyze_portfolio_risk(holdings=None)
    corr = analyze_holding_correlation(holdings=None)
    attr = analyze_attribution(holdings=None)
    alloc = suggest_allocation(holdings=None)

    result["risk"] = risk if isinstance(risk, dict) else {}
    result["correlation"] = corr if isinstance(corr, dict) else {}
    result["attribution"] = attr if isinstance(attr, dict) else {}
    result["allocation"] = alloc if isinstance(alloc, dict) else {}

    # ST risk for holdings
    st_risks: list[dict[str, Any]] = []
    holding_codes: list[str] = _extract_holding_codes(result.get("risk", {}))
    if holding_codes:
        from skills.SupremeFormless.analysis.risk.st_filter import check_st_risk

        for code in holding_codes[:20]:  # cap to 20
            try:
                st_risks.append(check_st_risk(code))
            except Exception as exc:
                logger.debug("check_st_risk %s failed: %s", code, exc)
    result["st_risk"] = st_risks

    return result


def _extract_holding_codes(risk: dict[str, Any]) -> list[str]:
    """Extract ts_code list from portfolio_risk result dict."""
    codes: list[str] = []
    holdings = risk.get("holdings") or risk.get("holding_list") or []
    for h in holdings:
        if isinstance(h, dict):
            code = h.get("ts_code") or h.get("code") or h.get("symbol")
            if code:
                codes.append(code)
    return codes


def _fetch_sim_trade(trade_date: date) -> dict[str, Any]:
    """Fetch simulated trading positions and today's trades."""
    result: dict[str, Any] = {
        "positions": [],
        "today_trades": [],
        "cash": 0.0,
        "market_value": 0.0,
        "total_asset": 0.0,
        "total_pnl": 0.0,
        "total_pnl_pct": 0.0,
        "equity_curve": [],
    }

    try:
        from skills.SupremeFormless.qmt import QMTSimTrader

        trader = QMTSimTrader(dry_run=True)
        positions = trader.query_positions() or []
        result["cash"] = float(trader.query_cash() or 0)

        total_mv = 0.0
        total_pnl = 0.0
        total_cost = 0.0
        pos_list: list[dict[str, Any]] = []

        for pos in positions:
            shares = float(getattr(pos, "shares", getattr(pos, "quantity", 0)) or 0)
            cost_price = float(getattr(pos, "cost_price", 0) or 0)
            current_price = float(getattr(pos, "current_price", 0) or 0)
            pnl = (current_price - cost_price) * shares if all([shares, cost_price, current_price]) else 0

            pos_list.append(
                {
                    "ts_code": getattr(pos, "ts_code", ""),
                    "name": getattr(pos, "name", ""),
                    "shares": int(shares),
                    "cost_price": round(cost_price, 3),
                    "current_price": round(current_price, 3),
                    "pnl": round(pnl, 2),
                    "pnl_pct": round((current_price / cost_price - 1) * 100, 2) if cost_price else 0,
                    "market_value": round(shares * current_price, 2),
                }
            )
            total_mv += shares * current_price
            total_pnl += pnl
            total_cost += shares * cost_price

        result["positions"] = pos_list
        result["market_value"] = round(total_mv, 2)
        result["total_asset"] = round(result["cash"] + total_mv, 2)
        result["total_pnl"] = round(total_pnl, 2)
        result["total_pnl_pct"] = round((total_pnl / total_cost * 100), 2) if total_cost else 0

        # today's trades — try sf.trade_records
        try:
            from skills.SupremeFormless.qmt import sf_trade_records

            today_records = sf_trade_records().get(trade_date.isoformat(), [])
            trades: list[dict[str, Any]] = []
            for tr in today_records:
                trades.append(
                    {
                        "time": getattr(tr, "trade_time", ""),
                        "ts_code": getattr(tr, "ts_code", ""),
                        "name": getattr(tr, "name", ""),
                        "direction": getattr(tr, "trade_type", ""),
                        "quantity": getattr(tr, "quantity", 0),
                        "price": getattr(tr, "price", 0),
                        "amount": round(
                            float(getattr(tr, "quantity", 0) or 0)
                            * float(getattr(tr, "price", 0) or 0),
                            2,
                        ),
                    }
                )
            result["today_trades"] = trades
        except Exception as exc:
            logger.debug("sf.trade_records read failed: %s", exc)

        # equity curve — try sf.sim_equity_daily if available
        try:
            from skills.SupremeFormless.qmt import sf_equity_daily

            curve = sf_equity_daily()
            if isinstance(curve, list):
                result["equity_curve"] = curve[-30:]  # last 30 days
        except Exception:
            pass

    except Exception as exc:
        logger.warning("sim_trade adapter failed: %s", exc, exc_info=True)

    return result


def _fetch_news(trade_date: date) -> dict[str, Any]:
    """Fetch today's major news and stock-related kuaixun hits (read-only)."""
    result: dict[str, Any] = {
        "important_news": [],
        "stock_hits": [],
        "counts": {"fetched": 0, "important_count": 0, "stock_hit_count": 0},
    }

    try:
        from skills.SupremeFormless.sentiment.evening_report_fused import (
            load_daily_important_news_deduped,
        )

        items = load_daily_important_news_deduped(
            trade_date,
            max_per_source=12,
            max_total=12,
        )
        for item in items:
            result["important_news"].append(
                {
                    "time": item.get("created_at") or item.get("pub_date") or "",
                    "title": item.get("title", ""),
                    "summary": item.get("content", ""),
                    "severity": "高" if float(item.get("score") or 0) >= 4 else "中",
                    "reason": item.get("source", "新闻"),
                    "url": item.get("url", ""),
                }
            )
        result["llm_summary"] = _summarize_important_news_with_llm(result["important_news"])
    except Exception as exc:
        logger.debug("daily important news fallback failed: %s", exc)

    try:
        from skills.SupremeFormless.monitor.kuaixun_client import EastMoneyKuaixunClient
        from skills.SupremeFormless.monitor.news_matcher import (
            is_major_candidate,
            judge_major_news,
            load_stock_pool,
            match_stock_pool,
        )

        client = EastMoneyKuaixunClient()
        # fetch latest pages, filter by trade_date
        items = []
        for page in range(1, 4):  # 3 pages ≈ 60-90 items
            try:
                page_items = client.fetch_page(page=page, page_size=30)
                if not page_items:
                    break
                for item in page_items:
                    show_time = getattr(item, "show_time", "") or ""
                    if trade_date.isoformat() in show_time or str(trade_date) in show_time:
                        items.append(item)
                    # break early if items are too old
                    elif items and show_time < trade_date.isoformat():
                        break
            except Exception:
                break

        result["counts"]["fetched"] = len(items)

        stock_pool_data = load_stock_pool() if callable(load_stock_pool) else []

        for item in items:
            title = getattr(item, "title", "")
            summary = getattr(item, "summary", "")

            # stock hits
            matched = match_stock_pool(item, stock_pool_data) if stock_pool_data else []
            if matched:
                result["stock_hits"].append(
                    {
                        "time": getattr(item, "show_time", ""),
                        "title": title,
                        "matched_codes": [m.get("ts_code", "") for m in matched],
                        "matched_names": [m.get("name", "") for m in matched],
                        "url": getattr(item, "detail_url", ""),
                    }
                )

            # major news
            if is_major_candidate(title, summary):
                severity, reason = judge_major_news(title, summary)
                result["important_news"].append(
                    {
                        "time": getattr(item, "show_time", ""),
                        "title": title,
                        "summary": summary,
                        "severity": severity,
                        "reason": reason,
                        "url": getattr(item, "detail_url", ""),
                    }
                )

        result["counts"]["important_count"] = len(result["important_news"])
        result["counts"]["stock_hit_count"] = len(result["stock_hits"])

    except Exception as exc:
        logger.warning("news adapter failed: %s", exc, exc_info=True)

    return result


def _summarize_important_news_with_llm(items: list[dict[str, Any]]) -> str:
    """Summarize important market news with the SupremeFormless LLM module."""
    if not items:
        return ""
    try:
        from skills.SupremeFormless.core.llm import call_llm_str
    except Exception as exc:
        logger.debug("LLM module unavailable for news summary: %s", exc)
        return ""

    payload = []
    for item in items[:12]:
        payload.append(
            {
                "title": str(item.get("title") or "")[:120],
                "source": str(item.get("reason") or item.get("source") or ""),
                "summary": str(item.get("summary") or "")[:500],
            }
        )

    prompt = (
        "请把以下当日重磅财经信息提炼成适合盘后报告的中文 Markdown 摘要。\n"
        "要求：\n"
        "1. 不要只复述标题，要提炼事件、影响方向、可能关联板块。\n"
        "2. 输出 5-8 条项目符号，每条 40-80 字。\n"
        "3. 不要输出信息评分、不要输出 JSON、不要输出推理过程。\n"
        "4. 如果信息偏个股或纪要，也要概括它可能代表的产业线索。\n\n"
        f"新闻输入：{payload}"
    )
    content = call_llm_str(
        prompt,
        system_prompt="你是A股盘后财经信息摘要器，只输出可直接进入报告的Markdown要点。",
        max_tokens=900,
        temperature=0.2,
    )
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S | re.I).strip()
    if len(content) > 2600:
        truncated = content[:2600]
        last_newline = truncated.rfind("\n")
        content = truncated[:last_newline].strip() if last_newline > 1200 else truncated.strip()
    return content


def _fetch_shadow_signals(trade_date: date) -> list[dict[str, Any]]:
    """Fetch today's shadow scanner signals."""
    try:
        from skills.SupremeFormless.analysis.trade_audit.shadow_scanner import (
            scan_today_signals,
        )

        signals = scan_today_signals(target_date=trade_date, include_candidates=True)
        if isinstance(signals, list):
            return signals
        return []
    except Exception as exc:
        logger.warning("shadow_scanner adapter failed: %s", exc)
        return []


def _fetch_stock_pool(trade_date: date) -> list[dict[str, Any]]:
    """Read today's pattern stock pool from the public table."""
    try:
        from skills.SupremeFormless.public.pattern_stock_pool_current import (
            get_current_pool,
        )

        pool = get_current_pool()
        if isinstance(pool, list):
            return pool

        # Try history table
        from skills.SupremeFormless.public.pattern_stock_pool_history import (
            get_history_pool,
        )

        pool = get_history_pool(trade_date.isoformat())
        return pool if isinstance(pool, list) else []
    except Exception:
        logger.debug("public stock_pool adapters not available, trying evening report DB fallback")

    try:
        from skills.SupremeFormless.sentiment.evening_report_fused import _fetch_pattern_stocks

        pool = _fetch_pattern_stocks(trade_date)
        if not isinstance(pool, list):
            return []
        for item in pool:
            if not isinstance(item, dict):
                continue
            reason = str(item.get("reason") or "")
            match = re.search(r"盈亏评分([0-9]+(?:\.[0-9]+)?)", reason)
            if match and "pnl_score" not in item:
                item["pnl_score"] = float(match.group(1))
        return pool
    except Exception as exc:
        logger.debug("stock_pool DB fallback failed: %s", exc)
        return []


def _fetch_recommended_pool(trade_date: date) -> list[dict[str, Any]]:
    """Read the scored recommended stock pool used by the evening report."""
    try:
        from skills.SupremeFormless.scoring.pool.constants import POOL_RECOMMENDED, to_db
        from skills.SupremeFormless.scripts.scoring import three_dimension_report as fdr

        rows = fdr._fetch_pool_scores(
            to_db(POOL_RECOMMENDED),
            limit=10,
            min_score=0,
            trade_date=trade_date,
        )
        trends: dict[str, float] = {}
        try:
            from skills.SupremeFormless.sentiment.evening_report_fused import _fetch_trends_for_rows

            trends = _fetch_trends_for_rows(rows, trade_date=trade_date)
        except Exception as exc:
            logger.debug("recommended pool trend fallback failed: %s", exc)

        result: list[dict[str, Any]] = []
        for row in rows:
            ts_code = row[0]
            result.append(
                {
                    "ts_code": ts_code,
                    "name": row[1] or ts_code,
                    "total_score": row[6],
                    "trend_score": trends.get(ts_code),
                    "pnl_score": row[8] if len(row) > 8 else None,
                    "score_date": str(row[7]) if len(row) > 7 else "",
                }
            )
        return result
    except Exception as exc:
        logger.debug("recommended pool fetch failed: %s", exc)
        return []


def _fetch_stock_reports(
    portfolio: dict[str, Any],
    sim_trade: dict[str, Any],
    signals: dict[str, Any],
) -> list[dict[str, Any]]:
    """Generate stock report summaries for holdings and top pool stocks."""
    from skills.SupremeFormless.analysis.stock_report import main_analyze

    # collect all codes we care about
    codes: set[str] = set()

    # from portfolio holdings
    for code in _extract_holding_codes(portfolio.get("risk", {})):
        codes.add(code)

    # from sim_trade positions
    for pos in sim_trade.get("positions", []) or []:
        code = pos.get("ts_code", "")
        if code:
            codes.add(code)

    # Cap to 10 to keep runtime reasonable
    codes_list = list(codes)[:10]

    reports: list[dict[str, Any]] = []
    for ts_code in codes_list:
        try:
            md = main_analyze(ts_code)
            summary = _extract_stock_report_summary(md, ts_code)
            reports.append(summary)
        except Exception as exc:
            logger.debug("stock_report %s failed: %s", ts_code, exc)
            reports.append(
                {
                    "ts_code": ts_code,
                    "name": ts_code,
                    "summary": f"研报获取失败: {exc}",
                }
            )

    return reports


def _extract_stock_report_summary(md: str, ts_code: str) -> dict[str, Any]:
    """Extract key fields from a stock_report markdown string."""
    result: dict[str, Any] = {
        "ts_code": ts_code,
        "name": ts_code,
        "rating": "N/A",
        "technical_signal": "",
        "valuation": "",
        "financial_quality": "",
        "risk": "",
        "recommendation": "",
    }

    if not md:
        return result

    lines = md.split("\n")
    # try to extract structured fields from headings
    section: str | None = None
    for line in lines:
        line = line.strip()
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if not section:
            if "评级" in line or "综合评分" in line:
                result["rating"] = line
            continue

        sec_lower = section.lower()
        if "技术" in sec_lower or "technical" in sec_lower:
            result["technical_signal"] += line + "\n"
        elif "估值" in sec_lower or "valuation" in sec_lower:
            result["valuation"] += line + "\n"
        elif "财务" in sec_lower or "financial" in sec_lower:
            result["financial_quality"] += line + "\n"
        elif "风险" in sec_lower or "risk" in sec_lower:
            result["risk"] += line + "\n"
        elif "建议" in sec_lower or "recommend" in sec_lower:
            result["recommendation"] += line + "\n"

    # trim trailing newlines
    for key in ("technical_signal", "valuation", "financial_quality", "risk", "recommendation"):
        result[key] = result[key].strip()

    return result


# ------------------------------------------------------ optional adapters


def _fetch_hindsight(trade_date: date) -> dict[str, Any] | None:
    """Generate hindsight report for today."""
    try:
        from skills.SupremeFormless.analysis.hindsight import generate_hindsight_report

        report = generate_hindsight_report(as_of_date=trade_date.isoformat())
        return report
    except Exception as exc:
        logger.warning("hindsight adapter failed: %s", exc)
        return None


def _fetch_factor_lab(trade_date: date) -> dict[str, Any] | None:
    """Evaluate a few key alphas (optional, kept simple)."""
    try:
        from skills.SupremeFormless.analysis.factor_lab.alpha_zoo import (
            evaluate_factor,
            list_alphas,
        )

        alpha_ids = list_alphas(universe="equity_cn")[:5]
        results = []
        for alpha_id in alpha_ids:
            try:
                summary = evaluate_factor(alpha_id, panel_data=None)
                results.append(summary)
            except Exception:
                results.append({"alpha_id": alpha_id, "error": "evaluation failed"})
        return {"alphas": results}
    except Exception as exc:
        logger.warning("factor_lab adapter failed: %s", exc)
        return None


def _fetch_validation() -> dict[str, Any] | None:
    """Consume an existing backtest result (no heavy recompute)."""
    try:
        from skills.SupremeFormless.analysis.backtest import run_validation

        # This adapter expects a backtest_result to already exist.
        # For now, return a stub so the report still compiles.
        validation = run_validation(backtest_result=None)
        return validation
    except Exception as exc:
        logger.debug("backtest validation adapter: %s", exc)
        return None
