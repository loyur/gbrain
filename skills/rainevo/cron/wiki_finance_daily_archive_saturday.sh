#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="${WORKSPACE:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
FINANCE_ROOT="$WORKSPACE/skills/rainevo/memory/macwiki/finance"
ARCHIVE_ROOT="$FINANCE_ROOT/archive"
RETENTION_DAYS="15"
DRY_RUN=0
CATEGORIES=("每日信息汇总" "散户情绪")

usage() {
  cat <<'EOF'
Usage: wiki_finance_daily_archive_saturday.sh [--apply|--dry-run] [--days N] [--categories a b]

归档 macwiki/finance 下时间序列 board 中超过保留窗口的 compiled md 到 archive/：
- 每日信息汇总/YYYY-MM-DD.md          → archive/{YYYY年M月}/每日信息汇总/{原名}
- 每日信息汇总/YYYY-WN.md（ISO 周）
- 散户情绪/YYYY-MM-DD.md                → archive/{YYYY年M月}/散户情绪/{原名}

归档目录按文件自身日期的年月组织（不补零，如 2026年6月）。
幂等：目标已存在则跳过并告警，不覆盖；移动而非删除，archive 永久保留。
raw 文件不在本脚本范围内。

默认行为：执行归档（非 dry-run）。
默认保留：近 15 天（含今天）。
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
    --categories)
      shift
      CATEGORIES=()
      while [[ $# -gt 0 ]] && [[ "$1" != --* ]]; do
        CATEGORIES+=("$1")
        shift
      done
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

if [[ ${#CATEGORIES[@]} -eq 0 ]]; then
  echo "No categories specified" >&2
  exit 2
fi

# bash 数组每个元素作为独立 argv 传递（类别名无空格，安全）
python3 - "$RETENTION_DAYS" "$DRY_RUN" "$FINANCE_ROOT" "$ARCHIVE_ROOT" "${CATEGORIES[@]}" <<'PY'
from __future__ import annotations

import os
import re
import sys
import shutil
from datetime import date, timedelta
from pathlib import Path

retention_days = int(sys.argv[1])
dry_run = bool(int(sys.argv[2]))
finance_root = Path(sys.argv[3])
archive_root = Path(sys.argv[4])
categories = [a for a in sys.argv[5:] if a]

# 结构性文件名：跳过，不参与归档
STRUCTURAL_STEMS = {"index", "log", "README"}
# 散户情绪 crawler inbound 文件（非日期序列），跳过
INBOUND_PREFIX = "wechat-inbound-"

if not finance_root.exists():
    print(f"[FATAL] finance root not found: {finance_root}", file=sys.stderr)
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


def month_bucket(d: date) -> str:
    """文件自身日期的年月桶，不补零：2026年6月"""
    return f"{d.year}年{d.month}月"


def is_structural(stem: str) -> bool:
    if stem in STRUCTURAL_STEMS:
        return True
    if stem.startswith(INBOUND_PREFIX):
        return True
    return False


print(f"finance_root={finance_root}")
print(f"archive_root={archive_root}")
print(f"categories={categories}")
print(f"retention_days={retention_days}")
print(f"cutoff={cutoff.isoformat()} (含今天起向前 {retention_days} 天)")
print(f"dry_run={dry_run}")
print("=" * 60)

total_archived = 0
total_skipped_exists = 0
total_kept = 0
total_skipped_non_date = 0
failed = False

for cat in categories:
    board_dir = finance_root / cat
    print(f"\n--- {cat} ---")
    if not board_dir.exists():
        print(f"[WARN] board dir not found, skip: {board_dir}")
        continue

    matched = 0
    kept = 0
    archived = 0
    skipped_exists = 0
    skipped_non_date = 0
    to_archive: list[tuple[Path, date, Path]] = []

    for path in sorted(board_dir.glob("*.md")):
        stem = path.stem
        if is_structural(stem):
            skipped_non_date += 1
            continue
        parsed = parse_date_from_stem(stem)
        if parsed is None:
            skipped_non_date += 1
            continue
        matched += 1
        if parsed < cutoff:
            dest = archive_root / month_bucket(parsed) / cat / path.name
            to_archive.append((path, parsed, dest))
        else:
            kept += 1

    print(f"matched={matched} kept={kept} to_archive={len(to_archive)} skipped_non_date={skipped_non_date}")

    for path, parsed, dest in to_archive:
        rel_src = path.relative_to(finance_root)
        rel_dest = dest.relative_to(finance_root)
        if dest.exists():
            print(f"SKIP_EXISTS {rel_dest} (src {rel_src} parsed_date={parsed.isoformat()})")
            skipped_exists += 1
            continue
        if dry_run:
            print(f"DRY_ARCHIVE {rel_src} -> {rel_dest} parsed_date={parsed.isoformat()}")
            archived += 1
            continue
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(dest))
            print(f"ARCHIVE {rel_src} -> {rel_dest} parsed_date={parsed.isoformat()}")
            archived += 1
        except OSError as exc:
            failed = True
            print(f"[ERROR] failed to move {path} -> {dest}: {exc}", file=sys.stderr)

    total_archived += archived
    total_skipped_exists += skipped_exists
    total_kept += kept
    total_skipped_non_date += skipped_non_date
    print(f"board_summary: archived={archived} skipped_exists={skipped_exists} kept={kept}")

print("\n" + "=" * 60)
print(f"TOTAL archived={total_archived} skipped_exists={total_skipped_exists} kept={total_kept} skipped_non_date={total_skipped_non_date}")
if dry_run:
    print("DRY-RUN completed; no files were moved.")
elif total_archived == 0 and total_skipped_exists == 0:
    print("No files matched retention window for archiving.")
elif not failed:
    print("APPLY completed.")
else:
    sys.exit(1)
PY
