from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from scripts import skill_lint


def _opts() -> SimpleNamespace:
    return SimpleNamespace(
        max_lines=500,
        max_tokens=5000,
        max_desc_len=300,
        max_code_lines=20,
        allow_127=False,
        strict=True,
    )


def _valid_auto_evolution_skill(extra: str = "") -> str:
    return f"""---
name: auto-evolution
description: Daily Hermes auto-evolution workflow. See references/ for tool-gap fallback notes.
---

# Auto Evolution

- Every research or optimization run must write one AI wiki experience record.
- For multi-round runs, keep one run-level record with per-round summaries inside it.
- All wiki, knowledge base, memory, and runtime record files are no-git records.
- Only code changes and core Markdown changes enter the outer source git path.
- Set `CODEX_REVIEW_PATHS` to allowed source files only.
- Set `CODEX_REVIEW_AUTO_COMMIT_PATHS` to the same allowed source files.
- Do not create one wiki entry per round.

{extra}
"""


def test_current_auto_evolution_skill_passes_specialized_lint() -> None:
    # The canonical auto-evolution contract lives at skills/local-imports/auto-evolution/SKILL.md.
    # The legacy stub at skills/auto-evolution-legacy/SKILL.md is no longer the contract source;
    # the previous bare-name collision (both files matching `name: auto-evolution`) was resolved
    # by renaming the legacy directory so the loader's parent-name heuristic no longer fires.
    content = Path("skills/local-imports/auto-evolution/SKILL.md").read_text(encoding="utf-8")

    result = skill_lint.lint_skill(content, "skills/local-imports/auto-evolution/SKILL.md", _opts())

    assert result.passed, [issue.dict() for issue in result.issues]


def test_auto_evolution_lint_rejects_legacy_review_gate_invocation() -> None:
    content = _valid_auto_evolution_skill("Run `scripts/codex_review_gate.sh --uncommitted` after patching.")

    result = skill_lint.lint_skill(content, "skills/local-imports/auto-evolution/SKILL.md", _opts())

    assert not result.passed
    assert any(issue.code == "AUTO_EVOLUTION_LEGACY_GATE" for issue in result.issues)


def test_auto_evolution_lint_rejects_wiki_path_in_gate_env() -> None:
    content = _valid_auto_evolution_skill(
        "`CODEX_REVIEW_AUTO_COMMIT_PATHS=skills/rainevo/memory/MacClaw/ai/compiled/自动进化/index.md`"
    )

    result = skill_lint.lint_skill(content, "skills/local-imports/auto-evolution/SKILL.md", _opts())

    assert not result.passed
    assert any(issue.code == "AUTO_EVOLUTION_WIKI_IN_GATE_PATHS" for issue in result.issues)


def test_auto_evolution_lint_rejects_per_round_wiki_entries() -> None:
    content = _valid_auto_evolution_skill("Create one wiki entry per round so each commit has evidence.")

    result = skill_lint.lint_skill(content, "skills/local-imports/auto-evolution/SKILL.md", _opts())

    assert not result.passed
    assert any(issue.code == "AUTO_EVOLUTION_PER_ROUND_WIKI" for issue in result.issues)


def test_auto_evolution_lint_allows_negated_anti_patterns() -> None:
    content = _valid_auto_evolution_skill(
        "\n".join(
            [
                "Do not run `scripts/opencode_review_gate.sh` directly.",
                "Do not create a wiki evidence commit.",
                "Use no per-round wiki entries.",
            ]
        )
    )

    result = skill_lint.lint_skill(content, "skills/local-imports/auto-evolution/SKILL.md", _opts())

    assert result.passed, [issue.dict() for issue in result.issues]
