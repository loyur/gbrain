from __future__ import annotations

import re
from pathlib import Path

from .base_collector import RawItem, SourceItem, WORKSPACE_ROOT

SOURCE_GLOBS = [
    "skills/rainevo/memory/MacClaw/finance/raw/**/*.md",
    "skills/rainevo/memory/MacClaw/note/**/*.md",
]

RAW_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/finance/raw"

NOTE_CATEGORY_MAP = {
    "个股": ("个股分析", "manual_note_stock"),
    "行业": ("行业基本面研究", "manual_note"),
    "投资笔记": ("投资复盘", "manual_note"),
}


def _slug_from_source_id(source_id: str) -> str:
    return source_id.replace(":", "-").replace("/", "-")


def _derive_smid(path: Path, idx: int) -> str:
    try:
        rel = path.relative_to(WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/note")
    except ValueError:
        return f"finance:{path.stem or idx}"
    if len(rel.parts) >= 2:
        return f"note:{rel.parts[0]}:{rel.stem}"
    return f"note:{rel.stem or idx}"


def _resolve_created_date(frontmatter: dict[str, object], path: Path) -> str:
    for key in ("created", "date"):
        value = str(frontmatter.get(key) or "").strip()
        if value:
            return value[:10]
    match = re.search(r"(20\d{2}-\d{2}-\d{2})", path.name)
    if match:
        return match.group(1)
    return ""


def _note_source_type(path: Path) -> str:
    return "manual_note_stock" if "个股" in path.parts else "manual_note"


def _normalize_title(title: str, body: str, path: Path) -> str:
    title = str(title or "").strip()
    if title and title.lower() not in {"unknown", "untitled", "none"}:
        return title
    h1, _body = _title_from_markdown(body, path.stem)
    return h1 or path.stem


def _title_from_markdown(body: str, fallback: str) -> tuple[str, str]:
    lines = body.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("# "):
            title = stripped[2:].strip() or fallback
            remaining = "\n".join(lines[index + 1 :]).lstrip("\n")
            return title, remaining
    return fallback, body


def _strip_frontmatter(markdown: str) -> str:
    if not markdown.startswith("---\n"):
        return markdown
    lines = markdown.splitlines()
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[index + 1 :]).lstrip("\n")
    return markdown


def _yaml_quote(value: object) -> str:
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


class FinanceWikiCollector:
    raw_root = RAW_ROOT

    def output_path_for(self, source_id: str) -> Path:
        category = "行业基本面研究"
        if source_id.startswith("sectors:"):
            category = "AI产业"
        elif source_id.startswith("note:"):
            note_type = source_id.split(":", 2)[1]
            category = NOTE_CATEGORY_MAP.get(note_type, ("投资笔记", "manual_note"))[0]
        elif source_id.startswith("stock:"):
            category = "个股分析"
        return self.raw_root / category / f"{_slug_from_source_id(source_id)}.md"

    def collect(self, sources: list[SourceItem]) -> list[RawItem]:
        raw_items: list[RawItem] = []
        for source in sources:
            body = _strip_frontmatter(source.raw_content)
            title, clean_body = _title_from_markdown(
                body,
                _normalize_title(str(source.frontmatter.get("title") or ""), body, source.path),
            )
            note_type = ""
            if source.source_id.startswith("note:"):
                parts = source.source_id.split(":", 2)
                note_type = parts[1] if len(parts) > 1 else ""
            category, source_type = NOTE_CATEGORY_MAP.get(note_type, ("投资笔记", "manual_note"))
            created = _resolve_created_date(source.frontmatter, source.path)
            fm = [
                ("title", title),
                ("type", "raw"),
                ("domain", "finance"),
                ("category", category),
                ("source_type", source_type),
                ("source_memory_id", source.source_id),
            ]
            if created:
                fm.append(("created", created))
            frontmatter = "\n".join(f"{key}: {_yaml_quote(value)}" for key, value in fm)
            content = f"---\n{frontmatter}\n---\n\n{clean_body}".rstrip() + "\n"
            raw_items.append(
                RawItem(
                    source_id=source.source_id,
                    content_hash=source.content_hash,
                    output_path=self.output_path_for(source.source_id),
                    content=content,
                    source_path=source.path,
                    state_payload={},
                )
            )
        return raw_items

    def build_raw_file(self, source: SourceItem) -> str:
        return self.collect([source])[0].content
