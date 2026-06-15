"""Tests ensuring daily_info compile template matches the 2026-06-07 clean style.

Covers three drift vectors identified by Zhuque's root-cause analysis:
  1. SYSTEM_PROMPT must not template forbidden sections / code fences.
  2. preserve_append_sections must not carry legacy END-outside sections.
  3. page_frontmatter must match 06-07 (no owner/executor, inline clean tags).
"""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.wiki_manager.daily_info_compile import (
    SYSTEM_PROMPT,
    page_frontmatter,
    preserve_append_sections,
)


# ── Test 1: SYSTEM_PROMPT matches 06-07 template ─────────────────────────────

def test_daily_info_system_prompt_matches_0607_template() -> None:
    """SYSTEM_PROMPT must not contain forbidden tokens and must include the
    10-chapter skeleton with START/END markers."""
    forbidden = [
        "```",
        "## 板块归类",
        "## 摘要",
        "## 关键信息",
        "## 来源锚点",
        "免责声明",
        "## 十一、",
    ]
    for token in forbidden:
        assert token not in SYSTEM_PROMPT, (
            f"SYSTEM_PROMPT must not contain forbidden token {token!r}"
        )

    assert "<!-- AUTO-GENERATED:WIKI-MANAGER START -->" in SYSTEM_PROMPT
    assert "<!-- AUTO-GENERATED:WIKI-MANAGER END -->" in SYSTEM_PROMPT

    for chapter in [
        "## 一、",
        "## 二、",
        "## 三、",
        "## 四、",
        "## 五、",
        "## 六、",
        "## 七、",
        "## 八、",
        "## 九、",
        "## 十、",
    ]:
        assert chapter in SYSTEM_PROMPT, (
            f"SYSTEM_PROMPT must include chapter {chapter!r}"
        )


# ── Test 2: preserve_append_sections does not append legacy sections ──────────

def test_preserve_append_sections_does_not_append_legacy_sections(tmp_path: Path) -> None:
    """Even if the old page contains 小作文/段子群总结 and 当日编译记录,
    the new output must not include them (PRESERVED_APPEND_HEADINGS == ())."""
    page = tmp_path / "2026-06-15.md"
    page.write_text(
        "---\n"
        "---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# old\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
        "\n"
        "## 小作文/段子群总结\n"
        "/private/var/folders/pytest-of-x\n"
        "\n"
        "## 当日编译记录\n"
        "/tmp/pytest-x\n",
        encoding="utf-8",
    )
    final = (
        "---\n"
        "---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# new\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
    )

    out = preserve_append_sections(page, final)

    assert "小作文/段子群总结" not in out
    assert "当日编译记录" not in out
    assert "pytest" not in out
    # Output should be unchanged from input when nothing is preserved
    assert out == final


# ── Test 3: frontmatter matches 06-07 style ──────────────────────────────────

def test_daily_info_frontmatter_0607_style() -> None:
    """page_frontmatter must drop owner/executor and emit clean inline tags."""
    fm = page_frontmatter(
        "2026-06-15",
        "数据来源：zsxq（1条）",
        tags=["**AI算力**", "002361.SZ", "（残片", "当前板块:foo"],
    )

    assert "owner: xuanwu" not in fm
    assert "executor: xuanwu" not in fm
    assert "tags: [" in fm
    assert "**" not in fm
    assert "当前板块" not in fm
    assert "（残片" not in fm
    assert "002361.SZ" in fm
    assert "AI算力" in fm  # bold stripped, value preserved
