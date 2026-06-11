#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Append or merge conclusion atoms into the rainevo fusion queue."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import fcntl
from zoneinfo import ZoneInfo

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]

for _path in (str(_WORKSPACE_ROOT), str(_SCRIPT_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from skills.rainevo.scripts.memory_consolidation.interface_paths import (
    get_fusion_pending_queue,
    get_skill_suggestions_queue,
)
try:
    from skills.rainevo.scripts.memory_consolidation import trajectory_distill as _trajectory_distill
    default_task_id = _trajectory_distill.default_task_id
    run_distill = _trajectory_distill.run_distill
except Exception:  # pragma: no cover - fail-open optional sidecar
    _trajectory_distill = None  # type: ignore
    default_task_id = None  # type: ignore
    run_distill = None  # type: ignore

ALLOWED_VERDICTS = {"pass", "pass-with-note"}
ALLOWED_DOMAINS = {"supremeformless", "process", "infra"}
QUEUE_TYPE = "conclusion"
LOCAL_TZ = ZoneInfo("Asia/Shanghai")
COMPONENT_TAGS = {
    "system_prompt",
    "tool_desc",
    "middleware",
    "skill",
    "subagent_config",
    "routing",
    "gate",
    "longterm_memory",
}
COMPONENT_TAG_PROMPT = """
Component root-cause tagging:
- For every suggestion, also output optional `component_tag`.
- `component_tag` must be one of: system_prompt, tool_desc, middleware, skill, subagent_config, routing, gate, longterm_memory.
- Choose the Harness component most likely responsible for the failure or procedural lesson.
"""


def _infer_component_tag(text: str, skill_name: str = "") -> str:
    haystack = f"{text} {skill_name}".lower()
    keyword_map = [
        ("routing", ("route", "routing", "派工", "路由", "agent", "角色串位")),
        ("gate", ("gate", "verdict", "验证", "验收", "门禁", "check", "review")),
        ("longterm_memory", ("memory", "gbrain", "wiki", "记忆", "知识", "结晶", "召回")),
        ("skill", ("skill", "技能", "skill.md", "avoid", "risk")),
        ("subagent_config", ("subagent", "agentid", "子会话", "timeout", "model")),
        ("tool_desc", ("tool", "工具", "schema", "参数", "description")),
        ("middleware", ("middleware", "connector", "feishu", "pipeline", "cron", "wrapper")),
        ("system_prompt", ("system prompt", "prompt", "系统提示", "指令")),
    ]
    for tag, keywords in keyword_map:
        if any(keyword in haystack for keyword in keywords):
            return tag
    return "skill"


def _install_component_tag_distill_hooks() -> None:
    """Patch the optional trajectory distiller to preserve `component_tag`.

    The sidecar module owns prompt construction and skill_suggestions writes; this
    script installs a fail-open compatibility hook so the new optional field can
    be introduced without changing existing output consumers.
    """
    if _trajectory_distill is None:
        return

    prompt = getattr(_trajectory_distill, "DISTILL_TRAJECTORY_PROMPT", "")
    if "component_tag" not in prompt:
        setattr(
            _trajectory_distill,
            "DISTILL_TRAJECTORY_PROMPT",
            prompt.replace("Rules:\n", f"{COMPONENT_TAG_PROMPT}\nRules:\n", 1),
        )

    if getattr(_trajectory_distill, "_component_tag_hooked", False):
        return

    def normalize_suggestions_with_component_tag(
        raw_suggestions,
        *,
        task_id: str,
        fallback_skill: str,
        source: str,
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        for item in raw_suggestions:
            content = _trajectory_distill.normalize_text(item.get("content"))
            field = _trajectory_distill.normalize_text(item.get("field") or item.get("type")).title()
            if field == "Warning":
                field = "Risk"
            skill_name = _trajectory_distill.normalize_text(item.get("skill_name") or item.get("skill") or fallback_skill)
            try:
                confidence = float(item.get("confidence", 0.5))
            except Exception:
                confidence = 0.5
            confidence = min(max(confidence, 0.0), 1.0)
            if not content or field not in _trajectory_distill.FIELDS or not skill_name:
                continue
            key = (skill_name.casefold(), field.casefold(), _trajectory_distill.content_hash(content))
            if key in seen:
                continue
            seen.add(key)
            component_tag = _trajectory_distill.normalize_text(item.get("component_tag"))
            if component_tag not in COMPONENT_TAGS:
                component_tag = _infer_component_tag(content, skill_name)
            normalized.append(
                {
                    "skill_name": skill_name,
                    "field": field,
                    "content": content,
                    "source_task": task_id,
                    "confidence": round(confidence, 3),
                    "source": source,
                    "created_at": _trajectory_distill.now_iso(),
                    "component_tag": component_tag,
                }
            )
        return normalized

    _trajectory_distill.normalize_suggestions = normalize_suggestions_with_component_tag
    setattr(_trajectory_distill, "_component_tag_hooked", True)


def _today_local() -> str:
    return datetime.now(LOCAL_TZ).date().isoformat()


def _normalize_text(value: str) -> str:
    return " ".join(str(value or "").strip().split())


def _parse_conclusions(raw: str) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for part in str(raw or "").split(";"):
        conclusion = _normalize_text(part)
        if not conclusion:
            continue
        key = conclusion.casefold()
        if key in seen:
            continue
        seen.add(key)
        items.append(conclusion)

    if not items:
        raise ValueError("--conclusions 至少需要 1 条有效结论")
    if len(items) > 5:
        raise ValueError("--conclusions 最多允许 5 条原子结论")
    return items


def _load_jsonl_lines(handle) -> list[dict[str, Any]]:
    handle.seek(0)
    records: list[dict[str, Any]] = []
    for line in handle.read().splitlines():
        raw = line.strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            records.append(payload)
    return records


def _merge_atoms(existing_atoms: list[dict[str, Any]], incoming_atoms: list[dict[str, Any]]) -> list[dict[str, str]]:
    merged: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for atom in [*(existing_atoms or []), *(incoming_atoms or [])]:
        content = _normalize_text(atom.get("content", ""))
        domain = _normalize_text(atom.get("domain", ""))
        if not content or not domain:
            continue
        key = (content.casefold(), domain.casefold())
        if key in seen:
            continue
        seen.add(key)
        merged.append({"content": content, "domain": domain})
    return merged


def crystallize(*, task: str, verdict: str, conclusions: list[str], domain: str, queue_path: Path | None = None) -> dict[str, Any]:
    normalized_task = _normalize_text(task)
    if not normalized_task:
        raise ValueError("--task 不能为空")
    if verdict not in ALLOWED_VERDICTS:
        raise ValueError(f"--verdict 仅支持: {', '.join(sorted(ALLOWED_VERDICTS))}")
    if domain not in ALLOWED_DOMAINS:
        raise ValueError(f"--domain 仅支持: {', '.join(sorted(ALLOWED_DOMAINS))}")

    date_str = _today_local()
    incoming_atoms = [{"content": item, "domain": domain} for item in conclusions]
    queue_file = Path(queue_path or get_fusion_pending_queue())
    queue_file.parent.mkdir(parents=True, exist_ok=True)

    with queue_file.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            records = _load_jsonl_lines(handle)

            match_indexes: list[int] = []
            merged_atoms: list[dict[str, str]] = []
            for idx, record in enumerate(records):
                if (
                    record.get("type") == QUEUE_TYPE
                    and _normalize_text(record.get("task", "")) == normalized_task
                    and _normalize_text(record.get("date", "")) == date_str
                ):
                    match_indexes.append(idx)
                    merged_atoms = _merge_atoms(merged_atoms, list(record.get("atoms") or []))

            merged_atoms = _merge_atoms(merged_atoms, incoming_atoms)
            now_iso = datetime.now(ZoneInfo("UTC")).isoformat()
            target_record = {
                "type": QUEUE_TYPE,
                "task": normalized_task,
                "date": date_str,
                "atoms": merged_atoms,
                "status": "claim",
                "claim_time": now_iso,
                "confirmed_time": None,
                "executed_time": None,
                "review_note": "",
            }

            created = not match_indexes
            removed_duplicates = max(0, len(match_indexes) - 1)
            previous_atom_count = 0
            if match_indexes:
                first_idx = match_indexes[0]
                existing_atoms: list[dict[str, Any]] = []
                for idx in match_indexes:
                    existing_atoms = _merge_atoms(existing_atoms, list(records[idx].get("atoms") or []))
                previous_atom_count = len(existing_atoms)
                records[first_idx] = target_record
                for idx in reversed(match_indexes[1:]):
                    records.pop(idx)
            else:
                records.append(target_record)

            handle.seek(0)
            handle.truncate()
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

            return {
                "ok": True,
                "task": normalized_task,
                "date": date_str,
                "verdict": verdict,
                "domain": domain,
                "atoms": merged_atoms,
                "created": created,
                "atoms_added": len(merged_atoms) - previous_atom_count,
                "removed_duplicate_records": removed_duplicates,
                "queue_path": str(queue_file),
            }
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _gbrain_add_tag(slug: str, tag: str) -> None:
    """Add a tag to a gbrain page via MCP brain_put."""
    mcp_cmd = [
        sys.executable, "-m", "mcp",
        "--server", "gbrain",
        "call", "brain_put",
        "--input", json.dumps({"slug": slug, "tags": [tag]}, ensure_ascii=False),
    ]
    subprocess.run(
        mcp_cmd,
        cwd=str(_WORKSPACE_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def main() -> int:
    _install_component_tag_distill_hooks()
    parser = argparse.ArgumentParser(description="白起 verdict pass 后自动经验结晶")
    parser.add_argument("--task", required=True, help="任务名")
    parser.add_argument("--verdict", required=True, choices=sorted(ALLOWED_VERDICTS))
    parser.add_argument("--conclusions", required=True, help="分号分隔的原子结论，最多 5 条")
    parser.add_argument("--domain", required=True, choices=sorted(ALLOWED_DOMAINS))
    parser.add_argument("--task-id", help="可选：轨迹侧车 task_id；缺省由 --task 派生")
    parser.add_argument("--trajectory-file", type=Path, help="可选：轨迹 JSONL 文件；存在时并行蒸馏")
    args = parser.parse_args()

    try:
        result = crystallize(
            task=args.task,
            verdict=args.verdict,
            conclusions=_parse_conclusions(args.conclusions),
            domain=args.domain,
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1

    trajectory_warning = None
    trajectory_result = None
    if run_distill is not None and (args.trajectory_file or args.task_id):
        try:
            task_id = args.task_id or (default_task_id(args.task) if default_task_id else args.task)
            trajectory_result = run_distill(
                task_id=task_id,
                trajectory_file=args.trajectory_file,
                skill_name=args.domain,
            )

            # Phase 2: auto-create Harness manifests for component-tagged suggestions
            try:
                if trajectory_result.get("ok"):
                    suggestions_path_str = trajectory_result.get("output")
                    written_count = trajectory_result.get("written", 0)
                    if suggestions_path_str and written_count > 0:
                        suggestions_path = Path(suggestions_path_str)
                        if suggestions_path.exists():
                            raw = suggestions_path.read_text(encoding="utf-8").strip()
                            new_lines = raw.splitlines()[-written_count:] if raw else []
                            for line in new_lines:
                                if not line.strip():
                                    continue
                                try:
                                    suggestion = json.loads(line)
                                except json.JSONDecodeError:
                                    continue
                                component_tag = (suggestion.get("component_tag") or "").strip()
                                if not component_tag or component_tag == "unknown":
                                    continue

                                content = suggestion.get("content", "")
                                field = suggestion.get("field", "")
                                evidence = f"[{field}] {content[:300]}"
                                root_cause = f"组件归因: {component_tag}: {content[:200]}"
                                fix_text = f"[{component_tag}][{field}] {content[:200]}"

                                subprocess.run(
                                    [
                                        "python3", "scripts/harness_manifest.py", "create",
                                        "--file", "auto_crystallize.py",
                                        "--author", "张良",
                                        "--evidence", evidence,
                                        "--root-cause", root_cause,
                                        "--fix", fix_text,
                                    ],
                                    cwd=str(_WORKSPACE_ROOT),
                                    capture_output=True,
                                    text=True,
                                    timeout=15,
                                    check=False,
                                )
            except Exception:
                pass  # fail-open: do not block crystallize
        except Exception as exc:  # fail-open: do not block crystallize
            trajectory_warning = f"trajectory_distill failed: {exc}"
            print(f"warning: {trajectory_warning}", file=sys.stderr)
    elif run_distill is None:
        trajectory_warning = "trajectory_distill unavailable"

    if trajectory_result is not None:
        result["trajectory_distill"] = trajectory_result
    if trajectory_warning:
        result["trajectory_warning"] = trajectory_warning

    print(json.dumps(result, ensure_ascii=False, indent=2))

    # Phase 3: tag the page as experience
    try:
        if result.get("ok") and result.get("task"):
            date_str = result.get("date", _today_local())
            page_slug = f"knowledge/{date_str}-{result['task']}"
            _gbrain_add_tag(slug=page_slug, tag="experience")
    except Exception:
        pass  # fail-open: tagging must not block crystallize

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
