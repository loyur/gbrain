#!/usr/bin/env python3
"""
weekly_chinese_summary.py — Collect "## 中文摘要" sections from the week's
auto-evolution wiki records and produce a consolidated markdown report.

Usage:
    python3 scripts/weekly_chinese_summary.py         # current week (Mon-Sun)
    python3 scripts/weekly_chinese_summary.py --week 2026-07-04   # specific week

Schedule recommendation: Sunday 18:00 (0 18 * * 0) — harvest the week's summaries.
"""

import argparse
import re
import sys
from datetime import date, timedelta
from pathlib import Path

WIKI_DIR = Path.home() / ".hermes" / "skills" / "rainevo" / "memory" / "macwiki" / "ai" / "自动进化"


def log(msg: str) -> None:
    print(f"[weekly-summary] {msg}", file=sys.stderr)


def get_week_range(ref_date: date) -> tuple[date, date]:
    """Return (monday, sunday) for the ISO week containing ref_date."""
    # iso weekday: 1=Mon ... 7=Sun
    iso_weekday = ref_date.isoweekday()
    monday = ref_date - timedelta(days=iso_weekday - 1)
    sunday = monday + timedelta(days=6)
    return monday, sunday


def extract_chinese_summary(content: str):
    """Extract the text under '## 中文摘要' (Chinese summary) header."""
    # Match after "## 中文摘要" up to the next heading or end of file
    match = re.search(
        r"##\s*中文摘要\s*\n(.*?)(?=\n##\s|\Z)",
        content,
        re.DOTALL,
    )
    if match:
        text = match.group(1).strip()
        return text if text else None
    return None


def gather_weekly_summaries(
    monday: date, sunday: date
) -> list[dict]:
    """Scan wiki directory for files between monday and sunday, extract summaries."""
    records: list[dict] = []

    if not WIKI_DIR.exists():
        log(f"Wiki directory does not exist: {WIKI_DIR}")
        return records

    for fpath in sorted(WIKI_DIR.glob("*.md")):
        if fpath.name == "index.md":
            continue

        # Parse date from filename (YYYY-MM-DD.md)
        try:
            file_date = date.fromisoformat(fpath.stem)
        except ValueError:
            continue

        if not (monday <= file_date <= sunday):
            continue

        try:
            content = fpath.read_text(encoding="utf-8")
        except OSError as e:
            log(f"Failed to read {fpath.name}: {e}")
            continue

        # Extract outcome
        outcome_match = re.search(r"^- outcome:\s*(\S+)", content, re.MULTILINE)
        outcome = outcome_match.group(1) if outcome_match else "unknown"

        # Extract target
        target_match = re.search(r"^- target:\s*(.+)", content, re.MULTILINE)
        target = target_match.group(1).strip() if target_match else "—"

        summary = extract_chinese_summary(content) or "（无中文摘要）"

        records.append(
            {
                "date": file_date.isoformat(),
                "outcome": outcome,
                "target": target,
                "summary": summary,
            }
        )

    return records


def generate_report(
    monday: date,
    sunday: date,
    records: list[dict],
) -> str:
    """Generate the weekly Chinese summary report."""
    lines = [
        f"# 自动进化周报 — {monday} ~ {sunday}",
        "",
        f"共 {len(records)} 个运行记录。",
        "",
    ]

    if not records:
        lines.append("本周无自动进化运行记录。")
        lines.append("")
        return "\n".join(lines)

    # Count by outcome
    outcome_counts: dict[str, int] = {}
    for r in records:
        oc = r["outcome"]
        outcome_counts[oc] = outcome_counts.get(oc, 0) + 1

    lines.append("## 概览")
    lines.append("")
    lines.append("| 指标 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| 总运行次数 | {len(records)} |")
    for oc, cnt in sorted(outcome_counts.items()):
        lines.append(f"| {oc} | {cnt} |")
    lines.append("")

    lines.append("## 逐日摘要")
    lines.append("")
    for r in records:
        lines.append(f"### {r['date']}")
        lines.append("")
        lines.append(f"- **outcome**: {r['outcome']}")
        lines.append(f"- **target**: {r['target']}")
        lines.append(f"- **中文摘要**：{r['summary']}")
        lines.append("")

    lines.append("---")
    lines.append(f"*自动生成于 {date.today().isoformat()}*")
    lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect Chinese summaries from this week's auto-evolution wiki records."
    )
    parser.add_argument(
        "--week",
        default=None,
        help="Reference date in YYYY-MM-DD format to determine ISO week (default: today)",
    )
    args = parser.parse_args()

    ref_date = date.fromisoformat(args.week) if args.week else date.today()
    monday, sunday = get_week_range(ref_date)

    log(f"Scanning week {monday} ~ {sunday} in {WIKI_DIR}")

    records = gather_weekly_summaries(monday, sunday)
    log(f"Found {len(records)} record(s) with summaries")

    report = generate_report(monday, sunday, records)
    print(report)

    log("Report generated.")


if __name__ == "__main__":
    main()
