#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Backward-compatible wrapper for the unified rainevo weekly distill entrypoint.

All domain-specific distillation logic lives in
`skills/rainevo/scripts/distill_weekly_wiki.py --domain {finance,ai}`.
This wrapper only resolves the default finance inbox date and delegates.

Data flow clarification (FINAL-fusion-plan P0-5):
- weekly distill is responsible for **weekly-level compression & governance**
  (inbox JSONL → Layer 1 theme pages + sector README sync + archive)
- long-term atomic memories entering gbrain go through the **fusion queue**
  (state/rainevo/pending_fusion_write.jsonl) as the canonical entry
- if weekly distill produces new long-term atomic memories, they MUST also
  enqueue via the same fusion_write path (not bypass to gbrain directly)
- weekly distill does NOT read from MEMORY.md directly; it is driven by
  inbox files under memory/knowledge/investment/_distill/inbox/
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Optional

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
INBOX_DIR = WORKSPACE_ROOT / "memory" / "knowledge" / "investment" / "_distill" / "inbox"
WIKI_SCRIPT = WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / "distill_weekly_wiki.py"
VALID_DOMAINS = ("finance", "ai")


def _latest_inbox_date() -> Optional[str]:
    if not INBOX_DIR.exists():
        return None
    dates = []
    for p in INBOX_DIR.glob("*.jsonl"):
        stem = p.stem.strip()
        if len(stem) == 8 and stem.isdigit():
            dates.append(stem)
    if not dates:
        return None
    return sorted(dates)[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Delegate to unified distill_weekly_wiki.py entrypoint")
    parser.add_argument("--date", help="Explicit distill date (YYYYMMDD)")
    parser.add_argument("--domain", choices=VALID_DOMAINS, default="finance", help="Wiki domain, default finance")
    args = parser.parse_args()

    if not WIKI_SCRIPT.exists():
        print(f"[ERROR] missing distill script: {WIKI_SCRIPT}", file=sys.stderr)
        return 2

    date = (args.date or "").strip() or (_latest_inbox_date() if args.domain == "finance" else "")
    if args.domain == "finance" and not date:
        print("[INFO] component=distill_weekly_wrapper domain=finance no inbox date found; skip weekly distill")
        print("[OK] component=distill_weekly_wrapper domain=finance distill_weekly primary wrapper finished")
        return 0

    cmd = [sys.executable, str(WIKI_SCRIPT), "--domain", args.domain]
    if date:
        cmd.extend(["--date", date])
    print(f"[RUN] component=distill_weekly_wrapper distill_weekly_wiki --domain {args.domain}" + (f" --date {date}" if date else ""))
    result = subprocess.run(cmd, cwd=str(WORKSPACE_ROOT), check=False)
    if result.returncode == 0:
        print(f"[OK] component=distill_weekly_wrapper domain={args.domain} distill_weekly primary wrapper finished")
    else:
        print(f"[FAIL] component=distill_weekly_wrapper domain={args.domain} distill_weekly primary wrapper rc={result.returncode}", file=sys.stderr)
    return int(result.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
