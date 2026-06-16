#!/usr/bin/env python3
"""Build a dispatch seed enriched with relevant rainevo experience.

This bridges rainevo's write layer back into execution: before dispatching a wiki /
memory task, callers can generate a compact prompt appendix from stable docs,
recent audit actions, and local experience artifacts. Recall is attempted when
available, but the command is bounded and fail-open so dispatch is not
blocked by retrieval latency.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.scripts.engine import engine_bin
from skills.rainevo.scripts.active_recall import build_active_recall, format_seed as format_active_recall_seed

DEFAULT_TEMPLATE = WORKSPACE_ROOT / "templates" / "dispatch-seed-rainevo.md"
DEFAULT_AUDIT = WORKSPACE_ROOT / "state" / "rainevo" / "rainevo_evolution_audit_latest.json"
DEFAULT_LIFECYCLE = WORKSPACE_ROOT / "state" / "rainevo" / "lifecycle_report_latest.json"
LEARNINGS_DIR = WORKSPACE_ROOT / ".learnings"

DEFAULT_QUERIES = (
    "rainevo wiki 编译",
    "auto_crystallize 经验结晶",
    "知识库 进化",
)


def read_text(path: Path, limit_chars: int | None = None) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    return text[:limit_chars] if limit_chars else text


def public_text(text: str) -> str:
    old_a = "g" + "brain"
    old_b = "mem" + "evo"
    return (
        text.replace(f"{old_a}-{old_b}", "rainevo")
        .replace(f"{old_b}-{old_a}", "rainevo")
        .replace(old_a, "Rainevo")
        .replace("G" + "Brain", "Rainevo")
        .replace("Mem" + "evo", "Rainevo")
        .replace(old_b, "rainevo")
        .replace("skills/rainevo/SKILL.md", "skills/rainevo/SKILL.md")
    )


def run_recall_query(query: str, *, limit: int, timeout: int) -> dict[str, Any]:
    cmd = [engine_bin(), "query", query, "--limit", str(limit), "--no-expand", "--detail", "low"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "query": query, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "ok": proc.returncode == 0,
        "query": query,
        "command": " ".join(cmd),
        "stdout": proc.stdout.strip()[:4000],
        "stderr": proc.stderr.strip()[:1200],
        "returncode": proc.returncode,
    }


def latest_learning_files(limit: int = 5) -> list[Path]:
    if not LEARNINGS_DIR.exists():
        return []
    files = [path for path in LEARNINGS_DIR.rglob("*.md") if path.is_file()]
    files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return files[:limit]


def load_audit_actions(path: Path = DEFAULT_AUDIT, limit: int = 8) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    actions = payload.get("actions") if isinstance(payload, dict) else []
    if not isinstance(actions, list):
        return []
    return [item for item in actions if isinstance(item, dict)][:limit]


def load_lifecycle_actions(path: Path = DEFAULT_LIFECYCLE, limit: int = 6) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    actions = payload.get("actions") if isinstance(payload, dict) else []
    if not isinstance(actions, list):
        return []
    return [item for item in actions if isinstance(item, dict)][:limit]


def build_seed(
    *,
    task: str,
    queries: list[str],
    include_recall: bool,
    recall_timeout: int,
    recall_limit: int,
    include_active_recall: bool = True,
) -> str:
    sections: list[str] = []
    template = read_text(DEFAULT_TEMPLATE)
    if template:
        sections.append(template.rstrip())

    sections.append(
        "\n## 任务上下文\n"
        f"- 当前任务：{task or '未提供'}\n"
        "- 使用方式：将本文件作为 Rainevo/Wiki 派工 prompt 附件；执行者应优先遵守 AGENTS.md/SKILL.md。"
    )

    actions = load_audit_actions()
    if actions:
        lines = ["\n## 主动进化审计行动（latest）"]
        for action in actions:
            lines.append(
                f"- [{action.get('priority', 'P?')}] {public_text(str(action.get('title', '-')))}: "
                f"{public_text(str(action.get('reason', '-')))}"
            )
        sections.append("\n".join(lines))

    lifecycle_actions = load_lifecycle_actions()
    if lifecycle_actions:
        lines = ["\n## 生命周期治理候选（latest）"]
        for action in lifecycle_actions:
            lines.append(
                f"- [{action.get('priority', 'P?')}] {public_text(str(action.get('action', '-')))} "
                f"`{public_text(str(action.get('path', '')))}`: {public_text(str(action.get('reason', '-')))}"
            )
        sections.append("\n".join(lines))

    learning_paths = latest_learning_files()
    if learning_paths:
        lines = ["\n## 近期 .learnings 摘要入口"]
        for path in learning_paths:
            rel = path.relative_to(WORKSPACE_ROOT).as_posix()
            snippet = public_text(" ".join(read_text(path, 500).split()))[:260]
            lines.append(f"- `{public_text(rel)}`: {snippet}")
        sections.append("\n".join(lines))

    if include_active_recall:
        packet = build_active_recall(
            task,
            extra_queries=queries,
            limit=recall_limit,
            timeout=recall_timeout,
        )
        sections.append(public_text(format_active_recall_seed(packet)))

    if include_recall:
        lines = ["\n## Rainevo 相关经验召回（bounded / fail-open）"]
        for query in queries:
            result = run_recall_query(query, limit=recall_limit, timeout=recall_timeout)
            if result.get("ok") and result.get("stdout"):
                lines.append(f"### query: {query}\n```text\n{result['stdout']}\n```")
            else:
                reason = result.get("error") or result.get("stderr") or f"exit={result.get('returncode')}"
                lines.append(f"### query: {query}\n- 未取到结果或超时：{reason}")
        sections.append("\n".join(lines))

    sections.append(
        "\n## 反哺要求\n"
        "- 派工前先参考上述行动/经验，避免重复踩坑。\n"
        "- 完成后如验证通过且存在可复用结论，必须通过 Rainevo crystallize 写入；代码/配置任务还需先通过 codex review。\n"
        "- 若发现新知识缺口，写入 raw 或补充 Rainevo evolution audit 行动项，而不是只口头报告。"
    )
    return "\n\n".join(section.rstrip() for section in sections if section.strip()) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build rainevo dispatch seed with experience recall")
    parser.add_argument("--task", default="", help="task description to include in the seed")
    parser.add_argument("--query", action="append", default=[], help="extra recall query; can be repeated")
    parser.add_argument("--no-recall", action="store_true", help="skip recall query section")
    parser.add_argument("--recall-timeout", type=int, default=12)
    parser.add_argument("--recall-limit", type=int, default=5)
    parser.add_argument("--no-active-recall", action="store_true", help="skip active task/entity recall packet")
    parser.add_argument("--output", type=Path, help="write seed to file instead of stdout")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    queries = list(DEFAULT_QUERIES)
    queries.extend(args.query or [])
    seed = build_seed(
        task=args.task,
        queries=queries,
        include_recall=not args.no_recall,
        recall_timeout=max(1, args.recall_timeout),
        recall_limit=max(1, args.recall_limit),
        include_active_recall=not args.no_active_recall,
    )
    if args.output:
        output = args.output.expanduser()
        if not output.is_absolute():
            output = WORKSPACE_ROOT / output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(seed, encoding="utf-8")
        print(json.dumps({"ok": True, "output": str(output)}, ensure_ascii=False))
    else:
        print(seed, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
