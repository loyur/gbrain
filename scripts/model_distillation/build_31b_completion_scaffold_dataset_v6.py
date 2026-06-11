#!/usr/bin/env python3
"""Build 31B prompt-completion scaffold data after raw text continuation failures."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.build_31b_text_scaffold_dataset_v5 import DEFAULT_DATASET_ROOT, SYSTEM_PROMPT, read_jsonl, write_jsonl


DEFAULT_SOURCE_DATASET = "20260515_31b_messages_short_core_wiki_v4"
DEFAULT_OUTPUT_NAME = "20260515_31b_completion_scaffold_core_wiki_v6"


def messages_to_completion(row: dict[str, Any], *, source_dataset: str) -> dict[str, Any]:
    messages = row.get("messages") or []
    if len(messages) < 3:
        raise ValueError("expected system, user, assistant messages")
    user = str(messages[1].get("content") or "").strip()
    assistant = str(messages[2].get("content") or "").strip()
    if not user or not assistant:
        raise ValueError("empty user or assistant content")
    prompt = "\n\n".join(
        [
            "### System",
            SYSTEM_PROMPT,
            "### User",
            user,
            "### Assistant",
            "",
        ]
    )
    metadata = dict(row.get("metadata") or {})
    metadata["source_dataset"] = source_dataset
    metadata["completion_scaffold_v6"] = True
    return {"prompt": prompt, "completion": assistant, "metadata": metadata}


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    train_rows = [messages_to_completion(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "train.jsonl")]
    valid_rows = [messages_to_completion(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "valid.jsonl")]
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "completions",
        "target": "31b",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "training_mode": "prompt-completion scaffold with --mask-prompt",
        "generation_mode": "use --ignore-chat-template with the same prompt scaffold",
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B completion scaffold v6 dataset")
    parser.add_argument("--dataset-root", default=str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
