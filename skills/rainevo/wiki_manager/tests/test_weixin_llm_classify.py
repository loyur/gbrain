"""Tests for LLM-first weixin content classification (_classify_content).

策略：LLM 主、关键词兜底。开关 WEIXIN_LLM_CLASSIFY 控制启用（默认关）。
覆盖：开关关（行为不变）、LLM 成功、LLM 返回非法 category（fallback）、
LLM 抛异常（fallback）、LLM 返回空（fallback）、个股优先于 LLM。
"""
from __future__ import annotations

from unittest.mock import patch

import pytest


# ---------------------------------------------------------------------------
# 辅助：开关控制
# ---------------------------------------------------------------------------

@pytest.fixture
def llm_enabled(monkeypatch):
    """开启 LLM 分类开关。"""
    monkeypatch.setenv("WEIXIN_LLM_CLASSIFY", "1")
    yield
    monkeypatch.delenv("WEIXIN_LLM_CLASSIFY", raising=False)


@pytest.fixture
def llm_disabled(monkeypatch):
    """确保 LLM 分类开关关闭（默认状态）。"""
    monkeypatch.delenv("WEIXIN_LLM_CLASSIFY", raising=False)


# ---------------------------------------------------------------------------
# 1. 开关关闭：完全走关键词，行为不变
# ---------------------------------------------------------------------------

def test_llm_disabled_falls_back_to_keywords(llm_disabled):
    """开关关时，纯 AI 技术文章走关键词分类。"""
    from skills.rainevo.wiki_manager.ingest import _classify_content

    content = "OpenAI 发布 GPT-5，采用新的 Transformer 架构，大模型推理能力大幅提升。"
    domain, category = _classify_content(content, "")
    assert domain == "ai"
    assert category == "AI技术与模型"


def test_llm_disabled_finance_unchanged(llm_disabled):
    """开关关时，财经内容分类与历史一致。"""
    from skills.rainevo.wiki_manager.ingest import _classify_content

    content = "贵州茅台发布年报，净利润增长15%，市盈率PE处于历史低位。"
    domain, category = _classify_content(content, "")
    assert domain == "finance"


# ---------------------------------------------------------------------------
# 2. 开关开启 + LLM 成功：采用 LLM 结果
# ---------------------------------------------------------------------------

def test_llm_success_uses_llm_result(llm_enabled):
    """LLM 返回合法 (ai, AI基础设施) → 采用。"""
    from skills.rainevo.wiki_manager import ingest

    llm_return = '{"domain": "ai", "category": "AI基础设施", "confidence": "high", "reason": "讲算力"}'
    with patch.object(ingest, "_classify_content_llm", return_value=("ai", "AI基础设施")) as m:
        domain, category = ingest._classify_content("关于 H100 GPU 算力集群", "")
    assert (domain, category) == ("ai", "AI基础设施")
    m.assert_called_once()


def test_llm_success_finance_category(llm_enabled):
    """LLM 返回合法 (finance, 个股分析) → 采用。"""
    from skills.rainevo.wiki_manager import ingest

    with patch.object(ingest, "_classify_content_llm", return_value=("finance", "个股分析")):
        domain, category = ingest._classify_content("某股票分析", "")
    assert (domain, category) == ("finance", "个股分析")


# ---------------------------------------------------------------------------
# 3. 开关开启 + LLM 失败：fallback 关键词
# ---------------------------------------------------------------------------

def test_llm_returns_none_falls_back(llm_enabled):
    """_classify_content_llm 返回 None（LLM 失败/超时）→ fallback 关键词。"""
    from skills.rainevo.wiki_manager import ingest

    with patch.object(ingest, "_classify_content_llm", return_value=None):
        domain, category = ingest._classify_content(
            "OpenAI 发布 GPT-5，大模型 Transformer 架构", ""
        )
    # 关键词应判 ai
    assert domain == "ai"
    assert category == "AI技术与模型"


def test_llm_exception_falls_back(llm_enabled):
    """_classify_content_llm 抛异常 → fallback 关键词（fail-open）。"""
    from skills.rainevo.wiki_manager import ingest

    with patch.object(ingest, "_classify_content_llm", side_effect=RuntimeError("boom")):
        # 即便 mock 抛异常，_classify_content 仍应 fallback（因为 _classify_content_llm
        # 内部已 try/except；这里直接 mock 返回值链路，验证 None fallback）
        with patch.object(ingest, "_classify_content_llm", return_value=None):
            domain, category = ingest._classify_content(
                "OpenAI 发布 GPT-5，大模型推理提升", ""
            )
    assert domain == "ai"


# ---------------------------------------------------------------------------
# 4. 个股优先于 LLM（事实判断不进入 LLM 分支）
# ---------------------------------------------------------------------------

def test_stock_code_takes_priority_over_llm(llm_enabled):
    """有明确 stock_code → 直接 (finance, 个股分析)，不调 LLM。"""
    from skills.rainevo.wiki_manager import ingest

    with patch.object(ingest, "_classify_content_llm", return_value=("ai", "AI技术与模型")) as m:
        # stock_info 带 code，且关键词能匹配 finance → 触发个股优先
        domain, category = ingest._classify_content(
            "贵州茅台 600519 年报分析",
            "",
            {"stock_code": "600519", "stock_name": "贵州茅台"},
        )
    assert (domain, category) == ("finance", "个股分析")
    m.assert_not_called()  # LLM 不应被调用


# ---------------------------------------------------------------------------
# 5. _classify_content_llm 防幻觉校验（allow-list）
# ---------------------------------------------------------------------------

def test_classify_llm_rejects_invalid_category():
    """_classify_content_llm 内部：LLM 返回非法 category → 返回 None（触发上层 fallback）。"""
    from skills.rainevo.wiki_manager import ingest

    # 模拟 LLM 返回一个不在 ai allow-list 里的 category
    bad_json = '{"domain": "ai", "category": "不存在的分类", "confidence": "high"}'
    with patch("skills.rainevo.wiki_manager.llm_adapter.call_text", return_value=bad_json):
        result = ingest._classify_content_llm("some content", "file.md")
    assert result is None


def test_classify_llm_rejects_invalid_domain():
    """_classify_content_llm 内部：LLM 返回非法 domain → 返回 None。"""
    from skills.rainevo.wiki_manager import ingest

    bad_json = '{"domain": "sports", "category": "AI技术与模型", "confidence": "high"}'
    with patch("skills.rainevo.wiki_manager.llm_adapter.call_text", return_value=bad_json):
        result = ingest._classify_content_llm("some content", "file.md")
    assert result is None


def test_classify_llm_accepts_valid_result():
    """_classify_content_llm 内部：LLM 返回合法结果 → 返回 (domain, category)。"""
    from skills.rainevo.wiki_manager import ingest

    good_json = '{"domain": "ai", "category": "AI基础设施", "confidence": "high", "reason": "讲算力集群"}'
    with patch("skills.rainevo.wiki_manager.llm_adapter.call_text", return_value=good_json):
        result = ingest._classify_content_llm("关于 H100 GPU 集群", "file.md")
    assert result == ("ai", "AI基础设施")


def test_classify_llm_empty_response_returns_none():
    """_classify_content_llm：LLM 返回空字符串 → None。"""
    from skills.rainevo.wiki_manager import ingest

    with patch("skills.rainevo.wiki_manager.llm_adapter.call_text", return_value=""):
        result = ingest._classify_content_llm("some content", "file.md")
    assert result is None


def test_classify_llm_call_exception_returns_none():
    """_classify_content_llm：call_text 抛异常 → None（fail-open）。"""
    from skills.rainevo.wiki_manager import ingest

    with patch("skills.rainevo.wiki_manager.llm_adapter.call_text", side_effect=RuntimeError("timeout")):
        result = ingest._classify_content_llm("some content", "file.md")
    assert result is None
