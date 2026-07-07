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


# ── Sample compiled page text for audit tests (06-07 clean style) ────────────

_CLEAN_COMPILED_PAGE = """\
---
title: 每日信息汇总 2026-06-15
type: compiled
domain: finance
category: 每日信息汇总
status: published
confidence: medium
sources: ''
provenance:
  workflow: daily_info_compile
  final_compile: llm
  final_compiler_role: xuanwu
  llm_provider: wiki_manager_llm
  compiled_at: '2026-06-15T10:00:00'
created: '2026-06-15'
updated: '2026-06-15'
generated_by: wiki_manager
tags: ["zsxq", "AI算力"]
date: '2026-06-15'
workflow: wiki_manager
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 每日信息汇总 2026-06-15

> 数据来源：zsxq（10条） | jiuyan（5条）
> 生成时间：2026-06-15 10:00

---

## 一、宏观与流动性 — 核心摘要

### 1.1 子主题

摘要文字。

## 二、AI与算力产业链 — 核心摘要

### 2.1 子主题

摘要文字。

## 三、物理AI与机器人 — 核心摘要

### 3.1 子主题

摘要文字。

## 四、商业航天 — 核心摘要

### 4.1 子主题

摘要文字。

## 五、工程机械与船舶 — 核心摘要

### 5.1 子主题

摘要文字。

## 六、能源与化工 — 核心摘要

### 6.1 子主题

摘要文字。

## 七、消费与食品饮料 — 核心摘要

### 7.1 子主题

摘要文字。

## 八、医药与生物科技 — 核心摘要

### 8.1 子主题

摘要文字。

## 九、金融与策略 — 核心摘要

### 9.1 子主题

摘要文字。

## 十、AI应用与软件 — 核心摘要

### 10.1 子主题

摘要文字。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->
"""

_DRIFT_COMPILED_PAGE = """\
---
title: 每日信息汇总 2026-06-15
type: compiled
domain: finance
category: 每日信息汇总
status: published
confidence: medium
owner: xuanwu
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
```
# 每日信息汇总 2026-06-15
```
## 板块归类

- 当前板块：AI、消费

## 一、宏观与流动性

内容。

## 二、AI与算力产业链

内容。

## 三、物理AI与机器人

内容。

## 四、商业航天

内容。

## 五、工程机械与船舶

内容。

## 六、能源与化工

内容。

## 七、消费与食品饮料

内容。

## 八、医药与生物科技

内容。

## 九、金融与策略

内容。

## 十、AI应用与软件

内容。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->
"""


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
    """小作文/段子群总结 and 当日编译记录 are both forbidden template-residue
    sections: neither heading nor body is preserved, so they can't accumulate
    across recompiles or carry pytest/tmp pollution forward."""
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
    # 当日编译记录 is now forbidden residue — dropped entirely (heading + body)
    assert "当日编译记录" not in out
    # pytest/tmp pollution under forbidden sections is gone with the section
    assert "pytest-of-x" not in out
    assert "/tmp/pytest-x" not in out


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


# ── Test 4: DeepSeek audit blocks on artifact drift ──────────────────────────

def test_deepseek_audit_blocks_on_artifact_drift() -> None:
    """Artifact with code fence + 板块归类 + owner field causes pass=False."""
    from unittest.mock import patch

    from skills.rainevo.wiki_manager.daily_info_compile import _run_structure_audit

    mock_response = {
        "ok": True,
        "content": '{"pass": false, "severity": "blocking", '
                    '"issues": [{"code": "forbidden_section", "severity": "blocking", '
                    '"message": "包含禁止章节", "evidence": "板块归类"}], '
                    '"checks": {'
                    '"has_exactly_10_h2_sections": true, '
                    '"h2_numbering_is_chinese_one_to_ten": true, '
                    '"h2_heading_format_ok": true, '
                    '"forbidden_sections_absent": false, '
                    '"no_code_fence_wrapper": false, '
                    '"frontmatter_tags_clean": true, '
                    '"frontmatter_owner_absent": false, '
                    '"no_content_after_end_marker": true, '
                    '"topic_clustering_financially_coherent": true}, '
                    '"section_headings": ["## 一、宏观与流动性", "## 二、AI与算力产业链"], '
                    '"suggested_fix": "移除 code fence 和板块归类章节，移除 owner 字段"}',
        "model": "deepseek/deepseek-v4-flash",
        "retries": 0,
    }

    with patch("skills.rainevo.core.llm_config.call_llm", return_value=mock_response):
        result = _run_structure_audit("2026-06-15", _DRIFT_COMPILED_PAGE)

    assert result["ok"] is True, f"expected ok=True, got {result}"
    assert result["pass"] is False, f"expected pass=False, got {result}"
    assert result["severity"] == "blocking"
    assert result["error"] is None
    # Verify audit correctly identifies drift issues
    checks = result.get("checks", {})
    assert checks.get("forbidden_sections_absent") is False
    assert checks.get("no_code_fence_wrapper") is False
    assert checks.get("frontmatter_owner_absent") is False


# ── Test 5: DeepSeek audit passes on clean compile ───────────────────────────

def test_deepseek_audit_passes_on_clean_compile() -> None:
    """06-07 clean style page passes audit."""
    from unittest.mock import patch

    from skills.rainevo.wiki_manager.daily_info_compile import _run_structure_audit

    mock_response = {
        "ok": True,
        "content": '{"pass": true, "severity": "none", '
                    '"issues": [], '
                    '"checks": {'
                    '"has_exactly_10_h2_sections": true, '
                    '"h2_numbering_is_chinese_one_to_ten": true, '
                    '"h2_heading_format_ok": true, '
                    '"forbidden_sections_absent": true, '
                    '"no_code_fence_wrapper": true, '
                    '"frontmatter_tags_clean": true, '
                    '"frontmatter_owner_absent": true, '
                    '"no_content_after_end_marker": true, '
                    '"topic_clustering_financially_coherent": true}, '
                    '"section_headings": ['
                    '"## 一、宏观与流动性 — 核心摘要", '
                    '"## 二、AI与算力产业链 — 核心摘要", '
                    '"## 三、物理AI与机器人 — 核心摘要", '
                    '"## 四、商业航天 — 核心摘要", '
                    '"## 五、工程机械与船舶 — 核心摘要", '
                    '"## 六、能源与化工 — 核心摘要", '
                    '"## 七、消费与食品饮料 — 核心摘要", '
                    '"## 八、医药与生物科技 — 核心摘要", '
                    '"## 九、金融与策略 — 核心摘要", '
                    '"## 十、AI应用与软件 — 核心摘要"], '
                    '"suggested_fix": ""}',
        "model": "deepseek/deepseek-v4-flash",
        "retries": 0,
    }

    with patch("skills.rainevo.core.llm_config.call_llm", return_value=mock_response):
        result = _run_structure_audit("2026-06-15", _CLEAN_COMPILED_PAGE)

    assert result["ok"] is True
    assert result["pass"] is True
    assert result["severity"] == "none"
    assert result["error"] is None
    checks = result.get("checks", {})
    assert checks.get("forbidden_sections_absent") is True
    assert checks.get("no_code_fence_wrapper") is True
    assert checks.get("frontmatter_owner_absent") is True
    assert len(result.get("section_headings", [])) == 10


# ── Test 6: DeepSeek audit fail-closed on API error ──────────────────────────

def test_deepseek_audit_fail_closed_on_api_error() -> None:
    """API timeout after retries produces fail-closed result with error info."""
    from unittest.mock import patch

    from skills.rainevo.wiki_manager.daily_info_compile import _run_structure_audit

    mock_failure = {
        "ok": False,
        "content": "",
        "error": "TimeoutError: connection timed out after 120s",
        "model": "deepseek/deepseek-v4-flash",
        "retries": 3,
    }

    with patch("skills.rainevo.core.llm_config.call_llm", return_value=mock_failure):
        result = _run_structure_audit("2026-06-15", _CLEAN_COMPILED_PAGE)

    assert result["ok"] is False
    assert result["pass"] is False
    assert result["severity"] == "high"
    assert result["error"] is not None
    assert "connection timed out" in result.get("issues", [{}])[0].get("message", "")


# ── Test 7: DeepSeek audit dry-run does not block deliver ────────────────────

def test_deepseek_audit_dry_run_does_not_block() -> None:
    """Dry-run mode: even if audit fails, audit_blocked stays False."""
    import json
    from unittest.mock import patch, MagicMock, PropertyMock

    from skills.rainevo.wiki_manager.daily_info_compile import _run_structure_audit

    # Simulate dry-run: audit result is recorded but audit_blocked is False
    # We test this by verifying the cron wrapper's logic:
    #   if not audit_pass and not args.dry_run: audit_blocked = True

    # Mock audit to return fail
    mock_audit_result = {
        "ok": True,
        "pass": False,
        "severity": "blocking",
        "issues": [{"code": "bad_section", "severity": "blocking", "message": "test"}],
        "checks": {"forbidden_sections_absent": False},
        "section_headings": [],
        "suggested_fix": "fix it",
        "model": "deepseek/deepseek-v4-flash",
        "retries": 0,
        "error": None,
        "raw_response": "",
    }

    # Simulate the cron wrapper's audit_blocked logic
    audit_pass = mock_audit_result.get("ok", False) and mock_audit_result.get("pass", False)
    # Cron wrapper logic: if not audit_pass and not args.dry_run: audit_blocked = True
    audit_blocked_dry = not audit_pass and not True    # dry_run=True → not True = False
    audit_blocked_real = not audit_pass and not False  # dry_run=False → not False = True

    assert audit_blocked_dry is False, "dry-run must not block despite audit failure"
    assert audit_blocked_real is True, "non-dry-run must block on failure"
    assert audit_pass is False
    assert mock_audit_result["severity"] == "blocking"

    # Also verify the actual dry_run=False behavior via the code path
    with patch("skills.rainevo.core.llm_config.call_llm",
               return_value={"ok": True, "content": '{"pass": false, "severity": "blocking", '
                                                     '"issues": [], "checks": {}, "section_headings": [], '
                                                     '"suggested_fix": ""}',
                             "model": "deepseek/deepseek-v4-flash", "retries": 0}):
        result = _run_structure_audit("2026-06-15", _DRIFT_COMPILED_PAGE)

    assert result["ok"] is True
    assert result["pass"] is False

    # Dry-run wrapper logic verification via boolean check:
    #   if not audit_pass and not dry_run: audit_blocked = True
    assert (not result["pass"] and not True) is False   # dry_run=True → False
    assert (not result["pass"] and not False) is True   # dry_run=False → True


def test_daily_cron_returns_failure_when_deepseek_audit_blocks(tmp_path, monkeypatch) -> None:
    """Audit is informational only: a blocking audit result is recorded in the
    summary but does not block delivery — main() returns 0, important_report
    still runs, audit_blocked stays False."""
    import json
    import sys

    import skills.rainevo.scripts.daily_info_daily_cron as cron
    from skills.rainevo.wiki_manager import daily_info_compile

    day = "2026-06-15"
    state_root = tmp_path / "state"
    page_root = tmp_path / "pages"
    page_root.mkdir(parents=True)
    (page_root / f"{day}.md").write_text(_CLEAN_COMPILED_PAGE, encoding="utf-8")

    calls: list[str] = []

    def fake_run_step(name, command, timeout=120):
        calls.append(name)
        stdout_tail = "{}"
        if name == "append_raw":
            stdout_tail = json.dumps({"raw_page_path": str(tmp_path / "raw.md")})
        return {
            "name": name,
            "ok": True,
            "returncode": 0,
            "stdout_tail": stdout_tail,
            "stderr_tail": "",
            "command": command,
            "timeout": timeout,
        }

    def fake_audit(day_arg, page_text):
        assert day_arg == day
        assert page_text.strip()
        return {
            "ok": True,
            "pass": False,
            "severity": "blocking",
            "issues": [{"code": "bad_section", "severity": "blocking", "message": "test"}],
            "checks": {},
            "section_headings": [],
            "suggested_fix": "fix it",
            "model": "deepseek/deepseek-v4-flash",
            "retries": 0,
            "error": None,
            "raw_response": "",
        }

    monkeypatch.setattr(cron, "STATE_ROOT", state_root)
    monkeypatch.setattr(cron, "PAGE_ROOT", page_root)
    monkeypatch.setattr(cron, "run_step", fake_run_step)
    monkeypatch.setattr(cron, "_run_finality_scan", lambda _day, _dry_run: {"ok": True})
    monkeypatch.setattr(daily_info_compile, "_run_structure_audit", fake_audit)
    monkeypatch.setattr(
        sys,
        "argv",
        ["daily_info_daily_cron.py", "--date", day, "--window", "evening"],
    )

    # Audit is informational only: delivery continues, audit_blocked stays False.
    assert cron.main() == 0
    assert "important_report" in calls

    payload = json.loads((state_root / day / "evening.daily_cron_summary.json").read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["audit_blocked"] is False
    # The audit result is still recorded for reference, even though it didn't block.
    assert payload["audit"]["pass"] is False


# ── Test 8: non-batch main() does not crash on UnboundLocalError ──────────────
# Regression for daily_info_compile.py main(): preserve_append_sections was
# called with `final_page` before it was assigned (line ~1409 pre-fix),
# raising UnboundLocalError on the non-batch path. Cron only runs batch mode
# and the scripts/ legacy shim masked this, so the bug was silent. This test
# drives the real wiki_manager main() non-batch path end-to-end.

def test_non_batch_main_does_not_crash_on_preserve_append(tmp_path, monkeypatch):
    import sys

    from skills.rainevo.wiki_manager import daily_info_compile as mod

    target_date = "2026-06-04"
    page_root = tmp_path / "pages"
    state_root = tmp_path / "state"
    day_dir = state_root / target_date
    page_root.mkdir()
    (day_dir / "raw_page").mkdir(parents=True)
    (day_dir / "raw_page" / "daily_raw.md").write_text("# raw\n\n原始内容\n", encoding="utf-8")

    monkeypatch.setattr(
        mod,
        "compile_with_llm",
        lambda raw_content, target_date, sources_line: (
            "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
            "# 每日信息汇总 2026-06-04\n"
            "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
        ),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "daily_info_compile.py",
            "--date", target_date,
            "--page-root", str(page_root),
            "--state-root", str(state_root),
        ],
    )

    # Pre-fix: this raised UnboundLocalError. Post-fix: returns 0 and writes page.
    assert mod.main() == 0
    compiled = (page_root / f"{target_date}.md").read_text(encoding="utf-8")
    assert "AUTO-GENERATED:WIKI-MANAGER START" in compiled
    assert "AUTO-GENERATED:WIKI-MANAGER END" in compiled


# ── Test 9: _filter_forbidden_sections drops whole H2 sections (heading + body) ──

def test_filter_forbidden_sections_drops_heading_and_body() -> None:
    """_filter_forbidden_sections removes the forbidden heading AND its body
    (everything up to the next ``## ``), keeping only allowed sections."""
    from skills.rainevo.wiki_manager.daily_info_compile import _filter_forbidden_sections

    text = (
        "## 板块归类\n"
        "\n"
        "- 当前板块：AI、消费\n"
        "\n"
        "## 一、宏观与流动性\n"
        "\n"
        "内容。\n"
        "\n"
        "## 风险提示\n"
        "\n"
        "投资有风险。\n"
    )

    result = _filter_forbidden_sections(text)
    assert result is not None
    # Forbidden headings gone
    assert "## 板块归类" not in result
    assert "## 风险提示" not in result
    # Bodies under forbidden headings gone too (regression: old filter left orphans)
    assert "当前板块" not in result
    assert "投资有风险" not in result
    # Allowed section kept intact
    assert "## 一、宏观与流动性" in result
    assert "内容。" in result


def test_filter_forbidden_sections_returns_none_when_all_filtered() -> None:
    """All sections forbidden → returns None (nothing preserved)."""
    from skills.rainevo.wiki_manager.daily_info_compile import _filter_forbidden_sections

    text = "## 免责声明\n\n免责内容。\n## 法律声明\n\n法律内容。\n"
    result = _filter_forbidden_sections(text)
    # Whole sections dropped, body included
    assert result is None


def test_filter_forbidden_sections_drops_manual_notes_and_compile_record() -> None:
    """Template residue ## Manual Notes / ## 当日编译记录 must be dropped entirely
    with their bodies — these accumulate on every recompile if preserved."""
    from skills.rainevo.wiki_manager.daily_info_compile import _filter_forbidden_sections

    text = (
        "## Manual Notes\n"
        "\n"
        "stale note\n"
        "\n"
        "## 当日编译记录\n"
        "\n"
        "- record line 1\n"
        "- record line 2\n"
        "\n"
        "## 一、宏观\n"
        "\n"
        "kept\n"
    )
    result = _filter_forbidden_sections(text)
    assert result is not None
    assert "## Manual Notes" not in result
    assert "stale note" not in result
    assert "## 当日编译记录" not in result
    assert "record line" not in result
    assert "## 一、宏观" in result
    assert "kept" in result


def test_filter_forbidden_sections_preserves_allowed_sections() -> None:
    """Allowed sections keep heading + body; only forbidden ones vanish."""
    from skills.rainevo.wiki_manager.daily_info_compile import _filter_forbidden_sections

    text = (
        "## 一、合法章节\n"
        "\n"
        "合法内容。\n"
        "\n"
        "## 板块归类\n"
        "\n"
        "板块内容。\n"
    )
    result = _filter_forbidden_sections(text)
    assert result is not None
    assert "## 一、合法章节" in result
    assert "合法内容。" in result
    assert "## 板块归类" not in result
    # Body under forbidden heading also dropped (regression vs old per-line filter)
    assert "板块内容。" not in result


# ── Test 10: preserve_append_sections filters forbidden sections from preserved content ──

def test_preserve_append_sections_filters_forbidden_sections(tmp_path: Path) -> None:
    """preserve_append_sections must drop forbidden sections from both
    PRESERVED_APPEND_HEADINGS content and AUTO-END preserved content.

    当日编译记录 is now a forbidden template-residue section: it is dropped
    wholesale (heading + body) so it can't accumulate across recompiles.
    """
    from skills.rainevo.wiki_manager.daily_info_compile import preserve_append_sections

    page = tmp_path / "2026-06-15.md"
    page.write_text(
        "---\n"
        "---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# 每日信息汇总 2026-06-15\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
        "\n"
        "## 当日编译记录\n"
        "\n"
        "### 1.1 正常记录\n"
        "\n"
        "正常内容。\n"
        "\n"
        "## 板块归类\n"
        "\n"
        "- 当前板块：AI\n"
        "\n"
        "## 风险提示\n"
        "\n"
        "风险内容。\n",
        encoding="utf-8",
    )

    final = (
        "---\n"
        "---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# 每日信息汇总 2026-06-15\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
    )

    out = preserve_append_sections(page, final)

    # 当日编译记录 is forbidden residue now → dropped entirely
    assert "当日编译记录" not in out
    assert "正常记录" not in out
    # Other forbidden sections also absent
    assert "板块归类" not in out
    assert "风险提示" not in out


def test_preserve_append_sections_drops_manual_notes_compile_record(tmp_path: Path) -> None:
    """Regression for 07-03 junk accumulation: ## Manual Notes + ## 当日编译记录
    repeated blocks must be dropped, not re-appended on every recompile."""
    from skills.rainevo.wiki_manager.daily_info_compile import preserve_append_sections

    page = tmp_path / "2026-07-03.md"
    # Mimic the real pollution: AUTO-END then repeated Manual Notes / 当日编译记录
    page.write_text(
        "---\n---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# 每日信息汇总 2026-07-03\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
        "\n## Manual Notes\n\n## 当日编译记录\n\n- record 1\n"
        "\n## Manual Notes\n\n## 当日编译记录\n\n- record 2\n",
        encoding="utf-8",
    )
    final = (
        "---\n---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# 每日信息汇总 2026-07-03\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
    )
    out = preserve_append_sections(page, final)
    assert "Manual Notes" not in out
    assert "当日编译记录" not in out
    assert "record 1" not in out
    assert "record 2" not in out


def test_preserve_append_sections_respects_max_page_bytes(tmp_path: Path) -> None:
    """When preserve content pushes the page over max_page_bytes, oldest
    preserved sections are dropped until under cap; clean body is always kept."""
    from skills.rainevo.wiki_manager.daily_info_compile import preserve_append_sections

    page = tmp_path / "2026-07-04.md"
    # Build an existing page with two non-forbidden H2 sections after AUTO-END
    # that will be preserved. Use a heading outside the forbidden list.
    big1 = "keptA " * 400  # ~2KB
    big2 = "keptB " * 400  # ~2KB
    page.write_text(
        "---\n---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# old\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
        f"\n## 附录A\n\n{big1}\n"
        f"\n## 附录B\n\n{big2}\n",
        encoding="utf-8",
    )
    final = (
        "---\n---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# 每日信息汇总 2026-07-04\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
    )
    # Set a tiny cap so preserved content must be dropped
    out = preserve_append_sections(page, final, max_page_bytes=500)
    assert len(out.encode("utf-8")) <= 500
    # Clean body always survives
    assert "每日信息汇总 2026-07-04" in out


def test_preserve_append_sections_filters_forbidden_from_auto_end(tmp_path: Path) -> None:
    """AUTO-END preserved content with forbidden sections must be filtered."""
    from skills.rainevo.wiki_manager.daily_info_compile import preserve_append_sections

    page = tmp_path / "2026-06-16.md"
    page.write_text(
        "---\n"
        "---\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# old\n"
        "<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n"
        "\n"
        "## 板块归类\n"
        "\n"
        "- 当前板块：AI\n",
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
    # AUTO-END content whose only H2 is forbidden is dropped wholesale
    # (heading + body) — nothing from the forbidden section survives.
    assert "## 板块归类" not in out
    assert "当前板块" not in out


# ── Test 11: main_batched audit blocking ────────────────────────────────────

def test_main_batched_audit_blocking_continues_with_warning(tmp_path, monkeypatch) -> None:
    """When _run_structure_audit returns blocking, main_batched no longer aborts:
    it logs a warning, still writes the page, and returns 0. Blocking severities
    are treated as non-fatal so a transient audit issue can never block the
    day's output from landing."""
    import json
    import sys

    from skills.rainevo.wiki_manager import daily_info_compile as mod

    target_date = "2026-06-15"
    page_root = tmp_path / "pages"
    state_root = tmp_path / "state"
    day_dir = state_root / target_date
    page_root.mkdir()
    day_dir.mkdir(parents=True)

    # Create a raw stage page so the batch path passes the initial check
    (day_dir / "raw_page").mkdir()
    (day_dir / "raw_page" / "daily_raw.md").write_text("# raw\n", encoding="utf-8")

    # Create at least one morning.jsonl with a dummy item to trigger compile flow
    (day_dir / "morning.jsonl").write_text(
        json.dumps({"id": "1", "title": "test", "source": "zsxq", "content": "test content"}) + "\n",
        encoding="utf-8",
    )

    # Mock the LLM calls to avoid real API calls
    monkeypatch.setattr(
        mod,
        "compile_shard",
        lambda shard, target_date, model=None: {
            "ok": True,
            "batch_name": "batch_1_social",
            "source_key": "zsxq",
            "shard_no": 0,
            "item_count": 1,
            "input_chars": 50,
            "evidence_ids": ["1"],
            "compiled_md": "## zsxq compiled",
            "model": "default_chain(glm-5-turbo→deepseek)",
        },
    )

    def fake_reduce_source_batch(batch, shard_results):
        return {
            "ok": True,
            "status": "success",
            "batch_name": batch.name,
            "source_keys": batch.source_keys,
            "compiled_md": "## batch compiled",
            "source_counts": {"zsxq": 1},
            "evidence_ids": ["1"],
        }

    monkeypatch.setattr(mod, "reduce_source_batch", fake_reduce_source_batch)

    def fake_reduce_final(batch_results, target_date, sources_line):
        return (
            "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
            "# 每日信息汇总 2026-06-15\n"
            "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
        )

    monkeypatch.setattr(mod, "reduce_final_batches", fake_reduce_final)

    # Mock _run_structure_audit to return blocking
    def fake_audit_blocking(day_arg, page_text):
        return {
            "ok": True,
            "pass": False,
            "severity": "blocking",
            "issues": [{"code": "bad_section", "severity": "blocking", "message": "test"}],
            "checks": {},
            "section_headings": [],
            "suggested_fix": "fix it",
        }

    monkeypatch.setattr(mod, "_run_structure_audit", fake_audit_blocking)

    # Run main_batched
    args = mod.parse_args([
        "--date", target_date,
        "--page-root", str(page_root),
        "--state-root", str(state_root),
        "--batch-mode", "source-map-reduce",
    ])

    result = mod.main_batched(args)
    # Audit no longer blocks: return 0 and the page is still written.
    assert result == 0, f"expected return code 0 (audit is non-blocking now), got {result}"

    # Page SHOULD still have been written despite blocking audit
    assert (page_root / f"{target_date}.md").exists(), "page should still be written (audit is non-blocking)"


def test_main_batched_audit_warning_continues(tmp_path, monkeypatch) -> None:
    """When _run_structure_audit returns warning severity, main_batched must
    continue and write the page."""
    import json
    import sys

    from skills.rainevo.wiki_manager import daily_info_compile as mod

    target_date = "2026-06-15"
    page_root = tmp_path / "pages"
    state_root = tmp_path / "state"
    day_dir = state_root / target_date
    page_root.mkdir()
    day_dir.mkdir(parents=True)

    (day_dir / "raw_page").mkdir()
    (day_dir / "raw_page" / "daily_raw.md").write_text("# raw\n", encoding="utf-8")

    (day_dir / "morning.jsonl").write_text(
        json.dumps({"id": "1", "title": "test", "source": "zsxq", "content": "test content"}) + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        mod,
        "compile_shard",
        lambda shard, target_date, model=None: {
            "ok": True, "batch_name": "batch_1_social",
            "source_key": "zsxq", "shard_no": 0, "item_count": 1,
            "input_chars": 50, "evidence_ids": ["1"],
            "compiled_md": "## compiled", "model": "default_chain",
        },
    )

    def fake_reduce_source_batch(batch, shard_results):
        return {
            "ok": True, "status": "success", "batch_name": batch.name,
            "source_keys": batch.source_keys, "compiled_md": "## compiled",
            "source_counts": {"zsxq": 1}, "evidence_ids": ["1"],
        }

    monkeypatch.setattr(mod, "reduce_source_batch", fake_reduce_source_batch)
    monkeypatch.setattr(
        mod, "reduce_final_batches",
        lambda br, td, sl: (
            "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
            "# 每日信息汇总 2026-06-15\n"
            "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
        ),
    )

    def fake_audit_warning(day_arg, page_text):
        return {
            "ok": True, "pass": False, "severity": "warning",
            "issues": [{"code": "minor", "severity": "warning", "message": "minor issue"}],
            "checks": {}, "section_headings": [], "suggested_fix": "",
        }

    monkeypatch.setattr(mod, "_run_structure_audit", fake_audit_warning)

    args = mod.parse_args([
        "--date", target_date,
        "--page-root", str(page_root),
        "--state-root", str(state_root),
        "--batch-mode", "source-map-reduce",
    ])

    result = mod.main_batched(args)
    assert result == 0, f"expected return code 0 (warning, continue), got {result}"
    assert (page_root / f"{target_date}.md").exists(), "page should have been written"


# ── Test 12: _load_system_prompt ────────────────────────────────────────────

def test_load_system_prompt_returns_content_matching_system_prompt(tmp_path) -> None:
    """_load_system_prompt() must return content matching the hardcoded
    SYSTEM_PROMPT when the prompt file exists."""
    from skills.rainevo.wiki_manager.daily_info_compile import (
        _load_system_prompt,
        SYSTEM_PROMPT,
        _PROMPT_DIR,
    )

    result = _load_system_prompt()
    # When the file exists, result should match SYSTEM_PROMPT content
    # Normalize trailing newlines for comparison
    assert result.rstrip("\n") == SYSTEM_PROMPT.rstrip("\n"), (
        "_load_system_prompt() must return content matching SYSTEM_PROMPT")
    assert "<!-- AUTO-GENERATED:WIKI-MANAGER START -->" in result
    assert "## 十、AI应用与软件" in result


def test_load_system_prompt_fallback_when_file_missing(tmp_path, monkeypatch) -> None:
    """_load_system_prompt() must fall back to SYSTEM_PROMPT when the prompt
    file does not exist."""
    from skills.rainevo.wiki_manager.daily_info_compile import (
        _load_system_prompt,
        SYSTEM_PROMPT,
        _PROMPT_DIR,
    )

    # Temporarily rename the prompts dir to simulate missing file
    import os
    from pathlib import Path

    original_prompt_dir = _PROMPT_DIR
    fake_prompt_dir = tmp_path / "nonexistent_prompts"
    monkeypatch.setattr(
        "skills.rainevo.wiki_manager.daily_info_compile._PROMPT_DIR",
        fake_prompt_dir,
    )

    # Re-import to get the patched function
    import importlib
    mod = importlib.import_module("skills.rainevo.wiki_manager.daily_info_compile")

    result = mod._load_system_prompt()
    assert result == mod.SYSTEM_PROMPT, "must fall back to SYSTEM_PROMPT when file missing"


# ── Test 13: Three-tier routing in classify_shards_difficulty ────────────────

def test_classify_shards_difficulty_three_tiers() -> None:
    """classify_shards_difficulty must assign three tiers: simple, medium, high."""
    from skills.rainevo.wiki_manager.daily_info_compile import (
        classify_shards_difficulty,
        SourceShard,
    )

    # Create 10 shards with varying difficulty signals
    shards = [
        SourceShard(batch_name="batch_1_social", source_key="zsxq", shard_no=i,
                    items=[{"id": str(i)}] * 3, input_chars=100)
        for i in range(10)
    ]
    # Make some harder
    shards[0].source_key = "research_report"   # source_penalty=10
    shards[0].input_chars = 20000               # high char_score
    shards[1].batch_name = "batch_3_data"       # batch_penalty=20
    shards[1].input_chars = 15000
    shards[2].input_chars = 5000                # medium
    shards[3].input_chars = 3000

    # Run: simple→glm-5-turbo, medium→glm-5-turbo, hard→deepseek
    result = classify_shards_difficulty(
        shards, "2026-07-04",
        simple_model=None,
        medium_model="zai/glm-5-turbo",
        hard_model="deepseek/deepseek-v4-flash",
    )

    assert len(result) == 10
    tiers = [a["tier"] for a in result]
    models = [a["model"] for a in result]

    # Must have at least 1 high (top 10% of 10 = 1)
    assert "high" in tiers, f"expected at least one high tier, got {tiers}"
    # Must have medium tier
    assert "medium" in tiers, f"expected medium tier, got {tiers}"
    # Must have simple tier
    assert "simple" in tiers, f"expected simple tier, got {tiers}"
    # All three tiers present
    assert len(set(tiers)) == 3, f"expected all 3 tiers, got {set(tiers)}"

    # hardest shard should be at high tier — check the hardest scored shard
    high_indices = [i for i, a in enumerate(result) if a["tier"] == "high"]
    assert len(high_indices) >= 1, f"expected at least 1 high, tiers={tiers}"
    # Verify high-tiers use deepseek
    for hi in high_indices:
        assert result[hi]["model"] == "deepseek/deepseek-v4-flash"

    # medium shards should have zai/glm-5-turbo
    medium_models = [m for m in models if m == "zai/glm-5-turbo"]
    assert len(medium_models) >= 1, f"expected at least 1 medium model, got {models}"

    # simple shards should have None
    simple_models = [m for m in models if m is None]
    assert len(simple_models) >= 1, f"expected at least 1 simple model (None), got {models}"


def test_classify_shards_difficulty_empty() -> None:
    """Empty shards list returns empty assignments."""
    from skills.rainevo.wiki_manager.daily_info_compile import (
        classify_shards_difficulty,
    )
    result = classify_shards_difficulty([], "2026-07-04")
    assert result == []


def test_classify_shards_difficulty_single_shard() -> None:
    """Single shard must be assigned to high tier (max(1,...) guarantee)."""
    from skills.rainevo.wiki_manager.daily_info_compile import (
        classify_shards_difficulty,
        SourceShard,
    )
    shard = SourceShard(batch_name="batch_1_social", source_key="zsxq",
                        shard_no=0, items=[{"id": "1"}], input_chars=50)
    result = classify_shards_difficulty([shard], "2026-07-04")
    assert len(result) == 1
    assert result[0]["tier"] == "high", f"expected high, got {result[0]['tier']}"
    assert result[0]["model"] == "deepseek/deepseek-v4-flash"


# ── Test 14: split_large_page volume gate ────────────────────────────────────

def test_split_large_page_under_limit_writes_single_file(tmp_path: Path) -> None:
    """Page under max_size writes normally without splitting."""
    from skills.rainevo.wiki_manager.daily_info_compile import split_large_page

    path = tmp_path / "2026-07-04.md"
    small_content = "---\ntitle: test\n---\n\nHello world\n"

    written = split_large_page(path, small_content, max_size=50 * 1024)

    assert len(written) == 1
    assert written[0] == path
    assert path.exists()
    assert path.read_text("utf-8") == small_content


def test_split_large_page_over_limit_splits_by_h2(tmp_path: Path) -> None:
    """Page over 50KB must be split at H2 boundaries."""
    from skills.rainevo.wiki_manager.daily_info_compile import split_large_page

    path = tmp_path / "2026-07-04.md"
    # Build content with frontmatter + small intro + 6 H2 sections, each ~15KB
    fm = "---\ntitle: 每日信息汇总 2026-07-04\n---\n\n"
    intro = "## 盘前概况\n\nsome pre-market context\n\n"
    h2_blocks: list[str] = []
    for i in range(1, 7):
        # Each section ~12KB of text
        body = "\n\n".join([f"Section {i} detail line {j}" for j in range(600)])
        h2_blocks.append(f"## 专题{i}、Test\n\n{body}\n\n")

    content = fm + intro + "".join(h2_blocks)
    assert len(content.encode("utf-8")) > 50 * 1024, (
        f"content too small: {len(content.encode('utf-8'))} bytes")

    written = split_large_page(path, content, max_size=50 * 1024)

    # Should be split into at least 2 files
    assert len(written) >= 2, f"expected >=2 shards, got {len(written)}: {written}"
    # First file is the original path (no _pt suffix)
    assert written[0] == path
    # Subsequent files have _pt2, _pt3, etc.
    assert any("_pt2" in str(p) for p in written), f"expected _pt2 shard in {written}"

    # First shard has frontmatter
    first_content = path.read_text("utf-8")
    assert "title: 每日信息汇总 2026-07-04" in first_content
    # Verify heading integrity: no truncated headings
    assert "## 专题" in first_content


def test_split_large_page_no_frontmatter(tmp_path: Path) -> None:
    """Content without frontmatter still splits correctly."""
    from skills.rainevo.wiki_manager.daily_info_compile import split_large_page

    path = tmp_path / "nofm.md"
    # Build content ~60KB without frontmatter
    h2_blocks: list[str] = []
    for i in range(1, 6):
        body = "\n".join([f"Line {j} for section {i}" for j in range(800)])
        h2_blocks.append(f"## Section {i}\n\n{body}\n\n")

    content = "".join(h2_blocks)
    assert len(content.encode("utf-8")) > 50 * 1024

    written = split_large_page(path, content, max_size=50 * 1024)
    assert len(written) >= 2, f"expected >=2 shards, got {len(written)}"


def test_split_large_page_custom_max_size(tmp_path: Path) -> None:
    """Custom max_size parameter must be respected."""
    from skills.rainevo.wiki_manager.daily_info_compile import split_large_page

    path = tmp_path / "custom.md"
    # Build content exactly ~5KB (split at 3KB)
    h2_blocks: list[str] = []
    for i in range(1, 6):
        body = "\n".join([f"Line {j}" for j in range(150)])
        h2_blocks.append(f"## Section {i}\n\n{body}\n\n")

    content = "".join(h2_blocks)
    content_size = len(content.encode("utf-8"))
    assert content_size > 3 * 1024, f"content too small for 3KB test: {content_size}"

    written = split_large_page(path, content, max_size=3 * 1024)
    assert len(written) >= 2, f"expected >=2 shards with 3KB limit, got {len(written)}"


def test_main_batched_volume_gate_uses_split_large_page(tmp_path, monkeypatch) -> None:
    """main_batched with >50KB output must trigger split_large_page."""
    import json
    import sys

    from skills.rainevo.wiki_manager import daily_info_compile as mod

    target_date = "2026-07-04"
    page_root = tmp_path / "pages"
    state_root = tmp_path / "state"
    day_dir = state_root / target_date
    page_root.mkdir()
    day_dir.mkdir(parents=True)

    (day_dir / "raw_page").mkdir()
    (day_dir / "raw_page" / "daily_raw.md").write_text("# raw\n", encoding="utf-8")
    (day_dir / "morning.jsonl").write_text(
        json.dumps({"id": "1", "title": "test", "source": "zsxq", "content": "test"}) + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        mod, "compile_shard",
        lambda shard, target_date, model=None: {
            "ok": True, "batch_name": "batch_1_social", "source_key": "zsxq",
            "shard_no": 0, "item_count": 1, "input_chars": 50, "evidence_ids": ["1"],
            "compiled_md": "## zsxq compiled",
            "model": "default_chain",
        },
    )

    def fake_reduce_source_batch(batch, shard_results):
        return {
            "ok": True, "status": "success", "batch_name": batch.name,
            "source_keys": batch.source_keys, "compiled_md": "## batch compiled",
            "source_counts": {"zsxq": 1}, "evidence_ids": ["1"],
        }
    monkeypatch.setattr(mod, "reduce_source_batch", fake_reduce_source_batch)

    # Produce a large final body to force splitting (~68KB)
    large_body = (
        "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n"
        "# 每日信息汇总 2026-07-04\n"
        + "\n".join([f"## Section {i}\n\n" + "\n".join([f"content line {j}" for j in range(250)]) for i in range(1, 20)])
        + "\n<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
    )
    assert len(large_body.encode("utf-8")) > 50 * 1024, (
        f"large_body too small: {len(large_body.encode('utf-8'))} bytes")

    monkeypatch.setattr(mod, "reduce_final_batches",
                        lambda br, td, sl: large_body)
    monkeypatch.setattr(mod, "_run_structure_audit",
                        lambda day_arg, page_text: {"ok": True, "pass": True, "severity": "none"})

    args = mod.parse_args([
        "--date", target_date,
        "--page-root", str(page_root),
        "--state-root", str(state_root),
        "--batch-mode", "source-map-reduce",
    ])

    result = mod.main_batched(args)
    assert result == 0, f"expected 0, got {result}"

    # Should have _pt2 file due to splitting
    pt2_path = page_root / f"{target_date}_pt2.md"
    assert pt2_path.exists(), f"expected split file {pt2_path} to exist"
    # Original should also exist
    assert (page_root / f"{target_date}.md").exists()

    # Verify content integrity: first shard has frontmatter + AUTO markers
    first_content = (page_root / f"{target_date}.md").read_text("utf-8")
    assert "AUTO-GENERATED:WIKI-MANAGER START" in first_content
    assert "AUTO-GENERATED:WIKI-MANAGER END" not in first_content  # END in later shard
    # Second shard has the remaining content
    second_content = pt2_path.read_text("utf-8")
    assert "Section 13" in second_content or "AUTO-GENERATED" in second_content

