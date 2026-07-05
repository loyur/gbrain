#!/usr/bin/env python3
"""
fix-provenance-paths.py — 批量修正 macwiki compiled 页面中的 provenance 旧路径。

旧路径格式: <domain>/raw/<子目录名>/<文件名>.md
新路径格式: macraw/<domain>/<英文子目录名>/<文件名>.md

映射规则:
  finance/raw/宏观研究/  → macraw/finance/macro-research/
  finance/raw/每日信息汇总/ → macraw/finance/daily-digest/
  finance/raw/方法论/  → macraw/finance/methodology/
  finance/raw/知识星球/  → macraw/finance/zsxq/
  finance/raw/个股分析/  → macraw/finance/stock-analysis/
  finance/raw/其他新闻/  → macraw/finance/other-news/
  finance/raw/宏观分析/  → macraw/finance/macro-analysis/
  finance/raw/投资复盘/  → macraw/finance/research-notes/
  finance/raw/雪球/      → macraw/finance/xueqiu/
  finance/raw/散户情绪/  → macraw/finance/retail-sentiment/
  finance/raw/市场热点/  → macraw/finance/market-hotspots/
  finance/raw/政策/      → macraw/finance/policy/
  finance/raw/行业研究/  → macraw/finance/research-notes/
  finance/raw/AI算力/    → macraw/finance/ai-computing/
  finance/raw/AI板块/    → macraw/finance/ai-computing/
  finance/raw/金融地产/  → macraw/finance/cyclical-industries/
  finance/raw/消费医药/  → macraw/finance/consumer-healthcare/
  finance/raw/新能源/    → macraw/finance/new-energy/
  finance/raw/stock/     → macraw/finance/stock/
  finance/raw/ procedures/ → macraw/finance/trading-rules/

  ai/raw/Hermes 主会话/   → macraw/ai/hermes-session/
  ai/raw/AI热点与信息/    → macraw/ai/ai-trends-info/
  ai/raw/记忆系统/        → macraw/ai/memory-system/
  ai/raw/AI工程与工具链/   → macraw/ai/ai-engineering-toolchain/
  ai/raw/系统架构/        → macraw/ai/system-architecture/
  ai/raw/经验沉淀/        → macraw/ai/learnings/
  ai/raw/AI技术与模型/    → macraw/ai/ai-tech-models/
  ai/raw/Agent运行经验/    → macraw/ai/agent-operational-experience/
  ai/raw/系统运维/        → macraw/ai/system-operations/
  ai/raw/AI架构研究/       → macraw/ai/ai-architecture-research/
  ai/raw/主会话路由铁律/    → macraw/ai/hermes-session/

  reading/raw/            → macraw/reading/ (flat, no subdir)

Usage:
  python3 scripts/fix-provenance-paths.py [--dry-run] [--verbose]
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# ── Configuration ──────────────────────────────────────────────────────────

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent  # ~/.hermes/skills/rainevo
MACWIKI_DIR = WORKSPACE_ROOT / "memory" / "macwiki"
MACRAW_DIR = WORKSPACE_ROOT / "memory" / "macraw"

# Subdirectory name mapping: old Chinese → new English
FINANCE_SUBDIR_MAP: dict[str, str] = {
    "宏观研究": "macro-research",
    "每日信息汇总": "daily-digest",
    "方法论": "methodology",
    "知识星球": "zsxq",
    "个股分析": "stock-analysis",
    "其他新闻": "other-news",
    "宏观分析": "macro-analysis",
    "投资复盘": "research-notes",
    "雪球": "xueqiu",
    "散户情绪": "retail-sentiment",
    "市场热点": "market-hotspots",
    "政策": "policy",
    "行业研究": "research-notes",
    "AI算力": "ai-computing",
    "AI板块": "ai-computing",
    "金融地产": "cyclical-industries",
    "消费医药": "consumer-healthcare",
    "新能源": "new-energy",
    "stock": "stock",
    "procedures": "trading-rules",
    # Already-English subdirs that also appear
    "daily-digest": "daily-digest",
    "macro-research": "macro-research",
    "archive": "archive",
}

AI_SUBDIR_MAP: dict[str, str] = {
    "AI热点与信息": "ai-trends-info",
    "AI工程与工具链": "ai-engineering-toolchain",
    "AI技术与模型": "ai-tech-models",
    "AI架构研究": "ai-architecture-research",
    "AI板块": "ai-trends-info",
    "AI算力": "ai-computing",
    "记忆系统": "memory-system",
    "系统架构": "system-architecture",
    "系统运维": "system-operations",
    "经验沉淀": "learnings",
    "Agent运行经验": "agent-operational-experience",
    "Hermes 主会话": "hermes-session",
    "主会话路由铁律": "hermes-session",
    "hermes-session": "hermes-session",
    "learnings": "learnings",
    "auto-evolution": "auto-evolution",
    "workflows": "workflows",
}


def build_path_rewriter() -> callable:
    """Build a function that rewrites old provenance paths to new paths."""

    def rewrite(old_ref: str) -> str:
        """Rewrite a single provenance path reference."""
        if not old_ref or not isinstance(old_ref, str):
            return old_ref

        text = old_ref.strip()
        if not text:
            return old_ref

        # Strip surrounding [[...]] if present
        stripped = text
        if stripped.startswith("[[") and stripped.endswith("]]"):
            inner = stripped[2:-2]
            # Handle [[path|label]] → extract path
            if "|" in inner:
                inner = inner.split("|")[0]
            stripped = inner.strip()

        new_path = _rewrite_path(stripped)
        if new_path == stripped:
            return old_ref  # No change needed

        # Re-wrap if was wikilink
        if text.startswith("[[") and text.endswith("]]"):
            return f"[[{new_path}]]"
        return new_path

    return rewrite


def _rewrite_path(path: str) -> str:
    """Core path rewriting logic.

    Handles three patterns:
    1. finance/raw/<subdir>/<file>  → macraw/finance/<mapped_subdir>/<file>
    2. ai/raw/<subdir>/<file>       → macraw/ai/<mapped_subdir>/<file>
    3. reading/raw/<file>             → macraw/reading/<file>
    4. finance/raw/<file> (no subdir) → macraw/finance/<file>
    5. ai/raw/<file> (no subdir)     → macraw/ai/<file>
    """
    # Normalize backslashes
    path = path.replace("\\", "/")

    # ── finance/raw/ ─────────────────────────────────────────────────────
    if path.startswith("finance/raw/"):
        rest = path[len("finance/raw/"):]
        parts = rest.split("/", 1)
        if len(parts) == 2:
            old_subdir = parts[0]
            filename = parts[1]
            new_subdir = FINANCE_SUBDIR_MAP.get(old_subdir, old_subdir)
            new_path = f"macraw/finance/{new_subdir}/{filename}"
            # Verify the target exists
            target = MACRAW_DIR / new_path
            if target.exists():
                return new_path
            # If not found with mapping, try original subdir name
            target_orig = MACRAW_DIR / f"finance/{old_subdir}/{filename}"
            if target_orig.exists():
                return f"macraw/finance/{old_subdir}/{filename}"
            # Return mapped path anyway (file may have been renamed)
            return new_path
        else:
            # No subdir: finance/raw/<file> → macraw/finance/<file>
            return f"macraw/finance/{rest}"

    # ── ai/raw/ ─────────────────────────────────────────────────────────
    if path.startswith("ai/raw/"):
        rest = path[len("ai/raw/"):]
        parts = rest.split("/", 1)
        if len(parts) == 2:
            old_subdir = parts[0]
            filename = parts[1]
            new_subdir = AI_SUBDIR_MAP.get(old_subdir, old_subdir)
            new_path = f"macraw/ai/{new_subdir}/{filename}"
            target = MACRAW_DIR / new_path
            if target.exists():
                return new_path
            target_orig = MACRAW_DIR / f"ai/{old_subdir}/{filename}"
            if target_orig.exists():
                return f"macraw/ai/{old_subdir}/{filename}"
            return new_path
        else:
            return f"macraw/ai/{rest}"

    # ── reading/raw/ ─────────────────────────────────────────────────────
    if path.startswith("reading/raw/"):
        rest = path[len("reading/raw/"):]
        # reading files are flat in macraw/reading/
        return f"macraw/reading/{rest}"

    return path


def load_markdown(path: Path) -> tuple[dict, str]:
    """Load frontmatter and body from a markdown file."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        import yaml
        fm = yaml.safe_load(parts[1]) or {}
    except Exception:
        # Fallback: try JSON parse for inline JSON provenance
        fm = {}
    body = parts[2]
    if body.startswith("\n"):
        body = body[1:]
    return fm, body


def dump_markdown(frontmatter: dict, body: str) -> str:
    """Serialize frontmatter + body back to markdown."""
    import yaml
    fm_text = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True, sort_keys=False)
    return f"---\n{fm_text}---\n{body}"


def rewrite_provenance_paths(frontmatter: dict, rewrite: callable) -> dict:
    """Rewrite all provenance path references in frontmatter."""
    provenance = frontmatter.get("provenance")
    if isinstance(provenance, dict):
        # Rewrite raw_file (string)
        if "raw_file" in provenance and isinstance(provenance["raw_file"], str):
            provenance["raw_file"] = rewrite(provenance["raw_file"])

        # Rewrite raw_files (list)
        if "raw_files" in provenance and isinstance(provenance["raw_files"], list):
            provenance["raw_files"] = [rewrite(f) for f in provenance["raw_files"]]

        # Rewrite source_hashes keys (they may contain old paths)
        if "source_hashes" in provenance and isinstance(provenance["source_hashes"], dict):
            new_hashes = {}
            for k, v in provenance["source_hashes"].items():
                new_key = rewrite(str(k)) if isinstance(k, str) else k
                new_hashes[new_key] = v
            provenance["source_hashes"] = new_hashes

        frontmatter["provenance"] = provenance

    # Also check top-level raw_file / raw_files (some pages have them outside provenance)
    for key in ("raw_file", "raw_files"):
        if key in frontmatter:
            if isinstance(frontmatter[key], str):
                frontmatter[key] = rewrite(frontmatter[key])
            elif isinstance(frontmatter[key], list):
                frontmatter[key] = [rewrite(f) for f in frontmatter[key]]

    return frontmatter


def contains_old_path(text: str) -> bool:
    """Check if text contains any old provenance path patterns."""
    return bool(re.search(r'(?:finance|ai|reading)/raw/', text))


def main():
    dry_run = "--dry-run" in sys.argv
    verbose = "--verbose" in sys.argv

    if not MACWIKI_DIR.exists():
        print(f"ERROR: macwiki directory not found: {MACWIKI_DIR}", file=sys.stderr)
        sys.exit(1)

    rewrite = build_path_rewriter()

    stats = {"checked": 0, "modified": 0, "skipped": 0, "errors": 0}
    modified_files: list[str] = []
    unmapped_paths: dict[str, int] = {}  # path → count

    md_files = sorted(MACWIKI_DIR.rglob("*.md"))
    print(f"Scanning {len(md_files)} files in {MACWIKI_DIR} ...")

    for md_file in md_files:
        stats["checked"] += 1

        try:
            text = md_file.read_text(encoding="utf-8")
        except Exception as exc:
            stats["errors"] += 1
            if verbose:
                print(f"  ERROR reading {md_file}: {exc}")
            continue

        if not contains_old_path(text):
            stats["skipped"] += 1
            continue

        try:
            fm, body = load_markdown(md_file)
        except Exception:
            stats["skipped"] += 1
            continue

        original_fm_str = json.dumps(fm, ensure_ascii=False, sort_keys=True)
        fm = rewrite_provenance_paths(fm, rewrite)
        new_fm_str = json.dumps(fm, ensure_ascii=False, sort_keys=True)

        if original_fm_str == new_fm_str:
            # No change in frontmatter — might be in body (e.g. cross-ref links)
            # Also scan body for old paths in Obsidian-style links
            new_body = _rewrite_body_links(body, rewrite)
            if new_body == body:
                stats["skipped"] += 1
                continue
            body = new_body
        else:
            # Also rewrite body links
            new_body = _rewrite_body_links(body, rewrite)
            if new_body != body:
                body = new_body

        stats["modified"] += 1
        rel_path = md_file.relative_to(WORKSPACE_ROOT)
        modified_files.append(str(rel_path))

        # Collect unmapped paths for report
        for old_p in re.findall(r'(?:finance|ai|reading)/raw/[^\s"\'\\]\)>]+', text):
            rewritten = _rewrite_path(old_p)
            if rewritten != old_p:
                target = MACRAW_DIR / rewritten
                if not target.exists():
                    unmapped_paths[old_p] = unmapped_paths.get(old_p, 0) + 1

        if dry_run:
            print(f"  WOULD MODIFY: {rel_path}")
            if verbose:
                # Show diff
                fm_changes = []
                orig_fm, _ = load_markdown(md_file)
                for k in set(list(orig_fm.get("provenance", {}).keys()) + list(fm.get("provenance", {}).keys())):
                    ov = orig_fm.get("provenance", {}).get(k)
                    nv = fm.get("provenance", {}).get(k)
                    if ov != nv:
                        fm_changes.append(f"    provenance.{k}: {ov} → {nv}")
                for line in fm_changes[:5]:
                    print(line)
        else:
            new_text = dump_markdown(fm, body)
            md_file.write_text(new_text, encoding="utf-8")
            if verbose:
                print(f"  MODIFIED: {rel_path}")

    # ── Summary ──────────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"Provenance Path Fix — {'DRY RUN' if dry_run else 'APPLIED'}")
    print(f"{'='*60}")
    print(f"  Scanned:    {stats['checked']} files")
    print(f"  Modified:   {stats['modified']} files")
    print(f"  Skipped:    {stats['skipped']} files (no old paths)")
    print(f"  Errors:     {stats['errors']} files")

    if unmapped_paths:
        print(f"\n⚠ Unmapped paths (target file not found in macraw):")
        for p, count in sorted(unmapped_paths.items(), key=lambda x: -x[1])[:20]:
            print(f"  [{count}x] {p}")

    if modified_files:
        print(f"\nModified files:")
        for f in modified_files[:50]:
            print(f"  {f}")
        if len(modified_files) > 50:
            print(f"  ... and {len(modified_files) - 50} more")


def _rewrite_body_links(body: str, rewrite: callable) -> str:
    """Rewrite old provenance paths in Obsidian-style [[links]] within body text."""
    # Match [[path]] and [[path|label]] patterns
    def replace_link(match: re.Match) -> str:
        prefix = match.group(1)  # [[
        path = match.group(2)
        suffix = match.group(3)  # ]] or |label]]

        if not contains_old_path(path):
            return match.group(0)

        # Split pipe label
        if "|" in path:
            parts = path.split("|", 1)
            new_path = rewrite(parts[0].strip())
            return f"{prefix}{new_path}|{parts[1]}{suffix}"
        else:
            new_path = rewrite(path.strip())
            return f"{prefix}{new_path}{suffix}"

    # Match [[...]] and [[...|...]]
    return re.sub(r'(\[\[)([^\]]+?)(\]\])', replace_link, body)


if __name__ == "__main__":
    main()
