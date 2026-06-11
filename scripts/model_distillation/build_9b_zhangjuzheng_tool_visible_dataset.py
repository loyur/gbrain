#!/usr/bin/env python3
"""Add Zhangjuzheng tool-result visible-answer repair rows to a 9B SFT set."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v5_short2600_concise_timeline"
DEFAULT_OUTPUT_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v6_tool_visible"


TOOL_PAGE = {
    "slug": "rainevo/wiki-reading-reading-websearch-ai-2026-05-07-2eea719fa92e",
    "type": "note",
    "title": "rainevo: wiki-reading-reading-websearch-哈萨比斯-谷歌AI之脑-2026-05-07",
    "updated_at": "2026-05-21T20:04:08.613Z",
}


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


def make_tool_visible_row(row_id: str, prompt: str, completion: str, split: str) -> dict[str, Any]:
    return {
        "dataset_name": DEFAULT_OUTPUT_NAME,
        "target": "9b-zhangjuzheng",
        "task": "tool_result_visible_answer",
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是 Hermes 张居正的工具结果收口模型。工具结果已经给出时，"
                    "必须输出一条可见中文摘要。禁止只输出 thinking，禁止再次调用工具，"
                    "禁止输出代码围栏或 YAML frontmatter。"
                ),
            },
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": completion},
        ],
        "metadata": {
            "id": row_id,
            "split": split,
            "builder": "build_9b_zhangjuzheng_tool_visible_dataset.py",
            "repair": "tool_result_must_have_visible_answer",
        },
    }


def repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    page_json = json.dumps([TOOL_PAGE], ensure_ascii=False, indent=2)
    train_specs = [
        (
            "tool_visible_train_list_pages_summary",
            f"工具 rainevo__list_pages 返回：\n{page_json}\n\n请用一句可见中文摘要结果。",
            "`rainevo__list_pages` 返回 1 个 note 页面，标题为“rainevo: wiki-reading-reading-websearch-哈萨比斯-谷歌AI之脑-2026-05-07”，更新时间为 2026-05-21。",
        ),
        (
            "tool_visible_train_no_thinking_after_result",
            f"已完成工具调用，结果如下：\n{page_json}\n\n不要输出 thinking，只输出最终可见摘要。",
            "已列出 1 个页面：`rainevo: wiki-reading-reading-websearch-哈萨比斯-谷歌AI之脑-2026-05-07`，最近更新于 2026-05-21。",
        ),
        (
            "tool_visible_train_empty_list",
            "工具 rainevo__list_pages 返回：\n[]\n\n请用一句话摘要结果。",
            "`rainevo__list_pages` 没有返回页面。",
        ),
        (
            "tool_visible_train_get_page_missing",
            "工具 rainevo__get_page 返回错误：page not found\n\n请用一句可见中文说明。",
            "`rainevo__get_page` 未找到目标页面，需要核对 slug 后再重试。",
        ),
        (
            "tool_visible_train_put_page_ok",
            "工具 rainevo__put_page 返回：{\"ok\": true, \"slug\": \"ai/compiled/test\"}\n\n请用一句可见中文摘要结果。",
            "`rainevo__put_page` 已写入 `ai/compiled/test`，结果为成功。",
        ),
    ]
    valid_specs = [
        (
            "tool_visible_valid_list_pages_summary",
            f"工具结果：\n{page_json}\n\n请只给最终可见摘要。",
            "工具返回 1 个页面：`rainevo: wiki-reading-reading-websearch-哈萨比斯-谷歌AI之脑-2026-05-07`，更新时间为 2026-05-21。",
        ),
        (
            "tool_visible_valid_empty_recall",
            "工具 rainevo__recall 返回：[]\n\n请用一句可见中文摘要。",
            "`rainevo__recall` 没有召回相关记录。",
        ),
    ]
    train_rows = [
        make_tool_visible_row(f"{row_id}_r{repeat}", prompt, completion, "train")
        for repeat in range(1, 7)
        for row_id, prompt, completion in train_specs
    ]
    valid_rows = [
        make_tool_visible_row(row_id, prompt, completion, "valid")
        for row_id, prompt, completion in valid_specs
    ]
    return train_rows, valid_rows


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
    repair_train, repair_valid = repair_rows()
    for row in repair_train + repair_valid:
        row["dataset_name"] = args.output_name
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    write_jsonl(output_dir / "train.jsonl", train_rows)
    write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset": args.output_name,
        "source_dataset": args.source_name,
        "train_rows": len(train_rows),
        "valid_rows": len(valid_rows),
        "repair_train_rows_added": len(repair_train),
        "repair_valid_rows_added": len(repair_valid),
        "repair": "tool_result_must_have_visible_answer",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
