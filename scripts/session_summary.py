#!/usr/bin/env python3
"""Generate lightweight summaries for Hermes session JSONL files.

The parser is intentionally streaming: it reads one JSON object at a time and
keeps only aggregate counters/last-message state in memory.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

VERDICT_RE = re.compile(
    r"(?:\*{0,2}\bverdict\b\*{0,2}\s*[:=]\s*|"
    r"\*{0,2}(?:风险判断|审查结论|结论)\*{0,2}\s*[:：]\s*)"
    r"(pass-with-note|pass-with-risk|clear|note|risk|block|pass|fail)\b",
    re.IGNORECASE,
)
TASK_TYPE_RE = re.compile(r"\b(L[123])\b", re.IGNORECASE)
INPUT_TOKEN_KEYS = ("input_tokens", "inputTokens", "input", "prompt_tokens", "promptTokens")
OUTPUT_TOKEN_KEYS = ("output_tokens", "outputTokens", "output", "completion_tokens", "completionTokens")


@dataclass
class SessionAccumulator:
    path: Path
    session_id: str | None = None
    agent_id: str | None = None
    model: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    message_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    task_type: str | None = None
    last_type: str | None = None
    last_role: str | None = None
    last_assistant_text: str = ""
    first_user_text: str = ""
    tool_ids: set[str] = field(default_factory=set)
    anonymous_tool_events: int = 0
    tool_names_set: set[str] = field(default_factory=set)

    def as_summary(self) -> dict[str, Any]:
        started = parse_timestamp(self.started_at)
        ended = parse_timestamp(self.ended_at)
        duration = None
        if started and ended:
            duration = max(0, int((ended - started).total_seconds()))

        verdict = extract_verdict(self.last_assistant_text)
        return {
            "session_id": self.session_id or self.path.stem,
            "agent_id": self.agent_id,
            "model": self.model,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_seconds": duration,
            "message_count": self.message_count,
            "tool_calls": len(self.tool_ids) + self.anonymous_tool_events,
            "tool_names": sorted(self.tool_names_set),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "verdict": verdict,
            "task_type": self.task_type,
            "status": infer_status(self.last_type, self.last_role),
        }


def parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        normalized = value.replace("Z", "+00:00")
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def normalize_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Session message timestamps are often JavaScript epoch milliseconds.
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, str):
        return value
    return None


def extract_agent_id(session_key: str | None, path: Path) -> str | None:
    if session_key:
        parts = session_key.split(":")
        if len(parts) >= 2 and parts[0] == "agent" and parts[1]:
            return parts[1]
    # Fallback for legacy session files under ~/.hermes/agents/<agent>/sessions/.
    parts = path.expanduser().parts
    try:
        idx = parts.index("agents")
    except ValueError:
        return None
    if idx + 1 < len(parts):
        return parts[idx + 1]
    return None


def provider_model(provider: Any, model_id: Any) -> str | None:
    if provider and model_id:
        return f"{provider}/{model_id}"
    if model_id:
        return str(model_id)
    return None


def text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, str):
                chunks.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    chunks.append(text)
        return "\n".join(chunks)
    if isinstance(content, dict):
        text = content.get("text")
        return text if isinstance(text, str) else ""
    return ""


def first_matching_task_type(*values: Any) -> str | None:
    for value in values:
        if isinstance(value, dict):
            result = first_matching_task_type(*value.values())
            if result:
                return result
        elif isinstance(value, list):
            result = first_matching_task_type(*value)
            if result:
                return result
        elif isinstance(value, str):
            match = TASK_TYPE_RE.search(value)
            if match:
                return match.group(1).upper()
    return None


def extract_verdict(text: str) -> str | None:
    match = VERDICT_RE.search(text or "")
    return match.group(1).lower() if match else None


def pick_token_count(mapping: dict[str, Any], keys: Iterable[str]) -> int:
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return int(value)
    return 0


def add_usage(acc: SessionAccumulator, obj: dict[str, Any]) -> None:
    usage: Any
    if obj.get("type") in {"model_usage", "usage"}:
        usage = obj.get("usage", obj)
    else:
        usage = obj.get("usage")
    if not isinstance(usage, dict):
        return
    acc.input_tokens += pick_token_count(usage, INPUT_TOKEN_KEYS)
    acc.output_tokens += pick_token_count(usage, OUTPUT_TOKEN_KEYS)


def add_tool(acc: SessionAccumulator, tool_id: Any, tool_name: Any) -> None:
    if isinstance(tool_name, str) and tool_name:
        acc.tool_names_set.add(tool_name)
    if isinstance(tool_id, str) and tool_id:
        acc.tool_ids.add(tool_id)
    else:
        # Preserve useful counts for formats that do not expose a call id.
        acc.anonymous_tool_events += 1


def inspect_message(acc: SessionAccumulator, obj: dict[str, Any]) -> None:
    message = obj.get("message") if isinstance(obj.get("message"), dict) else obj
    role = message.get("role") if isinstance(message, dict) else None
    if role in {"user", "assistant"}:
        acc.message_count += 1
        text = text_from_content(message.get("content"))
        if role == "user" and not acc.first_user_text:
            acc.first_user_text = text
            if not acc.task_type:
                acc.task_type = first_matching_task_type(text)
        elif role == "assistant":
            acc.last_assistant_text = text
        acc.last_role = role
    elif role == "toolResult":
        add_tool(acc, message.get("toolCallId"), message.get("toolName"))
        acc.last_role = role

    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") in {"toolCall", "tool_use"}:
                add_tool(acc, item.get("id"), item.get("name"))

    add_usage(acc, message if isinstance(message, dict) else obj)


def consume_object(acc: SessionAccumulator, obj: dict[str, Any]) -> None:
    obj_type = obj.get("type")
    acc.last_type = str(obj_type) if obj_type is not None else None

    ts = normalize_timestamp(obj.get("timestamp", obj.get("ts")))
    if ts and acc.started_at is None:
        acc.started_at = ts
    if ts:
        acc.ended_at = ts

    if obj_type == "session":
        acc.session_id = str(obj.get("id")) if obj.get("id") else acc.session_id
        acc.agent_id = extract_agent_id(obj.get("sessionKey"), acc.path) or acc.agent_id
        if not acc.task_type:
            acc.task_type = first_matching_task_type(obj.get("metadata"), obj.get("data"))
    elif obj_type == "session.started":
        acc.session_id = str(obj.get("sessionId") or obj.get("traceId") or obj.get("runId") or acc.session_id)
        acc.agent_id = extract_agent_id(obj.get("sessionKey"), acc.path) or acc.agent_id
        acc.model = provider_model(obj.get("provider"), obj.get("modelId")) or acc.model
        if not acc.task_type:
            acc.task_type = first_matching_task_type(obj.get("data"))
    elif obj_type == "model_change":
        acc.model = provider_model(obj.get("provider"), obj.get("modelId")) or acc.model
    elif obj_type in {"model.completed", "trace.metadata", "context.compiled", "prompt.submitted", "trace.artifacts", "session.ended"}:
        acc.session_id = str(obj.get("sessionId") or obj.get("traceId") or obj.get("runId") or acc.session_id)
        acc.agent_id = extract_agent_id(obj.get("sessionKey"), acc.path) or acc.agent_id
        acc.model = provider_model(obj.get("provider"), obj.get("modelId")) or acc.model
        if not acc.task_type:
            acc.task_type = first_matching_task_type(obj.get("data"))

    if obj_type in {"user", "assistant"}:
        acc.message_count += 1
        text = text_from_content(obj.get("content") or obj.get("text") or obj.get("message"))
        if obj_type == "user" and not acc.first_user_text:
            acc.first_user_text = text
            if not acc.task_type:
                acc.task_type = first_matching_task_type(text)
        elif obj_type == "assistant":
            acc.last_assistant_text = text
        acc.last_role = obj_type
    elif obj_type == "message":
        inspect_message(acc, obj)
    elif obj_type in {"tool_use", "tool_result"}:
        add_tool(acc, obj.get("id") or obj.get("toolCallId") or obj.get("tool_call_id"), obj.get("name") or obj.get("toolName"))

    add_usage(acc, obj)


def infer_status(last_type: str | None, last_role: str | None) -> str:
    if last_type in {"session.ended", "assistant"} or last_role == "assistant":
        return "completed"
    return "unknown"


def summarize_file(path: Path) -> dict[str, Any]:
    acc = SessionAccumulator(path=path)
    with path.expanduser().open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
            if isinstance(obj, dict):
                consume_object(acc, obj)
    if acc.agent_id is None:
        acc.agent_id = extract_agent_id(None, path)
    return acc.as_summary()


def iter_session_files(target: Path, batch: bool) -> list[Path]:
    target = target.expanduser()
    if target.is_file():
        if target.name.endswith(".trajectory.jsonl"):
            return []
        return [target]
    if target.is_dir():
        if not batch:
            raise SystemExit(f"error: {target} is a directory; pass --batch to process all .jsonl files")
        return sorted(
            path for path in target.glob("*.jsonl")
            if path.is_file() and not path.name.endswith(".trajectory.jsonl")
        )
    raise SystemExit(f"error: path not found: {target}")


def output_path_for(session_path: Path, output_dir: Path | None) -> Path:
    if output_dir is None:
        return session_path.with_name(f"{session_path.stem}.summary.json")
    return output_dir.expanduser() / f"{session_path.stem}.summary.json"


def write_summary(summary: dict[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate summary.json files from Hermes session JSONL files.",
    )
    parser.add_argument("path", help="session .jsonl file, or a sessions directory when --batch is set")
    parser.add_argument("--batch", action="store_true", help="process all .jsonl files in the given directory")
    parser.add_argument("-o", "--output-dir", help="directory for generated *.summary.json files")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    output_dir = Path(args.output_dir).expanduser() if args.output_dir else None
    files = iter_session_files(Path(args.path), args.batch)
    if not files:
        return 0

    for session_file in files:
        summary = summarize_file(session_file)
        destination = output_path_for(session_file.expanduser(), output_dir)
        write_summary(summary, destination)
        print(destination)
    return 0


if __name__ == "__main__":
    sys.exit(main())
