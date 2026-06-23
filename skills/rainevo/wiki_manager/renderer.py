from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ._shared import RAW_ROOT, WIKI_ROOT, WORKSPACE_ROOT, dump_markdown, load_markdown, markdown_title, normalize_frontmatter


def _obsidian_link_target(raw_ref: str) -> str:
    if not raw_ref:
        return ""
    target = raw_ref[:-3] if raw_ref.endswith(".md") else raw_ref
    return target.strip()


def _compiled_page_link(path: Path, *, label: str | None = None) -> str:
    try:
        fm, body = load_markdown(path)
        title = markdown_title(fm, body, path.stem)
    except Exception:
        title = path.stem
    display = label or title
    target = _obsidian_link_target(_wiki_relative(path))
    return f"[[{target}|{display}]]" if target else display


def _compiled_ref(path: Path) -> str:
    """Return the compact page reference used in cross_references frontmatter."""
    return path.stem


def _strip_wikilink_ref(value: Any) -> str:
    text = str(value or "").strip()
    match = re.match(r"^\[\[([^|\]]+)(?:\|[^\]]+)?\]\]$", text)
    if match:
        text = match.group(1).strip()
    return text.split("#", 1)[0].strip()


def _wiki_relative(path: Path) -> str:
    # raw 路径优先剥 RAW_ROOT（macraw），compiled 路径剥 WIKI_ROOT（macwiki）
    for root in (RAW_ROOT, WIKI_ROOT):
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            try:
                return path.resolve().relative_to(root).as_posix()
            except ValueError:
                continue
    try:
        return path.resolve().relative_to(WORKSPACE_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()
