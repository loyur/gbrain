#!/usr/bin/env python3
"""Migrate legacy per-news news_data raw pages into aggregate wiki raw pages."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts import news_to_wiki_raw as news_sync
from skills.rainevo.wiki_manager.core import load_markdown


RAW_ROOT = news_sync.WIKI_ROOT.parent / "macraw" / "finance" / "raw"
COMPILED_ROOT = news_sync.WIKI_ROOT / "finance"
ARCHIVE_ROOT = RAW_ROOT / "archive" / "news_data_orphans_archive"
COMPILED_ARCHIVE_ROOT = RAW_ROOT / "archive" / "news_data_orphans_archive_compiled"


def _coerce_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple, set)):
        return tuple(str(item).strip().strip('"').strip("'") for item in value if str(item).strip())
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ()
        if text.startswith("["):
            try:
                decoded = json.loads(text)
            except json.JSONDecodeError:
                decoded = None
            if isinstance(decoded, list):
                return _coerce_list(decoded)
        return tuple(item.strip().strip('"').strip("'") for item in re.split(r"[,，;；]", text.strip("{}[]")) if item.strip())
    return (str(value).strip(),) if str(value).strip() else ()


def _parse_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip().strip('"')
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text[: len(fmt)], fmt)
            return parsed
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _target_date(path: Path, frontmatter: dict[str, Any]) -> date:
    pub_date = _parse_datetime(frontmatter.get("pubDate") or frontmatter.get("created"))
    if pub_date is not None:
        return pub_date.date()
    match = re.search(r"news_data-(\d{4}-\d{2}-\d{2})-", path.name)
    if match:
        return datetime.strptime(match.group(1), "%Y-%m-%d").date()
    return date.today()


def _news_id(path: Path, frontmatter: dict[str, Any]) -> int:
    value = frontmatter.get("news_id")
    if value is not None:
        try:
            return int(value)
        except (TypeError, ValueError):
            pass
    source_id = str(frontmatter.get("source_id") or "")
    match = re.search(r"news_data:(\d+)", source_id)
    if match:
        return int(match.group(1))
    match = re.search(r"news_data-\d{4}-\d{2}-\d{2}-(\d+)-", path.name)
    return int(match.group(1)) if match else 0


def _body_content(body: str) -> str:
    marker = "\n## 原文\n"
    if marker in body:
        return body.split(marker, 1)[1].strip()
    return body.strip()


def _row_from_raw(path: Path) -> tuple[news_sync.NewsRow, date]:
    frontmatter, body = load_markdown(path)
    target_date = _target_date(path, frontmatter)
    row = news_sync.NewsRow(
        id=_news_id(path, frontmatter),
        msg_id=news_sync.one_line(frontmatter.get("msg_id")),
        source=news_sync.one_line(frontmatter.get("source") or "news_data"),
        title=news_sync.one_line(frontmatter.get("title") or path.stem),
        content=news_sync.clean_text(_body_content(body)),
        pub_date=_parse_datetime(frontmatter.get("pubDate")),
        created_at=_parse_datetime(frontmatter.get("created") or frontmatter.get("ingestedAt")),
        url=news_sync.one_line(frontmatter.get("url")),
        category=news_sync.one_line(frontmatter.get("category")),
        stock_codes=_coerce_list(frontmatter.get("stockCodes") or frontmatter.get("stock_code")),
        stock_names=_coerce_list(frontmatter.get("stockNames") or frontmatter.get("stock_name")),
        content_hash=news_sync.one_line(frontmatter.get("contentHash")),
        extended_fields={},
    )
    return row, target_date


def _archive_path(path: Path) -> Path:
    rel = path.relative_to(RAW_ROOT)
    return ARCHIVE_ROOT / rel


def _compiled_archive_path(path: Path) -> Path:
    rel = path.relative_to(COMPILED_ROOT)
    return COMPILED_ARCHIVE_ROOT / rel


def _target_contains(target: Path, row: news_sync.NewsRow) -> bool:
    if not target.exists():
        return False
    text = target.read_text(encoding="utf-8", errors="ignore")
    source_id = f"{news_sync.SOURCE_ID_PREFIX}{row.id}"
    row_hash = news_sync.stable_hash(row)
    return source_id in text or row_hash in text


def _display_path(path: Path) -> str:
    for root in (news_sync.WORKSPACE_ROOT, WORKSPACE_ROOT):
        try:
            return str(path.relative_to(root))
        except ValueError:
            continue
    return str(path)


def migrate(*, apply: bool = False, limit: int | None = None, include_compiled: bool = True) -> dict[str, Any]:
    candidates = sorted(path for path in RAW_ROOT.rglob("news_data-*.md") if path.is_file())
    if limit is not None:
        candidates = candidates[:limit]
    compiled_candidates = sorted(path for path in COMPILED_ROOT.rglob("news_data-*.md") if path.is_file()) if include_compiled else []
    result: dict[str, Any] = {
        "dry_run": not apply,
        "scanned": len(candidates),
        "compiled_scanned": len(compiled_candidates),
        "migrated": 0,
        "compiled_archived": 0,
        "skipped": 0,
        "errors": [],
        "items": [],
        "compiled_items": [],
    }
    for path in candidates:
        try:
            row, target_date = _row_from_raw(path)
            targets = news_sync.finance_targets(row, target_date)
            target_paths = [target.path for target in targets]
            if any(target.resolve() == path.resolve() for target in target_paths):
                result["skipped"] += 1
                continue
            already_present = all(_target_contains(target.path, row) for target in targets)
            archived = _archive_path(path)
            item = {
                "source": _display_path(path),
                "targets": [_display_path(target) for target in target_paths],
                "archive": _display_path(archived),
                "already_present": already_present,
            }
            result["items"].append(item)
            if apply:
                if not already_present:
                    for target in targets:
                        news_sync.append_entries(target.path, target, [row], target_date, dry_run=False)
                archived.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(path.as_posix(), archived.as_posix())
            result["migrated"] += 1
        except Exception as exc:
            result["errors"].append({"path": str(path), "error": f"{type(exc).__name__}: {exc}"})
    for path in compiled_candidates:
        try:
            archived = _compiled_archive_path(path)
            result["compiled_items"].append(
                {
                    "source": _display_path(path),
                    "archive": _display_path(archived),
                }
            )
            if apply:
                archived.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(path.as_posix(), archived.as_posix())
            result["compiled_archived"] += 1
        except Exception as exc:
            result["errors"].append({"path": str(path), "error": f"{type(exc).__name__}: {exc}"})
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migrate legacy finance news_data raw orphan pages into aggregate raw pages.")
    parser.add_argument("--apply", action="store_true", help="write aggregate pages and archive old per-news raw pages")
    parser.add_argument("--limit", type=int, help="limit number of source raw pages to scan")
    parser.add_argument("--skip-compiled", action="store_true", help="do not archive legacy compiled news_data pages")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    print(json.dumps(migrate(apply=args.apply, limit=args.limit, include_compiled=not args.skip_compiled), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
