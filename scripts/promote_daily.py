#!/usr/bin/env python3
"""Daily memory promotion: yesterday daily.md -> memory/mid-term.md

After promotion, also writes pending entries to the Rainevo fusion queue.

After promotion, also runs session summary & cleanup for completed subagent sessions.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

WORKSPACE = Path(os.path.expanduser("~/.hermes"))
MEMORY_DIR = WORKSPACE / "memory"
MID_TERM_FILE = MEMORY_DIR / "mid-term.md"
EVENTS_FILE = MEMORY_DIR / "events.jsonl"
PENDING_JSONL = WORKSPACE / "state" / "rainevo" / "pending_fusion_write.jsonl"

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


def extract_candidates(text: str):
    items = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if any(k.lower() in line.lower() for k in KEYWORDS):
            line = re.sub(r"\s*<!--.*?-->\s*", "", line).strip()
            items.append(line)
    return items


def _load_existing_pending_texts() -> set:
    """Load text field of existing pending entries for dedup."""
    if not PENDING_JSONL.exists():
        return set()
    texts = set()
    for line in PENDING_JSONL.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
            text = entry.get("text", "").strip()
            if text:
                texts.add(text)
        except json.JSONDecodeError:
            continue
    return texts


def main():
    parser = argparse.ArgumentParser(
        description="Promote completed/decision lines from yesterday's daily memory into mid-term.md"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute how many records would be promoted, but do not write anything",
    )
    args = parser.parse_args()

    target_date = datetime.now() - timedelta(days=1)
    daily_file = MEMORY_DIR / f"{target_date.strftime('%Y-%m-%d')}.md"
    if not daily_file.exists():
        print(f"No daily file: {daily_file}")
        return

    content = daily_file.read_text(encoding="utf-8")
    lines = extract_candidates(content)
    if not lines:
        print("No promotable lines found")
        return

    events = load_events()
    promoted_ids = {
        e.get("memory_id")
        for e in events
        if e.get("event_type") == "promote" and e.get("promoted_to") == "mid-term"
    }

    to_promote = []
    seen = set()
    for line_no, raw in enumerate(content.splitlines(), start=1):
        if not any(k.lower() in raw.lower() for k in KEYWORDS):
            continue
        match = re.search(r"memory_id:\s*([^;\s]+)", raw)
        memory_id = match.group(1) if match else None
        cleaned = re.sub(r"\s*<!--.*?-->\s*", "", raw).strip()
        if not cleaned:
            continue
        key = memory_id or cleaned
        if key in seen:
            continue
        if memory_id and memory_id in promoted_ids:
            continue
        seen.add(key)
        to_promote.append((memory_id, cleaned, line_no))

    if not to_promote:
        print("No new promotable records")
        return

    # --- Construct pending fusion_write entries (with dedup) ---
    existing_pending_texts = _load_existing_pending_texts()
    pending_entries = []
    for memory_id, cleaned, line_no in to_promote:
        if cleaned in existing_pending_texts:
            continue
        entry = {
            "text": cleaned,
            "source_memory_id": f"promote:memory/{daily_file.name}:{line_no}",
            "source_file": f"memory/{daily_file.name}",
            "source_type": "promote",
            "user_id": "shared",
        }
        pending_entries.append(entry)
        existing_pending_texts.add(cleaned)  # prevent intra-batch dupes

    if args.dry_run:
        print(f"Dry run - would promote {len(to_promote)} records")
        print(f"Dry run - would write {len(pending_entries)} entries to {PENDING_JSONL}")
        sys.exit(0)

    # --- Write to mid-term.md ---
    MID_TERM_FILE.parent.mkdir(parents=True, exist_ok=True)
    header = f"\n## Daily Promote {target_date.strftime('%Y-%m-%d')}\n"
    with MID_TERM_FILE.open("a", encoding="utf-8") as f:
        f.write(header)
        for memory_id, cleaned, line_no in to_promote:
            suffix = f" <!-- promoted_from: {daily_file}; memory_id: {memory_id} -->" if memory_id else f" <!-- promoted_from: {daily_file} -->"
            f.write(f"- {cleaned.lstrip('- ').strip()}{suffix}\n")

    promoted_at = datetime.now().isoformat()
    for memory_id, cleaned, line_no in to_promote:
        append_event({
            "event_type": "promote",
            "memory_id": memory_id,
            "promoted_to": "mid-term",
            "promoted_at": promoted_at,
            "source_file": str(daily_file),
            "target_file": str(MID_TERM_FILE),
            "text": cleaned,
        })

    # --- Write to pending_fusion_write.jsonl ---
    if pending_entries:
        PENDING_JSONL.parent.mkdir(parents=True, exist_ok=True)
        with PENDING_JSONL.open("a", encoding="utf-8") as f:
            for entry in pending_entries:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    print(f"Promoted {len(to_promote)} records to {MID_TERM_FILE}")
    if pending_entries:
        print(f"Wrote {len(pending_entries)} entries to {PENDING_JSONL}")


def run_session_cleanup(dry_run: bool = False) -> None:
    """Run session summary & cleanup after promotion."""
    script_path = WORKSPACE / "skills" / "rainevo" / "scripts" / "summarize_and_cleanup_sessions.py"
    if not script_path.exists():
        print(f"[SKIP] Session cleanup script not found: {script_path}")
        return

    python_bin = WORKSPACE / "dxwx" / ".venv" / "bin" / "python"
    cmd = [str(python_bin), str(script_path), "--max-sessions", "10"]
    if dry_run:
        cmd.append("--dry-run")

    print("\n--- Running session summary & cleanup ---")
    try:
        result = subprocess.run(
            cmd,
            cwd=str(WORKSPACE),
            capture_output=True,
            text=True,
            timeout=300,
        )
        if result.stdout:
            print(result.stdout.rstrip())
        if result.stderr:
            print(result.stderr.rstrip(), file=sys.stderr)
        if result.returncode != 0:
            print(f"[WARN] Session cleanup exited with code {result.returncode}", file=sys.stderr)
        else:
            print("Session cleanup completed.")
    except subprocess.TimeoutExpired:
        print("[WARN] Session cleanup timed out (300s)", file=sys.stderr)
    except Exception as e:
        print(f"[WARN] Session cleanup failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()

    # Always run session cleanup after promotion (even if promotion had nothing to promote)
    _args = sys.argv[1:]
    dry_run_flag = "--dry-run" in _args
    run_session_cleanup(dry_run=dry_run_flag)
