#!/usr/bin/env python3
"""自动将 .learnings/ 内容 promote 到统一记忆系统。"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path(__file__).resolve().parents[1])).expanduser().resolve()
LEARNINGS_DIR = Path(os.environ.get("HERMES_LEARNINGS_DIR", HERMES_HOME / ".learnings")).expanduser().resolve()

import sys
sys.path.insert(0, str(HERMES_HOME))

from memory.integrated_memory import append_event, unified_store, _contains_sensitive_memory  # type: ignore

SOURCE_FILES = ["LEARNINGS.md", "ERRORS.md"]
SESSION_ID = "promote-learnings"
MAX_LINES = 12
MAX_CHARS = 1500


def extract_important_lines(content: str) -> list[str]:
    important: list[str] = []
    for raw in content.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("## ", "### ", "- ", "* ", "1. ", "2. ", "3. ", "4. ", "5. ")):
            important.append(line)
            continue
        if any(key in line for key in ["错误", "问题", "教训", "改进", "已解决", "待处理", "风险", "事件"]):
            important.append(line)
    deduped: list[str] = []
    seen = set()
    for line in important:
        if line in seen:
            continue
        seen.add(line)
        deduped.append(line)
    return deduped[:MAX_LINES]


def build_summary(filename: str, lines: list[str]) -> str:
    body = "\n".join(lines)
    text = f"Promoted learnings from {filename} @ {datetime.now().isoformat()}\n\n{body}".strip()
    return text[:MAX_CHARS]


def promote_learnings() -> int:
    if not LEARNINGS_DIR.exists():
        print(f"No learnings directory found: {LEARNINGS_DIR}")
        return 0

    promoted = 0
    for filename in SOURCE_FILES:
        filepath = LEARNINGS_DIR / filename
        if not filepath.exists():
            continue

        content = filepath.read_text(encoding="utf-8")
        important = extract_important_lines(content)
        if not important:
            continue

        summary = build_summary(filename, important)
        if _contains_sensitive_memory(summary):
            append_event({
                "event_type": "promote_blocked",
                "memory_id": None,
                "promoted_at": datetime.now().isoformat(),
                "source_file": str(filepath),
                "target_file": None,
                "text": "[REDACTED: sensitive summary blocked]",
                "status": "blocked",
                "reason": "sensitive_term_detected",
            })
            print(f"⚠ skipped {filename}: sensitive term detected")
            continue

        result = unified_store(
            summary,
            session_id=SESSION_ID,
            internal_mode=True,
            provenance={
                "source": "promote_learnings",
                "learning_file": str(filepath),
                "kind": "learnings_summary",
            },
        )
        append_event({
            "event_type": "promote",
            "memory_id": result.get("memory_id"),
            "promoted_to": "daily-memory",
            "promoted_at": datetime.now().isoformat(),
            "source_file": str(filepath),
            "target_file": result.get("source_file"),
            "text": summary,
            "status": "ok" if not result.get("errors") else "partial",
        })
        promoted += 1
        print(f"✓ promoted {filename}: memory_id={result.get('memory_id')} errors={len(result.get('errors', []))}")

    print(f"\n✅ Learnings promotion complete: {promoted} file(s) promoted")
    return promoted


if __name__ == "__main__":
    raise SystemExit(0 if promote_learnings() >= 0 else 1)
