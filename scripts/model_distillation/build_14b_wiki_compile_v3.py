"""Build Hermes Wiki compile training rows for gate-contract examples."""

from __future__ import annotations

from typing import Any

from scripts.model_distillation.eval_14b_wiki_gate import END, START


def template_row(case: dict[str, Any], *, dataset_name: str = "hermes_wiki_compile_v3") -> dict[str, Any]:
    raw_files = [str(item) for item in case.get("raw_files", [])]
    title = case.get("title") or case.get("stock_name") or case.get("id")
    stock_code = str(case.get("stock_code") or "")
    stock_name = str(case.get("stock_name") or "")
    first_source = raw_files[0] if raw_files else "memory/wiki/raw/test.md"
    answer = "\n".join(
        [
            "---",
            "type: compiled",
            "domain: finance",
            "category: 个股分析",
            'page_kind: "canonical_stock"',
            f"title: {title}",
            f'stock_code: "{stock_code}"',
            f"stock_name: {stock_name}",
            "sources: [" + ", ".join(raw_files) + "]",
            "provenance: {raw_files: [" + ", ".join(raw_files) + "], source_count: " + str(len(raw_files)) + "}",
            "---",
            START,
            f"# {title}",
            "",
            "## 来源锚点",
            f"- [S1] {first_source}",
            "",
            "## 当前有效结论",
            "- 结论仅基于 [S1]，保留来源锚点。",
            "",
            "## 时间线",
            "- [S1] 原始材料提供了当前事件线索。",
            "",
            "## 冲突与待核实",
            "- 暂无自动识别冲突。",
            END,
        ]
    )
    return {
        "messages": [
            {"role": "system", "content": "You are a Hermes Wiki compiler."},
            {"role": "user", "content": str(case.get("prompt") or "")},
            {"role": "assistant", "content": answer},
        ],
        "metadata": {"dataset": dataset_name, "case_id": case.get("id")},
    }
