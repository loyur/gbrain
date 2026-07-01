#!/usr/bin/env python3
"""Query past auto-evolution wiki records for direction dedup."""
import argparse, json, re, sys
from datetime import datetime, timedelta
from pathlib import Path

WIKI_DIR = Path.home() / ".hermes" / "skills" / "rainevo" / "memory" / "macwiki" / "ai" / "自动进化"


def parse_wiki_entry(content: str, date_str: str) -> dict:
    """Extract target, outcome, mode from a wiki markdown entry."""
    entry = {"date": date_str, "target": None, "outcome": None, "mode": None}
    for line in content.split("\n"):
        m = re.match(r"-\s*target:\s*(.+)", line)
        if m:
            entry["target"] = m.group(1).strip()
        m = re.match(r"-\s*outcome:\s*(.+)", line)
        if m:
            entry["outcome"] = m.group(1).strip()
        m = re.match(r"-\s*mode:\s*(.+)", line)
        if m:
            entry["mode"] = m.group(1).strip()
    return entry


def main():
    parser = argparse.ArgumentParser(description="Query tried auto-evolution directions")
    parser.add_argument("--keyword", help="Keyword to search in targets")
    parser.add_argument("--days", type=int, default=30, help="Days to look back (default: 30)")
    parser.add_argument("--format", choices=["json", "table"], default="table", help="Output format")
    parser.add_argument("--list-all", action="store_true", help="List all targets with outcomes")
    parser.add_argument("--verbose", action="store_true", help="Show wiki dir and debug info")
    args = parser.parse_args()

    cutoff = datetime.now() - timedelta(days=args.days)
    entries = []

    if not WIKI_DIR.exists():
        print(f"WARNING: wiki directory not found: {WIKI_DIR}", file=sys.stderr)
        if args.format == "json":
            print("[]")
        else:
            print(f"No matching entries found (keyword: {args.keyword or 'all'}, days: {args.days})")
        return

    if args.verbose:
        print(f"Wiki dir: {WIKI_DIR}", file=sys.stderr)

    for md_file in sorted(WIKI_DIR.glob("*.md"), reverse=True):
        if md_file.name == "index.md":
            continue
        # Parse date from filename YYYY-MM-DD.md
        date_match = re.match(r"(\d{4}-\d{2}-\d{2})\.md$", md_file.name)
        if not date_match:
            continue
        file_date = datetime.strptime(date_match.group(1), "%Y-%m-%d")
        if file_date < cutoff:
            continue
        content = md_file.read_text(encoding="utf-8")
        entry = parse_wiki_entry(content, date_match.group(1))
        entries.append(entry)

    # Filter by keyword if specified
    if args.keyword:
        kw = args.keyword.lower()
        entries = [e for e in entries if e["target"] and kw in e["target"].lower()]

    if args.format == "json":
        print(json.dumps(entries, ensure_ascii=False, indent=2))
    else:
        # Table format
        if not entries:
            print(f"No matching entries found (keyword: {args.keyword or 'all'}, days: {args.days})")
            return
        print(f"| Date | Mode | Outcome | Target |")
        print(f"|------|------|---------|--------|")
        for e in entries:
            target = (e["target"] or "")[:60]
            outcome = e["outcome"] or "-"
            mode = e["mode"] or "-"
            print(f"| {e['date']} | {mode} | {outcome} | {target} |")


if __name__ == "__main__":
    main()
