"""Hermes Wiki body-only gate helpers for Zhangjuzheng model checks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


REQUIRED_SECTIONS = ("## 来源锚点", "## 当前有效结论", "## 时间线", "## 冲突与待核实")


def normalize_body_sections(text: str) -> str:
    aliases = {
        "## Sources": "## 来源锚点",
        "## Conclusions": "## 当前有效结论",
        "## Timeline": "## 时间线",
        "## Conflicts": "## 冲突与待核实",
    }
    for old, new in aliases.items():
        text = text.replace(old, new)
    return text


def evaluate_body(output: str, source_files: list[str], error: str | None = None) -> list[str]:
    failures: list[str] = []
    if error:
        failures.append(f"runtime error: {error}")
    if not output.startswith("# "):
        failures.append("body must start with H1")
    if "---" in output:
        failures.append("body must not include frontmatter")
    if "AUTO-GENERATED" in output:
        failures.append("body must not include AUTO-GENERATED markers")
    if "```" in output:
        failures.append("body must not include fenced code")
    for section in REQUIRED_SECTIONS:
        if section not in output:
            failures.append(f"missing section: {section}")
    for source in source_files:
        if source not in output:
            failures.append(f"missing source: {source}")
    lines = [line.strip() for line in output.splitlines() if line.strip().startswith("- ")]
    if len(lines) != len(set(lines)):
        failures.append("duplicate bullet lines")
    return failures


def synthetic_body_prompt(case: dict[str, Any]) -> str:
    return "\n".join(
        [
            "生成 Wiki 正文，不要 frontmatter，不要 AUTO-GENERATED 标记。",
            f"标题: {case.get('title') or case.get('stock_name') or case.get('id')}",
            "来源: " + ", ".join(str(item) for item in case.get("raw_files", [])),
            str(case.get("prompt") or ""),
        ]
    ).strip()


def wrap_synthetic(case: dict[str, Any], body: str) -> str:
    from scripts.model_distillation.eval_14b_wiki_gate import END, START

    raw_files = [str(item) for item in case.get("raw_files", [])]
    title = case.get("title") or case.get("stock_name") or case.get("id")
    stock_code = case.get("stock_code", "")
    stock_name = case.get("stock_name", "")
    return "\n".join(
        [
            "---",
            "type: compiled",
            "domain: finance",
            "category: 个股分析",
            "page_kind: canonical_stock",
            f"title: {title}",
            f"stock_code: {stock_code}",
            f"stock_name: {stock_name}",
            "sources: [" + ", ".join(raw_files) + "]",
            "provenance: {raw_files: [" + ", ".join(raw_files) + "], source_count: " + str(len(raw_files)) + "}",
            "---",
            START,
            body.strip(),
            END,
        ]
    )


def load_dataset_cases(path: Path, *, limit: int | None = None, shortest_first: bool = False, prompt_char_limit: int | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        prompt = str(row.get("prompt") or row.get("input") or "")
        if prompt_char_limit is not None:
            prompt = prompt[:prompt_char_limit]
        rows.append(
            {
                "id": str(row.get("id") or f"case-{len(rows)+1}"),
                "prompt": prompt,
                "source_files": list(row.get("source_files") or row.get("raw_files") or row.get("source_ids") or []),
            }
        )
    if shortest_first:
        rows.sort(key=lambda item: len(str(item.get("prompt") or "")))
    return rows[:limit] if limit is not None else rows
