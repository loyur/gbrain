#!/usr/bin/env python3
"""
Batch fix canonical stock pages missing Obsidian co-reading sections.

Scans all canonical stock compiled files in finance domain and adds any
missing canonical sections before the AUTO-GENERATED:WIKI-MANAGER END marker.

Sections managed:
  - ## 当前有效结论
  - ## 时间线
  - ## 来源锚点
  - ## 冲突与待核实
  - ## 已过期/仅历史参考

Usage:
  python3 skills/rainevo/wiki_manager/heal_canonical_sections.py          # live
  python3 skills/rainevo/wiki_manager/heal_canonical_sections.py --dry-run # preview
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
WIKI_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macwiki"
RAW_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macraw"
COMPILED_DIR = WIKI_ROOT / "finance" / "个股分析"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.wiki_manager.core import dump_markdown  # noqa: E402

# 旧路径前缀（历史 frontmatter 里可能残留）+ 新前缀，统一剥离为 wiki 相对路径
_PATH_PREFIXES = ("memory/macraw/", "memory/macwiki/", "memory/macwiki/")


def _strip_to_wiki_rel(s: str) -> str:
    """Strip absolute/legacy path prefixes to wiki-relative form."""
    for prefix in _PATH_PREFIXES:
        if prefix in s:
            return s.split(prefix, 1)[1]
    if str(WIKI_ROOT) in s:
        return s.replace(str(WIKI_ROOT), "").lstrip("/")
    if str(RAW_ROOT) in s:
        return s.replace(str(RAW_ROOT), "").lstrip("/")
    return s

# Canonical stock 章节标准参考 rules/wiki/page_structure.md
HEADING_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def has_heading(body: str, heading: str) -> bool:
    """Check if a heading exists in the body."""
    pattern = re.compile(r"^##\s+" + re.escape(heading) + r"\s*$", re.MULTILINE)
    return bool(pattern.search(body))


def wiki_relative(path: Path) -> str:
    """Convert an absolute path to a wiki-relative path (e.g. finance/raw/个股分析/...)."""
    try:
        return path.relative_to(WIKI_ROOT).as_posix()
    except ValueError:
        try:
            return path.resolve().relative_to(WORKSPACE_ROOT).as_posix()
        except ValueError:
            return path.resolve().as_posix()


def obsidian_link_target(raw_ref: str) -> str:
    """Convert a wiki-relative path to an Obsidian wikilink target (without .md)."""
    target = raw_ref[:-3] if raw_ref.endswith(".md") else raw_ref
    return target.strip()


def load_frontmatter(text: str) -> tuple[dict, str]:
    """Parse YAML frontmatter from text. Returns (fm, body)."""
    if not text.startswith("---\n"):
        return {}, text

    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    try:
        import yaml
        fm = yaml.safe_load(parts[1]) or {}
    except Exception:
        return {}, text

    body = parts[2]
    return fm, body


def get_source_id(provenance: dict, raw_files: list[str]) -> list[str]:
    """Generate source anchor lines from raw_files for ## 来源锚点 section."""
    lines: list[str] = []
    for idx, raw_ref in enumerate(raw_files, start=1):
        raw_path = WIKI_ROOT / raw_ref
        if raw_path.exists():
            title = raw_path.stem
        else:
            title = Path(raw_ref).stem

        raw_path_obj = Path(raw_ref)
        if len(raw_path_obj.parts) >= 2:
            category = raw_path_obj.parent.name
        else:
            category = "未分类"

        link_target = obsidian_link_target(raw_ref)
        if link_target:
            lines.append(f"- [S{idx}] [[{link_target}|{title}]] — `{raw_ref}` — 原始分类：{category}")
        else:
            lines.append(f"- [S{idx}] {title} — 原始分类：{category}")
    return lines


def get_timeline_lines(raw_files: list[str]) -> list[str]:
    """Generate timeline lines from raw_files."""
    return [f"- [S{idx}] {rf}" for idx, rf in enumerate(raw_files, start=1)]


def add_missing_sections(body: str, raw_files: list[str]) -> tuple[str, list[str]]:
    """Add missing sections before the AUTO-GENERATED END marker."""
    added: list[str] = []

    # Generate source lines
    source_lines: list[str] = []
    if raw_files:
        source_lines = get_source_id({}, raw_files)

    # Precompute S1/S2/etc for source ID check
    source_ids = [f"[S{idx}]" for idx in range(1, len(raw_files) + 1)] if raw_files else []

    sections_to_add: list[tuple[str, str]] = []

    # Check ## 当前有效结论
    if not has_heading(body, "当前有效结论"):
        sections_to_add.append((
            "当前有效结论",
            "## 当前有效结论\n\n"
            "### 看多逻辑\n"
            "- 素材不足，等待新增 raw 证据补充。\n\n"
            "### 风险因素\n"
            "- 暂无自动识别风险。\n\n"
            "### 退出条件\n"
            "- 素材不足，等待人工补充。"
        ))
    else:
        thesis_additions: list[str] = []
        if "### 看多逻辑" not in body:
            thesis_additions.append("### 看多逻辑\n- 素材不足，等待新增 raw 证据补充。")
        if "### 风险因素" not in body:
            thesis_additions.append("### 风险因素\n- 暂无自动识别风险。")
        if "### 退出条件" not in body:
            thesis_additions.append("### 退出条件\n- 素材不足，等待人工补充。")
        if thesis_additions:
            idx = body.find("## 当前有效结论")
            after = body[idx:]
            next_h = HEADING_RE.search(after[20:]) if len(after) > 20 else None
            insert_at = idx + 20 + next_h.start() if next_h else len(body)
            body = body[:insert_at].rstrip() + "\n\n" + "\n\n".join(thesis_additions) + "\n\n" + body[insert_at:].lstrip()
            added.append("当前有效结论(补 thesis 结构)")

    # Check ## 时间线
    if not has_heading(body, "时间线"):
        timeline = get_timeline_lines(raw_files)
        sections_to_add.append((
            "时间线",
            "## 时间线\n\n" + "\n".join(timeline)
        ))

    # Check ## 来源锚点
    if not has_heading(body, "来源锚点"):
        if source_lines:
            sections_to_add.append((
                "来源锚点",
                "## 来源锚点\n\n" + "\n".join(source_lines)
            ))
        else:
            sections_to_add.append(("来源锚点", "## 来源锚点\n\n素材不足"))
    elif raw_files and source_ids:
        # Source anchor exists but source IDs might not be cited
        missing_ids = [sid for sid in source_ids if sid not in body]
        if missing_ids:
            # Insert detailed source index after the 来源锚点 heading
            idx = body.find("## 来源锚点")
            if idx >= 0:
                after = body[idx:]
                if len(after) > 20:
                    next_h = HEADING_RE.search(after[20:])
                else:
                    next_h = None
                if next_h:
                    insert_at = idx + 20 + next_h.start()
                else:
                    insert_at = len(body)
                addition = "### 编译来源索引\n\n" + "\n".join(source_lines)
                body = body[:insert_at].rstrip() + "\n\n" + addition + "\n\n" + body[insert_at:].lstrip()
                added.append("来源锚点(补来源索引)")

    # Check ## 冲突与待核实
    if not has_heading(body, "冲突与待核实"):
        sections_to_add.append((
            "冲突与待核实",
            "## 冲突与待核实\n\n- 暂无自动识别冲突；如 raw 之间出现口径不一致，优先在此保留并标注来源编号。"
        ))

    # Check ## 已过期/仅历史参考
    if not has_heading(body, "已过期/仅历史参考"):
        sections_to_add.append((
            "已过期/仅历史参考",
            "## 已过期/仅历史参考\n\n- 暂无。"
        ))

    if sections_to_add:
        addition_text = "\n\n".join(s[1] for s in sections_to_add)
        added.extend(s[0] for s in sections_to_add)
        body = body.rstrip() + "\n\n" + addition_text + "\n\n"

    return body, added


def get_raw_files(fm: dict) -> list[str]:
    """Extract raw files list from frontmatter provenance."""
    provenance = fm.get("provenance", {})
    if isinstance(provenance, str):
        try:
            provenance = json.loads(provenance)
        except (json.JSONDecodeError, TypeError):
            provenance = {}

    raw_files = provenance.get("raw_files", [])
    if isinstance(raw_files, list) and raw_files:
        result = []
        for rf in raw_files:
            if not isinstance(rf, str):
                continue
            rf = _strip_to_wiki_rel(rf)
            result.append(rf)
        return result

    # Try provenance.raw_file or frontmatter.raw_file
    raw_file = provenance.get("raw_file", fm.get("raw_file", ""))
    if isinstance(raw_file, str) and raw_file.strip():
        raw_file = _strip_to_wiki_rel(raw_file)
        return [raw_file]

    # Try sources list
    sources = fm.get("sources", [])
    if isinstance(sources, list) and sources:
        result = []
        for s in sources:
            if not isinstance(s, str) or not s.strip():
                continue
            s = _strip_to_wiki_rel(s)
            result.append(s)
        if result:
            return result

    # Fallback: find raw files by stock_code
    stock_code = str(fm.get("stock_code", "")).strip()
    if stock_code:
        raw_dir = WIKI_ROOT / "finance" / "raw" / "个股分析"
        code_prefix = stock_code.split(".")[0]
        for rp in sorted(raw_dir.rglob("*.md")):
            if rp.name.startswith(code_prefix):
                return [wiki_relative(rp)]

    return []


def default_cross_references(path: Path, fm: dict) -> dict[str, list[str]]:
    """Build a conservative local cross_references skeleton for a stock page."""
    current_sector = {
        str(fm.get(key) or "").strip()
        for key in ("sector", "industry", "board", "plate")
        if str(fm.get(key) or "").strip()
    }
    same_sector: list[str] = []
    if current_sector and COMPILED_DIR.exists():
        for other in sorted(COMPILED_DIR.glob("*.md")):
            if other == path or other.name == "index.md":
                continue
            try:
                other_fm, _other_body = load_frontmatter(other.read_text("utf-8"))
            except Exception:
                continue
            other_sector = {
                str(other_fm.get(key) or "").strip()
                for key in ("sector", "industry", "board", "plate")
                if str(other_fm.get(key) or "").strip()
            }
            if current_sector.intersection(other_sector):
                same_sector.append(other.stem)
    return {"same_sector": same_sector[:24], "same_theme": [], "related_topics": []}


def heal_page(path: Path, dry_run: bool = True) -> dict:
    """Heal a single canonical stock page, adding missing sections."""
    text = path.read_text("utf-8")
    fm, body = load_frontmatter(text)

    if not fm:
        return {"path": str(path), "status": "skip", "reason": "no valid frontmatter"}

    page_kind = str(fm.get("page_kind", fm.get("provenance", {}).get("page_kind", ""))).strip()
    if page_kind != "canonical_stock":
        return {"path": str(path), "status": "skip", "reason": f"not canonical_stock (page_kind={page_kind})"}

    fm_changes: list[str] = []
    cross_refs = fm.get("cross_references")
    if not isinstance(cross_refs, dict):
        fm["cross_references"] = default_cross_references(path, fm)
        fm_changes.append("cross_references")
    else:
        changed = False
        for key in ("same_sector", "same_theme", "related_topics"):
            if not isinstance(cross_refs.get(key), list):
                cross_refs[key] = []
                changed = True
        if changed:
            fm["cross_references"] = cross_refs
            fm_changes.append("cross_references")

    required = ["来源锚点", "当前有效结论", "时间线", "冲突与待核实", "已过期/仅历史参考"]
    present = [h for h in required if has_heading(body, h)]
    missing = [h for h in required if not has_heading(body, h)]

    if not missing and not fm_changes:
        # Still check if source IDs are properly cited
        raw_files = get_raw_files(fm)
        if raw_files:
            source_ids = [f"[S{idx}]" for idx in range(1, len(raw_files) + 1)]
            missing_ids = [sid for sid in source_ids if sid not in body]
            if not missing_ids:
                return {"path": str(path), "status": "ok", "reason": "all sections present"}

        return {"path": str(path), "status": "ok", "reason": "all sections present"}

    raw_files = get_raw_files(fm)

    # Find the AUTO-GENERATED end marker
    auto_end_idx = text.find("<!-- AUTO-GENERATED:WIKI-MANAGER END -->")
    if auto_end_idx < 0:
        auto_end_idx = text.find("WIKI-MANAGER END")

    if auto_end_idx < 0 and missing:
        return {"path": str(path), "status": "skip", "reason": "no AUTO-GENERATED markers"}

    auto_end_marker = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
    auto_end_idx = body.find(auto_end_marker)
    if auto_end_idx < 0:
        auto_end_idx = body.find("WIKI-MANAGER END")
    if auto_end_idx < 0 and missing:
        return {"path": str(path), "status": "skip", "reason": "no AUTO-GENERATED END marker"}

    if auto_end_idx >= 0:
        auto_body = body[:auto_end_idx]
        after_marker = body[auto_end_idx:]
    else:
        auto_body = body
        after_marker = ""

    modified_auto, added = add_missing_sections(auto_body, raw_files)
    added.extend(fm_changes)

    if not added and raw_files:
        # Still check source IDs
        source_ids = [f"[S{idx}]" for idx in range(1, len(raw_files) + 1)]
        missing_ids = [sid for sid in source_ids if sid not in modified_auto]
        if not missing_ids:
            return {"path": str(path), "status": "ok", "reason": "all sections ok"}
        # Missing source IDs means we need to add compile source index
        # But add_missing_sections already handles that via the "来源锚点(补来源索引)" path
        # If we got here, that path already ran
        if not added:
            return {"path": str(path), "status": "ok", "reason": "all sections ok"}

    if dry_run:
        return {
            "path": str(path),
            "status": "would_patch",
            "changes": added,
            "missing": missing,
        }

    modified_body = modified_auto + after_marker

    path.write_text(dump_markdown(fm, modified_body), "utf-8")

    return {
        "path": str(path),
        "status": "patched",
        "changes": added,
        "missing": missing,
    }


def main() -> None:
    dry_run = "--dry-run" in sys.argv or "-n" in sys.argv

    if not COMPILED_DIR.exists():
        print(f"ERROR: Compiled directory not found: {COMPILED_DIR}", file=sys.stderr)
        sys.exit(1)

    print(f"{'DRY RUN (use without --dry-run to apply)' if dry_run else 'LIVE'}")
    print(f"Scanning: {COMPILED_DIR}")
    print()

    stats = {"ok": 0, "skip": 0, "would_patch": 0, "patched": 0, "error": 0}
    total_files = 0

    EXCLUDED = frozenset({"index.md", "_index.md", "hot.md", "log.md", "README.md"})

    for p in sorted(COMPILED_DIR.rglob("*.md")):
        if p.name in EXCLUDED:
            continue

        total_files += 1

        try:
            result = heal_page(p, dry_run=dry_run)
        except Exception as exc:
            stats["error"] += 1
            print(f"  ERROR {p.name}: {exc}")
            continue

        s = result["status"]
        stats[s] = stats.get(s, 0) + 1

        if s == "patched":
            changes = ", ".join(result.get("changes", []))
            print(f"  PATCHED {p.name}: +{changes}")
        elif s == "would_patch":
            changes = ", ".join(result.get("changes", []))
            print(f"  WOULD_PATCH {p.name}: +{changes}")
        elif s == "error":
            print(f"  ERROR {p.name}: {result.get('reason', 'unknown')}")

    print()
    print(f"Total files scanned: {total_files}")
    print(f"  ok (already complete): {stats.get('ok', 0)}")
    print(f"  skip (not canonical):  {stats.get('skip', 0)}")
    if dry_run:
        print(f"  would_patch:           {stats.get('would_patch', 0)}")
    else:
        print(f"  patched:               {stats.get('patched', 0)}")
    print(f"  errors:                {stats.get('error', 0)}")
    print(f"  Auto-generated section count: {stats.get('patched', 0) + stats.get('would_patch', 0)}")


if __name__ == "__main__":
    main()
