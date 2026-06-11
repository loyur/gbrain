#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
COMPILED_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/finance/compiled"
MIGRATION_MARKER = "<!-- FINANCE-CONCEPT-WIKI-MIGRATION -->"
HIDDEN_PREFIXES = (".git", ".quarantine", ".qurantine")
CONCEPT_ALIASES = {
    ("AI算力", "综合/液冷散热"): "液冷",
    ("AI算力", "液冷散热"): "液冷",
    ("AI算力", "高速铜连接"): "铜缆高速连接",
    ("AI算力", "铜连接"): "铜缆高速连接",
}
REQUIRED_PLACEHOLDERS = {
    "AI算力": (
        "AI芯片",
        "光模块",
        "CPO",
        "数据中心",
        "服务器",
        "AI服务器",
        "算力租赁",
        "PCB",
        "铜缆高速连接",
        "HBM",
        "SiC第三代半导体",
        "液冷",
        "玻璃基板",
        "铜箔",
    ),
}


@dataclass(frozen=True)
class MovePlan:
    source: Path
    target: Path
    category: str
    concept: str
    old_subpath: str


def _is_active_path(path: Path) -> bool:
    rel = path.relative_to(COMPILED_ROOT)
    return not any(part.startswith(HIDDEN_PREFIXES) for part in rel.parts)


def _slug_name(text: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|]+", "-", text).strip(" .-_")
    return cleaned or "未命名"


def _concept_name(category: str, subpath: tuple[str, ...]) -> str:
    normalized = "/".join(part for part in subpath if part)
    return CONCEPT_ALIASES.get((category, normalized)) or _slug_name(subpath[-1])


def _unique_target(target: Path, used: set[Path], source: Path, subpath: tuple[str, ...]) -> Path:
    if target == source:
        used.add(target)
        return target
    if target not in used and not target.exists():
        used.add(target)
        return target
    prefix = _slug_name("-".join(subpath))
    candidate = target.with_name(f"{prefix}-{target.name}")
    index = 2
    while candidate in used or candidate.exists():
        candidate = target.with_name(f"{prefix}-{target.stem}-{index}{target.suffix}")
        index += 1
    used.add(candidate)
    return candidate


def build_move_plan() -> list[MovePlan]:
    plans: list[MovePlan] = []
    used: set[Path] = set()
    for source in sorted(COMPILED_ROOT.rglob("*.md")):
        if not _is_active_path(source):
            continue
        rel = source.relative_to(COMPILED_ROOT)
        if len(rel.parts) <= 2:
            continue
        category = rel.parts[0]
        subpath = rel.parts[1:-1]
        if not subpath:
            continue
        concept = _concept_name(category, subpath)
        category_dir = COMPILED_ROOT / category
        if source.name == "index.md":
            target = category_dir / f"{concept}.md"
        else:
            target = category_dir / source.name
        target = _unique_target(target, used, source, subpath)
        plans.append(
            MovePlan(
                source=source,
                target=target,
                category=category,
                concept=concept,
                old_subpath="/".join(subpath),
            )
        )
    return plans


def active_subdirs() -> list[Path]:
    subdirs: list[Path] = []
    for path in sorted(COMPILED_ROOT.rglob("*")):
        if not path.is_dir() or not _is_active_path(path):
            continue
        rel = path.relative_to(COMPILED_ROOT)
        if len(rel.parts) >= 2:
            subdirs.append(path)
    return subdirs


def required_placeholder_files() -> list[Path]:
    return [
        COMPILED_ROOT / category / f"{concept}.md"
        for category, concepts in REQUIRED_PLACEHOLDERS.items()
        for concept in concepts
    ]


def ensure_readme_indexes(*, dry_run: bool) -> int:
    written = 0
    for category_dir in sorted(path for path in COMPILED_ROOT.iterdir() if path.is_dir() and _is_active_path(path)):
        legacy_index = category_dir / "index.md"
        readme = category_dir / "README.md"
        if readme.exists() or not legacy_index.exists():
            continue
        written += 1
        if not dry_run:
            readme.write_text(legacy_index.read_text(encoding="utf-8"), encoding="utf-8")
    return written


def _concept_page_text(category: str, concept: str, old_subpath: str, moved: list[MovePlan]) -> str:
    lines = [
        "---",
        f"title: {concept}",
        "type: concept",
        "domain: finance",
        f"category: {category}",
        f"concept: {concept}",
        "status: seed",
        "generated_by: migrate_finance_compiled_concept_pages.py",
        "---",
        "",
        f"# {concept}",
        "",
        "## 摘要",
        "此页承接原细分目录内容，后续 raw 编译应继续沉淀到本概念 WIKI 文件。",
        "",
        "## 关键信息",
        "- 已从原细分目录迁移为大类目录下的概念页。",
        "",
        "## 来源锚点",
    ]
    if old_subpath:
        lines.append(f"- 原目录：`{category}/{old_subpath}/`")
    if moved:
        lines.append("- 迁移后相关页面：")
        for item in moved[:80]:
            rel = item.target.relative_to(COMPILED_ROOT).as_posix()
            lines.append(f"  - [[finance/compiled/{rel[:-3]}|{item.target.stem}]]")
    else:
        lines.append("- 暂无已迁移来源；等待后续 raw 编译补充。")
    lines.extend([
        "",
        "## 板块归类",
        f"- 当前板块：{category}",
        f"- 细分概念：{concept}",
        "",
        MIGRATION_MARKER,
        "",
    ])
    return "\n".join(lines)


def ensure_concept_pages(plans: list[MovePlan], *, dry_run: bool) -> int:
    grouped: dict[tuple[str, str], list[MovePlan]] = {}
    old_subpaths: dict[tuple[str, str], str] = {}
    for item in plans:
        key = (item.category, item.concept)
        grouped.setdefault(key, []).append(item)
        old_subpaths.setdefault(key, item.old_subpath)

    for category, concepts in REQUIRED_PLACEHOLDERS.items():
        for concept in concepts:
            grouped.setdefault((category, concept), [])
            old_subpaths.setdefault((category, concept), "")

    written = 0
    for (category, concept), items in sorted(grouped.items()):
        page = COMPILED_ROOT / category / f"{concept}.md"
        if page.exists():
            text = page.read_text(encoding="utf-8")
            if MIGRATION_MARKER in text:
                continue
            addition = _concept_page_text(category, concept, old_subpaths.get((category, concept), ""), items)
            content = text.rstrip() + "\n\n## 迁移来源\n\n" + "\n".join(addition.splitlines()[17:]) + "\n"
        else:
            content = _concept_page_text(category, concept, old_subpaths.get((category, concept), ""), items)
        written += 1
        if not dry_run:
            page.parent.mkdir(parents=True, exist_ok=True)
            page.write_text(content, encoding="utf-8")
    return written


def rewrite_internal_links(plans: list[MovePlan], *, dry_run: bool) -> int:
    replacements: list[tuple[str, str]] = []
    for item in plans:
        old_rel = item.source.relative_to(COMPILED_ROOT).as_posix()
        new_rel = item.target.relative_to(COMPILED_ROOT).as_posix()
        replacements.append((f"finance/compiled/{old_rel[:-3]}", f"finance/compiled/{new_rel[:-3]}"))
        replacements.append((f"finance/compiled/{old_rel}", f"finance/compiled/{new_rel}"))

    changed = 0
    for path in sorted(COMPILED_ROOT.rglob("*.md")):
        if not _is_active_path(path):
            continue
        text = path.read_text(encoding="utf-8")
        updated = text
        for old, new in replacements:
            updated = updated.replace(old, new)
        updated = _collapse_deep_compiled_links(updated)
        if updated == text:
            continue
        changed += 1
        if not dry_run:
            path.write_text(updated, encoding="utf-8")
    return changed


def _collapse_deep_compiled_links(text: str) -> str:
    pattern = re.compile(r"((?:finance/)?compiled/)([^\]\)\s`|]+)")

    def replace(match: re.Match[str]) -> str:
        prefix, target = match.groups()
        parts = target.split("/")
        if len(parts) < 3:
            return match.group(0)
        category, concept_raw = parts[0], parts[1]
        concept = CONCEPT_ALIASES.get((category, concept_raw)) or concept_raw
        return f"{prefix}{category}/{concept}"

    return pattern.sub(replace, text)


def apply_plan(plans: list[MovePlan], *, dry_run: bool) -> None:
    for item in plans:
        print(f"MOVE {item.source.relative_to(COMPILED_ROOT)} -> {item.target.relative_to(COMPILED_ROOT)}")
        if dry_run:
            continue
        item.target.parent.mkdir(parents=True, exist_ok=True)
        item.source.rename(item.target)
    pages = ensure_concept_pages(plans, dry_run=dry_run)
    print(f"CONCEPT_PAGES {pages}")
    readmes = ensure_readme_indexes(dry_run=dry_run)
    print(f"README_INDEXES {readmes}")
    rewritten = rewrite_internal_links(plans, dry_run=dry_run)
    print(f"REWRITTEN_LINK_FILES {rewritten}")
    if dry_run:
        return
    for path in sorted(active_subdirs(), key=lambda p: len(p.parts), reverse=True):
        try:
            path.rmdir()
        except OSError:
            pass


def main() -> int:
    global COMPILED_ROOT
    parser = argparse.ArgumentParser(description="Flatten finance compiled subdirs into concept wiki files.")
    parser.add_argument("--root", type=Path, default=COMPILED_ROOT)
    parser.add_argument("--apply", action="store_true", help="apply migration; default is dry-run")
    parser.add_argument("--check", action="store_true", help="only check for active compiled subdirectories")
    args = parser.parse_args()

    COMPILED_ROOT = args.root.resolve()
    if not COMPILED_ROOT.exists():
        raise SystemExit(f"compiled root does not exist: {COMPILED_ROOT}")

    if args.check:
        remaining = active_subdirs()
        missing = [path for path in required_placeholder_files() if not path.exists()]
        if remaining:
            for path in remaining[:120]:
                print(f"SUBDIR {path.relative_to(COMPILED_ROOT)}")
            print(f"FAIL active_subdirs={len(remaining)}")
            return 1
        if missing:
            for path in missing[:120]:
                print(f"MISSING {path.relative_to(COMPILED_ROOT)}")
            print(f"FAIL missing_required_concepts={len(missing)}")
            return 1
        print("PASS active_subdirs=0")
        print("PASS required_concepts=present")
        return 0

    plans = build_move_plan()
    print(f"PLANNED_MOVES {len(plans)}")
    apply_plan(plans, dry_run=not args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
