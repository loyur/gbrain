from __future__ import annotations

from skills.SupremeFormless.analysis.stock_analysis.html_renderer import markdown_to_stock_html


def test_stock_report_html_renderer_builds_email_header():
    html = markdown_to_stock_html(
        """# 沪电股份(002463.SZ)个股研究报告

> **报告日期**:2026-05-28
> **分析师**:AI量化研究团队

## 摘要

**评级:⚠️ 🟢 Buy(综合评分 62/100)**

| 指标 | 数值 |
|------|------|
| PE | 25x |

## Finance Wiki 知识库补充

本机知识库摘要。
"""
    )

    assert "report-header" in html
    assert "rating-badge rating-buy" in html
    assert "Buy · 62/100" in html
    assert "报告日期 2026-05-28" in html
    assert "<h1>沪电股份(002463.SZ)个股研究报告</h1>" in html
    assert "<title>沪电股份(002463.SZ)个股研究报告</title>" in html
    assert "公开数据 + Finance Wiki" in html
    assert "<h2>摘要</h2>" in html
    assert "<table>" in html


def test_stock_report_html_renderer_disables_raw_html():
    html = markdown_to_stock_html("# 测试报告\n\n<script>alert(1)</script>")

    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_stock_report_html_renderer_uses_plain_source_label_without_wiki():
    html = markdown_to_stock_html("# 测试报告\n\n## 摘要\n\n**评级:⚠️ Neutral(综合评分 50/100)**")

    assert "公开数据模型" in html
    assert "公开数据 + Finance Wiki" not in html


def test_stock_report_html_renderer_accepts_rating_spacing_variants():
    html = markdown_to_stock_html("# 测试报告\n\n## 摘要\n\n**评级: Buy 综合评分 61 / 100**")

    assert "rating-badge rating-buy" in html
    assert "Buy · 61/100" in html
