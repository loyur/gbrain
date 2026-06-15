#!/usr/bin/env python3
"""Safe text-level patch helper for `cron/jobs.json` (2026-06-15).

**Why this exists**

`cron/jobs.json` is written by the runner with `next_run_at / last_run_at /
last_status / state / ...` fields in unicode-escaped form (`\\u4e2d\\u6587`).
A naive `json.loads → json.dumps(data, ensure_ascii=False, indent=2)` rewrite
swaps every escaped Chinese sequence for a direct UTF-8 char, producing
**200+ line phantom diffs** that bury the 1 line of real config change and
break review_gate / 大象 verify.

This script does the **minimum** text-level surgery to delete one job block
(or any other block matched by id) without touching the rest of the file.

**Pitfall 44** (see `references/dispatch-pitfalls-2026-06-14.md`) for the
full reasoning and the 6-step workflow this script slots into.

Usage
-----

1. Copy this script to a working path:

       cp ~/.hermes/skills/devops/hermes-routing-brain/scripts/safe_jobs_json_patch.py \\
          /tmp/safe_jobs_json_patch_<task>.py

2. Edit the `JOB_IDS_TO_DELETE` list and the input/output paths.

3. Run, then **always** verify with:

       git diff --stat cron/jobs.json        # expect ≤50 lines for 1-job delete
       grep -c '<job_id>' cron/jobs.json     # expect 0
       python3 -c 'import json; json.load(open("cron/jobs.json"))'  # must parse

This script does **not** run review_gate, does **not** commit, does **not**
push. Those are the caller's job (and are subject to gates.md).

Why this lives here
-------------------

jobs.json hygiene is a recurring class of work and a real risk vector. Having
a re-runnable, copy-modify-runnable template next to the routing rules
means future agents (and humans) don't have to re-derive the brace-counting
trick from scratch.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# ─── Configuration: edit per task ──────────────────────────────────────────

JOBS_JSON = Path("cron/jobs.json")

# Job ids (uuid strings) to remove. Modify per task.
JOB_IDS_TO_DELETE: list[str] = [
    # "<uuid-1>",
    # "<uuid-2>",
]

# Safety: refuse to run if file is too small (likely wrong path)
MIN_FILE_LINES = 100


# ─── Patch logic: do not edit below unless you understand brace counting ─────


def find_block_bounds(lines: list[str], job_id: str) -> tuple[int, int] | None:
    """Find the start and end line indices (inclusive) of the job block.

    Walks backwards from the `id` line to find the opening `{` of the
    job object, then forward-counts braces to find the matching `}`.

    Returns (start_idx, end_idx) inclusive, or None if not found.
    """
    id_line_idx = None
    for i, line in enumerate(lines):
        # Match `"id": "<uuid>"` but skip other `"id"` matches
        if f'"{job_id}"' in line and ('"id"' in line or '"id" :' in line):
            id_line_idx = i
            break

    if id_line_idx is None:
        return None

    # Walk back to find the opening `{` of this job object.
    # jobs.json uses 4-space indent; job blocks open with `    {` at the
    # same indent as the previous job's closing `},` (which we delete too).
    start_idx = None
    for j in range(id_line_idx, max(0, id_line_idx - 10), -1):
        if lines[j].strip() == "{":
            start_idx = j
            break

    if start_idx is None:
        return None

    # Forward-count braces to find the matching `}`.
    brace_count = 0
    end_idx = None
    for k in range(start_idx, len(lines)):
        for ch in lines[k]:
            if ch == "{":
                brace_count += 1
            elif ch == "}":
                brace_count -= 1
                if brace_count == 0:
                    end_idx = k
                    break
        if end_idx is not None:
            break

    return (start_idx, end_idx) if end_idx is not None else None


def delete_job_block(lines: list[str], job_id: str) -> list[str] | None:
    """Return a new lines list with the given job block removed, or None on miss."""
    bounds = find_block_bounds(lines, job_id)
    if bounds is None:
        return None
    start_idx, end_idx = bounds

    # Also remove the trailing comma on the closing `},` of this block.
    # jobs.json uses `},` (with comma) between blocks and no comma on the last.
    # If the line AFTER the closing `}` is just a comma at the right indent,
    # absorb it into the deletion.
    if end_idx + 1 < len(lines) and lines[end_idx + 1].strip() == ",":
        end_idx += 1
    # Alternative: some files put the comma on the closing `}` line itself
    # (we don't expect this in jobs.json, but handle defensively).
    if lines[end_idx].rstrip().endswith("},") and not lines[end_idx + 1].strip().startswith("{"):
        # closing line is `    },` — strip the comma
        lines[end_idx] = lines[end_idx].rstrip().rstrip(",").rstrip()

    return lines[:start_idx] + lines[end_idx + 1 :]


def main() -> int:
    if not JOB_IDS_TO_DELETE:
        print("ERROR: JOB_IDS_TO_DELETE is empty — nothing to do", file=sys.stderr)
        return 2

    if not JOBS_JSON.exists():
        print(f"ERROR: {JOBS_JSON} not found", file=sys.stderr)
        return 2

    original = JOBS_JSON.read_text(encoding="utf-8")
    original_lines = original.splitlines()

    if len(original_lines) < MIN_FILE_LINES:
        print(
            f"ERROR: {JOBS_JSON} has only {len(original_lines)} lines "
            f"(min {MIN_FILE_LINES}); wrong file?",
            file=sys.stderr,
        )
        return 2

    new_lines = list(original_lines)
    for job_id in JOB_IDS_TO_DELETE:
        result = delete_job_block(new_lines, job_id)
        if result is None:
            print(f"ERROR: job id {job_id} not found in {JOBS_JSON}", file=sys.stderr)
            return 2
        new_lines = result
        print(f"  removed {job_id}")

    # Validate: file must still be valid JSON.
    try:
        json.loads("\n".join(new_lines))
    except json.JSONDecodeError as exc:
        print(f"ERROR: post-patch JSON invalid: {exc}", file=sys.stderr)
        return 2

    # Diff sanity check: line count must drop by ~40 per job, not 200+.
    delta = len(original_lines) - len(new_lines)
    print(
        f"  line delta: {delta} "
        f"(expect ~{40 * len(JOB_IDS_TO_DELETE)} for {len(JOB_IDS_TO_DELETE)} job(s))"
    )
    if delta > 100 * len(JOB_IDS_TO_DELETE):
        print(
            "WARNING: line delta is much larger than expected — "
            "you may have accidentally reformatted the file. "
            "Run `git diff cron/jobs.json | head -30` to inspect.",
            file=sys.stderr,
        )

    JOBS_JSON.write_text("\n".join(new_lines), encoding="utf-8")
    print(f"  wrote {JOBS_JSON} ({len(new_lines)} lines)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
