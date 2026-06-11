#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="${WORKSPACE:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
COMPILED_ROOT="$WORKSPACE/skills/rainevo/memory/MacClaw/finance/compiled"
# 默认保留 60 天，需保留 raw 不变更。
RETENTION_DAYS="60"
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: wiki_daily_info_essay_retention_cleanup_saturday.sh [--apply|--dry-run] [--days N]

清理 finance/compiled 下两个序列目录中的过期 compiled md：
  - 每日信息汇总/YYYY-MM-DD.md
  - 每日信息汇总/2026-WN.md（ISO 周）
  - 小作文/YYYY-MM-DD.md
  - 小作文/2026-WN.md（ISO 周）

默认行为：执行清理（非 dry-run）；支持 --dry-run 预演。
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
    -d|--days|--retention-days)
      if [[ $# -lt 2 ]]; then
        echo "--days requires a number" >&2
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
      usage
      exit 2
      ;;
  esac
done

if ! [[ "$RETENTION_DAYS" =~ ^[0-9]+$ ]]; then
  echo "Retention days must be a non-negative integer" >&2
  exit 2
fi

python3 - "$WORKSPACE" "$RETENTION_DAYS" "$DRY_RUN" "$COMPILED_ROOT" <<'PY'
from __future__ import annotations

import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

workspace = Path(sys.argv[1])
retention_days = int(sys.argv[2])
dry_run = bool(int(sys.argv[3]))
compiled_root = Path(sys.argv[4])

if not compiled_root.exists():
    print(f"[FATAL] compiled_root not found: {compiled_root}", file=sys.stderr)
    raise SystemExit(1)

categories = ["每日信息汇总", "小作文"]
cutoff = date.today() - timedelta(days=retention_days)

today_iso = date.today().isoformat()

date_re = re.compile(r"^(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})$")
week_re = re.compile(r"^(?P<y>\d{4})-W(?P<w>\d{1,2})$")

def parse_date_from_name(name: str) -> date | None:
    m = date_re.fullmatch(name)
    if m:
        try:
            return date.fromisoformat(name)
        except ValueError:
            return None

    m = week_re.fullmatch(name)
    if m:
        try:
            return date.fromisocalendar(int(m.group("y")), int(m.group("w")), 1)
        except ValueError:
            return None
    return None


def analyze_dir(category: str) -> tuple[int, int, list[tuple[Path, date]], int]:
    base = compiled_root / category
    if not base.exists():
        print(f"[WARN] category dir not found: {base}")
        return 0, 0, [], 0

    matched_total = 0
    retain_count = 0
    to_delete: list[tuple[Path, date]] = []
    skipped_non_standard = 0

    for path in sorted(base.glob("*.md")):
        # raw 文件与异常入口不应落在 compiled 的 category 目录，这里仍用目录白名单兜底
        if "/raw/" in str(path):
            continue

        parsed = parse_date_from_name(path.stem)
        if parsed is None:
            skipped_non_standard += 1
            continue

        matched_total += 1
        if parsed < cutoff:
            to_delete.append((path, parsed))
        else:
            retain_count += 1

    return matched_total, retain_count, to_delete, skipped_non_standard

all_to_delete: list[tuple[Path, date, str]] = []
summary = {}
total_kept = 0
total_matched = 0
total_skipped = 0

for category in categories:
    matched, kept, to_delete, skipped = analyze_dir(category)
    summary[category] = {
        "matched": matched,
        "kept": kept,
        "to_delete": [path for path, _ in to_delete],
        "skipped_non_standard": skipped,
    }
    total_matched += matched
    total_kept += kept
    total_skipped += skipped
    for item in to_delete:
        all_to_delete.append((item[0], item[1], category))

# 按路径排序，便于审计
all_to_delete.sort(key=lambda x: (x[2], x[0].name))

print(f"workspace={workspace}")
print(f"compiled_root={compiled_root}")
print(f"categories={','.join(categories)}")
print(f"retention_days={retention_days}")
print(f"cutoff={cutoff.isoformat()} (strictly older than this)")
print(f"as_of={today_iso}")
print(f"mode={'DRY-RUN' if dry_run else 'APPLY'}")
print(f"matched_compiled_count={total_matched}")
print(f"non_standard_compiled_skipped={total_skipped}")
print(f"to_delete_count={len(all_to_delete)}")
print(f"retained_count={total_kept}")

if all_to_delete:
    print("deleted_files:")
for path, parsed, category in all_to_delete:
    print(f" - [{category}] {parsed.isoformat()} {path}")

deleted_ok = True
for path, parsed, category in all_to_delete:
    if not dry_run:
        try:
            path.unlink()
        except OSError as exc:
            print(f"[WARN] failed to delete {path}: {exc}", file=sys.stderr)
            deleted_ok = False

if dry_run:
    print("DRY-RUN completed; no files were deleted.")
elif not all_to_delete:
    print("No files matched retention window for deletion.")
elif deleted_ok:
    print("APPLY completed.")

sys.exit(0)
PY
