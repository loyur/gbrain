#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="${WORKSPACE:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
COMPILED_ROOT="$WORKSPACE/skills/rainevo/memory/MacClaw/finance/compiled"
RETENTION_DAYS="30"
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: wiki_daily_info_essay_retention_cleanup_saturday.sh [--apply|--dry-run] [--days N]

清理 finance/compiled/每日信息汇总 中超过保留窗口的 compiled md：
- 每日信息汇总/YYYY-MM-DD.md
- 每日信息汇总/YYYY-WN.md（ISO 周）

默认行为：执行清理（非 dry-run）；raw 文件不在本脚本范围内。
默认保留：近 30 天（含今天）。
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --apply)
      DRY_RUN=0
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --days)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for --days" >&2
        usage >&2
        exit 2
      fi
      RETENTION_DAYS="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! [[ "$RETENTION_DAYS" =~ ^[0-9]+$ ]] || [[ "$RETENTION_DAYS" -lt 1 ]]; then
  echo "Retention days must be a positive integer" >&2
  exit 2
fi

python3 - "$RETENTION_DAYS" "$DRY_RUN" "$COMPILED_ROOT" <<'PY'
from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from pathlib import Path

retention_days = int(sys.argv[1])
dry_run = bool(int(sys.argv[2]))
compiled_root = Path(sys.argv[3])
daily_dir = compiled_root / "每日信息汇总"

if not daily_dir.exists():
    print(f"[FATAL] daily info directory not found: {daily_dir}", file=sys.stderr)
    sys.exit(1)

cutoff = date.today() - timedelta(days=retention_days - 1)
date_re = re.compile(r"^(?P<ymd>\d{4}-\d{2}-\d{2})(?:-.+)?$")
week_re = re.compile(r"^(?P<year>\d{4})-W(?P<week>\d{1,2})(?:-.+)?$")


def parse_date_from_stem(stem: str) -> date | None:
    if match := date_re.fullmatch(stem):
        try:
            return date.fromisoformat(match.group("ymd"))
        except ValueError:
            return None
    if match := week_re.fullmatch(stem):
        try:
            return date.fromisocalendar(
                int(match.group("year")),
                int(match.group("week")),
                1,
            )
        except ValueError:
            return None
    return None


matched = 0
kept = 0
skipped_non_standard = 0
to_delete: list[tuple[Path, date]] = []

for path in sorted(daily_dir.glob("*.md")):
    parsed = parse_date_from_stem(path.stem)
    if parsed is None:
        skipped_non_standard += 1
        continue
    matched += 1
    if parsed < cutoff:
        to_delete.append((path, parsed))
    else:
        kept += 1

print(f"compiled_root={compiled_root}")
print(f"daily_dir={daily_dir}")
print(f"retention_days={retention_days}")
print(f"cutoff={cutoff.isoformat()}")
print(f"dry_run={dry_run}")
print(f"matched={matched}")
print(f"kept={kept}")
print(f"to_delete={len(to_delete)}")
print(f"skipped_non_standard={skipped_non_standard}")

deleted_ok = True
for path, parsed in to_delete:
    rel = path.relative_to(compiled_root)
    if dry_run:
        print(f"DRY_DELETE {rel} parsed_date={parsed.isoformat()}")
        continue
    try:
        path.unlink()
        print(f"DELETE {rel} parsed_date={parsed.isoformat()}")
    except OSError as exc:
        deleted_ok = False
        print(f"[ERROR] failed to delete {path}: {exc}", file=sys.stderr)

if dry_run:
    print("DRY-RUN completed; no files were deleted.")
elif not to_delete:
    print("No files matched retention window for deletion.")
elif deleted_ok:
    print("APPLY completed.")
else:
    sys.exit(1)
PY
