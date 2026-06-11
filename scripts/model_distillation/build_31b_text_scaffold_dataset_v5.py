#!/usr/bin/env python3
"""Build 31B raw text scaffold data after chat-template prompt replay failures."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Iterable


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_DATASET = "20260515_31b_messages_short_core_wiki_v4"
DEFAULT_OUTPUT_NAME = "20260515_31b_text_scaffold_core_wiki_v5"
SYSTEM_PROMPT = (
    "You are an Hermes main-session assistant. Final answer only. Follow the requested task boundary, "
    "preserve evidence, and do not invent commands, files, logs, metrics, model names, or accuracy."
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count


def messages_to_text(row: dict[str, Any], *, source_dataset: str) -> dict[str, Any]:
    messages = row.get("messages") or []
    if len(messages) < 3:
        raise ValueError("expected system, user, assistant messages")
    user = str(messages[1].get("content") or "").strip()
    assistant = str(messages[2].get("content") or "").strip()
    if not user or not assistant:
        raise ValueError("empty user or assistant content")
    text = "\n\n".join(
        [
            "### System",
            SYSTEM_PROMPT,
            "### User",
            user,
            "### Assistant",
            assistant,
        ]
    )
    metadata = dict(row.get("metadata") or {})
    metadata["source_dataset"] = source_dataset
    metadata["text_scaffold_v5"] = True
    return {"text": text, "metadata": metadata}


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    train_rows = [messages_to_text(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "train.jsonl")]
    valid_rows = [messages_to_text(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "valid.jsonl")]
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "text",
        "target": "31b",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "generation_mode": "use --ignore-chat-template with the same ### System/User/Assistant scaffold",
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B text scaffold v5 dataset")
    parser.add_argument("--dataset-root", default=str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
