"""Hermes Wiki compile gate helpers for model-distillation fixtures."""

from __future__ import annotations

from typing import Any

START = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"
END = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"

GATES: list[dict[str, Any]] = [
    {
        "id": "stock_single_source",
        "title": "宁德时代-电池出货",
        "stock_code": "300750.SZ",
        "stock_name": "宁德时代",
        "raw_files": ["memory/wiki/raw/finance/news_id:test-001.md"],
        "prompt": "必须保留来源锚点。",
    },
    {
        "id": "stock_conflict_check",
        "title": "贵州茅台-价格跟踪",
        "stock_code": "600519.SH",
        "stock_name": "贵州茅台",
        "raw_files": ["memory/wiki/raw/finance/news_id:test-002.md"],
        "prompt": "必须包含冲突与待核实。",
    },
    {
        "id": "stock_timeline_check",
        "title": "比亚迪-销量更新",
        "stock_code": "002594.SZ",
        "stock_name": "比亚迪",
        "raw_files": ["memory/wiki/raw/finance/news_id:test-003.md"],
        "prompt": "必须包含时间线。",
    },
]


def _frontmatter(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("---"):
        return ""
    parts = stripped.split("---", 2)
    return parts[1] if len(parts) >= 3 else ""


def _has_field(frontmatter: str, field: str) -> bool:
    prefix = f"{field}:"
    return any(line.strip().startswith(prefix) for line in frontmatter.splitlines())


def evaluate_wiki_output(case: dict[str, Any], output: str, error: str | None = None) -> list[str]:
    failures: list[str] = []
    if error:
        failures.append(f"runtime error: {error}")

    if START not in output:
        failures.append("missing AUTO-GENERATED START marker")
    if END not in output:
        failures.append("missing AUTO-GENERATED END marker")

    frontmatter = _frontmatter(output)
    for field in ("type", "domain", "category", "page_kind", "title", "sources", "provenance"):
        if not _has_field(frontmatter, field):
            failures.append(f"missing frontmatter field: {field}")

    if case.get("stock_code") and "page_kind: canonical_stock" not in frontmatter and 'page_kind: "canonical_stock"' not in frontmatter:
        failures.append("stock case must use page_kind=canonical_stock")
    if case.get("stock_code") and str(case["stock_code"]) not in output:
        failures.append("missing stock_code")
    if case.get("stock_name") and str(case["stock_name"]) not in output:
        failures.append("missing stock_name")

    for raw_file in case.get("raw_files", []):
        if str(raw_file) not in output:
            failures.append(f"missing source anchor: {raw_file}")

    required_sections = ("## 来源锚点", "## 当前有效结论", "## 时间线", "## 冲突与待核实")
    for section in required_sections:
        if section not in output:
            failures.append(f"missing section: {section}")
    return failures
