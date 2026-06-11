#!/usr/bin/env python3
"""Extract tool-call summaries from Hermes session JSONL files.

Examples:
  python3 scripts/extract_tool_calls.py ~/.hermes/agents/xiangyu/sessions/example.jsonl
  python3 scripts/extract_tool_calls.py ~/.hermes/agents/xiangyu/sessions/
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = (WORKSPACE_ROOT / "state" / "rainevo" / "trajectories") if (WORKSPACE_ROOT / "state" / "rainevo" / "trajectories").exists() else (WORKSPACE_ROOT / "state" / "trajectories")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract Hermes tool-call summaries to JSONL.")
    parser.add_argument("path", type=Path, help="Session JSONL file or directory containing JSONL files")
    parser.add_argument("--output", type=Path, help="Output JSONL file. Defaults to state/rainevo/trajectories/<input>.tool_calls.jsonl")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Output directory for batch/file default output")
    return parser.parse_args()


def input_files(path: Path) -> list[Path]:
    path = path.expanduser()
    if path.is_dir():
        return sorted(p for p in path.rglob("*.jsonl") if not p.name.endswith(".trajectory.jsonl"))
    return [path]


def summarize(value: Any, limit: int = 200) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except TypeError:
            text = str(value)
    return " ".join(text.split())[:limit]


def iter_records(path: Path) -> Iterable[dict[str, Any]]:
    pending: dict[str, dict[str, Any]] = {}
    try:
        fh = path.open("r", encoding="utf-8", errors="ignore")
    except OSError as exc:
        print(f"[WARN] cannot read {path}: {exc}", file=sys.stderr)
        return

    with fh:
        for line in fh:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts = obj.get("timestamp") or obj.get("ts") or ""
            message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
            role = message.get("role")
            content = message.get("content")
            if role == "assistant" and isinstance(content, list):
                for item in content:
                    if not isinstance(item, dict) or item.get("type") != "toolCall":
                        continue
                    call_id = str(item.get("id") or "")
                    record = {
                        "timestamp": ts,
                        "tool_name": str(item.get("name") or ""),
                        "params_summary": summarize(item.get("arguments")),
                        "exit_code": None,
                        "duration_ms": None,
                        "error_msg": "",
                    }
                    if call_id:
                        pending[call_id] = record
                    else:
                        yield record
            elif role == "toolResult":
                call_id = str(message.get("toolCallId") or "")
                details = message.get("details") if isinstance(message.get("details"), dict) else {}
                record = pending.pop(call_id, None) or {
                    "timestamp": ts,
                    "tool_name": str(message.get("toolName") or ""),
                    "params_summary": "",
                    "exit_code": None,
                    "duration_ms": None,
                    "error_msg": "",
                }
                record["timestamp"] = record.get("timestamp") or ts
                record["tool_name"] = record.get("tool_name") or str(message.get("toolName") or "")
                record["exit_code"] = details.get("exitCode")
                record["duration_ms"] = details.get("durationMs")
                if message.get("isError"):
                    record["error_msg"] = summarize(message.get("content") or details.get("aggregated"), 200)
                yield record
    for record in pending.values():
        yield record


def output_path(args: argparse.Namespace) -> Path:
    if args.output:
        return args.output
    args.output_dir.mkdir(parents=True, exist_ok=True)
    source = args.path.expanduser()
    stem = source.name if source.is_dir() else source.stem
    return args.output_dir / f"{stem}.tool_calls.jsonl"


def main() -> int:
    args = parse_args()
    files = input_files(args.path)
    if not files:
        print(f"[WARN] no JSONL files found under {args.path}")
        return 1
    out = output_path(args)
    out.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with out.open("w", encoding="utf-8") as fh:
        for file_path in files:
            for record in iter_records(file_path):
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
    print(f"[OK] wrote {count} tool call records to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
