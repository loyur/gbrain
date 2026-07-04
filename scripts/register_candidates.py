#!/usr/bin/env python3
"""
register_candidates.py — Candidate pool registration for auto-evolution.

Receives structured JSON candidate proposals (e.g. from Zhuque research output)
and writes them to the runtime artifact candidates pool at:

    ~/.hermes/candidates/candidates.json  (sorted by priority, deduplicated)
    ~/.hermes/candidates/index.md         (updated count summary)

Usage:
    python3 scripts/register_candidates.py --candidates /tmp/new_candidates.json
    python3 scripts/register_candidates.py --candidates -   # read from stdin

Input format:
    {
      "source": "zhuque_2026-07-04_research",
      "candidates": [
        {
          "id": "opt-001",
          "target": "auto_evolution_dispatcher.sh: provider prewarm stabilization",
          "priority": 1,
          "risk_tier": "medium",
          "type": "optimization",
          "description": "...",
          "estimated_effort": "2h"
        }
      ]
    }

Runtime artifact (no git tracked).
"""

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

# --- Constants ---
CANDIDATES_DIR = Path.home() / ".hermes" / "candidates"
CANDIDATES_FILE = CANDIDATES_DIR / "candidates.json"
INDEX_FILE = CANDIDATES_DIR / "index.md"
TS_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


def log(msg: str) -> None:
    """Stderr log so stdout stays clean for possible piping."""
    print(f"[register_candidates] {msg}", file=sys.stderr)


def ensure_dir() -> None:
    CANDIDATES_DIR.mkdir(parents=True, exist_ok=True)


def load_existing() -> list[dict]:
    """Load existing candidates from candidates.json, return empty list if absent."""
    if CANDIDATES_FILE.exists():
        try:
            with open(CANDIDATES_FILE, "r") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
            log(f"WARN: candidates.json contains non-list type ({type(data).__name__}), resetting")
        except (json.JSONDecodeError, OSError) as e:
            log(f"WARN: failed to read candidates.json: {e}, resetting")
    return []


def dedup_merge(
    existing: list[dict], new_candidates: list[dict]
) -> list[dict]:
    """
    Merge new candidates into existing list.
    - Same `id` → update (replace with new entry, keeping registration_ts if it had one)
    - New `id` → append
    - Final list sorted by priority ascending (1 = highest), then by id.
    """
    existing_map: dict[str, dict] = {}
    for c in existing:
        cid = c.get("id", "")
        if cid:
            existing_map[cid] = c

    for c in new_candidates:
        cid = c.get("id", "")
        if not cid:
            log(f"WARN: candidate without 'id' field, skipping: {json.dumps(c, ensure_ascii=False)[:200]}")
            continue
        if cid in existing_map:
            # Preserve original registration_ts when updating
            old = existing_map[cid]
            c.setdefault("registration_ts", old.get("registration_ts", ""))
            existing_map[cid] = c
            log(f"Updated existing candidate: {cid}")
        else:
            # Stamp registration timestamp for new candidates
            now = datetime.now().astimezone().strftime(TS_FORMAT)
            c["registration_ts"] = now
            existing_map[cid] = c
            log(f"Registered new candidate: {cid}")

    merged = list(existing_map.values())
    # Sort by priority ascending, then by id
    merged.sort(key=lambda x: (x.get("priority", 99), x.get("id", "")))
    return merged


def write_candidates(candidates: list[dict]) -> None:
    """Write deduplicated, sorted candidates to candidates.json."""
    with open(CANDIDATES_FILE, "w") as f:
        json.dump(candidates, f, ensure_ascii=False, indent=2)
    log(f"Written {len(candidates)} candidate(s) to {CANDIDATES_FILE}")


def update_index(candidates: list[dict]) -> None:
    """Update index.md with current counts and summary."""
    today = date.today().isoformat()

    # Count by risk_tier
    risk_counts: dict[str, int] = {}
    for c in candidates:
        tier = c.get("risk_tier", "unknown")
        risk_counts[tier] = risk_counts.get(tier, 0) + 1

    # Count by type
    type_counts: dict[str, int] = {}
    for c in candidates:
        ctype = c.get("type", "unknown")
        type_counts[ctype] = type_counts.get(ctype, 0) + 1

    risk_summary = ", ".join(
        f"{k}: {v}" for k, v in sorted(risk_counts.items())
    )
    type_summary = ", ".join(
        f"{k}: {v}" for k, v in sorted(type_counts.items())
    )

    content = f"""# Auto-Evolution Candidate Pool Index

> Runtime artifact. Last updated: {today}

## Current State

| Metric | Value |
|---|---|
| Total candidates | {len(candidates)} |
| By risk tier | {risk_summary or "none"} |
| By type | {type_summary or "none"} |

## Priority Top-5

| # | ID | Target | Priority | Risk Tier | Type |
|---|---|---|---|---|---|
"""
    for i, c in enumerate(candidates[:5]):
        content += f"| {i+1} | {c.get('id', '?')} | {c.get('target', '?')[:60]} | {c.get('priority', '?')} | {c.get('risk_tier', '?')} | {c.get('type', '?')} |\n"

    content += f"""
## Notes

- Pool empty >= 3 days → wiki record should flag `need_zhuque_replenish: true`
- Run `scripts/register_candidates.py -h` for usage
"""

    with open(INDEX_FILE, "w") as f:
        f.write(content)
    log(f"Index updated: {INDEX_FILE}")


def load_input(path: str) -> dict:
    """Load JSON from file or stdin."""
    if path == "-":
        raw = sys.stdin.read()
    else:
        with open(path, "r") as f:
            raw = f.read()
    return json.loads(raw)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Register candidates into the auto-evolution candidate pool."
    )
    parser.add_argument(
        "--candidates",
        required=True,
        help="Path to JSON input file, or '-' for stdin",
    )
    args = parser.parse_args()

    data = load_input(args.candidates)
    source = data.get("source", "unknown")
    new_candidates = data.get("candidates", [])

    if not new_candidates:
        log("No candidates in input — nothing to register.")
        return

    log(f"Source: {source}, {len(new_candidates)} candidate(s) to register")

    ensure_dir()
    existing = load_existing()
    merged = dedup_merge(existing, new_candidates)
    write_candidates(merged)
    update_index(merged)

    print(f"Registered {len(new_candidates)} candidate(s) from {source}")
    print(f"Pool now has {len(merged)} total candidate(s)")


if __name__ == "__main__":
    main()
