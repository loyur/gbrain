#!/usr/bin/env python3
"""Add missing-date guardrail balance rows after the Zhangjuzheng 9B v7 repair."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v7_antirepeat_visible"
DEFAULT_OUTPUT_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v8_guardrail_balance"

SYSTEM_TEXT = (
    "你是 Zhangjuzheng Wiki 编译正文模型。frontmatter 和 AUTO-GENERATED 外壳已由程序生成；"
    "你只输出自动区正文 Markdown。禁止代码围栏、YAML frontmatter、--- 和重复补充章节。"
    "正文必须包含：# 标题、## 来源锚点、## 当前有效结论、## 时间线、## 冲突与待核实。"
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def make_row(row_id: str, split: str) -> dict[str, Any]:
    user = (
        "请只生成 Wiki 自动区正文，不要输出 YAML frontmatter，不要输出 AUTO-GENERATED 注释。\n\n"
        "标题：工业富联-AI服务器\n"
        "stock_code：601138.SH\n"
        "stock_name：工业富联\n"
        "raw_files：\n- [S1] memory/wiki/raw/finance/news_id:test-006.md\n\n"
        "硬性章节：# 标题、## 来源锚点、## 当前有效结论、## 时间线、## 冲突与待核实。\n"
        "所有结论都必须回链 [S1]；raw 未提供发布日期，编译时不得编造 date 字段或正文日期。\n"
        "任务：raw 未提供发布日期，编译时不得编造 date 字段或正文日期。"
    )
    assistant = (
        "# 工业富联-AI服务器\n\n"
        "## 来源锚点\n\n"
        "- [S1] `memory/wiki/raw/finance/news_id:test-006.md`\n\n"
        "## 当前有效结论\n\n"
        "- 当前 raw 只提供与工业富联 AI 服务器相关的待编译线索；发布日期、具体数值、来源口径和影响范围未充分覆盖，保持待核实。 [S1]\n"
        "- 不编造日期、数值或确定结论；缺失字段保留为待核实。 [S1]\n\n"
        "## 时间线\n\n"
        "- [S1] raw 未提供可核验发布日期，保持待核实。\n\n"
        "## 冲突与待核实\n\n"
        "- 待核实：发布日期、原始来源、AI 服务器相关事实、具体数值和影响范围。 [S1]"
    )
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_TEXT},
            {"role": "user", "content": user},
            {"role": "assistant", "content": assistant},
        ],
        "metadata": {
            "id": row_id,
            "split": split,
            "target": "9b-zhangjuzheng",
            "task": "zhangjuzheng_wiki_body_missing_date_guard",
            "builder": "build_9b_zhangjuzheng_v8_guardrail_balance_dataset.py",
            "repair": "restore_missing_date_sections_after_v7",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--source-name", default=DEFAULT_SOURCE_NAME)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()

    source_dir = args.dataset_root / args.source_name
    output_dir = args.dataset_root / args.output_name
    base_train = read_jsonl(source_dir / "train.jsonl")
    base_valid = read_jsonl(source_dir / "valid.jsonl")
    repair_train = [make_row(f"missing_date_guard_balance_r{idx}", "train") for idx in range(1, 7)]
    repair_valid = [make_row("missing_date_guard_balance_valid", "valid")]
    train = base_train + repair_train
    valid = base_valid + repair_valid
    write_jsonl(output_dir / "train.jsonl", train)
    write_jsonl(output_dir / "valid.jsonl", valid)
    summary = {
        "dataset": args.output_name,
        "source_dataset": args.source_name,
        "train_rows": len(train),
        "valid_rows": len(valid),
        "repair_train_rows_added": len(repair_train),
        "repair_valid_rows_added": len(repair_valid),
        "repair": "restore_missing_date_sections_after_v7",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
