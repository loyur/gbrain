from __future__ import annotations

from skills.SupremeFormless.data.crawlers import llm_preprocess
from skills.SupremeFormless.core.framework.models import NewsItem


def test_normalize_result_uses_strict_preprocess_fields(monkeypatch):
    monkeypatch.setattr(llm_preprocess, "_load_stock_basic_code_cache", lambda: ({}, {"600000", "000001"}))

    result = llm_preprocess._normalize_result(
        {
            "category": "政策宏观",
            "summary": "农业农村部发布生猪产能调控方案，强调稳定规模猪场数量并保障生猪供应。",
            "stock_codes": ["600000.SH", "600000", "000001.SZ", "not-a-code"],
            "keywords": ["生猪产能", "政策调控", "生猪产能"],
            "relevance": "中",
            "sentiment": "中性偏积极",
        }
    )

    assert result["category"] == "政策宏观"
    assert result["stock_codes"] == ["600000", "000001"]
    assert result["keywords"] == ["生猪产能", "政策调控"]
    assert result["relevance"] == 3
    assert result["relevance_score"] == 60
    assert result["sentiment"] == "neutral_positive"


def test_normalize_relevance_accepts_legacy_score_scale():
    assert llm_preprocess._normalize_relevance(100) == 5
    assert llm_preprocess._normalize_relevance(80) == 4
    assert llm_preprocess._normalize_relevance(60) == 3
    assert llm_preprocess._normalize_relevance(40) == 2
    assert llm_preprocess._normalize_relevance(10) == 1


def test_json_schema_requires_sentiment_and_numeric_relevance():
    schema = llm_preprocess._JSON_SCHEMA

    assert "sentiment" in schema["required"]
    assert schema["properties"]["relevance"]["enum"] == [1, 2, 3, 4, 5]
    assert "neutral_positive" in schema["properties"]["sentiment"]["enum"]
    assert schema["properties"]["stock_codes"]["items"]["pattern"] == "^\\d{6}$"


def test_call_ollama_falls_back_to_plain_json_when_schema_format_fails(monkeypatch):
    calls = []

    def fake_once(*args, **kwargs):
        calls.append(kwargs.get("response_format"))
        if len(calls) == 1:
            return None, "schema_format", "format error", 0.01
        return (
            {
                "category": "政策宏观",
                "summary": "农业农村部修订生猪产能调控方案，明确规模猪场保有量目标。",
                "stock_codes": [],
                "keywords": ["农业农村部", "生猪产能"],
                "relevance": 3,
                "sentiment": "neutral",
            },
            None,
            "",
            0.02,
        )

    monkeypatch.setattr(llm_preprocess, "_call_ollama_once", fake_once)
    monkeypatch.setattr(llm_preprocess, "_load_stock_basic_code_cache", lambda: ({}, set()))

    parsed, retries = llm_preprocess._call_ollama("title", "content", "source")

    assert calls == [None, "json"]
    assert retries == 1
    assert parsed["relevance"] == 3
    assert parsed["sentiment"] == "neutral"


def test_call_llama_uses_openai_compatible_json_backend(monkeypatch):
    captured = {}

    def fake_call(**kwargs):
        captured.update(kwargs)
        return (
            {
                "category": "行业资讯",
                "summary": "工程机械出口订单改善，海外需求回暖，多家公司被报道受益。",
                "stock_codes": ["600031", "000425"],
                "keywords": ["工程机械", "出口改善"],
                "relevance": 4,
                "sentiment": "neutral_positive",
            },
            None,
            "",
            0.01,
        )

    monkeypatch.setattr(llm_preprocess, "_call_openai_compatible_json", fake_call)
    monkeypatch.setattr(llm_preprocess, "_load_stock_basic_code_cache", lambda: ({}, {"600031", "000425"}))

    parsed, retries = llm_preprocess._call_llama("title", "content", "source")

    assert captured["base_url"] == llm_preprocess.LLAMA_BASE_URL
    assert captured["model"] == llm_preprocess.LLAMA_MODEL
    assert retries == 0
    assert parsed["stock_codes"] == ["600031", "000425"]


def test_clean_text_for_forwarding_deterministic_cleanup():
    text = '<e type="hashtag" title="%23%E4%B8%AA%E8%82%A1%23" />正文<br><span>下一行</span>\ufffd'

    cleaned, meta = llm_preprocess.clean_text_for_forwarding(text)

    assert cleaned == "#个股#正文\n下一行"
    assert meta["backend"] == "deterministic"
    assert meta["changed"] is True


def test_clean_text_for_forwarding_uses_27b_when_enabled(monkeypatch):
    monkeypatch.setattr(
        llm_preprocess,
        "_call_27b_cleanup",
        lambda text, source: ("标题\n\n正文", {"cleanup_27b_quality": "changed"}),
    )

    cleaned, meta = llm_preprocess.clean_text_for_forwarding("标题<br>正文", source_name="test", enable_27b=True)

    assert cleaned == "标题\n\n正文"
    assert meta["backend"] == "27b"
    assert meta["model"] == llm_preprocess.CLEANUP_27B_MODEL


def test_compact_text_applies_conservative_eastmoney_noise_filter():
    text = (
        "国家统计局：5月份制造业采购经理指数（PMI）为50.0% "
        "财经早知道：双创大幅调整，个股涨多跌少 午间论市 "
        "广东鸿图2025年度暨2026年第一季度网上业绩说明会【全景路演】 "
        "1 2 3 4 5 6 7 8 9 10 11 12"
    )

    compact = llm_preprocess._compact_text(text, source_name="eastmoney_news")

    assert "国家统计局" in compact
    assert "财经早知道" not in compact
    assert "午间论市" not in compact
    assert "全景路演" not in compact
    assert "1 2 3 4 5" not in compact


def test_preprocess_records_title_only_profile_when_model_fails(monkeypatch):
    item = NewsItem(
        msg_id="eastmoney:title-only",
        title="国家统计局：5月份制造业采购经理指数（PMI）为50.0%",
        content="",
        source="eastmoney_news",
    )
    monkeypatch.setattr(llm_preprocess, "_call_model", lambda *args, **kwargs: (None, 0))

    processed, success, _ = llm_preprocess._preprocess_news_item(item, source_name="eastmoney_news")

    assert success is False
    profile = processed.extra["llm_preprocess_input_profile"]
    assert profile["quality"] == "title_only"
    assert "title_only" in profile["flags"]
    assert profile["content_chars"] == 0


def test_preprocess_profile_marks_navigation_noise(monkeypatch):
    item = NewsItem(
        msg_id="eastmoney:noisy",
        title="测试标题",
        content="正文 查看原文 展开全文 财经早知道：摘要 午间论市 1 2 3 4 5 6 7 8 9 10",
        source="eastmoney_news",
    )
    monkeypatch.setattr(llm_preprocess, "_call_model", lambda *args, **kwargs: (None, 0))

    processed, _, _ = llm_preprocess._preprocess_news_item(item, source_name="eastmoney_news")

    profile = processed.extra["llm_preprocess_input_profile"]
    assert profile["quality"] == "noisy"
    assert "navigation_noise" in profile["flags"]
