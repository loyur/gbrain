#!/usr/bin/env python3
"""Distill task trajectory sidecars into skill-card suggestions.

Input trajectory format: one JSON event per line with at least
(task_id, phase, event_type, content, timestamp). Extra fields are preserved for
prompt/context formatting. The script is intentionally fail-open when called from
``auto_crystallize.py``: errors can be surfaced as warnings without blocking the
existing conclusion pipeline.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
for _path in (str(_WORKSPACE_ROOT), str(_SCRIPT_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from skills.rainevo.scripts.memory_consolidation.interface_paths import (  # noqa: E402
    get_skill_suggestions_queue,
    get_trajectories_dir,
)

try:  # Reuse the existing fail-open DeepSeek helper when available.
    from skills.rainevo.scripts.memory_consolidation.procedure_evolution import _call_llm  # type: ignore  # noqa: E402
except Exception:  # pragma: no cover - import fallback for degraded envs
    _call_llm = None  # type: ignore

LOCAL_TZ = ZoneInfo("Asia/Shanghai")
EVENT_TYPES = {"decision_point", "failure", "discovery", "correction", "workaround"}
FIELD_BY_EVENT_TYPE = {
    "failure": "Avoid",
    "correction": "Check",
    "workaround": "Check",
    "decision_point": "Risk",
    "discovery": "Risk",
}
FIELDS = {"Avoid", "Check", "Risk"}
DEFAULT_SKILL = "rainevo"
MAX_PROMPT_EVENTS = 80

DISTILL_TRAJECTORY_PROMPT = """You distill agent execution trajectories into reusable skill-card candidates.

Input is JSONL trajectory events from one task. Produce only valid JSON:
{{
  "suggestions": [
    {{"skill_name":"rainevo|dxwx|dayinxisheng|coding-agent|...",
     "field":"Avoid|Check|Risk",
     "content":"short imperative reusable rule, no transcript dump",
     "confidence":0.0}}
  ]
}}

Rules:
- Prefer durable procedural lessons, not facts or one-off status.
- Avoid = what future agents should not do.
- Check = verification or gate future agents should run.
- Risk = boundary/risk condition worth surfacing.
- Keep each content item <= 160 Chinese chars or <= 80 English words.
- Drop weak, vague, or duplicate lessons.

TRAJECTORY JSONL:
{events_text}
"""


def now_iso() -> str:
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")


def normalize_text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def slugify(value: str, max_len: int = 72) -> str:
    text = normalize_text(value).lower()
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", text, flags=re.IGNORECASE).strip("_")
    if not text:
        text = hashlib.sha1(value.encode("utf-8")).hexdigest()[:12]
    return text[:max_len].strip("_") or "item"


def content_hash(value: str) -> str:
    return hashlib.sha256(normalize_text(value).encode("utf-8")).hexdigest()


def default_task_id(task: str) -> str:
    prefix = datetime.now(LOCAL_TZ).strftime("%Y%m%d")
    return f"{prefix}-{slugify(task, 48)}"


def trajectory_path_for(task_id: str) -> Path:
    return get_trajectories_dir() / f"{slugify(task_id, 96)}.jsonl"


def load_trajectory_events(path: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    if not path.exists():
        return events
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        raw = line.strip()
        if not raw:
            continue
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        event.setdefault("_line", line_no)
        event["event_type"] = normalize_text(event.get("event_type"))
        event["phase"] = normalize_text(event.get("phase"))
        event["content"] = normalize_text(
            event.get("content")
            or event.get("lesson_learned")
            or event.get("result")
            or event.get("action")
        )
        if event["event_type"] in EVENT_TYPES and event["content"]:
            events.append(event)
    return events


def infer_skill_name(events: Iterable[dict[str, Any]], fallback: str = DEFAULT_SKILL) -> str:
    for event in events:
        for key in ("skill_name", "skill", "skill_domain", "domain"):
            value = normalize_text(event.get(key))
            if value:
                return value
    return fallback


def format_events_for_prompt(events: list[dict[str, Any]]) -> str:
    selected = events[-MAX_PROMPT_EVENTS:]
    lines = []
    for event in selected:
        payload = {
            "task_id": event.get("task_id"),
            "phase": event.get("phase"),
            "event_type": event.get("event_type"),
            "content": event.get("content"),
            "timestamp": event.get("timestamp"),
        }
        for key in ("action", "result", "lesson_learned", "skill_name", "skill_domain", "domain"):
            if event.get(key) and key not in payload:
                payload[key] = event.get(key)
        lines.append(json.dumps(payload, ensure_ascii=False))
    return "\n".join(lines)


def parse_llm_json(raw: str) -> list[dict[str, Any]]:
    if not raw:
        return []
    cleaned = raw.strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip()
    candidates = [cleaned]
    match = re.search(r"(\{[\s\S]*\})", cleaned)
    if match:
        candidates.append(match.group(1))
    for item in candidates:
        try:
            data = json.loads(item)
        except json.JSONDecodeError:
            continue
        suggestions = data.get("suggestions") if isinstance(data, dict) else data
        if isinstance(suggestions, list):
            return [s for s in suggestions if isinstance(s, dict)]
    return []


def normalize_suggestions(
    raw_suggestions: Iterable[dict[str, Any]],
    *,
    task_id: str,
    fallback_skill: str,
    source: str,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw_suggestions:
        content = normalize_text(item.get("content"))
        field = normalize_text(item.get("field") or item.get("type")).title()
        if field == "Warning":
            field = "Risk"
        skill_name = normalize_text(item.get("skill_name") or item.get("skill") or fallback_skill)
        try:
            confidence = float(item.get("confidence", 0.5))
        except Exception:
            confidence = 0.5
        confidence = min(max(confidence, 0.0), 1.0)
        if not content or field not in FIELDS or not skill_name:
            continue
        key = (skill_name.casefold(), field.casefold(), content_hash(content))
        if key in seen:
            continue
        seen.add(key)
        normalized.append(
            {
                "skill_name": skill_name,
                "field": field,
                "content": content,
                "source_task": task_id,
                "confidence": round(confidence, 3),
                "source": source,
                "created_at": now_iso(),
            }
        )
    return normalized


def heuristic_distill(events: list[dict[str, Any]], *, task_id: str, fallback_skill: str) -> list[dict[str, Any]]:
    raw: list[dict[str, Any]] = []
    for event in events:
        event_type = event.get("event_type")
        field = FIELD_BY_EVENT_TYPE.get(str(event_type), "Risk")
        content = normalize_text(event.get("lesson_learned") or event.get("content") or event.get("result"))
        if not content:
            continue
        if event_type == "failure" and not re.search(r"不要|禁止|avoid|must not|不能", content, re.I):
            content = f"不要重复触发该失败模式：{content}"
        elif field == "Check" and not re.search(r"检查|验证|确认|check|verify", content, re.I):
            content = f"完成前检查：{content}"
        raw.append(
            {
                "skill_name": event.get("skill_name") or event.get("skill_domain") or event.get("domain") or fallback_skill,
                "field": field,
                "content": content,
                "confidence": {"failure": 0.65, "correction": 0.7, "workaround": 0.62}.get(str(event_type), 0.55),
            }
        )
    return normalize_suggestions(raw, task_id=task_id, fallback_skill=fallback_skill, source="heuristic")


def distill_trajectory(events: list[dict[str, Any]], *, task_id: str, skill_name: str | None = None) -> list[dict[str, Any]]:
    fallback_skill = skill_name or infer_skill_name(events)
    llm_suggestions: list[dict[str, Any]] = []
    if _call_llm is not None and events:
        prompt = DISTILL_TRAJECTORY_PROMPT.format(events_text=format_events_for_prompt(events))
        raw = _call_llm(prompt)
        if raw:
            llm_suggestions = normalize_suggestions(
                parse_llm_json(raw),
                task_id=task_id,
                fallback_skill=fallback_skill,
                source="llm",
            )
    if llm_suggestions:
        return llm_suggestions
    return heuristic_distill(events, task_id=task_id, fallback_skill=fallback_skill)


def append_jsonl_records(path: Path, records: Iterable[dict[str, Any]]) -> int:
    items = list(records)
    if not items:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            for record in items:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return len(items)


def write_event(
    *,
    task_id: str,
    phase: str,
    event_type: str,
    content: str,
    timestamp: str | None = None,
    skill_name: str | None = None,
    trajectory_file: Path | None = None,
) -> Path:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"event_type must be one of: {', '.join(sorted(EVENT_TYPES))}")
    path = trajectory_file or trajectory_path_for(task_id)
    event = {
        "task_id": task_id,
        "phase": normalize_text(phase),
        "event_type": event_type,
        "content": normalize_text(content),
        "timestamp": timestamp or now_iso(),
    }
    if skill_name:
        event["skill_name"] = skill_name
    append_jsonl_records(path, [event])
    return path


def run_distill(
    *,
    task_id: str,
    trajectory_file: Path | None = None,
    skill_name: str | None = None,
    output: Path | None = None,
    min_confidence: float = 0.0,
) -> dict[str, Any]:
    path = trajectory_file or trajectory_path_for(task_id)
    events = load_trajectory_events(path)
    suggestions = [
        item for item in distill_trajectory(events, task_id=task_id, skill_name=skill_name)
        if float(item.get("confidence", 0.0)) >= min_confidence
    ]
    output_path = output or get_skill_suggestions_queue()
    written = append_jsonl_records(output_path, suggestions)
    return {
        "ok": True,
        "task_id": task_id,
        "trajectory_file": str(path),
        "events": len(events),
        "suggestions": len(suggestions),
        "written": written,
        "output": str(output_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Distill trajectory JSONL into Skill Card suggestions")
    sub = parser.add_subparsers(dest="command")

    distill = sub.add_parser("distill", help="distill a trajectory file (default command)")
    distill.add_argument("--task-id", help="stable task id; defaults from --task when omitted")
    distill.add_argument("--task", help="task name used to derive task id when --task-id is omitted")
    distill.add_argument("--trajectory-file", type=Path, help="trajectory JSONL file path")
    distill.add_argument("--skill", dest="skill_name", help="fallback skill name")
    distill.add_argument("--output", type=Path, help="output suggestions JSONL path")
    distill.add_argument("--min-confidence", type=float, default=0.0)

    event = sub.add_parser("event", help="append one trajectory event")
    event.add_argument("--task-id", required=True)
    event.add_argument("--phase", required=True)
    event.add_argument("--event-type", required=True, choices=sorted(EVENT_TYPES))
    event.add_argument("--content", required=True)
    event.add_argument("--skill", dest="skill_name")
    event.add_argument("--trajectory-file", type=Path)

    args = parser.parse_args(argv)
    command = args.command or "distill"

    try:
        if command == "event":
            path = write_event(
                task_id=args.task_id,
                phase=args.phase,
                event_type=args.event_type,
                content=args.content,
                skill_name=args.skill_name,
                trajectory_file=args.trajectory_file,
            )
            print(json.dumps({"ok": True, "trajectory_file": str(path)}, ensure_ascii=False, indent=2))
            return 0

        task_id = args.task_id or (default_task_id(args.task) if args.task else None)
        if not task_id:
            parser.error("distill requires --task-id or --task")
        result = run_distill(
            task_id=task_id,
            trajectory_file=args.trajectory_file,
            skill_name=args.skill_name,
            output=args.output,
            min_confidence=args.min_confidence,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
