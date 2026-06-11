#!/usr/bin/env python3
"""Weekly memory promotion: recent mid-term.md -> MEMORY.md"""
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

WORKSPACE = Path(os.path.expanduser("~/.hermes"))
MEMORY_DIR = WORKSPACE / "memory"
MID_TERM_FILE = MEMORY_DIR / "mid-term.md"
LONG_TERM_FILE = WORKSPACE / "MEMORY.md"
EVENTS_FILE = MEMORY_DIR / "events.jsonl"

KEYWORDS = ("完成", "已完成", "决策", "决定", "结论", "DONE", "[x]", "✅")


def load_events():
    if not EVENTS_FILE.exists():
        return []
    events = []
    for line in EVENTS_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def append_event(event: dict):
    with EVENTS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


def main():
    if not MID_TERM_FILE.exists():
        print(f"No mid-term file: {MID_TERM_FILE}")
        return

    lines = MID_TERM_FILE.read_text(encoding="utf-8").splitlines()
    cutoff = datetime.now() - timedelta(days=7)
    events = load_events()
    promoted_ids = {
        e.get("memory_id")
        for e in events
        if e.get("event_type") == "promote" and e.get("promoted_to") == "MEMORY"
    }

    collected = []
    current_date = None
    for raw in lines:
        line = raw.strip()
        if line.startswith("## Daily Promote "):
            date_str = line.replace("## Daily Promote ", "").strip()
            try:
                current_date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                current_date = None
            continue
        if not line.startswith("-"):
            continue
        if current_date and current_date < cutoff:
            continue
        if not any(k.lower() in line.lower() for k in KEYWORDS):
            continue
        match = re.search(r"memory_id:\s*([^;\s]+)", line)
        memory_id = match.group(1) if match else None
        if memory_id and memory_id in promoted_ids:
            continue
        cleaned = re.sub(r"\s*<!--.*?-->\s*", "", line).strip()
        collected.append((memory_id, current_date.strftime('%Y-%m-%d') if current_date else None, cleaned))

    if not collected:
        print("No weekly promotable records")
        return

    LONG_TERM_FILE.parent.mkdir(parents=True, exist_ok=True)
    week_label = datetime.now().strftime("%Y-%m-%d")
    with LONG_TERM_FILE.open("a", encoding="utf-8") as f:
        f.write(f"\n## Weekly Promote {week_label}\n")
        for memory_id, source_date, cleaned in collected:
            prefix = f"[{source_date}] " if source_date else ""
            suffix = f" <!-- promoted_from: {MID_TERM_FILE}; memory_id: {memory_id} -->" if memory_id else f" <!-- promoted_from: {MID_TERM_FILE} -->"
            f.write(f"- {prefix}{cleaned.lstrip('- ').strip()}{suffix}\n")

    promoted_at = datetime.now().isoformat()
    for memory_id, source_date, cleaned in collected:
        append_event({
            "event_type": "promote",
            "memory_id": memory_id,
            "promoted_to": "MEMORY",
            "promoted_at": promoted_at,
            "source_file": str(MID_TERM_FILE),
            "target_file": str(LONG_TERM_FILE),
            "source_date": source_date,
            "text": cleaned,
        })

    print(f"Promoted {len(collected)} records to {LONG_TERM_FILE}")


if __name__ == "__main__":
    main()
