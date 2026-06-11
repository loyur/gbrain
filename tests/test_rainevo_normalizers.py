from __future__ import annotations

from skills.rainevo.wiki_manager.normalizers import _normalize_generated


def test_normalize_generated_strips_preamble_before_first_h1() -> None:
    generated = (
        "好的，我会整理这份材料。\n\n"
        "# 页面标题\n\n"
        "这段是模型前置说明。\n\n"
        "## 摘要\n\n"
        "正文。"
    )

    normalized = _normalize_generated("页面标题", generated)

    assert normalized.startswith("# 页面标题\n\n## 摘要")
    assert "好的" not in normalized
    assert "前置说明" not in normalized


def test_normalize_generated_preserves_markdown_separator_inside_code_block() -> None:
    generated = (
        "# 页面标题\n\n"
        "## 摘要\n\n"
        "```markdown\n"
        "alpha\n"
        "---\n"
        "beta\n"
        "```\n\n"
        "## 来源锚点\n\n"
        "- [S1] source"
    )

    normalized = _normalize_generated("页面标题", generated)

    assert "alpha\n---\nbeta" in normalized
    assert normalized.count("---") == 1
    assert "```markdown" in normalized


def test_normalize_generated_removes_repeated_h1_lines() -> None:
    generated = (
        "# 页面标题\n\n"
        "## 摘要\n\n"
        "正文。\n\n"
        "# 页面标题\n\n"
        "重复标题后的内容。"
    )

    normalized = _normalize_generated("页面标题", generated)

    assert normalized.count("# 页面标题") == 1
    assert "重复标题后的内容。" in normalized


def test_normalize_generated_without_h1_does_not_crash() -> None:
    generated = "## 摘要\n\n正文。\n\n## 来源锚点\n\n- [S1] source"

    normalized = _normalize_generated("页面标题", generated)

    assert normalized.startswith("## 摘要")
    assert "正文。" in normalized


def test_normalize_generated_normalizes_source_heading_alias() -> None:
    generated = "# 页面标题\n\n## 材料 [S1]\n\n- raw item"

    normalized = _normalize_generated("页面标题", generated)

    assert "## 来源锚点" in normalized
    assert "## 材料" not in normalized
