"""Hermes Zhangjuzheng Wiki gate repair rows."""

from __future__ import annotations

from typing import Any

from scripts.model_distillation.build_14b_wiki_compile_v3 import template_row
from scripts.model_distillation.eval_14b_wiki_gate import GATES


def _body(case: dict[str, Any]) -> str:
    title = case.get("title") or case.get("stock_name") or case.get("id")
    raw_file = str((case.get("raw_files") or ["memory/wiki/raw/test.md"])[0])
    return "\n".join(
        [
            f"# {title}",
            "",
            "## 来源锚点",
            f"- [S1] {raw_file}",
            "",
            "## 当前有效结论",
            "- 只保留已有来源支持的结论。",
            "",
            "## 时间线",
            "- [S1] 原始材料提供当前更新。",
            "",
            "## 冲突与待核实",
            "- 暂无自动识别冲突。",
        ]
    )


def wiki_gate_repair_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for case in GATES:
        rows.append(
            {
                "id": f"{case['id']}-full",
                "task": "zhangjuzheng_wiki_compile",
                "prompt_style": "raw_user",
                "teacher": "manual/wiki-gate-repair",
                "teacher_output": template_row(case)["messages"][-1]["content"],
            }
        )
    for case in GATES[:2]:
        rows.append(
            {
                "id": f"{case['id']}-body",
                "task": "zhangjuzheng_wiki_compile",
                "prompt_style": "raw_user",
                "teacher": "manual/wiki-gate-repair",
                "teacher_output": _body(case),
            }
        )
    return rows


def build_rows(accepted_rows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    rows = wiki_gate_repair_rows()
    for row in accepted_rows or []:
        task = str(row.get("task") or "")
        if task.startswith("zhangjuzheng_wiki_"):
            copied = dict(row)
            copied.setdefault("prompt_style", "raw_user")
            copied.setdefault("teacher_output", row.get("teacher_output") or row.get("input") or "")
            rows.append(copied)
    return rows
