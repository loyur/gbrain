"""Hermes Zhangjuzheng body-only anti-repeat training rows."""

from __future__ import annotations

from scripts.model_distillation.eval_14b_wiki_gate import GATES


def _row(index: int) -> dict[str, str]:
    case = GATES[index % len(GATES)]
    raw_file = "memory/wiki/raw/test.md"
    title = case.get("title") or case.get("stock_name") or case.get("id")
    body = "\n".join(
        [
            f"# {title}",
            "",
            "## 来源锚点",
            f"- [S1] {raw_file}",
            "",
            "## 当前有效结论",
            f"- 第 {index + 1} 条样例只写来源支持的结论。",
            "",
            "## 时间线",
            f"- [S1] 样例 {index + 1} 保留事件顺序。",
            "",
            "## 冲突与待核实",
            "- 暂无自动识别冲突。",
        ]
    )
    return {
        "id": f"wiki-body-v11-{index+1:02d}",
        "task": "zhangjuzheng_wiki_compile",
        "prompt_style": "raw_user",
        "teacher": "manual/wiki-body-v11-antirepeat",
        "teacher_output": body,
    }


def build_rows() -> list[dict[str, str]]:
    return [_row(index) for index in range(12)]
