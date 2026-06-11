#!/usr/bin/env python3
"""修复 finance compiled 缺失的 frontmatter/sections/AUTO block。

解决的问题：
1. missing_required_section: 正文缺少 ## 摘要/关键信息/来源锚点/板块归类
2. missing_generated_block: 缺少 AUTO-GENERATED block
3. missing_frontmatter: frontmatter 缺少 title/domain/category/provenance

Usage:
  python3 scripts/fix_finance_compiled_metadata.py --dry-run
  python3 scripts/fix_finance_compiled_metadata.py --apply
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]
WIKI_ROOT = WORKSPACE / "skills" / "rainevo" / "memory" / "MacClaw"
COMPILED_DIR = WIKI_ROOT / "finance" / "compiled"

AUTO_START = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"
AUTO_END = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"

REQUIRED_SECTIONS = ("摘要", "关键信息", "来源锚点", "板块归类")
IGNORED_NAMES = {"index.md", "_index.md", "hot.md", "log.md", "README.md"}

HEADING_RE = re.compile(r"^##\s+([^#\n]+?)\s*$", re.MULTILINE)
H1_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)


# ---------------------------------------------------------------------------
# Markdown parsing helpers (lightweight, no yaml dependency issues)
# ---------------------------------------------------------------------------

def load_md(path: Path) -> tuple[dict[str, object], str]:
    """Parse frontmatter + body from a markdown file."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 3)
    if end < 0:
        return {}, text
    fm_raw = text[4:end]
    body = text[end + 5:]
    fm: dict[str, object] = {}
    for line in fm_raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        colon = line.find(":")
        if colon < 0:
            continue
        key = line[:colon].strip()
        val_raw = line[colon + 1:].strip()
        # Simple value parsing
        if val_raw.startswith('"') and val_raw.endswith('"'):
            val: object = val_raw[1:-1]
        elif val_raw.startswith("'") and val_raw.endswith("'"):
            val = val_raw[1:-1]
        elif val_raw == "true":
            val = True
        elif val_raw == "false":
            val = False
        elif val_raw == "[]":
            val = []
        elif val_raw == "{}":
            val = {}
        else:
            # Try number
            try:
                val = int(val_raw)
            except ValueError:
                try:
                    val = float(val_raw)
                except ValueError:
                    # Handle inline JSON-like dict
                    if val_raw.startswith("{"):
                        try:
                            val = json.loads(val_raw)
                        except json.JSONDecodeError:
                            val = val_raw
                    elif val_raw.startswith("["):
                        try:
                            val = json.loads(val_raw)
                        except json.JSONDecodeError:
                            val = val_raw
                    else:
                        val = val_raw
        # Handle multi-line lists (YAML list items on next lines)
        fm[key] = val
    return fm, body


def dump_md(fm: dict[str, object], body: str) -> str:
    """Serialize frontmatter + body back to markdown string."""
    import yaml

    class _Dumper(yaml.SafeDumper):
        pass

    def _dict_repr(dumper, data):
        return dumper.represent_mapping("tag:yaml.org,2002:map", data.items())

    _Dumper.add_representer(dict, _dict_repr)

    # Sort keys for consistency, but put common ones first
    priority = ["title", "type", "domain", "category", "status", "confidence",
                "sources", "provenance", "created", "updated", "generated_by",
                "page_kind", "concept", "tags"]
    ordered = {}
    for k in priority:
        if k in fm:
            ordered[k] = fm[k]
    for k in sorted(fm.keys()):
        if k not in ordered:
            ordered[k] = fm[k]

    fm_str = yaml.dump(ordered, Dumper=_Dumper, allow_unicode=True,
                       default_flow_style=False, sort_keys=False).strip()
    return f"---\n{fm_str}\n---\n{body}"


# ---------------------------------------------------------------------------
# Analysis helpers
# ---------------------------------------------------------------------------

def has_heading(text: str, heading: str) -> bool:
    return bool(re.search(r"^##\s+" + re.escape(heading) + r"\s*$", text, re.MULTILINE))


def has_auto_block(text: str) -> bool:
    return AUTO_START in text and AUTO_END in text


def get_h1(text: str) -> str | None:
    m = H1_RE.search(text)
    return m.group(1).strip() if m else None


def infer_category_from_path(path: Path) -> str:
    """Infer category from compiled directory structure."""
    try:
        rel = path.relative_to(COMPILED_DIR)
        if len(rel.parts) > 1:
            return rel.parts[0]
    except ValueError:
        pass
    return "未分类"


def infer_title_from_path(path: Path) -> str:
    """Infer title from filename (without extension)."""
    stem = path.stem
    # Remove __from-xxx suffix added by dedup
    if "__from-" in stem:
        stem = stem.split("__from-")[0]
    return stem


def get_existing_auto_body(body: str) -> str | None:
    """Extract existing AUTO block content, or None."""
    if AUTO_START not in body or AUTO_END not in body:
        return None
    start = body.find(AUTO_START) + len(AUTO_START)
    end = body.find(AUTO_END, start)
    if end < 0:
        return None
    return body[start:end].strip()


def body_without_auto(body: str) -> str:
    """Remove AUTO block markers from body, keep inner content."""
    if AUTO_START not in body:
        return body
    start = body.find(AUTO_START)
    end = body.find(AUTO_END, start)
    if end < 0:
        return body
    inner = body[start + len(AUTO_START):end].strip()
    after = body[end + len(AUTO_END):]
    return inner + after


# ---------------------------------------------------------------------------
# Fix logic
# ---------------------------------------------------------------------------

def fix_page(path: Path, dry_run: bool) -> dict[str, object]:
    """Fix a single compiled page. Returns action summary."""
    fm, body = load_md(path)
    rel_path = path.relative_to(WIKI_ROOT).as_posix()
    result: dict[str, object] = {
        "path": rel_path,
        "fixes": [],
    }

    category = infer_category_from_path(path)
    title = str(fm.get("title") or get_h1(body) or infer_title_from_path(path))

    # --- 1. Fix missing frontmatter fields ---
    fm_changed = False
    if not fm.get("title"):
        fm["title"] = title
        fm_changed = True
        result["fixes"].append("added_title")
    if not fm.get("domain"):
        fm["domain"] = "finance"
        fm_changed = True
        result["fixes"].append("added_domain")
    if not fm.get("category"):
        fm["category"] = category
        fm_changed = True
        result["fixes"].append("added_category")
    if not fm.get("type"):
        fm["type"] = "compiled"
        fm_changed = True
        result["fixes"].append("added_type")
    if not fm.get("status"):
        fm["status"] = "published"
        fm_changed = True
        result["fixes"].append("added_status")
    if not fm.get("confidence"):
        fm["confidence"] = "medium"
        fm_changed = True
        result["fixes"].append("added_confidence")
    if not fm.get("generated_by"):
        fm["generated_by"] = "wiki_manager"
        fm_changed = True
        result["fixes"].append("added_generated_by")
    if not fm.get("provenance"):
        fm["provenance"] = {"workflow": "legacy_manual_compiled_normalization"}
        fm_changed = True
        result["fixes"].append("added_provenance")
    elif isinstance(fm.get("provenance"), dict) and not fm["provenance"].get("workflow"):
        fm["provenance"]["workflow"] = "legacy_manual_compiled_normalization"
        fm_changed = True
        result["fixes"].append("added_provenance_workflow")

    # Ensure sources exists
    if "sources" not in fm:
        fm["sources"] = []
        fm_changed = True
        result["fixes"].append("added_sources")

    # Update timestamp
    today = datetime.now().strftime("%Y-%m-%d")
    if fm.get("updated") != today:
        fm["updated"] = today
        fm_changed = True

    # --- 2. Check and fix AUTO block + required sections ---
    existing_auto = get_existing_auto_body(body)

    if existing_auto is not None:
        # Has AUTO block — check if required sections are inside it
        missing_in_auto = [s for s in REQUIRED_SECTIONS if not has_heading(existing_auto, s)]
        if not missing_in_auto:
            # AUTO block is fine, only fix frontmatter if needed
            if fm_changed and not dry_run:
                path.write_text(dump_md(fm, body), encoding="utf-8")
            if result["fixes"]:
                result["status"] = "fixed_fm_only"
            else:
                result["status"] = "no_change"
                result.pop("fixes", None)
            return result
        else:
            # Missing sections inside AUTO block — append sections after AUTO block
            result["fixes"].append(f"insert_sections_in_auto:{'+'.join(missing_in_auto)}")
            section_text = _build_section_stubs(missing_in_auto, title, category, path)
            # Insert INSIDE AUTO block, before AUTO_END
            auto_end_pos = body.find(AUTO_END)
            body = body[:auto_end_pos] + "\n\n" + section_text + "\n\n" + body[auto_end_pos:]
    else:
        # No AUTO block — wrap entire body in AUTO block, then append missing sections
        result["fixes"].append("wrap_in_auto_block")
        missing_sections = [s for s in REQUIRED_SECTIONS if not has_heading(body, s)]
        if missing_sections:
            result["fixes"].append(f"append_missing_sections:{'+'.join(missing_sections)}")

        section_stubs = _build_section_stubs(missing_sections, title, category, path)
        # Wrap body in AUTO block
        new_auto_body = f"{AUTO_START}\n{body.rstrip()}\n\n{section_stubs}\n{AUTO_END}"
        body = new_auto_body

    if not dry_run:
        path.write_text(dump_md(fm, body), encoding="utf-8")

    result["status"] = "fixed"
    return result


def _build_section_stubs(missing: list[str], title: str, category: str, path: Path) -> str:
    """Build stub text for missing required sections."""
    parts = []
    for section in missing:
        if section == "摘要":
            parts.append(f"## 摘要\n\n（待补充：{title} 的内容摘要）")
        elif section == "关键信息":
            parts.append("## 关键信息\n\n（待补充：关键论点和数据）")
        elif section == "来源锚点":
            # Try to infer from provenance/sources
            fm, _ = load_md(path)
            sources = fm.get("sources", [])
            if sources:
                refs = []
                for idx, s in enumerate(sources[:5], 1):
                    if isinstance(s, str):
                        refs.append(f"- [S{idx}] {s}")
                    elif isinstance(s, dict):
                        refs.append(f"- [S{idx}] {s.get('title', s.get('path', str(s)))}")
                parts.append("## 来源锚点\n\n" + "\n".join(refs))
            else:
                parts.append("## 来源锚点\n\n（待补充：原始素材来源标注）")
        elif section == "板块归类":
            parts.append(f"## 板块归类\n\n- 当前板块：{category}\n- 细分领域：（待确认）")
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Fix finance compiled metadata")
    parser.add_argument("--apply", action="store_true", help="Actually apply fixes (default is dry-run)")
    args = parser.parse_args()
    dry_run = not args.apply

    if dry_run:
        print("=== DRY-RUN MODE (no files modified) ===\n")
    else:
        # Backup
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir = WORKSPACE / "backups" / f"fix-finance-compiled-{ts}"
        backup_dir.mkdir(parents=True, exist_ok=True)
        archive = backup_dir / "finance-compiled.tgz"
        print(f"Backing up to {archive} ...")
        shutil.make_archive(str(archive.with_suffix("")), "gztar", root_dir=str(COMPILED_DIR.parent),
                            base_dir="compiled")
        print(f"Backup done: {archive}\n")

    # Collect all .md files in compiled
    all_md = sorted(p for p in COMPILED_DIR.rglob("*.md")
                    if p.name not in IGNORED_NAMES and p.is_file())

    print(f"Scanning {len(all_md)} compiled pages...\n")

    results: list[dict] = []
    stats = {"total": 0, "fixed": 0, "fixed_fm_only": 0, "no_change": 0, "error": 0}

    for path in all_md:
        try:
            r = fix_page(path, dry_run)
            results.append(r)
            stats["total"] += 1
            st = r.get("status", "unknown")
            if st in stats:
                stats[st] += 1
        except Exception as exc:
            stats["total"] += 1
            stats["error"] += 1
            results.append({"path": str(path.relative_to(WIKI_ROOT)), "status": "error", "error": str(exc)})

    # Summary
    print(f"\n{'='*60}")
    print(f"Total: {stats['total']}")
    print(f"  Fixed (body+fm): {stats['fixed']}")
    print(f"  Fixed (fm only): {stats['fixed_fm_only']}")
    print(f"  No change:       {stats['no_change']}")
    print(f"  Errors:          {stats['error']}")

    # Show first N fixed
    fixed = [r for r in results if r.get("status") == "fixed"]
    if fixed:
        print(f"\n--- First {min(20, len(fixed))} fixed pages ---")
        for r in fixed[:20]:
            fixes = r.get("fixes", [])
            print(f"  {r['path']}: {fixes}")

    # Show errors
    errors = [r for r in results if r.get("status") == "error"]
    if errors:
        print(f"\n--- Errors ---")
        for r in errors:
            print(f"  {r['path']}: {r.get('error', '?')}")

    # Save detailed results
    out_path = WORKSPACE / f"reports/fix_finance_compiled_{'apply' if not dry_run else 'dryrun'}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"stats": stats, "results": results}, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(f"\nDetailed results saved to: {out_path}")

    return 0 if stats["error"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
