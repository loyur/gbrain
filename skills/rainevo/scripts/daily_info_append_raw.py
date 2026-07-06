#!/usr/bin/env python3
"""Stage lossless daily-info part archives for the daily LLM compiler."""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

def _find_workspace_root(start):
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    return Path(__file__).resolve().parents[3]

WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
STATE_ROOT = WORKSPACE_ROOT / "state" / "daily_info"
_CANDIDATE_PAGE_ROOTS = [
    WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/finance/每日信息汇总",
    WORKSPACE_ROOT / "skills/rainevo/memory/macclaw/finance/compiled/每日信息汇总",
]
DEFAULT_PAGE_ROOT = next((p for p in _CANDIDATE_PAGE_ROOTS if p.exists()), _CANDIDATE_PAGE_ROOTS[0])
DEFAULT_RAW_PAGE_ROOT = STATE_ROOT


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stage lossless daily-info parts for LLM daily compile.")
    parser.add_argument("--date", dest="target_date", help="YYYY-MM-DD, default today")
    parser.add_argument("--window", choices=("morning", "midday", "afternoon", "evening"), required=True)
    parser.add_argument("--state-root", default=str(STATE_ROOT))
    parser.add_argument("--page-root", default=str(DEFAULT_PAGE_ROOT), help="Compatibility only; not written.")
    parser.add_argument("--raw-page-root", default=None)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def resolve_date(raw: str | None) -> str:
    return raw or date.today().isoformat()


def window_label(window: str) -> str:
    return {
        "morning": "早间",
        "midday": "中午",
        "afternoon": "下午",
        "evening": "晚间",
    }[window]


def marker_start(target_date: str, window: str) -> str:
    return f"<!-- daily-info-raw:start date={target_date} window={window} -->"


def marker_end(target_date: str, window: str) -> str:
    return f"<!-- daily-info-raw:end date={target_date} window={window} -->"


def load_summary(day_dir: Path, window: str) -> dict:
    summary_path = day_dir / f"{window}.summary.json"
    if not summary_path.exists():
        raise FileNotFoundError(f"summary not found: {summary_path}")
    return json.loads(summary_path.read_text(encoding="utf-8"))


def roman_suffix_value(path: Path, prefix: str) -> int:
    suffix = path.stem.removeprefix(prefix)
    values = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total = 0
    previous = 0
    for char in reversed(suffix):
        value = values.get(char, 0)
        if value < previous:
            total -= value
        else:
            total += value
            previous = value
    return total


def roman_shard_paths(day_dir: Path, window: str, suffix: str) -> list[Path]:
    roman_chars = set("IVXLCDM")
    paths = [
        path
        for path in day_dir.glob(f"{window}[IVXLCDM]*.{suffix}")
        if (
            path.stem.startswith(window)
            and path.stem.removeprefix(window)
            and set(path.stem.removeprefix(window)).issubset(roman_chars)
        )
    ]
    return sorted(paths, key=lambda path: roman_suffix_value(path, window))


def part_paths(day_dir: Path, window: str) -> list[Path]:
    roman_parts = roman_shard_paths(day_dir, window, "md")
    if roman_parts:
        return roman_parts
    legacy_dir = day_dir / f"{window}.parts"
    return sorted(legacy_dir.glob("part-*.md")) if legacy_dir.is_dir() else []


def jsonl_paths(day_dir: Path, window: str) -> list[Path]:
    roman_parts = roman_shard_paths(day_dir, window, "jsonl")
    if roman_parts:
        return roman_parts
    legacy_dir = day_dir / f"{window}.parts"
    return sorted(legacy_dir.glob("part-*.jsonl")) if legacy_dir.is_dir() else []


def _split_multistock_content(
    content: str,
    stock_codes: list[str],
    stock_names: list[str],
    group_name: str,
    source: str,
    msg_id: int | str,
    pub_date: str,
    wiki_root: Path,
) -> list[Path]:
    """Write individual stock raw files for multi-stock articles.

    When stock_codes has >= 3 entries, write one file per stock code to
    finance/raw/stock/<code>/<msg_id>_<code>.md.  The full content is
    written for each snippet; the compile phase deduplicates by code.

    Returns list of paths written.
    """
    if len(stock_codes) < 3:
        return []

    written: list[Path] = []
    stock_dir = wiki_root / "finance" / "raw" / "stock"

    for code in stock_codes:
        # Normalize code for directory name (e.g. 002311.SZ -> 002311)
        bare = code.split(".")[0] if "." in code else code
        target_dir = stock_dir / bare
        target_dir.mkdir(parents=True, exist_ok=True)

        # Build frontmatter
        safe_name = ""
        name_map = {c: n for c, n in zip(stock_codes, stock_names)}
        if code in name_map:
            safe_name = name_map[code]

        header_lines = [
            "---",
            f"source: {source}",
            f"group: {group_name}",
            f"pub_date: {pub_date}",
            f"msg_id: {msg_id}",
            f"stock_code: {code}",
        ]
        if safe_name:
            header_lines.append(f"stock_name: {safe_name}")
        header_lines.append("---")
        header_lines.append("")

        file_content = "\n".join(header_lines) + content.strip() + "\n"

        out_path = target_dir / f"{msg_id}_{bare}.md"
        out_path.write_text(file_content, encoding="utf-8")
        written.append(out_path)

    return written


def build_raw_section(target_date: str, window: str, summary: dict, parts: list[Path]) -> str:
    label = window_label(window)
    lines = [
        marker_start(target_date, window),
        f"## {label}原始分片归档（{target_date}）",
        "",
        "- 本区块由 `scripts/daily_info_append_raw.py` 生成。",
        "- 内容来自预处理分片，保留完整原文；分片只是读取边界，不代表压缩摘要。",
        f"- window: {summary.get('start', '-')} -> {summary.get('end', '-')}",
        f"- row_count: {summary.get('row_count', 0)}",
        f"- part_count: {len(parts)}",
        "",
    ]
    if not parts:
        lines.append("> 当前窗口无分片。")
    for path in parts:
        lines.extend(
            [
                "",
                f"### {path.stem}",
                "",
                path.read_text(encoding="utf-8").rstrip(),
            ]
        )
    lines.extend(["", marker_end(target_date, window), ""])
    return "\n".join(lines)


def default_page(target_date: str) -> str:
    return "\n".join(
        [
            "---",
            f"title: 每日信息汇总 raw stage {target_date}",
            "type: raw_stage",
            "domain: finance",
            "category: 每日信息汇总",
            "status: staged",
            f"updated_at: {datetime.now().isoformat(timespec='seconds')}",
            "generated_by: scripts/daily_info_append_raw.py",
            "requires_final_llm_compile: true",
            "tags:",
            "  - 每日信息汇总",
            f"  - {target_date}",
            "---",
            "",
            f"# 每日信息汇总 {target_date}",
            "",
        ]
    )


def ensure_page_header(content: str, target_date: str) -> str:
    stripped = content.lstrip()
    if stripped.startswith("---") and f"# 每日信息汇总 {target_date}" in stripped[:1000]:
        return content
    return default_page(target_date).rstrip() + "\n\n" + stripped


def upsert_section(content: str, section: str, target_date: str, window: str) -> tuple[str, str]:
    start = marker_start(target_date, window)
    end = marker_end(target_date, window)
    start_idx = content.find(start)
    end_idx = content.find(end)
    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
        end_idx += len(end)
        return content[:start_idx].rstrip() + "\n\n" + section.rstrip() + "\n\n" + content[end_idx:].lstrip(), "replaced"
    return content.rstrip() + "\n\n" + section.rstrip() + "\n", "appended"


def main() -> int:
    args = parse_args()
    target_date = resolve_date(args.target_date)
    day_dir = Path(args.state_root) / target_date
    raw_page_root = Path(args.raw_page_root) if args.raw_page_root else Path(args.state_root)
    raw_page_path = raw_page_root / target_date / "raw_page" / "daily_raw.md"
    summary = load_summary(day_dir, args.window)
    parts = part_paths(day_dir, args.window)

    # --- Multi-stock splitting ---
    # Load JSONL parts and split records with >=3 stock codes into
    # individual finance/raw/stock/<code>/ files.
    # Derive wiki root from runtime --page-root so split outputs land
    # in the correct tree even when a non-default page root is used.
    runtime_wiki_root = Path(args.page_root).parents[2]  # .../compiled/每日信息汇总 -> .../macclaw
    jsonl_files = jsonl_paths(day_dir, args.window)
    split_count = 0
    split_files: list[Path] = []
    if jsonl_files:
        for jpath in jsonl_files:
            try:
                lines = jpath.read_text(encoding="utf-8").strip().splitlines()
            except Exception:
                continue
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                stock_codes = rec.get("stock_codes") or []
                if len(stock_codes) < 3:
                    continue
                written = _split_multistock_content(
                    content=rec.get("content", ""),
                    stock_codes=stock_codes,
                    stock_names=rec.get("stock_names") or [],
                    group_name=rec.get("category") or rec.get("source") or "",
                    source=rec.get("source") or "",
                    msg_id=rec.get("id", ""),
                    pub_date=(rec.get("time") or "").split(" ")[0] or target_date,
                    wiki_root=runtime_wiki_root,
                )
                split_count += len(written)
                split_files.extend(written)

    section = build_raw_section(target_date, args.window, summary, parts)
    content = raw_page_path.read_text(encoding="utf-8") if raw_page_path.exists() else default_page(target_date)
    content = ensure_page_header(content, target_date)
    next_content, action = upsert_section(content, section, target_date, args.window)
    if not args.dry_run:
        raw_page_path.parent.mkdir(parents=True, exist_ok=True)
        raw_page_path.write_text(next_content, encoding="utf-8")
    print(
        json.dumps(
            {
                "ok": True,
                "date": target_date,
                "window": args.window,
                "action": action,
                "raw_page_path": str(raw_page_path),
                "row_count": summary.get("row_count", 0),
                "part_count": len(parts),
                "split_count": split_count,
                "split_files": [str(p) for p in split_files[:20]],
                "dry_run": args.dry_run,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
