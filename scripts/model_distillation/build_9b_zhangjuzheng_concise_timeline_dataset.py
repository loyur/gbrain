#!/usr/bin/env python3
"""Derive a concise-timeline Zhangjuzheng SFT dataset from an existing SFT set."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v3_short2200_masked"
DEFAULT_OUTPUT_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v4_short2200_concise_timeline"
REQUIRED_CONFLICT_HEADING = "## 冲突与待核实"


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


def section_bounds(body: str, heading: str) -> tuple[int, int] | None:
    start = body.find(heading)
    if start < 0:
        return None
    next_match = re.search(r"^##\s+", body[start + len(heading) :], flags=re.MULTILINE)
    end = len(body) if next_match is None else start + len(heading) + next_match.start()
    return start, end


def cap_timeline(body: str, *, max_bullets: int) -> tuple[str, bool]:
    bounds = section_bounds(body, "## 时间线")
    if bounds is None:
        return body, False
    start, end = bounds
    section = body[start:end]
    lines = section.splitlines()
    kept: list[str] = []
    bullet_count = 0
    changed = False
    for line in lines:
        if line.lstrip().startswith("- "):
            bullet_count += 1
            if bullet_count > max_bullets:
                changed = True
                continue
        kept.append(line)
    if changed:
        kept.append("- 其余时间线细节待新增 raw 证据或后续编译补充。 [S1]")
    return body[:start] + "\n".join(kept).rstrip() + "\n\n" + body[end:].lstrip(), changed


def ensure_conflict_section(body: str) -> tuple[str, bool]:
    if REQUIRED_CONFLICT_HEADING in body:
        return body, False
    return (
        body.rstrip()
        + "\n\n"
        + REQUIRED_CONFLICT_HEADING
        + "\n\n- raw 未覆盖或证据不足的内容保持待核实，不得补造。 [S1]\n",
        True,
    )


def transform_row(row: dict[str, Any], *, max_timeline_bullets: int, output_name: str) -> tuple[dict[str, Any], dict[str, bool]]:
    copied = json.loads(json.dumps(row, ensure_ascii=False))
    messages = copied.get("messages") or []
    if len(messages) < 3:
        return copied, {"timeline_capped": False, "conflict_added": False}
    body = str(messages[2].get("content") or "")
    body, timeline_capped = cap_timeline(body, max_bullets=max_timeline_bullets)
    body, conflict_added = ensure_conflict_section(body)
    messages[2]["content"] = body
    metadata = copied.setdefault("metadata", {})
    metadata["dataset_name"] = output_name
    metadata["timeline_capped"] = timeline_capped
    metadata["conflict_added"] = conflict_added
    metadata["builder"] = "build_9b_zhangjuzheng_concise_timeline_dataset.py"
    return copied, {"timeline_capped": timeline_capped, "conflict_added": conflict_added}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--source-name", default=DEFAULT_SOURCE_NAME)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    parser.add_argument("--max-timeline-bullets", type=int, default=4)
    args = parser.parse_args()

    source_dir = args.dataset_root / args.source_name
    output_dir = args.dataset_root / args.output_name
    summary: dict[str, Any] = {
        "dataset": args.output_name,
        "source_dataset": args.source_name,
        "max_timeline_bullets": args.max_timeline_bullets,
    }
    for split in ("train", "valid"):
        rows = read_jsonl(source_dir / f"{split}.jsonl")
        transformed: list[dict[str, Any]] = []
        timeline_capped = 0
        conflict_added = 0
        for row in rows:
            new_row, flags = transform_row(row, max_timeline_bullets=args.max_timeline_bullets, output_name=args.output_name)
            transformed.append(new_row)
            timeline_capped += int(flags["timeline_capped"])
            conflict_added += int(flags["conflict_added"])
        write_jsonl(output_dir / f"{split}.jsonl", transformed)
        summary[f"{split}_rows"] = len(transformed)
        summary[f"{split}_timeline_capped"] = timeline_capped
        summary[f"{split}_conflict_added"] = conflict_added
        summary[f"{split}_path"] = str(output_dir / f"{split}.jsonl")
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
