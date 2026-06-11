#!/usr/bin/env python3
"""Prepare SFT train/validation JSONL from accepted teacher rows."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


DEFAULT_EXCLUDED_TASKS = {"crawler_preprocess"}
DEFAULT_DISTILL_ROOT = "/Users/loyuruan/.hermes/models_tuning/distill"
DEFAULT_DATASET_ROOT = "/Users/loyuruan/.hermes/models_tuning/datasets/sft"
TARGET_TASKS = {
    "31b": {
        "include": {"main_session_adaptation", "main_session_qa", "main_tool_calling_discipline"},
        "exclude": set(),
        "format": "text",
        "system": (
            "You are an Hermes Wolong main-session assistant. Focus on clarification, recall briefs, "
            "role routing, delegation boundaries, review gates, commit closure, and context discipline. "
            "Preserve evidence and avoid baking volatile facts into weights. Do not output hidden reasoning. "
            "For tool-argument questions, output only valid final arguments or concise rules: omit unused "
            "optional fields, never use null placeholders, keep arrays as arrays, and never wrap tool "
            "arguments in Markdown."
        ),
    },
    "27b-main": {
        "include": {"main_session_adaptation", "main_session_qa", "main_tool_calling_discipline"},
        "exclude": set(),
        "format": "messages",
        "system": (
            "You are an Hermes Wolong main-session assistant. Focus on clarification, recall briefs, "
            "role routing, delegation boundaries, review gates, commit closure, and context discipline. "
            "Preserve evidence and avoid baking volatile facts into weights. Do not output hidden reasoning. "
            "Never claim you are executing, checking, restarting, repairing, or committing work yourself. "
            "For tool-argument questions, output only valid final arguments or concise rules: omit unused "
            "optional fields, never use null placeholders, keep arrays as arrays, and never wrap tool "
            "arguments in Markdown. This target is retained for historical replay only; new 27B runs should "
            "use 27b-zhangjuzheng unless main-session training is explicitly reopened."
        ),
    },
    "9b-main": {
        "include": {"main_session_adaptation", "main_session_qa", "main_tool_calling_discipline"},
        "exclude": set(),
        "format": "messages",
        "system": (
            "You are an Hermes Wolong main-session assistant. Focus on clarification, recall briefs, "
            "role routing, delegation boundaries, review gates, commit closure, and context discipline. "
            "Preserve evidence and avoid baking volatile facts into weights. Do not output hidden reasoning. "
            "Never claim you are executing, checking, restarting, repairing, or committing work yourself. "
            "Never output visible thinking labels such as Thinking Process, Analysis, 思考过程, or reasoning notes. "
            "When execution is needed, say that the next step is to form a Brief and request the proper role; "
            "do not say the task has already been dispatched, assigned, queued, or sent to an execution group. "
            "Do not invent generic operators such as 运维组 or 执行组. Use known Hermes roles such as 项羽 only "
            "as a routing recommendation, not as an imperative command. Do not tell a role to immediately restart; "
            "state evidence requirements, impact confirmation, and review/summary boundaries instead. "
            "For tool-argument questions, output only valid final arguments or concise rules: omit unused "
            "optional fields, never use null placeholders, keep arrays as arrays, and never wrap tool "
            "arguments in Markdown. This target is for the 9B Wolong/main-session local training track."
        ),
    },
    "27b-zhangjuzheng": {
        "include": {"zhangjuzheng_wiki_compile", "zhangjuzheng_wiki_health"},
        "exclude": set(),
        "format": "messages",
        "system": (
            "You are the Hermes Zhangjuzheng Wiki manager. Convert raw knowledge into source-preserving "
            "compiled Wiki body drafts, check Wiki health, mark uncertainty, and keep deterministic wrappers "
            "outside the model output."
        ),
    },
    "8b": {
        "include": {"crawler_preprocess"},
        "exclude": set(),
        "format": "messages",
        "system": (
            "You are the Hermes crawler preprocessing model. Return strict JSON only with keys: "
            "category, summary, stock_codes, keywords, relevance, sentiment. Do not include Markdown, "
            "code fences, explanations, or trading advice."
        ),
    },
}
HTML_TAG_RE = re.compile(r"</?(?:h[1-6]|code|pre|script|style|div|span|p)\b", re.IGNORECASE)
CRAWLER_REQUIRED_KEYS = ("category", "summary", "stock_codes", "keywords", "relevance", "sentiment")
RELEVANCE_MAP = {
    "very_high": 5,
    "high": 5,
    "高度相关": 5,
    "中高": 4,
    "medium_high": 4,
    "medium": 3,
    "中等": 3,
    "neutral": 3,
    "low": 2,
    "低": 2,
    "very_low": 1,
    "none": 1,
    "irrelevant": 1,
}


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                yield row


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def truncate_text(value: str, max_chars: int) -> tuple[str, bool]:
    if max_chars <= 0 or len(value) <= max_chars:
        return value, False
    return value[:max_chars].rstrip() + "\n[TRUNCATED_FOR_TRAINING]", True


def unique_strings(items: Any, *, max_items: int = 0) -> list[str]:
    if not isinstance(items, list):
        items = [] if items in (None, "") else [items]
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        value = str(item).strip()
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
        if max_items > 0 and len(result) >= max_items:
            break
    return result


def strip_json_code_fence(value: str) -> str:
    text = value.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.IGNORECASE | re.DOTALL)
    if fence:
        return fence.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return text[start : end + 1].strip()
    return text


def normalize_relevance(value: Any) -> int:
    if isinstance(value, (int, float)):
        return max(1, min(5, int(round(value))))
    raw = str(value or "").strip()
    if raw.isdigit():
        return max(1, min(5, int(raw)))
    lowered = raw.lower().replace("-", "_").replace(" ", "_")
    return RELEVANCE_MAP.get(lowered, RELEVANCE_MAP.get(raw, 3))


def normalize_crawler_output(output: str) -> str | None:
    try:
        payload = json.loads(strip_json_code_fence(output))
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None

    normalized = {
        "category": str(payload.get("category") or "其他").strip() or "其他",
        "summary": str(payload.get("summary") or "").strip(),
        "stock_codes": unique_strings(payload.get("stock_codes"), max_items=8),
        "keywords": unique_strings(payload.get("keywords"), max_items=12),
        "relevance": normalize_relevance(payload.get("relevance")),
        "sentiment": str(payload.get("sentiment") or "neutral").strip() or "neutral",
    }
    if not normalized["summary"]:
        return None
    return json.dumps(normalized, ensure_ascii=False, sort_keys=True)


def build_user_content(row: dict[str, Any]) -> str:
    if str(row.get("prompt_style") or "").strip() == "raw_user":
        return str(row.get("input") or "").strip()
    source_ids = row.get("source_ids") or []
    if not isinstance(source_ids, list):
        source_ids = [source_ids]
    sources = ", ".join(str(item) for item in source_ids if str(item).strip()) or "none"
    return "\n\n".join(
        [
            f"Task: {row.get('task') or 'unknown'}",
            f"Instruction:\n{str(row.get('instruction') or '').strip()}",
            f"Input:\n{str(row.get('input') or '').strip()}",
            f"Source IDs: {sources}",
        ]
    )


def to_sft_row(
    row: dict[str, Any],
    *,
    target: str,
    dataset_format: str,
    system_prompt: str,
    max_input_chars: int = 0,
    max_output_chars: int = 0,
    long_input_policy: str = "truncate",
    long_output_policy: str = "truncate",
    reject_html_output: bool = False,
) -> dict[str, Any] | None:
    raw_output = str(row.get("teacher_output") or "").strip()
    task_id = str(row.get("id") or "").strip()
    task = str(row.get("task") or "").strip()
    if not task_id or not task or not raw_output:
        return None

    output_normalized = False
    output = raw_output
    if target == "8b" or task == "crawler_preprocess":
        normalized = normalize_crawler_output(raw_output)
        if normalized is None:
            return None
        output = normalized
        output_normalized = True
    if reject_html_output and HTML_TAG_RE.search(output):
        return None
    if max_output_chars > 0 and len(output) > max_output_chars and long_output_policy == "skip":
        return None
    output, output_truncated = truncate_text(output, max_output_chars)

    user_content_raw = build_user_content(row)
    if max_input_chars > 0 and len(user_content_raw) > max_input_chars and long_input_policy == "skip":
        return None
    user_content, input_truncated = truncate_text(user_content_raw, max_input_chars)
    prompt = "\n\n".join(
        [
            "### System",
            system_prompt,
            "### User",
            user_content,
            "### Assistant",
        ]
    )
    metadata = {
        "id": task_id,
        "task": task,
        "target": target,
        "teacher": str(row.get("teacher") or ""),
        "source_ids": row.get("source_ids") or [],
        "input_truncated": input_truncated,
        "output_truncated": output_truncated,
        "output_normalized": output_normalized,
    }
    if dataset_format == "messages":
        return {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
                {"role": "assistant", "content": output},
            ],
            "metadata": metadata,
        }
    if dataset_format == "completions":
        completion_prompt = "\n\n".join([system_prompt, user_content])
        return {
            "prompt": completion_prompt,
            "completion": output,
            "metadata": {
                **metadata,
                "prompt_format": "plain_system_plus_user",
            },
        }
    if dataset_format != "text":
        raise ValueError(f"unsupported dataset_format: {dataset_format}")
    return {
        "text": f"{prompt}\n{output}",
        "metadata": {
            **metadata,
            "response_marker": "### Assistant",
        },
    }


def validation_ids_for(rows: list[dict[str, Any]], validation_ratio: float) -> set[str]:
    if not 0 <= validation_ratio < 1:
        raise ValueError("validation_ratio must be >= 0 and < 1")
    ids = sorted({str(row["metadata"]["id"]) for row in rows}, key=stable_hash)
    if validation_ratio == 0 or len(ids) <= 1:
        return set()
    validation_count = round(len(ids) * validation_ratio)
    validation_count = max(1, min(len(ids) - 1, validation_count))
    return set(ids[:validation_count])


def build_sft_datasets(
    accepted_rows: Iterable[dict[str, Any]],
    *,
    target: str = "31b",
    include_tasks: set[str] | None = None,
    excluded_tasks: set[str] | None = None,
    dataset_format: str | None = None,
    validation_ratio: float = 0.1,
    max_input_chars: int = 0,
    max_output_chars: int = 0,
    long_input_policy: str = "truncate",
    long_output_policy: str = "truncate",
    reject_html_output: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    if target not in TARGET_TASKS:
        raise ValueError(f"unknown target: {target}")
    target_config = TARGET_TASKS[target]
    if include_tasks is None:
        include_tasks = target_config["include"]
    excluded_tasks = excluded_tasks if excluded_tasks is not None else set(target_config["exclude"])
    dataset_format = dataset_format or str(target_config["format"])
    system_prompt = str(target_config["system"])
    input_rows = 0
    excluded_rows = 0
    skipped_rows = 0
    sft_rows: list[dict[str, Any]] = []

    for row in accepted_rows:
        input_rows += 1
        task = str(row.get("task") or "")
        if include_tasks is not None and task not in include_tasks:
            excluded_rows += 1
            continue
        if task in excluded_tasks:
            excluded_rows += 1
            continue
        sft_row = to_sft_row(
            row,
            target=target,
            dataset_format=dataset_format,
            system_prompt=system_prompt,
            max_input_chars=max_input_chars,
            max_output_chars=max_output_chars,
            long_input_policy=long_input_policy,
            long_output_policy=long_output_policy,
            reject_html_output=reject_html_output,
        )
        if sft_row is None:
            skipped_rows += 1
            continue
        sft_rows.append(sft_row)

    validation_ids = validation_ids_for(sft_rows, validation_ratio)
    train_rows = [row for row in sft_rows if row["metadata"]["id"] not in validation_ids]
    validation_rows = [row for row in sft_rows if row["metadata"]["id"] in validation_ids]

    summary = {
        "target": target,
        "dataset_format": dataset_format,
        "input_rows": input_rows,
        "included_rows": len(sft_rows),
        "excluded_rows": excluded_rows,
        "skipped_rows": skipped_rows,
        "train_rows": len(train_rows),
        "validation_rows": len(validation_rows),
        "validation_task_ids": len(validation_ids),
        "included_tasks": sorted(include_tasks) if include_tasks is not None else None,
        "excluded_tasks": sorted(excluded_tasks),
        "input_truncated_rows": sum(1 for row in sft_rows if row["metadata"].get("input_truncated")),
        "output_truncated_rows": sum(1 for row in sft_rows if row["metadata"].get("output_truncated")),
        "long_input_policy": long_input_policy,
        "long_output_policy": long_output_policy,
        "output_normalized_rows": sum(1 for row in sft_rows if row["metadata"].get("output_normalized")),
        "task_counts": dict(sorted(Counter(row["metadata"]["task"] for row in sft_rows).items())),
        "teacher_counts": dict(sorted(Counter(row["metadata"]["teacher"] for row in sft_rows).items())),
    }
    return train_rows, validation_rows, summary


def parse_task_set(raw: str) -> set[str]:
    return {item.strip() for item in raw.split(",") if item.strip()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare SFT train/validation JSONL from accepted teacher rows")
    parser.add_argument("--date", required=True)
    parser.add_argument("--distill-root", default=os.environ.get("DISTILL_ROOT") or DEFAULT_DISTILL_ROOT)
    parser.add_argument("--output-root", default=os.environ.get("SFT_DATASET_ROOT") or DEFAULT_DATASET_ROOT)
    parser.add_argument("--output-name", help="Dataset directory name. Defaults to date for 31B, date_8b_crawler_preprocess for 8B.")
    parser.add_argument("--target", choices=sorted(TARGET_TASKS), default="31b")
    parser.add_argument("--format", choices=("text", "messages", "completions"), dest="dataset_format")
    parser.add_argument("--validation-ratio", type=float, default=0.1)
    parser.add_argument("--include-tasks", help="Comma-separated tasks to include. Defaults depend on --target.")
    parser.add_argument(
        "--exclude-tasks",
        help="Comma-separated tasks to exclude. Defaults depend on --target.",
    )
    parser.add_argument("--max-input-chars", type=int, default=0)
    parser.add_argument("--max-output-chars", type=int, default=0)
    parser.add_argument("--long-input-policy", choices=("truncate", "skip"), default="truncate")
    parser.add_argument("--long-output-policy", choices=("truncate", "skip"), default="truncate")
    parser.add_argument("--reject-html-output", action="store_true")
    args = parser.parse_args()

    accepted_path = Path(args.distill_root).expanduser() / "accepted" / f"{args.date}.jsonl"
    default_output_names = {
        "31b": args.date,
        "27b-main": f"{args.date}_27b_main_mixed_4_6",
        "9b-main": f"{args.date}_9b_main_wolong",
        "27b-zhangjuzheng": f"{args.date}_27b_zhangjuzheng_mixed_4_6",
        "8b": f"{args.date}_8b_crawler_preprocess",
    }
    output_name = args.output_name or default_output_names[args.target]
    output_dir = Path(args.output_root).expanduser() / output_name
    train_path = output_dir / "train.jsonl"
    validation_path = output_dir / "valid.jsonl"
    summary_path = output_dir / "summary.json"

    train_rows, validation_rows, summary = build_sft_datasets(
        read_jsonl(accepted_path),
        target=args.target,
        include_tasks=parse_task_set(args.include_tasks) if args.include_tasks else None,
        excluded_tasks=parse_task_set(args.exclude_tasks) if args.exclude_tasks is not None else None,
        dataset_format=args.dataset_format,
        validation_ratio=args.validation_ratio,
        max_input_chars=args.max_input_chars,
        max_output_chars=args.max_output_chars,
        long_input_policy=args.long_input_policy,
        long_output_policy=args.long_output_policy,
        reject_html_output=args.reject_html_output,
    )
    train_written = write_jsonl(train_path, train_rows)
    validation_written = write_jsonl(validation_path, validation_rows)
    output_dir.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(
            {
                **summary,
                "accepted_path": str(accepted_path),
                "train_path": str(train_path),
                "validation_path": str(validation_path),
                "train_written": train_written,
                "validation_written": validation_written,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    print(summary_path.read_text(encoding="utf-8"), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
