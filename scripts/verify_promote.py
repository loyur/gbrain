#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Verify that promote_daily.py ran successfully.

Checks:
1. If yesterday's daily file doesn't exist → PASS (nothing to promote)
2. If daily file has promotable lines → mid-term.md must contain
   at least one entry promoted from yesterday's file
3. If daily file exists but has no promotable lines → PASS

Exit codes:
  0 = verify passed
  1 = verify failed (promote likely did not run or wrote nothing)
"""
import argparse
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

WORKSPACE = Path(os.path.expanduser("~/.hermes"))
MEMORY_DIR = WORKSPACE / "memory"
MID_TERM_FILE = MEMORY_DIR / "mid-term.md"

KEYWORDS = ("完成", "已完成", "决策", "决定", "结论", "DONE", "[x]", "✅")


def main():
    target_date = datetime.now() - timedelta(days=1)
    date_str = target_date.strftime("%Y-%m-%d")
    daily_file = MEMORY_DIR / f"{date_str}.md"

    # Case 1: no daily file → nothing to promote, pass
    if not daily_file.exists():
        print(f"VERIFY:PASS no daily file ({date_str}), nothing to verify")
        sys.exit(0)

    # Case 2: daily file exists, check for promotable lines
    content = daily_file.read_text(encoding="utf-8")
    has_promotable = any(
        k.lower() in line.lower()
        for line in content.splitlines()
        for k in KEYWORDS
    )

    if not has_promotable:
        print(f"VERIFY:PASS no promotable lines in {date_str}")
        sys.exit(0)

    # Case 3: promotable lines exist → verify mid-term.md was updated
    if not MID_TERM_FILE.exists():
        print(f"VERIFY:FAIL mid-term.md missing after promote for {date_str}")
        sys.exit(1)

    mid_term = MID_TERM_FILE.read_text(encoding="utf-8")
    # Look for promotion header or promoted_from marker for yesterday
    pattern = re.compile(
        rf"(Daily Promote {date_str}|promoted_from:.*{date_str})"
    )
    if pattern.search(mid_term):
        print(f"VERIFY:PASS found promotion entries for {date_str}")
        sys.exit(0)
    else:
        print(f"VERIFY:FAIL no promotion entries found for {date_str} in mid-term.md")
        sys.exit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Verify that promote_daily.py ran successfully."
    )
    parser.parse_args()
    main()
