#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

def _find_workspace_root(start):
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    return Path(__file__).resolve().parents[3]

_workspace = str(_find_workspace_root(Path(__file__).resolve()))
if _workspace not in sys.path:
    sys.path.insert(0, _workspace)

from skills.rainevo.wiki_manager import daily_info_compile as _impl


def compile_with_llm(raw_content: str, target_date: str, sources_line: str) -> str:
    return _impl.compile_final(raw_content, target_date, sources_line, [], None)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--page-root", required=True)
    parser.add_argument("--state-root", required=True)
    parser.add_argument("--raw-page-path")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--batch-mode")
    parser.add_argument("--source-batches")
    return parser.parse_args(argv)


def _source_stats(state_root: Path, target_date: str) -> dict[str, int]:
    stats: dict[str, int] = {}
    day_dir = state_root / target_date
    for path in day_dir.glob("*.summary.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for source, count in (payload.get("source_counts") or {}).items():
            stats[str(source)] = stats.get(str(source), 0) + int(count)
    return stats


def _sources_line(stats: dict[str, int]) -> str:
    if not stats:
        return "数据来源：（未知）"
    return "数据来源：" + " | ".join(f"{source}（{count}条）" for source, count in stats.items())


def _load_items(state_root: Path, target_date: str) -> list[dict]:
    items: list[dict] = []
    for path in (state_root / target_date).glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                items.append(item)
    return items


def _tags(items: list[dict]) -> list[str]:
    seen: set[str] = set()
    tags: list[str] = []
    for item in items:
        for value in [item.get("category"), item.get("source")]:
            if value and value not in seen:
                seen.add(value)
                tags.append(str(value))
    return tags


def _stock_line(items: list[dict]) -> str:
    pairs: list[str] = []
    for item in items:
        codes = item.get("stock_codes") or []
        names = item.get("stock_names") or []
        for code, name in zip(codes, names):
            pair = f"{name}({code})"
            if pair not in pairs:
                pairs.append(pair)
    return "关联标的：" + "、".join(pairs) if pairs else ""


def _frontmatter(target_date: str, sources_line: str, tags: list[str]) -> str:
    rendered_tags = "\n".join(f"  - {tag}" for tag in tags)
    if rendered_tags:
        rendered_tags = "\ntags:\n" + rendered_tags
    return (
        "---\n"
        f"title: 每日信息汇总 {target_date}\n"
        "type: compiled\n"
        "domain: finance\n"
        "category: 每日信息汇总\n"
        f"{rendered_tags}\n"
        "final_compile: llm\n"
        "final_compiler_role: xuanwu\n"
        "llm_provider: wiki_manager_llm\n"
        f"compiled_at: {datetime.now(timezone.utc).replace(microsecond=0).isoformat()}\n"
        f"sources: {sources_line}\n"
        "---\n\n"
    )


def _legacy_main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    raw_path = Path(args.raw_page_path) if args.raw_page_path else Path(args.state_root) / args.date / "raw_page" / "daily_raw.md"
    raw_content = raw_path.read_text(encoding="utf-8")
    stats = _source_stats(Path(args.state_root), args.date)
    sources_line = _sources_line(stats)
    try:
        body = compile_with_llm(raw_content, args.date, sources_line)
    except Exception as exc:
        print(f"[daily-info-compile] compile failed: {exc}", file=sys.stderr)
        return 1
    items = _load_items(Path(args.state_root), args.date)
    stocks = _stock_line(items)
    if stocks and stocks not in body:
        body = body.rstrip() + "\n\n" + stocks + "\n"
    page = _frontmatter(args.date, sources_line, _tags(items)) + body.rstrip() + "\n"
    if args.dry_run:
        out = Path(args.state_root) / args.date / "dry_run" / f"{args.date}.compiled.md"
    else:
        out = Path(args.page_root) / f"{args.date}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(page, encoding="utf-8")
    tmp.replace(out)
    return 0


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if "--batch-mode" in raw_argv:
        return _impl.main(raw_argv)
    return _legacy_main(raw_argv)


if __name__ == "__main__":
    raise SystemExit(main())
