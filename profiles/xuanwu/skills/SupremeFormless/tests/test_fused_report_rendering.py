import json
import re
from datetime import date

from skills.SupremeFormless.analysis.fused_report.fetcher import (
    DailyFusedReportData,
    _build_content_status,
    _normalize_market_strength,
)
from skills.SupremeFormless.analysis.fused_report.renderer import render_daily_report
from skills.SupremeFormless.sentiment.evening_report_fused import _build_part3_investment_advice
from skills.SupremeFormless.sentiment import evening_report_fused
from skills.SupremeFormless.data.crawlers.crawl4ai_crawler import SOURCE_SPECS


def test_normalize_market_strength_maps_chinese_dimension_key():
    normalized = _normalize_market_strength(
        {
            "score": 50.48,
            "level": "弱",
            "action": "保守半仓",
            "维度": {
                "价格动量": {
                    "score": 68.85,
                    "signal": "偏强",
                    "weight": 0.35,
                }
            },
        },
        date(2026, 5, 26),
    )

    assert normalized["summary"] == "综合分 50.48 / 等级 弱 / 仓位动作 保守半仓"
    assert normalized["dimensions"] == [
        {
            "name": "价格动量",
            "score": 68.85,
            "signal": "偏强",
            "weight": 0.35,
        }
    ]


def test_render_daily_report_surfaces_existing_fused_data():
    data = DailyFusedReportData(
        trade_date=date(2026, 5, 26),
        meta={
            "trade_date": "2026-05-26",
            "generated_at": "2026-05-27T01:59:32",
            "status_summary": "9/9 模块运行成功，6/9 有有效内容，3 个为空",
            "warnings": [],
            "empty_sources": ["news", "stock_pool", "stock_reports"],
        },
        market_strength={
            "score": 50.48,
            "level": "弱",
            "action": "保守半仓",
            "summary": "综合分 50.48 / 等级 弱 / 仓位动作 保守半仓",
            "dimensions": [
                {
                    "name": "价格动量",
                    "score": 68.85,
                    "signal": "偏强",
                    "weight": 0.35,
                }
            ],
        },
        sector={"top": [], "avoid": []},
        sentiment={"items": [], "summary": "无数据"},
        portfolio={
            "risk": {},
            "correlation": {},
            "attribution": {},
            "allocation": {
                "risk_level": "high",
                "warnings": ["单票仓位超过上限"],
                "suggestions": [],
            },
            "st_risk": [],
        },
        sim_trade={
            "positions": [],
            "today_trades": [],
            "cash": 1000000.0,
            "market_value": 0.0,
            "total_asset": 1000000.0,
            "total_pnl": 0.0,
            "total_pnl_pct": 0.0,
            "equity_curve": [],
        },
        news={"important_news": [], "stock_hits": [], "counts": {"fetched": 0}},
        signals={
            "shadow_signals": [
                {
                    "symbol": "000962.SZ",
                    "name": "东方钽业",
                    "rule_id": "R1",
                    "rule_text": "开盘冲高买入，持有1-13天",
                    "score": 100.0,
                    "ts_code": "000962.SZ",
                }
            ],
            "stock_pool": [],
        },
        stock_pool=[],
    )

    report = render_daily_report(data)

    assert "综合分 50.48 / 等级 弱 / 仓位动作 保守半仓" in report
    assert "| 价格动量 | 68.85 | 偏强 | 0.35 |" in report
    assert "- 警告: 单票仓位超过上限" in report
    assert "|  | 东方钽业(000962.SZ) | 开盘冲高买入，持有1-13天 |  | 100.0 |" in report
    assert "**内容为空**: 新闻, 形态选股池, 个股研报" in report


def test_content_status_distinguishes_success_from_empty_payloads():
    data = DailyFusedReportData(
        trade_date=date(2026, 5, 26),
        market_strength={"score": 50.48},
        sector={"top": [], "avoid": []},
        sentiment={"items": [{"ts_code": "000001.SZ"}]},
        portfolio={"risk": {}, "allocation": {"warnings": ["集中度过高"]}},
        sim_trade={"cash": 1000000.0},
        news={"important_news": [], "stock_hits": [], "counts": {"fetched": 0}},
        signals={"shadow_signals": [{"ts_code": "000001.SZ"}], "stock_pool": []},
        stock_pool=[],
        stock_reports=[],
    )

    status = _build_content_status(data)

    assert status["market_strength"]["has_content"] is True
    assert status["portfolio_risk"]["has_content"] is True
    assert status["news"]["has_content"] is False
    assert status["stock_pool"]["has_content"] is False
    assert "stock_reports" not in status


def test_part3_investment_advice_calls_deepseek_direct(monkeypatch):
    captured = {}

    def fake_call_llm(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["model"] = kwargs.get("model")
        captured["response_format"] = kwargs.get("response_format")
        return {
            "ok": True,
            "model": kwargs.get("model"),
            "content": """
{
  "position_advice": "总仓位控制在六成以内，保留现金等待确认。",
  "holding_actions": [
    {"ts_code":"000001.SZ","name":"平安银行","operation":"持有","action_level":"等待触发","reason":"趋势未破坏但资金一般","trigger":"跌破5日线减仓"}
  ],
  "candidate_actions": [
    {"ts_code":"000002.SZ","name":"万科A","operation":"等待","reason":"评分中等需放量确认","trigger":"放量站上20日线"}
  ],
  "risk_tips": ["若指数放量下跌，降低试仓频率。"]
}
""",
        }

    monkeypatch.setattr(
        "skills.SupremeFormless.core.llm.caller.call_llm",
        fake_call_llm,
    )

    section = _build_part3_investment_advice(
        pool_rows=[("000002.SZ", "万科A", None, None, None, None, 68.0, None, 62.0)],
        holdings=[{"ts_code": "000001.SZ", "name": "平安银行", "shares": 1000}],
        holding_scores={"000001.SZ": {"total_score": 66.0, "trend_score": 55.0, "pnl_score": 60.0}},
        sentiment={"score": 52, "bullish": 3, "bearish": 2},
        market={"indices": {"000001.SH": {"pct_chg": 0.2}}},
    )

    assert captured["model"] == "deepseek/deepseek-v4-flash"
    assert captured["response_format"] == {"type": "json_object"}
    assert "DeepSeek 直连模型" in section
    assert "平安银行(000001.SZ)" in section
    assert "推荐池跟踪策略" in section
    assert "万科A(000002.SZ)" in section


def test_daily_news_summary_prefers_json_over_stock_dense_wiki(tmp_path, monkeypatch):
    trade_date = date(2026, 5, 26)
    daily_dir = tmp_path / "daily_news_important"
    wiki_dir = tmp_path / "wiki"
    daily_dir.mkdir()
    wiki_dir.mkdir()

    (daily_dir / "2026-05-26.json").write_text(
        json.dumps({"formatted_summary": "1. 国务院部署资本市场中长期改革举措"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (wiki_dir / "2026-05-26.md").write_text(
        """
## 一、AI硬件
### 详细条目
- 股票列表：中际旭创(300308)、新易盛(300502)、沪电股份(002463)、胜宏科技(300476)
- 今日央行开展逆回购操作，维护月末流动性平稳。
""",
        encoding="utf-8",
    )

    monkeypatch.setattr(evening_report_fused, "DAILY_NEWS_IMPORTANT_DIR", daily_dir)
    monkeypatch.setattr(evening_report_fused, "DAILY_INFO_WIKI_DIR", wiki_dir)
    monkeypatch.setattr(evening_report_fused, "load_daily_important_news", lambda *args, **kwargs: [])

    summary = evening_report_fused.load_daily_news_important_summary(trade_date)

    assert summary == "1. 国务院部署资本市场中长期改革举措"
    assert "300308" not in summary
    assert "详细条目" not in summary


def test_daily_news_summary_filters_stock_dense_wiki_fallback(tmp_path, monkeypatch):
    trade_date = date(2026, 5, 26)
    daily_dir = tmp_path / "daily_news_important"
    wiki_dir = tmp_path / "wiki"
    daily_dir.mkdir()
    wiki_dir.mkdir()

    (wiki_dir / "2026-05-26.md").write_text(
        """
## 一、宏观政策
### 详细条目
- 股票列表：中际旭创(300308)、新易盛(300502)、沪电股份(002463)、胜宏科技(300476)
- 财政部表示将加快专项债发行使用，支持重点项目建设。
""",
        encoding="utf-8",
    )

    monkeypatch.setattr(evening_report_fused, "DAILY_NEWS_IMPORTANT_DIR", daily_dir)
    monkeypatch.setattr(evening_report_fused, "DAILY_INFO_WIKI_DIR", wiki_dir)
    monkeypatch.setattr(evening_report_fused, "load_daily_important_news", lambda *args, **kwargs: [])

    summary = evening_report_fused.load_daily_news_important_summary(trade_date)

    assert "财政部表示将加快专项债发行使用" in summary
    assert "股票列表" not in summary
    assert "300308" not in summary
    assert "详细条目" not in summary


def test_fetch_all_data_preserves_filtered_wiki_items_when_db_empty(tmp_path, monkeypatch):
    trade_date = date(2026, 5, 26)
    daily_dir = tmp_path / "daily_news_important"
    wiki_dir = tmp_path / "wiki"
    daily_dir.mkdir()
    wiki_dir.mkdir()
    (wiki_dir / "2026-05-26.md").write_text(
        """
## 一、宏观政策
- 财政部表示将加快专项债发行使用，支持重点项目建设。
- 股票列表：中际旭创(300308)、新易盛(300502)、沪电股份(002463)、胜宏科技(300476)
""",
        encoding="utf-8",
    )

    monkeypatch.setattr(evening_report_fused, "DAILY_NEWS_IMPORTANT_DIR", daily_dir)
    monkeypatch.setattr(evening_report_fused, "DAILY_INFO_WIKI_DIR", wiki_dir)
    monkeypatch.setattr(evening_report_fused, "load_daily_important_news", lambda *args, **kwargs: [])
    monkeypatch.setattr(evening_report_fused, "load_daily_important_news_deduped", lambda *args, **kwargs: [])
    monkeypatch.setattr(evening_report_fused, "fetch_market_performance", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused, "fetch_market_breadth", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused, "fetch_chips_levels", lambda *args, **kwargs: [])
    monkeypatch.setattr(evening_report_fused, "fetch_strong_sector_boards", lambda *args, **kwargs: [])
    monkeypatch.setattr(evening_report_fused, "summarize_board_catalysts_with_llm", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused, "fetch_sector_themes", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused, "fetch_sector_tech_data", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused, "fetch_index_data", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused, "check_key_index_health", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused, "_fetch_trends_for_rows", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused, "_fetch_pattern_stocks", lambda *args, **kwargs: [])
    monkeypatch.setattr(evening_report_fused, "_fetch_sector_recommendation_daily", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused.fdr, "_fetch_pool_scores", lambda *args, **kwargs: [])
    monkeypatch.setattr(evening_report_fused.fdr, "_fetch_recommend_pool_latest_date", lambda *args, **kwargs: None)
    monkeypatch.setattr(evening_report_fused.fdr, "_fetch_pool_reasons", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused.fdr, "_fetch_pool_changes", lambda *args, **kwargs: [])
    monkeypatch.setattr(evening_report_fused.fdr, "_fetch_market_sentiment", lambda *args, **kwargs: {})
    monkeypatch.setattr(evening_report_fused.fdr, "_fetch_position_holdings", lambda *args, **kwargs: [])
    monkeypatch.setattr(evening_report_fused.fdr, "_fetch_holding_score_map", lambda *args, **kwargs: {})

    data = evening_report_fused.fetch_all_data(trade_date)

    assert data["important_news"] == [
        {"title": "财政部表示将加快专项债发行使用，支持重点项目建设。", "source": "wiki", "score": 3.0}
    ]


def test_crawl4ai_eastmoney_includes_cdfsd_source_and_article_pattern():
    spec = SOURCE_SPECS["eastmoney"]

    assert "https://finance.eastmoney.com/a/cdfsd_1.html" in spec.urls
    assert any(
        re.match(pattern, "https://finance.eastmoney.com/a/202605313418123456.html")
        for pattern in spec.link_patterns
    )
