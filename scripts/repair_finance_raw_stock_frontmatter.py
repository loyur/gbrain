#!/usr/bin/env python3
"""Repair script: fix semantically broken stock_code/stock_name in raw finance files.

Handles three categories:
1. Fake stock_codes (URL/news IDs extracted as stock): remove stock_code/stock_name, move out of 个股分析
2. 920xxx.SH → should be .BJ (BSE): fix exchange suffix if verified in stock_basic, else remove
3. Compiled pollution pages: move to raw/archive

Usage:
    python3 scripts/repair_finance_raw_stock_frontmatter.py --dry-run
    python3 scripts/repair_finance_raw_stock_frontmatter.py --apply
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parent if not os.environ.get("WORKSPACE_ROOT") else Path(os.environ["WORKSPACE_ROOT"]).expanduser().resolve()

RAW_ROOT = _WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "raw"
COMPILED_ROOT = _WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "compiled"
ARCHIVE_ROOT = RAW_ROOT / "archive"

# Fake stock codes from URL/news ID extraction
FAKE_CODES = frozenset({
    "145441.SH", "257272.SH", "523881.SH", "070577.SH", "994499.SH",
    "507773.SH", "237104.SH", "388230.SH", "469065.SH", "616461.SH",
    "700668.SH", "785867.SH",
})

# 920xxx with wrong .SH exchange
MISFLAGGED_920 = {
    "920218.SH": "920218.BJ",  # 新天力 - confirmed in stock_basic
    "920161.SH": "920161.BJ",  # 龙辰科技 - confirmed in stock_basic
    # 920211 not in stock_basic, will be demoted
}

# Stock codes that should be treated as index/concept, not stock
INDEX_CODES = frozenset({"000300.SH"})  # 沪深300

# stock_basic cache
_stock_basic: dict[str, str] | None = None


def _load_stock_basic() -> dict[str, str]:
    global _stock_basic
    if _stock_basic is not None:
        return _stock_basic
    if str(_WORKSPACE_ROOT) not in sys.path:
        sys.path.insert(0, str(_WORKSPACE_ROOT))
    try:
        import psycopg
        from skills.SupremeFormless.core.settings import get_db_url
        conn = psycopg.connect(get_db_url())
        cur = conn.cursor()
        cur.execute("SELECT ts_code, name FROM public.stock_basic")
        _stock_basic = {row[0]: row[1] for row in cur.fetchall()}
        conn.close()
    except Exception:
        _stock_basic = {}
    return _stock_basic


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse frontmatter from markdown text. Returns (fm_dict, body)."""
    if not text.startswith("---\n"):
        return {}, text
    rest = text[4:]
    idx = rest.find("\n---\n")
    if idx < 0:
        return {}, text
    fm_text = rest[:idx]
    body = rest[idx + 5:]

    data: dict[str, Any] = {}
    current_key: str | None = None
    for raw_line in fm_text.splitlines():
        line = raw_line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") and current_key:
            data.setdefault(current_key, [])
            if isinstance(data[current_key], list):
                data[current_key].append(line[4:].strip().strip('"').strip("'"))
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        current_key = key
        if not value:
            data[key] = []
            continue
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            data[key] = [p.strip().strip('"').strip("'") for p in inner.split(",") if p.strip()]
            continue
        data[key] = value.strip('"').strip("'")
    return data, body


def _rebuild_frontmatter(fm: dict[str, Any]) -> list[str]:
    """Rebuild YAML frontmatter lines from dict."""
    lines = ["---"]
    # Keep original order, just serialize values properly
    for key, value in fm.items():
        if isinstance(value, list):
            if not value:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}:")
                for item in value:
                    lines.append(f"  - {json.dumps(str(item), ensure_ascii=False)}")
        elif isinstance(value, dict):
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        elif value is None:
            lines.append(f"{key}: null")
        elif isinstance(value, (int, float)):
            lines.append(f"{key}: {value}")
        else:
            lines.append(f"{key}: {json.dumps(str(value), ensure_ascii=False)}")
    lines.append("---")
    return lines


def _write_md(path: Path, fm: dict[str, Any], body: str) -> None:
    """Write markdown file with frontmatter."""
    fm_lines = _rebuild_frontmatter(fm)
    content = "\n".join(fm_lines) + "\n" + body.lstrip("\n")
    if not content.endswith("\n"):
        content += "\n"
    path.write_text(content, encoding="utf-8")


def _move_if_no_conflict(src: Path, dst: Path) -> str | None:
    """Move src to dst if dst doesn't already exist. Returns error or None."""
    if dst.exists() and dst != src:
        return f"CONFLICT: target already exists: {dst}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)
    return None


def _remove_stock_fields(fm: dict[str, Any]) -> dict[str, Any]:
    """Remove stock-related fields from frontmatter."""
    result = dict(fm)
    for key in ("stock_code", "stock_name"):
        result.pop(key, None)
    # Remove "stock" from tags
    tags = result.get("tags", [])
    if isinstance(tags, list):
        result["tags"] = [t for t in tags if t != "stock"]
    return result


def _change_category(fm: dict[str, Any], new_category: str) -> dict[str, Any]:
    """Change category in frontmatter."""
    result = dict(fm)
    result["category"] = new_category
    return result


def process_file(path: Path, dry_run: bool) -> list[str]:
    """Process a single raw file. Returns list of actions taken."""
    actions = []
    text = path.read_text(encoding="utf-8", errors="replace")
    fm, body = _parse_frontmatter(text)

    stock_code = str(fm.get("stock_code") or "").strip()
    stock_name = str(fm.get("stock_name") or "").strip()

    if not stock_code:
        return actions

    # Case 1: Fake codes from URL/news ID
    if stock_code in FAKE_CODES:
        new_fm = _remove_stock_fields(fm)
        new_fm = _change_category(new_fm, "宏观研究")
        # Fix tags
        tags = new_fm.get("tags", [])
        if isinstance(tags, list):
            if "个股分析" in tags:
                tags = [t for t in tags if t != "个股分析"]
            if "宏观研究" not in tags:
                tags.append("宏观研究")
            new_fm["tags"] = tags

        # Move to 宏观研究
        rel = path.relative_to(RAW_ROOT)
        new_rel = Path(str(rel).replace("个股分析/", "宏观研究/", 1))
        new_path = RAW_ROOT / new_rel

        if not dry_run:
            if new_path.exists() and new_path != path:
                actions.append(f"CONFLICT: target exists: {new_path.name}")
                return actions
            new_path.parent.mkdir(parents=True, exist_ok=True)
            _tmp = new_path.with_suffix(".tmp")
            _write_md(_tmp, new_fm, body)
            _tmp.rename(new_path)
            if new_path != path:
                path.unlink()
        actions.append(f"FAKE_CODE {stock_code}: {path.name} → {new_rel} (removed stock fields)")
        return actions

    # Case 2: 920xxx.SH → should be .BJ
    if stock_code in MISFLAGGED_920:
        correct_code = MISFLAGGED_920[stock_code]
        sb = _load_stock_basic()
        if correct_code in sb:
            new_fm = dict(fm)
            new_fm["stock_code"] = correct_code
            # Fix stock_name if available
            if correct_code in sb:
                canonical_name = sb[correct_code]
                # Keep existing name if it's reasonable, else use canonical
                if not stock_name or len(stock_name) > 24:
                    new_fm["stock_name"] = canonical_name

            # Rename file
            new_name = path.name.replace(stock_code, correct_code)
            new_path = path.parent / new_name

            if not dry_run:
                if new_path != path and new_path.exists():
                    actions.append(f"CONFLICT: target exists: {new_path.name}")
                    return actions
                _tmp = path.with_suffix(".tmp")
                _write_md(_tmp, new_fm, body)
                if new_path != path:
                    _tmp.rename(new_path)
                else:
                    _tmp.rename(path)
            actions.append(f"920_FIX {stock_code} → {correct_code}: {path.name} → {new_name}")
        else:
            # Not in stock_basic, demote
            new_fm = _remove_stock_fields(fm)
            new_fm = _change_category(new_fm, "宏观研究")
            tags = new_fm.get("tags", [])
            if isinstance(tags, list):
                if "个股分析" in tags:
                    tags = [t for t in tags if t != "个股分析"]
                if "宏观研究" not in tags:
                    tags.append("宏观研究")
                new_fm["tags"] = tags

            rel = path.relative_to(RAW_ROOT)
            new_rel = Path(str(rel).replace("个股分析/", "宏观研究/", 1))
            new_path = RAW_ROOT / new_rel

            if not dry_run:
                if new_path.exists() and new_path != path:
                    actions.append(f"CONFLICT: target exists: {new_path.name}")
                    return actions
                new_path.parent.mkdir(parents=True, exist_ok=True)
                # Atomic: write to temp then rename
                _tmp = new_path.with_suffix(".tmp")
                _write_md(_tmp, new_fm, body)
                _tmp.rename(new_path)
                if new_path != path:
                    path.unlink()
            actions.append(f"920_DEMOTE {stock_code}: {path.name} → {new_rel}")
        return actions

    # Case 3: 920211.SH (not in stock_basic, not in MISFLAGGED)
    if stock_code.startswith("920") and stock_code.endswith(".SH"):
        # Check if 920xxx.BJ exists
        digits = stock_code.split(".")[0]
        bj_code = f"{digits}.BJ"
        sb = _load_stock_basic()

        if bj_code in sb:
            new_fm = dict(fm)
            new_fm["stock_code"] = bj_code
            canonical_name = sb[bj_code]
            if not stock_name or len(stock_name) > 24:
                new_fm["stock_name"] = canonical_name
            new_name = path.name.replace(stock_code, bj_code)
            new_path = path.parent / new_name
            if not dry_run:
                if new_path != path and new_path.exists():
                    actions.append(f"CONFLICT: target exists: {new_path.name}")
                    return actions
                _tmp = path.with_suffix(".tmp")
                _write_md(_tmp, new_fm, body)
                if new_path != path:
                    _tmp.rename(new_path)
                else:
                    _tmp.rename(path)
            actions.append(f"920_FIX {stock_code} → {bj_code}: {path.name} → {new_name}")
        else:
            # Demote
            new_fm = _remove_stock_fields(fm)
            new_fm = _change_category(new_fm, "宏观研究")
            tags = new_fm.get("tags", [])
            if isinstance(tags, list):
                if "个股分析" in tags:
                    tags = [t for t in tags if t != "个股分析"]
                if "宏观研究" not in tags:
                    tags.append("宏观研究")
                new_fm["tags"] = tags
            rel = path.relative_to(RAW_ROOT)
            new_rel = Path(str(rel).replace("个股分析/", "宏观研究/", 1))
            new_path = RAW_ROOT / new_rel
            if not dry_run:
                if new_path.exists() and new_path != path:
                    actions.append(f"CONFLICT: target exists: {new_path.name}")
                    return actions
                new_path.parent.mkdir(parents=True, exist_ok=True)
                # Atomic: write to temp then rename
                _tmp = new_path.with_suffix(".tmp")
                _write_md(_tmp, new_fm, body)
                _tmp.rename(new_path)
                if new_path != path:
                    path.unlink()
            actions.append(f"920_DEMOTE {stock_code}: {path.name} → {new_rel}")
        return actions

    # Case 4: Index codes (000300.SH etc)
    if stock_code in INDEX_CODES:
        new_fm = _remove_stock_fields(fm)
        new_fm = _change_category(new_fm, "宏观研究")
        tags = new_fm.get("tags", [])
        if isinstance(tags, list):
            if "个股分析" in tags:
                tags = [t for t in tags if t != "个股分析"]
            if "宏观研究" not in tags:
                tags.append("宏观研究")
            new_fm["tags"] = tags
        rel = path.relative_to(RAW_ROOT)
        new_rel = Path(str(rel).replace("个股分析/", "宏观研究/", 1))
        new_path = RAW_ROOT / new_rel
        if not dry_run:
            if new_path.exists() and new_path != path:
                actions.append(f"CONFLICT: target exists: {new_path.name}")
                return actions
            new_path.parent.mkdir(parents=True, exist_ok=True)
            _tmp = new_path.with_suffix(".tmp")
            _write_md(_tmp, new_fm, body)
            _tmp.rename(new_path)
            if new_path != path:
                path.unlink()
        actions.append(f"INDEX {stock_code}: {path.name} → {new_rel}")
        return actions

    return actions


def process_compiled_pollution(dry_run: bool) -> list[str]:
    """Move compiled pollution pages to archive."""
    actions = []
    all_fake = FAKE_CODES | set(MISFLAGGED_920.keys()) | INDEX_CODES
    # Also include 920211.SH
    all_fake = all_fake | {"920211.SH"}

    for path in sorted(COMPILED_ROOT.rglob("*.md")):
        if not path.is_file():
            continue
        stem = path.stem
        for code in all_fake:
            if stem.startswith(code):
                rel = path.relative_to(COMPILED_ROOT)
                archive_path = ARCHIVE_ROOT / "compiled_pollution" / rel
                if not dry_run:
                    archive_path.parent.mkdir(parents=True, exist_ok=True)
                    if archive_path.exists():
                        actions.append(f"SKIP CONFLICT: {archive_path} already exists")
                        continue
                    shutil.move(str(path), str(archive_path))
                actions.append(f"COMPILED_ARCHIVE: {rel} → raw/archive/compiled_pollution/{rel}")
                break
    return actions


def main() -> int:
    parser = argparse.ArgumentParser(description="Repair broken raw stock frontmatter")
    parser.add_argument("--apply", action="store_true", help="Apply repairs (default is dry-run)")
    parser.add_argument("--compiled-only", action="store_true", help="Only process compiled pollution")
    args = parser.parse_args()
    dry_run = not args.apply

    if dry_run:
        print("=== DRY RUN (no files modified) ===\n")
    else:
        print("=== APPLYING REPAIRS ===\n")

    all_actions = []

    if not args.compiled_only:
        # Pre-load stock_basic to ensure DB connection works
        sb = _load_stock_basic()
        print(f"stock_basic loaded: {len(sb)} entries")

        # Process raw files
        for path in sorted(RAW_ROOT.rglob("*.md")):
            if not path.is_file():
                continue
            actions = process_file(path, dry_run)
            all_actions.extend(actions)

    # Process compiled pollution
    compiled_actions = process_compiled_pollution(dry_run)
    all_actions.extend(compiled_actions)

    # Print summary
    fake_count = sum(1 for a in all_actions if a.startswith("FAKE_CODE"))
    fix920_count = sum(1 for a in all_actions if a.startswith("920_FIX"))
    demote920_count = sum(1 for a in all_actions if a.startswith("920_DEMOTE"))
    index_count = sum(1 for a in all_actions if a.startswith("INDEX"))
    archive_count = sum(1 for a in all_actions if a.startswith("COMPILED_ARCHIVE"))

    for action in all_actions:
        print(f"  {action}")

    print(f"\n=== SUMMARY ===")
    print(f"Fake codes demoted: {fake_count}")
    print(f"920xxx fixed (.SH→.BJ): {fix920_count}")
    print(f"920xxx demoted (no stock_basic): {demote920_count}")
    print(f"Index codes demoted: {index_count}")
    print(f"Compiled pages archived: {archive_count}")
    print(f"Total actions: {len(all_actions)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
