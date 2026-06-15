#!/usr/bin/env python3
"""Unified quality CLI for rainevo wiki compilation pipeline.

Usage:
  python3 skills/rainevo/wiki_manager/quality.py gate --domain ai --threshold 5 --post-check --auto-heal --json
  python3 skills/rainevo/wiki_manager/quality.py check --domain ai --json
  python3 skills/rainevo/wiki_manager/quality.py heal --domain ai --dry-run
  python3 skills/rainevo/wiki_manager/quality.py compiled-audit --domain all --sample-limit 20 --json
  python3 skills/rainevo/wiki_manager/quality.py patrol --domain all --json
  python3 skills/rainevo/wiki_manager/quality.py patrol --domain finance --check sections,frontmatter,stale --json
  python3 skills/rainevo/wiki_manager/quality.py query 平安银行 --domain finance --json
"""
from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent

SUBCOMMANDS = {
    "gate": "wiki_compile_gate.py",
    "check": "wiki_consistency_check.py",
    "heal": "wiki_heal_watcher.py",
    "templates": "prompt_template_audit.py",
    "compiled-audit": "wiki_compiled_quality_audit.py",
    "patrol": "wiki_patrol.py",
    "query": "query.py",
}

SUBCOMMAND_MODULES = {
    "check": "skills.rainevo.wiki_manager.wiki_consistency_check",
    "templates": "skills.rainevo.wiki_manager.prompt_template_audit",
    "compiled-audit": "skills.rainevo.wiki_manager.wiki_compiled_quality_audit",
    "query": "skills.rainevo.wiki_manager.query",
}


@dataclass(frozen=True)
class QualityIssue:
    check: str
    level: str
    message: str
    penalty: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "level": self.level,
            "message": self.message,
            "penalty": self.penalty,
        }


@dataclass(frozen=True)
class QualityReport:
    score: int
    issues: list[QualityIssue] = field(default_factory=list)
    passed: bool = True

    @property
    def pass_fail(self) -> str:
        return "pass" if self.passed else "fail"

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "passed": self.passed,
            "pass_fail": self.pass_fail,
            "issues": [issue.to_dict() for issue in self.issues],
        }


class QualityChecker:
    """Shared lightweight quality checks for collected and compiled wiki pages."""

    def __init__(
        self,
        *,
        min_score: int = 70,
        min_body_chars: int = 20,
        min_section_chars: int = 8,
        duplicate_min_chars: int = 40,
    ) -> None:
        self.min_score = min_score
        self.min_body_chars = min_body_chars
        self.min_section_chars = min_section_chars
        self.duplicate_min_chars = duplicate_min_chars

    def check(self, frontmatter: dict[str, Any] | None, body: str | None) -> QualityReport:
        fm = frontmatter or {}
        text = body or ""
        issues: list[QualityIssue] = []
        issues.extend(self._check_empty_content(text))
        issues.extend(self._check_format(fm, text))
        issues.extend(self._check_title_match(fm, text))
        issues.extend(self._check_paragraph_completeness(text))
        issues.extend(self._check_duplicate_paragraphs(text))

        score = max(0, 100 - sum(issue.penalty for issue in issues))
        passed = score >= self.min_score and not any(issue.level == "error" for issue in issues)
        return QualityReport(score=score, issues=issues, passed=passed)

    def _check_empty_content(self, body: str) -> list[QualityIssue]:
        text = _strip_markdown_noise(body)
        if not text:
            return [QualityIssue("empty_content", "error", "body is empty", 50)]
        if len(text) < self.min_body_chars:
            return [QualityIssue("empty_content", "warning", "body is too short", 20)]
        return []

    def _check_format(self, frontmatter: dict[str, Any], body: str) -> list[QualityIssue]:
        issues: list[QualityIssue] = []
        if not isinstance(frontmatter, dict):
            issues.append(QualityIssue("format", "error", "frontmatter must be a mapping", 30))
            return issues

        if not _present(frontmatter.get("title")):
            issues.append(QualityIssue("format", "warning", "frontmatter missing title", 10))
        if not _present(frontmatter.get("type")):
            issues.append(QualityIssue("format", "warning", "frontmatter missing type", 5))
        if not _present(frontmatter.get("domain")):
            issues.append(QualityIssue("format", "warning", "frontmatter missing domain", 5))
        if "---\n" in body:
            issues.append(QualityIssue("format", "warning", "body contains frontmatter delimiter", 10))
        return issues

    def _check_title_match(self, frontmatter: dict[str, Any], body: str) -> list[QualityIssue]:
        title = str(frontmatter.get("title") or "").strip()
        h1 = _first_h1(body)
        if not h1:
            return [QualityIssue("title_match", "warning", "body missing H1 title", 10)]
        if not title:
            return []

        norm_title = _normalize_title(title)
        norm_h1 = _normalize_title(h1)
        if not norm_title or not norm_h1:
            return []
        if norm_title == norm_h1 or norm_title in norm_h1 or norm_h1 in norm_title:
            return []
        return [
            QualityIssue(
                "title_match",
                "warning",
                f"frontmatter title does not match H1: {title!r} != {h1!r}",
                15,
            )
        ]

    # Sections that are structural placeholders — empty is acceptable
    _EXEMPT_EMPTY_SECTIONS = {"manual notes", "manual notes section", "人工备注", "人工注释"}
    # Sections that are short structural fields (category tags, etc.) — lower threshold
    _STRUCTURAL_FIELD_SECTIONS = {"板块归类", "板块分类", "category", "板块"}

    def _check_paragraph_completeness(self, body: str) -> list[QualityIssue]:
        headings = list(_iter_heading_sections(body))
        if not headings:
            return [QualityIssue("paragraph_completeness", "warning", "body has no markdown sections", 10)]

        issues: list[QualityIssue] = []
        for heading, content in headings:
            # Exempt known placeholder sections that are expected to be empty
            if heading.strip().lower() in self._EXEMPT_EMPTY_SECTIONS:
                continue
            # Structural field sections use a lower threshold (non-empty is enough)
            threshold = 1 if heading.strip() in self._STRUCTURAL_FIELD_SECTIONS else self.min_section_chars
            normalized = _strip_markdown_noise(content)
            if len(normalized) < threshold:
                issues.append(
                    QualityIssue(
                        "paragraph_completeness",
                        "warning",
                        f"section has little or no content: {heading}",
                        8,
                    )
                )
        return issues

    def _check_duplicate_paragraphs(self, body: str) -> list[QualityIssue]:
        seen: dict[str, str] = {}
        duplicates: list[str] = []
        for paragraph in _paragraphs(body):
            normalized = _normalize_paragraph(paragraph)
            if len(normalized) < self.duplicate_min_chars:
                continue
            if normalized in seen:
                duplicates.append(paragraph[:80])
            else:
                seen[normalized] = paragraph
        if not duplicates:
            return []
        return [
            QualityIssue(
                "duplicate_paragraphs",
                "warning",
                f"duplicate paragraphs detected: {len(duplicates)}",
                min(25, 10 + len(duplicates) * 5),
            )
        ]


def check_quality(
    frontmatter: dict[str, Any] | None,
    body: str | None,
    *,
    min_score: int = 70,
) -> QualityReport:
    """Run the shared quality checker and return a structured report."""

    return QualityChecker(min_score=min_score).check(frontmatter, body)


def quality_report_dict(
    frontmatter: dict[str, Any] | None,
    body: str | None,
    *,
    min_score: int = 70,
) -> dict[str, Any]:
    """Compatibility helper for callers that need plain JSON-serializable data."""

    return check_quality(frontmatter, body, min_score=min_score).to_dict()


def check_markdown_quality(markdown: str, *, min_score: int = 70) -> QualityReport:
    """Parse a markdown document and run the shared quality checker."""

    frontmatter, body = _split_markdown_frontmatter(markdown)
    return check_quality(frontmatter, body, min_score=min_score)


def markdown_quality_report_dict(markdown: str, *, min_score: int = 70) -> dict[str, Any]:
    return check_markdown_quality(markdown, min_score=min_score).to_dict()


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return True


def _first_h1(body: str) -> str:
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            return stripped[2:].strip()
    return ""


def _normalize_title(value: str) -> str:
    text = value.lower().strip()
    text = re.sub(r"[《》「」『』【】\[\]()（）\"'`]", "", text)
    return re.sub(r"\s+", "", text)


def _strip_markdown_noise(value: str) -> str:
    lines = []
    for line in value.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped in {"素材不足", "（待人工整理）", "（无）"}:
            continue
        lines.append(stripped)
    return "\n".join(lines).strip()


def _iter_heading_sections(body: str) -> list[tuple[str, str]]:
    """Parse markdown headings hierarchically.

    A parent section (e.g. ## Key Info) includes all lines up to the next
    heading of the *same or higher* level.  Sub-headings (###) and their
    content are folded into the parent so that a parent with only sub-sections
    is not treated as empty.
    """
    # First pass: collect all headings with their level and text
    raw_sections: list[tuple[int, str, list[str]]] = []
    current: tuple[int, str, list[str]] | None = None
    for line in body.splitlines():
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            if current is not None:
                raw_sections.append(current)
            level = len(heading.group(1))
            if level == 1:
                current = None
                continue
            current = (level, heading.group(2).strip(), [])
            continue
        if current is not None:
            current[2].append(line)
    if current is not None:
        raw_sections.append(current)

    # Second pass: fold child sections into parents
    result: list[tuple[str, list[str]]] = []
    for level, title, lines in raw_sections:
        # Check if this section's content is empty but it has child headings
        # We need to look ahead in raw_sections for children
        content_lines = list(lines)
        # Find children: consecutive sections with level > current level
        idx = raw_sections.index((level, title, lines))
        child_start = idx + 1
        while child_start < len(raw_sections):
            child_level, child_title, child_lines = raw_sections[child_start]
            if child_level > level:
                # Add child heading line and its content
                child_hash = "#" * child_level
                content_lines.append(f"{child_hash} {child_title}")
                content_lines.extend(child_lines)
                child_start += 1
            else:
                break
        result.append((title, content_lines))

    return [(heading, "\n".join(content)) for heading, content in result]


def _paragraphs(body: str) -> list[str]:
    return [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", body)
        if paragraph.strip() and not paragraph.lstrip().startswith("#")
    ]


def _normalize_paragraph(value: str) -> str:
    text = re.sub(r"\s+", " ", value.strip().lower())
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text)


def _split_markdown_frontmatter(markdown: str) -> tuple[dict[str, Any], str]:
    if not markdown.startswith("---\n"):
        return {}, markdown
    lines = markdown.splitlines(keepends=True)
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            frontmatter_text = "".join(lines[1:idx])
            body = "".join(lines[idx + 1 :])
            return _parse_frontmatter(frontmatter_text), body
    return {}, markdown


def _parse_frontmatter(text: str) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    current_key: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") and current_key:
            parsed.setdefault(current_key, [])
            if isinstance(parsed[current_key], list):
                parsed[current_key].append(line[4:].strip().strip('"').strip("'"))
            continue
        if line.startswith("  "):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        current_key = key.strip()
        value = value.strip()
        if not value:
            parsed[current_key] = []
        elif value == "[]":
            parsed[current_key] = []
        else:
            parsed[current_key] = value.strip('"').strip("'")
    return parsed


def build_subcommand_args(subcommand: str, args: list[str]) -> list[str]:
    module = SUBCOMMAND_MODULES.get(subcommand)
    if module:
        return [sys.executable, "-m", module, *args]

    script = SCRIPTS_DIR / SUBCOMMANDS[subcommand]
    if script.exists():
        return [sys.executable, str(script), *args]

    raise FileNotFoundError(f"quality subcommand '{subcommand}' target is missing: {script}")


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in SUBCOMMANDS:
        print(f"usage: quality.py <{'|'.join(SUBCOMMANDS)}> [...]", file=sys.stderr)
        sys.exit(1)

    subcommand = sys.argv[1]
    try:
        args = build_subcommand_args(subcommand, sys.argv[2:])
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    sys.exit(subprocess.call(args))


if __name__ == "__main__":
    main()
