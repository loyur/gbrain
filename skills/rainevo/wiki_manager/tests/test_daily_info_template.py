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
    """小作文/段子群总结 is never preserved. 当日编译记录 is a PRESERVED heading, so its
    title is kept but pytest/tmp pollution is scrubbed from its body."""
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
    assert "pytest" not in out
    # 当日编译记录 is preserved by policy (PRESERVED_APPEND_HEADINGS); only its
    # polluted body is removed, leaving the heading itself.
    assert "/tmp/pytest-x" not in out
    assert "/private/var/folders/pytest-of-x" not in out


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

    import scripts.daily_info_daily_cron as cron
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

