#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


WORKSPACE = Path("/Users/loyuruan/.hermes/workspace")
DEFAULT_ROOT = WORKSPACE / "skills/rainevo/memory/MacClaw/finance/compiled"
DEFAULT_REPORT_DIR = WORKSPACE / "reports/agent_artifacts/finance-compiled-naming-audit"
DEFAULT_CANDIDATES = DEFAULT_REPORT_DIR / "finance-compiled-cleanup-candidates.jsonl"

STOCK_RE = re.compile(r"^个股分析/(?P<code>\d{6}\.(?:SH|SZ|BJ)|[A-Z]{1,5}\.US|\d{5}\.HK)-")


@dataclass
class ReclassifyTask:
    phase: str
    action: str
    confidence: str
    source_paths: list[str]
    target_path: str
    source_policy: str
    compile_policy: str
    reason: str
    issue_codes: list[str]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise SystemExit(f"Invalid JSONL at {path}:{line_no}: {exc}") from exc
    return rows


def infer_target_for_source(source_path: str) -> str:
    parts = Path(source_path).parts
    if not parts:
        return ""
    if len(parts) >= 2 and parts[0] == "个股分析":
        match = STOCK_RE.match(source_path)
        if match:
            return f"个股分析/{match.group('code')}-<名称>.md"
        return ""
    if len(parts) >= 2:
        return f"{parts[0]}/<对应wiki>.md"
    return ""


def build_tasks(rows: list[dict[str, Any]]) -> list[ReclassifyTask]:
    tasks: list[ReclassifyTask] = []
    for row in rows:
        action = str(row.get("action") or "")
        confidence = str(row.get("confidence") or "low")
        source_paths = [str(item) for item in (row.get("source_paths") or [])]
        target_path = str(row.get("target_path") or "")
        issue_codes = [str(item) for item in (row.get("issue_codes") or [])]
        requires_merge = bool(row.get("requires_merge"))
        reason = str(row.get("reason") or "")

        if action == "exact_duplicate_covered":
            tasks.append(
                ReclassifyTask(
                    phase="phase1",
                    action="source_already_covered_by_target",
                    confidence=confidence,
                    source_paths=source_paths,
                    target_path=target_path,
                    source_policy="remove_source_after_hash_verify",
                    compile_policy="skip_recompile_exact_duplicate",
                    reason=reason,
                    issue_codes=issue_codes,
                )
            )
            continue

        if action == "merge_stock_duplicates":
            tasks.append(
                ReclassifyTask(
                    phase="phase2",
                    action="reextract_merge_stock_wiki",
                    confidence=confidence,
                    source_paths=source_paths,
                    target_path=target_path,
                    source_policy="remove_source_after_successful_merge",
                    compile_policy="extract_unique_sections_preserve_manual_notes_then_merge",
                    reason=reason,
                    issue_codes=issue_codes,
                )
            )
            continue

        if requires_merge:
            inferred = target_path or (infer_target_for_source(source_paths[0]) if source_paths else "")
            tasks.append(
                ReclassifyTask(
                    phase="phase2" if confidence in {"medium", "high"} else "phase3",
                    action="reextract_classify_to_target_wiki",
                    confidence=confidence,
                    source_paths=source_paths,
                    target_path=inferred,
                    source_policy="remove_source_after_successful_merge",
                    compile_policy="extract_structured_facts_route_to_existing_or_new_canonical_wiki",
                    reason=reason,
                    issue_codes=issue_codes,
                )
            )
            continue

        tasks.append(
            ReclassifyTask(
                phase="phase3",
                action="manual_review",
                confidence=confidence,
                source_paths=source_paths,
                target_path=target_path,
                source_policy="decide_after_review",
                compile_policy="manual",
                reason=reason,
                issue_codes=issue_codes,
            )
        )
    return tasks


def write_jsonl(path: Path, tasks: list[ReclassifyTask]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for task in tasks:
            handle.write(json.dumps(asdict(task), ensure_ascii=False, sort_keys=True) + "\n")


def write_summary(path: Path, tasks: list[ReclassifyTask], root: Path) -> None:
    by_phase = Counter(task.phase for task in tasks)
    by_action = Counter(task.action for task in tasks)
    by_confidence = Counter(task.confidence for task in tasks)
    lines = [
        "# Finance compiled reclassify plan",
        "",
        f"- generated_at: {datetime.now().isoformat(timespec='seconds')}",
        f"- root: `{root}`",
        f"- tasks_total: {len(tasks)}",
        "- quarantine_policy: disabled",
        "- source_policy: after successful extraction/merge, source pages should be removed rather than moved into quarantine",
        "",
        "## By Phase",
    ]
    for key, count in sorted(by_phase.items()):
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## By Action"])
    for key, count in by_action.most_common():
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## By Confidence"])
    for key, count in sorted(by_confidence.items()):
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## First Tasks"])
    for task in tasks[:80]:
        source = ", ".join(f"`{item}`" for item in task.source_paths)
        target = f"`{task.target_path}`" if task.target_path else "`<unresolved>`"
        lines.append(f"- [{task.phase}] {task.action}: {source} -> {target}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build no-quarantine reclassify plan from finance compiled candidates.")
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    rows = load_jsonl(args.candidates)
    tasks = build_tasks(rows)
    run_id = datetime.now().strftime("%Y%m%dT%H%M%S")
    report_dir = args.report_dir.resolve()
    tasks_path = report_dir / f"reclassify-plan-{run_id}.jsonl"
    summary_path = report_dir / f"reclassify-plan-{run_id}.md"
    write_jsonl(tasks_path, tasks)
    write_summary(summary_path, tasks, args.root.resolve())

    payload = {
        "tasks_total": len(tasks),
        "by_phase": dict(Counter(task.phase for task in tasks)),
        "by_action": dict(Counter(task.action for task in tasks)),
        "tasks": str(tasks_path),
        "summary": str(summary_path),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"tasks_total={payload['tasks_total']}")
        print(f"tasks={payload['tasks']}")
        print(f"summary={payload['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
