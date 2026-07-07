"""
daily_info_compile.py — compile raw inputs into the finance compiled daily overview.

Reads the raw page produced by `daily_info_append_raw.py`, sends the full text
to an LLM for thematic synthesis, and writes back an AI-compiled version that
matches the format of the hand-curated 2026-05-28 edition (wiki_manager style).

Usage:
    python3 -m skills.rainevo.wiki_manager daily-info --date 2026-05-30
    python3 -m skills.rainevo.wiki_manager daily-info --date 2026-05-30 --dry-run
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

# ── paths ──────────────────────────────────────────────────────────────────

from skills.rainevo.wiki_manager._shared import WORKSPACE_ROOT  # noqa: E402

# Discover canonical compiled-page root (case-sensitive on some filesystems).
# 历史曾含 macclaw/finance/compiled/ 候选 (macwiki 旧名), 2026-06-29 删除:
# macclaw 已不存在, 该候选是死路径, 且若误存在会导致 daily_info 写错 vault。
_CANDIDATE_PAGE_ROOTS = [
    WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/finance/每日信息汇总",
]
DEFAULT_PAGE_ROOT = next((p for p in _CANDIDATE_PAGE_ROOTS if p.exists()), _CANDIDATE_PAGE_ROOTS[0])
STATE_ROOT = WORKSPACE_ROOT / "state" / "daily_info"


def _refresh_finance_index_after_compile(target_date: str, compiled_items: list[dict]) -> None:
    """编译完成后刷新 finance 域 index.md/log.md。

    daily_info_compile 写入 canonical 目录 macwiki/finance/每日信息汇总/，
    但历史上从不刷新域根 index.md/log.md，导致目录索引长期 stale。
    此处惰性调用 update_hot_index.update_domain 统一刷新；失败不阻断编译
    （index 更新是编译的后置附带动作，不应让它的失败吃掉编译成果）。
    """
    try:
        from skills.rainevo.wiki_manager.update_hot_index import update_domain
        update_domain(
            "finance",
            dry_run=False,
            compiled_items=compiled_items,
            compile_trigger="daily_info_compile",
        )
        print(f"[daily_info_compile] refreshed finance index/log after {target_date}", file=sys.stderr)
    except Exception as exc:
        # index 更新失败不应让已完成的编译成果丢失
        print(f"[daily_info_compile] WARN: index/log refresh failed: {exc}", file=sys.stderr)


# ── source key normalization ───────────────────────────────────────────────

SOURCE_ALIASES: dict[str, str] = {
    "知识星球": "zsxq",
    "韭研公社": "jiuyan",
    "jiuyangongshe": "jiuyan",
    "东方财富快讯": "eastmoney_news",
    "东方财富-东方视点": "eastmoney_news",
    "东方财富研报": "eastmoney_news",
    "eastmoney": "eastmoney_news",
    "金斧头星球": "jinfutou_zsxq",
    "雪球": "xueqiu",
    "xueqiu": "xueqiu",
    "wechat_stock_group": "wechat_stock_group",
    "微信公众号": "news_data",
    "新浪财经": "news_data",
}

SOURCE_BATCHES_TOPIC: dict[str, list[str]] = {
    "batch_1_social": ["zsxq", "jinfutou_zsxq", "wechat_stock_group"],
    "batch_2_media": ["jiuyan", "eastmoney_news", "xueqiu"],
    "batch_3_data": ["news_data", "research_report", "daily_info_raw_bundle", "other"],
}


def source_key_for(item: dict) -> str:
    """Normalize raw source string to a canonical source_key."""
    raw = (item.get("source") or item.get("source_key") or "").strip()
    if raw.startswith("发现报告("):
        return "research_report"
    return SOURCE_ALIASES.get(raw, "other")


WINDOWS = ("morning", "midday", "afternoon", "evening")


# ── dataclasses for batched mode ────────────────────────────────────────────

@dataclass
class SourceShard:
    batch_name: str
    source_key: str
    shard_no: int
    items: list[dict] = field(default_factory=list)
    input_chars: int = 0


@dataclass
class SourceBatch:
    name: str
    source_keys: list[str] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)
    shards: list[SourceShard] = field(default_factory=list)
    truncated: dict | None = None  # {"dropped_shards": N, "dropped_items": M, "source_key": str} or None


# ── arg parsing ────────────────────────────────────────────────────────────

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Compile raw inputs into the finance compiled daily overview.")
    p.add_argument("--date", dest="target_date", help="YYYY-MM-DD (default: today)")
    p.add_argument("--page-root", default=str(DEFAULT_PAGE_ROOT))
    p.add_argument("--state-root", default=str(STATE_ROOT))
    p.add_argument("--raw-page-root", default=None)
    p.add_argument("--raw-page-path", default=None)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-routing", action="store_true", help="Skip difficulty routing, use default model")
    p.add_argument("--no-difficulty-routing", dest="no_difficulty_routing", action="store_true",
                   help="Skip score-based shard difficulty routing (all shards use default chain)")
    p.add_argument("--no-xunfei", dest="no_difficulty_routing", action="store_true",
                   help=argparse.SUPPRESS)  # legacy alias, 讯飞已下线
    p.add_argument("--simple-model", default=None, help="Model for simple shards (default: zai/glm-5-turbo)")
    p.add_argument("--medium-model", default=None, help="Model for medium shards (default: zai/glm-5-turbo)")
    p.add_argument("--hard-model", default="deepseek/deepseek-v4-flash", help="Model for hard shards")
    # batched mode arguments
    p.add_argument("--batch-mode", choices=["source-map-reduce"], default=None,
                   help="Enable batched compile by source key")
    p.add_argument("--source-batches", choices=["topic"], default="topic",
                   help="Batch grouping policy (default: topic)")
    p.add_argument("--max-shard-items", type=int, default=40)
    p.add_argument("--max-shard-chars", type=int, default=100_000)
    p.add_argument("--max-batch-shards", type=int, default=20,
                   help="Max shards per batch before truncation (default 20; raised from 8 after P2 concurrency)")
    p.add_argument("--max-shard-workers", type=int, default=4,
                   help="Max concurrent workers for shard compilation within a batch (default 4)")
    p.add_argument("--fail-on-partial", action="store_true",
                   help="Abort final page write if any batch fails")
    p.add_argument("--max-page-size", type=int, default=50 * 1024,
                   help="Max page size in bytes before auto-split (default: 50KB)")
    p.add_argument("--max-page-bytes", type=int, default=_MAX_PAGE_BYTES,
                   help="Hard cap on total page bytes after preserve_append_sections; "
                        "oldest preserved sections are dropped until under cap (default: 60KB)")
    p.add_argument("--max-page-bytes-only", action="store_true",
                   help="Only check page volume without splitting; emit warning if over limit")
    p.add_argument("--forbidden-filter", action=argparse.BooleanOptionalAction,
                   default=True,
                   help="Enable forbidden-section filter (default: True); "
                        "use --no-forbidden-filter to bypass")
    p.add_argument("--forbidden-filter-dry-run", action="store_true",
                   help="Print forbidden-section filter diff without writing")
    p.add_argument("--output-state-root", default=None,
                   help="Override state root for compiled_batches output")
    return p.parse_args(argv)


def resolve_date(raw: str | None) -> str:
    return raw or date.today().isoformat()


# ── metadata helpers ───────────────────────────────────────────────────────

def _clean_tags(tags: list[str] | None) -> list[str]:
    """Sanitize tags to 06-07-style clean inline values.

    - Strip Markdown bold (**) and backticks and newlines.
    - Drop empties.
    - Drop bracket-fragment values starting with '（'.
    - Drop values containing '当前板块'.
    - Deduplicate preserving order.
    - Limit to 30 entries.
    """
    if not tags:
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        t = (raw or "").replace("**", "").replace("`", "").replace("\n", " ").strip()
        if not t:
            continue
        if t.startswith("（"):
            continue
        if "当前板块" in t:
            continue
        if t in seen:
            continue
        seen.add(t)
        cleaned.append(t)
    return cleaned[:30]


def page_frontmatter(target_date: str, sources_line: str, tags: list[str] | None = None) -> str:
    """Return YAML frontmatter matching 2026-06-07 wiki_manager style."""
    now_iso = datetime.now().strftime("%Y-%m-%d")
    clean = _clean_tags(tags)
    tags_line = f"tags: {json.dumps(clean, ensure_ascii=False)}"
    return "\n".join([
        "---",
        f"title: 每日信息汇总 {target_date}",
        "type: compiled",
        "domain: finance",
        "category: 每日信息汇总",
        "status: published",
        "confidence: medium",
        "sources: ''",
        "provenance:",
        "  workflow: daily_info_compile",
        "  final_compile: llm",
        "  final_compiler_role: xuanwu",
        "  llm_provider: wiki_manager_llm",
        f"  compiled_at: '{datetime.now().isoformat(timespec='seconds')}'",
        f"created: '{now_iso}'",
        f"updated: '{now_iso}'",
        "generated_by: wiki_manager",
        tags_line,
        f"date: '{target_date}'",
        "workflow: wiki_manager",
        "---",
    ])


def raw_page_path_for(args: argparse.Namespace, target_date: str) -> Path:
    if args.raw_page_path:
        return Path(args.raw_page_path)
    raw_page_root = Path(args.raw_page_root) if args.raw_page_root else Path(args.state_root)
    return raw_page_root / target_date / "raw_page" / "daily_raw.md"


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def split_large_page(
    path: Path,
    content: str,
    max_size: int = 50 * 1024,
) -> list[Path]:
    """Split a large page (>max_size bytes) by ``## `` H2 headings.

    The first shard retains the YAML frontmatter; each subsequent shard is a
    standalone markdown fragment named *xxx_pt2.md*, *xxx_pt3.md*, etc.
    Returns the list of written paths.
    """
    if len(content.encode("utf-8")) <= max_size:
        atomic_write_text(path, content)
        return [path]

    # Split into frontmatter + body
    import re
    fm_match = re.match(r"^---\s*\n.*?\n---\s*\n", content, re.DOTALL)
    frontmatter = fm_match.group(0) if fm_match else ""
    body = content[len(frontmatter):] if fm_match else content

    # Split body at ``## `` H2 headings (keep delimiter)
    h2_parts = re.split(r"^(## \S[^\n]*)", body, flags=re.MULTILINE)
    # Rejoin: each part is [before_h2, h2_heading, after_h2, ...]
    sections: list[str] = []
    i = 0
    while i < len(h2_parts):
        if h2_parts[i].startswith("## "):
            # This is a heading; combine heading + its content
            heading = h2_parts[i]
            content_part = h2_parts[i + 1] if i + 1 < len(h2_parts) else ""
            sections.append(heading + content_part)
            i += 2
        else:
            # Pre-heading intro (e.g. the AUTO-GENERATED start marker + page title)
            if h2_parts[i].strip():
                sections.insert(0, h2_parts[i])  # make it first
            i += 1

    # Distribute sections across shards
    shards: list[list[str]] = []
    current_shard: list[str] = []
    current_size = len(frontmatter.encode("utf-8")) if frontmatter else 0

    for sec in sections:
        sec_bytes = len(sec.encode("utf-8"))
        if current_size + sec_bytes > max_size and current_shard:
            shards.append(current_shard)
            current_shard = []
            current_size = 0
        current_shard.append(sec)
        current_size += sec_bytes

    if current_shard:
        shards.append(current_shard)

    if not shards:
        shards = [sections] if sections else [[""]]

    # Write shards
    stem = path.stem  # e.g. 2026-07-04
    suffix = path.suffix or ".md"
    written: list[Path] = []

    for idx, shard_sections in enumerate(shards):
        part_label = f"_pt{idx + 1}" if idx > 0 else ""
        shard_path = path.parent / f"{stem}{part_label}{suffix}"

        if idx == 0 and frontmatter:
            shard_content = frontmatter + "\n" + "".join(shard_sections)
        else:
            shard_content = "".join(shard_sections)

        atomic_write_text(shard_path, shard_content)
        written.append(shard_path)

    print(f"[daily_info_compile] split_large_page: {path.name} → "
          f"{[p.name for p in written]} ({len(content.encode('utf-8'))} bytes > {max_size} limit)",
          file=sys.stderr)
    return written


PRESERVED_APPEND_HEADINGS = ("当日编译记录",)

_FORBIDDEN_SECTION_PREFIXES = (
    "## 板块归类",
    "## 摘要",
    "## 关键信息",
    "## 来源锚点",
    "## 免责声明",
    "## 风险提示",
    "## 法律声明",
    "## 小作文/段子群总结",
    # 模板残留：永远不 preserve，否则每次重编译都会重复堆积。
    # compile record 可从 state/daily_info raw 重建，无需在页面里保留。
    "## Manual Notes",
    "## 当日编译记录",
)

_MAX_PRESERVE_CHARS = 8192
# 整页硬上限：preserve 段全部追加后若超过此阈值，从最旧的 preserve 段开始丢弃。
# 与 --max-page-size（split_large_page 拆分用，默认 50KB）并存：后者只拆文件不丢内容。
_MAX_PAGE_BYTES = 60 * 1024
_PYTEST_TMP_MARKERS = (
    "/private/var/folders/",
    "pytest-of-",
    "/tmp/pytest-",
    "finance-compiled-daily",
)


def _contains_pollution(text: str) -> bool:
    """Return True if text contains pytest/tmp path markers indicating pollution."""
    return any(marker in text for marker in _PYTEST_TMP_MARKERS)


def _extract_h2_section(markdown: str, heading: str) -> str:
    lines = markdown.splitlines()
    start = None
    marker = f"## {heading}"
    for idx, line in enumerate(lines):
        if line.strip() == marker:
            start = idx
            break
    if start is None:
        return ""

    end = len(lines)
    for idx in range(start + 1, len(lines)):
        if lines[idx].startswith("## "):
            end = idx
            break
    return "\n".join(lines[start:end]).strip()


def _filter_forbidden_sections(text: str) -> str | None:
    """Drop forbidden H2 sections (heading + body) from preserved content.

    Unlike the old per-line filter, this removes the heading *and* every line
    belonging to that section up to the next ``## `` heading — so template
    residue like ``## Manual Notes`` / ``## 当日编译记录`` and their bodies are
    discarded together instead of leaving orphaned content behind.

    Returns None if the result is empty (all content was forbidden).
    """
    if not text:
        return None
    lines = text.splitlines()
    kept: list[str] = []
    skipping = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            # New H2 — decide whether to skip this whole section
            skipping = any(stripped.startswith(p) for p in _FORBIDDEN_SECTION_PREFIXES)
            if skipping:
                continue
        if skipping:
            continue
        kept.append(line)
    result = "\n".join(kept).strip()
    return result if result else None


def preserve_append_sections(
    page_path: Path,
    final_page: str,
    max_page_bytes: int = _MAX_PAGE_BYTES,
) -> str:
    if not page_path.exists():
        return final_page
    existing = page_path.read_text(encoding="utf-8")
    preserved: list[str] = []
    for heading in PRESERVED_APPEND_HEADINGS:
        section = _extract_h2_section(existing, heading)
        if not section or section in final_page:
            continue

        # 当日编译记录 已整体加入 _FORBIDDEN_SECTION_PREFIXES（模板残留），
        # 直接跳过 —— 旧的 _clean_compile_record_section salvage 分支不再生效。

        # Detect pollution: pytest/tmp markers (non-compile headings only)
        if _contains_pollution(section):
            print(
                f"[daily_info_compile] WARNING: "
                f"'{heading}' contains pollution ({len(section)} chars) — skipping",
                file=sys.stderr,
            )
            continue

        # Drop forbidden H2 sections (heading + body) from preserved content
        section = _filter_forbidden_sections(section)
        if section is None:
            print(
                f"[daily_info_compile] WARNING: "
                f"'{heading}' entirely forbidden sections — skipping",
                file=sys.stderr,
            )
            continue

        # Cap section size
        if len(section) > _MAX_PRESERVE_CHARS:
            print(
                f"[daily_info_compile] WARNING: "
                f"'{heading}' {len(section)} chars exceeds {_MAX_PRESERVE_CHARS} limit — truncating",
                file=sys.stderr,
            )
            section = section[:_MAX_PRESERVE_CHARS]

        if not section.strip():
            continue
        preserved.append(section)

    # Also preserve content after AUTO-END marker (legacy compiled body)
    auto_end_marker = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
    if auto_end_marker in existing:
        after_end = existing.split(auto_end_marker, 1)[1].strip()
        if after_end and after_end not in final_page:
            after_end_filtered = _filter_forbidden_sections(after_end)
            if after_end_filtered:
                if len(after_end_filtered) > _MAX_PRESERVE_CHARS:
                    print(
                        f"[daily_info_compile] WARNING: "
                        f"AUTO-END content {len(after_end_filtered)} chars exceeds "
                        f"{_MAX_PRESERVE_CHARS} limit — truncating",
                        file=sys.stderr,
                    )
                    after_end_filtered = after_end_filtered[:_MAX_PRESERVE_CHARS]
                preserved.append(after_end_filtered)
            else:
                print(
                    f"[daily_info_compile] WARNING: "
                    f"AUTO-END content entirely forbidden sections — skipping",
                    file=sys.stderr,
                )

    if not preserved:
        return final_page

    # 整页体积门禁：preserve 段全部追加后若超阈值，从最旧的 preserve 段开始丢弃，
    # 直到降回 max_page_bytes 内。这是防止「每段截断+重复追加」滚雪球的硬上限。
    base_len = len(final_page.encode("utf-8"))
    while preserved and base_len + sum(len(s.encode("utf-8")) for s in preserved) > max_page_bytes:
        dropped = preserved.pop(0)
        print(
            f"[daily_info_compile] WARNING: page exceeds {max_page_bytes} bytes "
            f"after preserve — dropping oldest preserve section ({len(dropped)} chars)",
            file=sys.stderr,
        )

    if not preserved:
        return final_page
    return final_page.rstrip() + "\n\n" + "\n\n".join(preserved) + "\n"


# ── forbidden-section filter ──────────────────────────────────────────────
#
# 体现铁律 2（先读再编译）+ 铁律 3（不覆盖，编译融合）。
# 不是 regex 暴力删除，而是读全文识别模板污染 vs 数据内容，融合保留。


def _clean_forbidden_sections(
    content: str,
    dry_run: bool = False,
) -> str:
    """Clean forbidden template sections from compiled page content.

    扫描全文，识别并清理以下模板污染模式（体现铁律 2+3）：
    - ``### N.4 板块归类``（任何编号 N）— 有数据时保留数据合并到相邻章节；纯模板则整节删除
    - ``## 免责声明`` 整个章节 — 无数据价值，整节删除
    - 重复的 ``AUTO-GENERATED:WIKI-MANAGER END`` — 保留最后一个
    - 重复的 ``Manual Notes`` — 内容完全相同的去重，保留最多 3 个

    Args:
        content: 待写入的完整 markdown 内容（含 frontmatter + body）
        dry_run: 如果 True，打印 diff 信息但不修改内容

    Returns:
        清理后的内容（dry_run 时也返回清理后的内容以保持调用一致性；
        调用方需自行判断 dry_run 时不实际写入）
    """
    import re

    lines = content.splitlines(keepends=True)
    # Work on list of (line_number, line_text) for diff reporting
    changed: list[str] = []

    # ── Phase 1: Remove entire ``## 免责声明`` sections ──────────────────
    disclaimer_line_discard: set[int] = set()
    auto_end_marker = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("## ") and "免责声明" in stripped:
            start = i
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("## "):
                i += 1
            for j in range(start, i):
                # Do not discard AUTO-END markers — they are structural
                if auto_end_marker in lines[j]:
                    continue
                disclaimer_line_discard.add(j)
            if dry_run:
                changed.append(
                    f"  [DRY-RUN] remove 免责声明 section (L{start + 1}-L{i})"
                )
            continue
        i += 1

    # ── Phase 3: Handle ``### N.4 板块归类`` sections ─────────────────────
    # Pattern: ### <number>.<number> 板块归类
    guilei_pattern = re.compile(r"^###\s+(\d+)\.(\d+)\s+板块归类")
    guilei_line_discard: set[int] = set()

    i = 0
    while i < len(lines):
        m = guilei_pattern.match(lines[i].strip())
        if m:
            heading_line = i
            data_line_indices: list[int] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("## ") and not guilei_pattern.match(lines[i].strip()):
                stripped = lines[i].strip()
                # Check if this line has actual data content
                if stripped and not stripped.startswith("#") and not stripped.startswith(">") and stripped != "---":
                    data_line_indices.append(i)
                i += 1

            # Determine if this section has real data (stock codes, sector data, etc.)
            has_data = bool(data_line_indices)

            if not has_data:
                # Pure template framework — remove entire section
                for j in range(heading_line, i):
                    guilei_line_discard.add(j)
                if dry_run:
                    changed.append(
                        f"  [DRY-RUN] remove pure-template 板块归类 section (L{heading_line + 1}-L{i})"
                    )
            else:
                # Has real data — remove the heading "### N.4 板块归类" only, keep the data
                guilei_line_discard.add(heading_line)
                # Rewrite the heading line to merge into the previous H3
                # Try to re-parent: if the previous H3 exists, merge the data under it
                # Scan backward to find the last non-empty H3 heading
                prev_h3: str | None = None
                for j in range(heading_line - 1, -1, -1):
                    prev_stripped = lines[j].strip()
                    if prev_stripped.startswith("### ") and not guilei_pattern.match(prev_stripped):
                        prev_h3 = prev_stripped
                        break
                if prev_h3:
                    if dry_run:
                        changed.append(
                            f"  [DRY-RUN] strip 板块归类 heading at L{heading_line + 1}, "
                            f"merge data under '{prev_h3}'"
                        )
                    # Insert a brief context line so merged data isn't orphaned
                    # e.g. "**板块相关数据：**"
                    context_line = "**板块相关数据：**\n"
                    if dry_run:
                        changed.append(f"  [DRY-RUN] insert context marker at L{heading_line + 1}")
                    lines[heading_line] = context_line
                else:
                    # No previous H3 to merge into — just strip the heading
                    if dry_run:
                        changed.append(
                            f"  [DRY-RUN] strip 板块归类 heading at L{heading_line + 1}, "
                            f"keep data inline"
                        )
                    context_line = "**板块相关数据：**\n"
                    lines[heading_line] = context_line
            continue
        i += 1

    # ── Phase 4: Deduplicate Manual Notes sections ───────────────────────
    # Collect all Manual Notes headings and their content
    manual_notes_sections: list[dict] = []  # [{start, end, content_hash, text}]
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("## Manual Notes") or stripped == "## Manual Notes":
            start = i
            i += 1
            mn_content_lines: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("## "):
                mn_content_lines.append(lines[i])
                i += 1
            text = "".join(mn_content_lines).strip()
            manual_notes_sections.append({
                "start": start,
                "end": i,
                "hash": hash(text),
                "text": text,
            })
            continue
        i += 1

    # Determine which Manual Notes to keep (dedup by hash, max 3)
    manual_notes_keep: set[int] = set()
    if len(manual_notes_sections) > 1:
        # Keep up to 3 most diverse Manual Notes (by hash)
        seen_hashes: set[int] = set()
        keep_list: list[int] = []
        for idx, mn in enumerate(manual_notes_sections):
            if mn["hash"] not in seen_hashes:
                seen_hashes.add(mn["hash"])
                keep_list.append(idx)
                if len(keep_list) >= 3:
                    break
        manual_notes_keep = set(keep_list)
        if dry_run and len(manual_notes_sections) > len(keep_list):
            changed.append(
                f"  [DRY-RUN] deduplicate Manual Notes: {len(manual_notes_sections)} → {len(keep_list)} "
                f"(keeping indices {keep_list})"
            )

    # ── Phase 5: Deduplicate AUTO-END markers (last, so it runs on cleaned content) ──
    # Need to check the final cleaned text (before whitespace normalization)
    # We'll do this after building the result string.

    # ── Apply all discards ──────────────────────────────────────────
    all_discard = disclaimer_line_discard | guilei_line_discard
    for idx, mn in enumerate(manual_notes_sections):
        if idx not in manual_notes_keep:
            for j in range(mn["start"], mn["end"]):
                all_discard.add(j)

    # Build result
    cleaned_lines: list[str] = []
    for idx, line in enumerate(lines):
        if idx in all_discard:
            continue
        cleaned_lines.append(line)

    result = "".join(cleaned_lines).strip()

    # Phase 5: Deduplicate AUTO-END markers on the cleaned text
    auto_end_count = result.count(auto_end_marker)
    if auto_end_count > 1:
        # Keep only the last occurrence
        parts = result.rsplit(auto_end_marker, 1)
        # Remove all earlier occurrences
        text_before_last = parts[0].replace(auto_end_marker, "")
        result = text_before_last + auto_end_marker + parts[1]
        if dry_run:
            changed.append(
                f"  [DRY-RUN] deduplicate AUTO-END: {auto_end_count} → 1 (kept last)"
            )

    # Also strip any blank lines at boundaries
    # Re-normalize: collapse 3+ consecutive blank lines to at most 2
    result = re.sub(r"\n{4,}", "\n\n\n", result)

    if dry_run and changed:
        print("[daily_info_compile] forbidden-section filter DRY-RUN changes:", file=sys.stderr)
        for c in changed:
            print(c, file=sys.stderr)
        before_bytes = len(content.encode("utf-8"))
        after_bytes = len(result.encode("utf-8"))
        print(
            f"[daily_info_compile] forbidden-section filter: "
            f"{before_bytes} bytes → {after_bytes} bytes "
            f"({before_bytes - after_bytes} bytes removed)",
            file=sys.stderr,
        )

    return result + "\n"


# ── volume gate ───────────────────────────────────────────────────────────
#
# 体现铁律 2（先读再编译）+ 铁律 3（不覆盖，编译融合）。
# 在输出写入前检查 byte 大小，超限时按一级章节 ## 边界自动拆分。


def _check_page_volume(
    content: str,
    target_date: str,
    page_root: Path,
    max_page_bytes: int = 60 * 1024,
    dry_run: bool = False,
    check_only: bool = False,
) -> list[Path] | None:
    """Check page volume and split if necessary (体现铁律 2+3).

    逻辑：
    1. 获取待写入内容的 byte 大小
    2. 如果 > max_page_bytes（默认 60KB）：
       - 按一级章节 ``## X`` 边界自动拆分为多份
       - 每份保持独立完整的数据链路
       - 最后一篇保留完整的 AUTO-GENERATED 标记
    3. 分片后的命名规则：
       - ``{date}.md`` → ``{date}_A.md``、``{date}_B.md`` 等
    4. **不是"从中间咔嚓一刀"**（铁律 2+3）：
       - 读全文后理解章节结构，在章节边界处分割
       - 两片各自 frontmatter 完整
       - 两片各自数据链路完整

    Args:
        content: 待写入的完整 markdown 内容（含 frontmatter）
        target_date: YYYY-MM-DD 格式日期
        page_root: 输出根目录
        max_page_bytes: 体积阈值（默认 60KB）
        dry_run: 如果 True，只打印不会拆分的计划，不写文件
        check_only: 如果 True，只检查体积并告警，不拆分

    Returns:
        如果体积未超限：None（不拆分）
        如果体积超限且 check_only=False：写入后的路径列表
    """
    import re

    byte_size = len(content.encode("utf-8"))

    if byte_size <= max_page_bytes:
        return None

    print(
        f"[daily_info_compile] WARNING: page volume {byte_size} bytes "
        f"exceeds limit {max_page_bytes} bytes",
        file=sys.stderr,
    )

    if check_only:
        print(
            f"[daily_info_compile] Volume check only — not splitting. "
            f"Page would be {byte_size} bytes (limit: {max_page_bytes})",
            file=sys.stderr,
        )
        return None

    # ── Split by ``## `` H2 chapter boundaries ──────────────────────
    # Parse frontmatter
    fm_match = re.match(r"^---\s*\n.*?\n---\s*\n", content, re.DOTALL)
    frontmatter = fm_match.group(0) if fm_match else ""
    body = content[len(frontmatter):] if fm_match else content

    # Find all ## H2 sections with their content
    h2_pattern = re.compile(r"^(## [^\n]+)(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
    sections: list[dict[str, str | int]] = []

    pos = 0
    for m in h2_pattern.finditer(body):
        heading: str = m.group(1).strip()
        sec_body_text: str = m.group(2).strip()
        sec_text: str = heading + "\n" + sec_body_text if sec_body_text else heading
        sec_bytes: int = len(sec_text.encode("utf-8"))
        sections.append({
            "heading": heading,
            "text": sec_text,
            "bytes": sec_bytes,
        })

    if not sections:
        # No H2 sections found — cannot split semantically; warn and don't split
        print(
            f"[daily_info_compile] WARNING: no H2 sections found in body — "
            f"cannot semantic-split. Page at {byte_size} bytes exceeds limit.",
            file=sys.stderr,
        )
        return None

    # ── Distribute sections into shards ─────────────────────────────
    # 铁律 2+3: 在章节边界处分割，每片保持完整数据链路
    auto_end_marker = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
    start_marker = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"

    shards: list[list[dict]] = []
    current_shard: list[dict] = []
    current_bytes = len(frontmatter.encode("utf-8")) if frontmatter else 0

    for sec in sections:
        sec_b = sec["bytes"]
        # If this single section is already over limit (edge case), still put it in
        if current_bytes + sec_b > max_page_bytes and current_shard:
            shards.append(current_shard)
            current_shard = []
            current_bytes = len(frontmatter.encode("utf-8")) if frontmatter else 0
        current_shard.append(sec)
        current_bytes += sec_b

    if current_shard:
        shards.append(current_shard)

    if not shards:
        shards = [sections] if sections else []

    # ── Write shards ────────────────────────────────────────────────
    stem = page_root / f"{target_date}"
    suffix = ".md"
    written: list[Path] = []
    part_labels = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    # Determine which shard gets the AUTO-GENERATED markers (last one)
    for idx, shard_sections in enumerate(shards):
        part_label = f"_{part_labels[idx]}" if len(shards) > 1 else ""
        shard_path = page_root / f"{target_date}{part_label}{suffix}"

        # Build shard body
        shard_body_parts: list[str] = []
        for sec in shard_sections:
            shard_body_parts.append(str(sec["text"]))

        shard_body = "\n\n".join(shard_body_parts)

        # Every shard gets its own frontmatter
        this_fm = frontmatter

        # Per-shard AUTO-GENERATED markers
        is_last = (idx == len(shards) - 1)
        if not is_last:
            # Non-last shards: add start marker, no end marker (or a mini-end)
            if start_marker not in shard_body:
                shard_body = start_marker + "\n" + shard_body
        else:
            # Last shard: ensure both markers present
            if start_marker not in shard_body:
                shard_body = start_marker + "\n" + shard_body
            if auto_end_marker not in shard_body:
                shard_body = shard_body.rstrip() + "\n" + auto_end_marker

        full_shard = this_fm + shard_body + "\n"

        if dry_run:
            print(
                f"[daily_info_compile] VOLUME DRY-RUN: would write "
                f"{shard_path.name} ({len(full_shard.encode('utf-8'))} bytes, "
                f"{len(shard_sections)} sections)",
                file=sys.stderr,
            )
        else:
            atomic_write_text(shard_path, full_shard)
            written.append(shard_path)

    if dry_run:
        print(
            f"[daily_info_compile] Volume gate: {target_date}.md "
            f"({byte_size} bytes > {max_page_bytes} limit) → "
            f"{[f'{target_date}_{part_labels[i]}.md' if len(shards) > 1 else f'{target_date}.md' for i in range(len(shards))]}",
            file=sys.stderr,
        )
        return None  # dry_run: don't return paths (nothing was actually written)

    print(
        f"[daily_info_compile] Volume gate: split {target_date}.md "
        f"({byte_size} bytes > {max_page_bytes} limit) → "
        f"{[p.name for p in written]}",
        file=sys.stderr,
    )
    return written


def write_dry_run_page(state_root: Path, target_date: str, content: str) -> Path:
    out_path = state_root / target_date / "dry_run" / f"{target_date}.compiled.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")
    return out_path


def collect_source_stats(state_root: Path, target_date: str) -> dict:
    """Collect source counts across all windows for the date."""
    day_dir = state_root / target_date
    total_by_source: dict[str, int] = {}
    for window in ("midday", "afternoon", "evening"):
        sp = day_dir / f"{window}.summary.json"
        if sp.exists():
            summary = json.loads(sp.read_text("utf-8"))
            for src, cnt in summary.get("source_counts", {}).items():
                total_by_source[src] = total_by_source.get(src, 0) + cnt
    return total_by_source


def sources_line_from_stats(stats: dict[str, int]) -> str:
    if not stats:
        return "数据来源：（未知）"
    parts = [f"{k}（{v}条）" for k, v in stats.items()]
    return "数据来源：" + " | ".join(parts)


# ── load items from state ───────────────────────────────────────────────────

def extract_tags_from_all_items(all_items: list[dict]) -> list[str]:
    """Extract deterministic tags from all_items: categories, sources, and stock codes."""
    tags: list[str] = []
    seen: set[str] = set()

    # Collect categories
    for item in all_items:
        cat = item.get("category", "") or ""
        if cat and cat not in seen:
            seen.add(cat)
            tags.append(cat)

    # Collect source names
    for item in all_items:
        src = item.get("source", "") or ""
        if src and src not in seen:
            seen.add(src)
            tags.append(src)

    # Collect stock names from stock_codes
    for item in all_items:
        codes = item.get("stock_codes") or []
        if isinstance(codes, str):
            codes = [c.strip() for c in codes.strip("{}").split(",") if c.strip()]
        names = item.get("stock_names") or []
        if isinstance(names, str):
            names = [n.strip() for n in names.strip("{}").split(",") if n.strip()]
        for code, name in zip(codes, names):
            tag = f"{name}({code})" if name else code
            if tag not in seen:
                seen.add(tag)
                tags.append(tag)

    # Limit to reasonable number
    return tags[:30]


def extract_tags_from_final_body(final_body: str | None) -> list[str]:
    """Extract tags from the compiled final_body:行业概念标签汇总 and 板块归类 sections."""
    tags: list[str] = []
    seen: set[str] = set()

    if not final_body:
        return tags

    # 行业概念标签汇总 section: lines like '- 板块名：...'
    import re
    m = re.search(r'行业概念标签汇总\s*\n(.*?)(?:\n##\s|\Z)', final_body, re.DOTALL)
    if m:
        sec_text = m.group(1)
        for line in sec_text.split('\n'):
            mr = re.match(r'^-\s+(.+?)[：:]', line)
            if mr:
                t = mr.group(1).strip()
                if t and t not in seen:
                    seen.add(t)
                    tags.append(t)

    # 板块归类 section: '- 当前板块：...'
    m = re.search(r'板块归类\s*\n(.*?)(?:\n##\s|\Z)', final_body, re.DOTALL)
    if m:
        sec_text = m.group(1)
        for line in sec_text.split('\n'):
            mr = re.match(r'^-\s+当前板块[：:]\s*(.+)', line)
            if mr:
                for t in mr.group(1).split('、'):
                    t = t.strip()
                    if t and t not in seen:
                        seen.add(t)
                        tags.append(t)

    return tags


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


def roman_shard_paths(day_dir: Path, window: str) -> list[Path]:
    roman_chars = set("IVXLCDM")
    paths = [
        path
        for path in day_dir.glob(f"{window}[IVXLCDM]*.jsonl")
        if (
            path.stem.startswith(window)
            and path.stem.removeprefix(window)
            and set(path.stem.removeprefix(window)).issubset(roman_chars)
        )
    ]
    return sorted(paths, key=lambda path: roman_suffix_value(path, window))


def load_daily_items(state_root: Path, target_date: str) -> tuple[dict, list[dict]]:
    """Load all items from three windows, deduplicate, annotate source_key."""
    day_dir = state_root / target_date
    all_items: list[dict] = []
    source_counts: dict[str, int] = {}
    seen_ids: set[str] = set()

    for window in WINDOWS:
        # Prefer roman split shards, then legacy read-only shards, then <window>.jsonl.
        jsonl_files: list[Path] = roman_shard_paths(day_dir, window)
        legacy_dir = day_dir / f"{window}.parts"
        if not jsonl_files and legacy_dir.is_dir():
            jsonl_files = sorted(legacy_dir.glob("part-*.jsonl"))
        main_jsonl = day_dir / f"{window}.jsonl"
        if not jsonl_files and main_jsonl.exists():
            jsonl_files = [main_jsonl]

        for jf in jsonl_files:
            try:
                text = jf.read_text("utf-8")
            except Exception:
                continue
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                item["window"] = window
                item["source_key"] = source_key_for(item)
                # Estimate input chars
                content = item.get("content") or item.get("title") or ""
                item["input_chars"] = len(content)
                # Deduplicate by (source_key, id)
                dedup_key = f"{item['source_key']}:{item.get('id', id(item))}"
                if dedup_key in seen_ids:
                    continue
                seen_ids.add(dedup_key)
                all_items.append(item)
                sk = item["source_key"]
                source_counts[sk] = source_counts.get(sk, 0) + 1

    return source_counts, all_items


def build_source_batches(
    items: list[dict],
    policy: str,
    max_shard_items: int,
    max_shard_chars: int,
    max_batch_shards: int,
) -> list[SourceBatch]:
    """Group items into batches by source_key, then shard each source."""
    batch_defs = SOURCE_BATCHES_TOPIC  # only topic policy for now
    # Group items by batch
    batch_items: dict[str, list[dict]] = {name: [] for name in batch_defs}
    for item in items:
        sk = item["source_key"]
        assigned = False
        for bname, bkeys in batch_defs.items():
            if sk in bkeys:
                batch_items[bname].append(item)
                assigned = True
                break
        if not assigned:
            batch_items["batch_3_data"].append(item)

    batches: list[SourceBatch] = []
    for bname, bitems in batch_items.items():
        bkeys = batch_defs[bname]
        # Group by source_key within batch, then shard
        by_source: dict[str, list[dict]] = {k: [] for k in bkeys}
        for it in bitems:
            sk = it["source_key"]
            if sk not in by_source:
                by_source[sk] = []
            by_source[sk].append(it)

        shards: list[SourceShard] = []
        for sk in sorted(by_source.keys()):
            src_items = by_source[sk]
            if not src_items:
                continue
            # Shard this source
            shard_no = 0
            current_items: list[dict] = []
            current_chars = 0
            for it in src_items:
                ic = it.get("input_chars", 0)
                if (
                    (len(current_items) >= max_shard_items or current_chars + ic > max_shard_chars)
                    and current_items
                ):
                    shards.append(SourceShard(
                        batch_name=bname,
                        source_key=sk,
                        shard_no=shard_no,
                        items=current_items,
                        input_chars=current_chars,
                    ))
                    shard_no += 1
                    current_items = []
                    current_chars = 0
                current_items.append(it)
                current_chars += ic
            if current_items:
                shards.append(SourceShard(
                    batch_name=bname,
                    source_key=sk,
                    shard_no=shard_no,
                    items=current_items,
                    input_chars=current_chars,
                ))

        # Limit shards per batch (data-loss guard: truncation drops the tail)
        truncated_info = None
        if len(shards) > max_batch_shards:
            dropped = shards[max_batch_shards:]
            dropped_items = sum(len(s.items) for s in dropped)
            first_dropped_key = dropped[0].source_key if dropped else ""
            print(f"[daily_info_compile] ERROR: {bname} has {len(shards)} shards, "
                  f"truncating to {max_batch_shards} — DROPPING {len(dropped)} shards / "
                  f"{dropped_items} items (source_key={first_dropped_key})", file=sys.stderr)
            truncated_info = {
                "dropped_shards": len(dropped),
                "dropped_items": dropped_items,
                "source_key": first_dropped_key,
            }
            shards = shards[:max_batch_shards]

        batch = SourceBatch(name=bname, source_keys=bkeys, items=bitems, shards=shards,
                            truncated=truncated_info)
        batches.append(batch)

    return batches


def format_items_for_llm(items: list[dict]) -> str:
    """Format items into a text block suitable for LLM input."""
    parts: list[str] = []
    for it in items:
        title = it.get("title", "")
        content = it.get("content", "")
        source = it.get("source", "")
        time_str = it.get("time", "")
        lines = [f"[{source}] {time_str}"]
        if title:
            lines.append(f"标题：{title}")
        if content:
            # Truncate very long content
            if len(content) > 2000:
                content = content[:2000] + "...（截断）"
            lines.append(content)
        parts.append("\n".join(lines))
    return "\n\n---\n\n".join(parts)


# ── batched compile ──────────────────────────────────────────────────────────

# Top N% hardest shards → hard_model; next M% → medium_model; rest → simple_model (parallel).
# Three-tier routing: simple (glm-5-turbo/parallel chain) → medium (glm-5-turbo) → hard (deepseek).
_HIGH_TIER_PERCENT = 10     # Top 10% hardest → hard_model (deepseek)
_MEDIUM_TIER_PERCENT = 30   # Next 30% (10%-40%) → medium_model (glm-5-turbo)
_OWNER_AGENT = "xuanwu"


def classify_shards_difficulty(
    shards: list[SourceShard],
    target_date: str,
    simple_model: str | None = None,
    medium_model: str = "zai/glm-5-turbo",
    hard_model: str = "deepseek/deepseek-v4-flash",
) -> list[dict]:
    """Score shards by difficulty and return model assignments.

    Three tiers:
      Top   10% → hard_model   (deepseek; 高难度)
      Next  30% → medium_model (glm-5-turbo; 中等难度)
      Bottom 60% → simple_model (None / glm-5-turbo parallel chain; 简单)

    Returns a list of dicts matching shards order:
        {"model": str|None, "tier": "simple"|"medium"|"high"}
    """
    if not shards:
        return []

    # Score each shard by difficulty
    import math
    scored: list[tuple[int, float]] = []
    for idx, shard in enumerate(shards):
        # Score: item count + char volume (log-scale) + batch_3_data penalty
        item_score = min(30, len(shard.items) * 1.5)
        char_score = min(30, math.log2(max(shard.input_chars, 1)) * 2.5)
        batch_penalty = 20 if shard.batch_name == "batch_3_data" else 0
        source_penalty = 10 if shard.source_key in ("research_report", "news_data") else 0
        difficulty = item_score + char_score + batch_penalty + source_penalty
        scored.append((idx, min(100, difficulty)))

    scored.sort(key=lambda x: x[1], reverse=True)

    n = len(scored)
    high_count = max(1, int(n * _HIGH_TIER_PERCENT / 100))
    medium_count = max(1, int(n * _MEDIUM_TIER_PERCENT / 100))

    # Clamp: high + medium must not exceed total shards
    if high_count + medium_count > n:
        medium_count = n - high_count

    # Default: all simple
    assignments: list[dict] = [{"model": simple_model, "tier": "simple"}] * n
    # Medium tier (next M%)
    for idx, _diff in scored[high_count:high_count + medium_count]:
        assignments[idx] = {"model": medium_model, "tier": "medium"}
    # High tier (top N%)
    for idx, _diff in scored[:high_count]:
        assignments[idx] = {"model": hard_model, "tier": "high"}

    simple_count = sum(1 for a in assignments if a["tier"] == "simple")
    med_count = sum(1 for a in assignments if a["tier"] == "medium")
    high_count_actual = sum(1 for a in assignments if a["tier"] == "high")
    print(f"[daily_info_compile] scored {n} shards: "
          f"simple={simple_count} medium={med_count} high={high_count_actual} "
          f"(3-tier: simple→glm-5-turbo, medium→glm-5-turbo, hard→deepseek)",
          file=sys.stderr)
    return assignments


def compile_shard(shard: SourceShard, target_date: str, model: str | None = None) -> dict:
    """Compile a single shard via LLM.

    ``model`` can be one of:
      - ``None`` → uses default chain ``zai/glm-5-turbo → deepseek`` (fallback applies via call_llm_str).
      - A specific model string (e.g. ``zai/glm-5-turbo`` or ``deepseek/deepseek-v4-flash``).
    """
    from skills.rainevo.core.llm_config import call_llm_str

    text = format_items_for_llm(shard.items)
    user_prompt = (
        f"请将以下 {target_date} 来自 {shard.source_key} 的 {len(shard.items)} 条原始信息 "
        f"编译为结构化摘要。保留关键数据、标的代码和涨跌幅。去重合并同一标的多条信息。\n\n"
        f"{text}"
    )

    model_label = model or "default_chain(glm-5-turbo→deepseek)"
    print(f"[daily_info_compile] Compiling shard {shard.batch_name}/{shard.source_key}/{shard.shard_no} "
          f"({len(shard.items)} items, {len(text)} chars) model={model_label}", file=sys.stderr)

    result_text = call_llm_str(
        prompt=user_prompt,
        system_prompt=_load_system_prompt(),
        max_tokens=16384,
        model=model,
        timeout=180,
    )

    evidence_ids = [str(it.get("id", "")) for it in shard.items]
    return {
        "ok": bool(result_text.strip()),
        "batch_name": shard.batch_name,
        "source_key": shard.source_key,
        "shard_no": shard.shard_no,
        "item_count": len(shard.items),
        "input_chars": len(text),
        "evidence_ids": evidence_ids,
        "compiled_md": result_text.strip(),
        "model": model_label,
    }


def reduce_source_batch(batch: SourceBatch, shard_results: list[dict]) -> dict:
    """Reduce all shard results for a batch into a single compiled markdown."""
    if not shard_results:
        return {
            "ok": True,
            "status": "empty",
            "batch_name": batch.name,
            "source_keys": batch.source_keys,
            "compiled_md": f"（{batch.name} 无数据）",
            "source_counts": {},
            "evidence_ids": [],
        }

    source_counts: dict[str, int] = {}
    all_evidence_ids: list[str] = []
    shard_mds: list[str] = []
    all_ok = True

    for sr in shard_results:
        sk = sr["source_key"]
        source_counts[sk] = source_counts.get(sk, 0) + sr.get("item_count", 0)
        all_evidence_ids.extend(sr.get("evidence_ids", []))
        if sr.get("compiled_md"):
            shard_mds.append(sr["compiled_md"])
        if not sr.get("ok"):
            all_ok = False

    status = "success" if all_ok else "partial"

    # If multiple shards, merge them
    if len(shard_mds) <= 1:
        compiled_md = shard_mds[0] if shard_mds else ""
    else:
        # Simple concatenation with section dividers
        compiled_md = "\n\n---\n\n".join(shard_mds)

    return {
        "ok": all_ok,
        "status": status,
        "batch_name": batch.name,
        "source_keys": batch.source_keys,
        "source_counts": source_counts,
        "evidence_ids": all_evidence_ids,
        "compiled_md": compiled_md,
    }


def reduce_final_batches(
    batch_results: list[dict],
    target_date: str,
    sources_line: str,
) -> str:
    """Final reduce: merge all batch compiled results into the final page."""
    from skills.rainevo.core.llm_config import call_llm_str

    # Collect all batch summaries
    batch_summaries: list[str] = []
    all_ok = True
    batch_statuses: list[str] = []

    for br in batch_results:
        bname = br.get("batch_name", "unknown")
        status = br.get("status", "unknown")
        batch_statuses.append(f"{bname}={status}")
        if not br.get("ok"):
            all_ok = False
        compiled = br.get("compiled_md", "")
        if compiled:
            batch_summaries.append(f"## 批次: {bname}\n\n{compiled}")

    if not batch_summaries:
        raise RuntimeError("All batches produced no content")

    combined = "\n\n".join(batch_summaries)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    user_prompt = (
        f"请将以下 {target_date} 三个批次的 AI 编译结果合并为最终的每日信息汇总页面。\n"
        f"{sources_line}\n"
        f"生成时间：{now_str}\n"
        f"批次状态：{', '.join(batch_statuses)}\n\n"
        f"---以下是三批编译结果---\n\n{combined}\n\n---编译结果结束---\n\n"
        f"请严格按照系统指令中的输出格式，输出最终的每日信息汇总。"
    )

    print(f"[daily_info_compile] Final reduce: {len(combined)} chars from {len(batch_results)} batches",
          file=sys.stderr)

    # Final reduce: try glm-5-turbo first (matches the medium-difficulty routing
    # expectation), then fall back to deepseek if glm-5-turbo is unavailable (e.g.
    # API key HTTP 401, observed 2026-06-15/16). Previously this was a single
    # hardcoded model with no fallback, so one provider auth failure aborted the
    # entire compile (rc=1, empty content).
    #
    # timeout=180: default 90s per call × 5 retries × 2 fallback models can
    # blow past the cron wrapper's compile timeout.  180s per single call is
    # generous enough for 8K-token outputs while bounding worst-case wall time.
    # Model order: deepseek first — the final reduce prompt is large (often
    # 40K+ chars of shard outputs), and zai/glm-5-turbo times out on it
    # frequently (4 retries × ~40s wasted before fallback). deepseek handles
    # the large prompt more reliably; zai stays as backstop.
    result = ""
    for _reduce_model in ("deepseek/deepseek-v4-flash", "zai/glm-5-turbo"):
        result = call_llm_str(
            prompt=user_prompt,
            system_prompt=_load_system_prompt(),
            max_tokens=16384,
            model=_reduce_model,
            timeout=180,
        )
        if result.strip():
            break
        print(f"[daily_info_compile] {_reduce_model} returned empty, trying next fallback",
              file=sys.stderr)

    if not result.strip():
        raise RuntimeError("Final reduce LLM returned empty content")

    result = result.strip()

    # Strip frontmatter if LLM added it
    if result.startswith("---"):
        end_fm = result.find("---", 3)
        if end_fm != -1:
            result = result[end_fm + 3:].strip()

    # Ensure markers
    if "<!-- AUTO-GENERATED:WIKI-MANAGER START -->" not in result:
        result = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n" + result
    if "<!-- AUTO-GENERATED:WIKI-MANAGER END -->" not in result:
        result = result.rstrip() + "\n<!-- AUTO-GENERATED:WIKI-MANAGER END -->"

    return result


# ── batched main ────────────────────────────────────────────────────────────

def main_batched(args: argparse.Namespace) -> int:
    """Batched compile: source-map-reduce mode."""
    target_date = resolve_date(args.target_date)
    state_root = Path(args.state_root)
    page_root = Path(args.page_root)
    output_state_root = Path(args.output_state_root) if args.output_state_root else state_root
    raw_stage_path = raw_page_path_for(args, target_date)

    if not raw_stage_path.exists():
        print(f"[daily_info_compile] ERROR: raw stage page not found: {raw_stage_path}", file=sys.stderr)
        print(json.dumps({
            "ok": False,
            "date": target_date,
            "mode": "source-map-reduce",
            "error": "raw_stage_page_not_found",
            "raw_page_path": str(raw_stage_path),
            "dry_run": args.dry_run,
        }, ensure_ascii=False))
        return 1

    # 1. Load all items
    source_counts, all_items = load_daily_items(state_root, target_date)
    total_items = len(all_items)
    print(f"[daily_info_compile] Loaded {total_items} items from {len(source_counts)} sources",
          file=sys.stderr)

    if total_items == 0:
        print("[daily_info_compile] No items to compile", file=sys.stderr)
        return 0

    # 2. Build batches
    batches = build_source_batches(
        all_items,
        policy=args.source_batches,
        max_shard_items=args.max_shard_items,
        max_shard_chars=args.max_shard_chars,
        max_batch_shards=args.max_batch_shards,
    )

    total_shards = sum(len(b.shards) for b in batches)
    print(f"[daily_info_compile] Built {len(batches)} batches with {total_shards} total shards",
          file=sys.stderr)

    # 3. Compile shards
    compiled_dir = output_state_root / target_date / "stage_batches"
    compiled_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "date": target_date,
        "mode": "source-map-reduce",
        "policy": args.source_batches,
        "total_items": total_items,
        "source_counts": source_counts,
        "batches": {},
    }

    # 3a. Score-based routing: three-tier routing
    all_shards = [s for b in batches for s in b.shards]
    shard_assignments: list[dict] | None = None
    if not args.no_difficulty_routing and all_shards:
        shard_assignments = classify_shards_difficulty(
            all_shards, target_date,
            simple_model=args.simple_model,
            medium_model=args.medium_model,
            hard_model=args.hard_model,
        )

    batch_results: list[dict] = []
    any_failed = False
    shard_idx = 0

    for batch in batches:
        n = len(batch.shards)
        workers = max(1, min(args.max_shard_workers, n))
        shard_results: list[dict] = [None] * n  # 保序占位

        def _run_one(i, _batch=batch, _base_idx=shard_idx):
            """Compile one shard; write its dedicated output file. Returns (i, sr)."""
            shard = _batch.shards[i]
            assignment = shard_assignments[_base_idx + i] if shard_assignments else {"model": None, "tier": "parallel"}
            # parallel tier → None (defaults to glm-5-turbo chain, fallback to deepseek)
            # high tier → hard_model (玄武 DeepSeek, top 10% hardest)
            model_call = assignment["model"]
            try:
                sr = compile_shard(shard, target_date, model=model_call)
            except Exception as e:
                print(f"[daily_info_compile] Shard failed: {shard.batch_name}/{shard.source_key}/"
                      f"{shard.shard_no}: {e}", file=sys.stderr)
                sr = {
                    "ok": False,
                    "batch_name": shard.batch_name,
                    "source_key": shard.source_key,
                    "shard_no": shard.shard_no,
                    "item_count": len(shard.items),
                    "input_chars": shard.input_chars,
                    "evidence_ids": [str(it.get("id", "")) for it in shard.items],
                    "compiled_md": "",
                    "error": str(e),
                }
            # Write individual shard output (each thread writes a distinct path)
            shard_path = compiled_dir / f"{_batch.name}.source-{shard.source_key}.shard-{shard.shard_no:03d}.md"
            shard_path.write_text(sr.get("compiled_md", "") or "(compile failed)", "utf-8")
            return i, sr

        if workers == 1:
            # Serial path (small batches / debugging)
            for i in range(n):
                _, sr = _run_one(i)
                shard_results[i] = sr
                if not sr.get("ok"):
                    any_failed = True
        else:
            # Concurrent path — pool.map preserves order; result collection is single-threaded
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                for i, sr in pool.map(_run_one, range(n)):
                    shard_results[i] = sr
                    if not sr.get("ok"):
                        any_failed = True

        shard_idx += n  # align with pre-computed shard_assignments

        # Reduce batch
        br = reduce_source_batch(batch, shard_results)
        batch_results.append(br)

        # Write batch compiled
        batch_path = compiled_dir / f"{batch.name}.compiled.md"
        batch_path.write_text(br.get("compiled_md", "") or "(no content)", "utf-8")

        # Write batch manifest
        batch_manifest_path = compiled_dir / f"{batch.name}.manifest.json"
        batch_manifest = {
            "batch_name": batch.name,
            "source_keys": batch.source_keys,
            "status": br.get("status"),
            "source_counts": br.get("source_counts", {}),
            "evidence_ids": br.get("evidence_ids", []),
            "shards": [
                {
                    "source_key": sr.get("source_key"),
                    "shard_no": sr.get("shard_no"),
                    "item_count": sr.get("item_count"),
                    "ok": sr.get("ok"),
                    "error": sr.get("error"),
                }
                for sr in shard_results
            ],
        }
        batch_manifest_path.write_text(json.dumps(batch_manifest, ensure_ascii=False, indent=2), "utf-8")

        manifest["batches"][batch.name] = {
            "status": br.get("status"),
            "source_counts": br.get("source_counts", {}),
            "shard_count": len(shard_results),
            "truncated": batch.truncated,
        }

        if br.get("status") in ("partial", "failed"):
            any_failed = True

    # 4. Final reduce
    src_line = sources_line_from_stats(source_counts)
    final_body: str | None = None
    final_error: str | None = None

    if any_failed and args.fail_on_partial:
        print("[daily_info_compile] Skipping final reduce due to partial/failed batches "
              "(fail-on-partial)", file=sys.stderr)
        final_error = "Skipped due to partial/failed batches"
    else:
        try:
            final_body = reduce_final_batches(batch_results, target_date, src_line)
        except Exception as e:
            print(f"[daily_info_compile] Final reduce failed: {e}", file=sys.stderr)
            final_error = str(e)
            any_failed = True

    # Write final summary to compiled_batches
    final_summary_path = compiled_dir / "final.summary.md"
    if final_body:
        final_summary_path.write_text(final_body, "utf-8")
    else:
        final_summary_path.write_text(f"(final reduce failed: {final_error})", "utf-8")

    # Write master manifest
    manifest["final_ok"] = final_body is not None
    manifest["final_error"] = final_error
    manifest_path = compiled_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")

    # 5. Write final page (only if successful)
    if final_body and not (any_failed and args.fail_on_partial):
        # Extract tags from final_body and all_items
        _body_tags = extract_tags_from_final_body(final_body)
        _item_tags = extract_tags_from_all_items(all_items)
        _deduped_tags: list[str] = []
        _seen: set[str] = set()
        for t in _body_tags + _item_tags:
            if t not in _seen:
                _seen.add(t)
                _deduped_tags.append(t)
        frontmatter = page_frontmatter(target_date, src_line, tags=_deduped_tags)
        final_page = frontmatter + "\n" + final_body + "\n"
        page_path = page_root / f"{target_date}.md"
        final_page = preserve_append_sections(
            page_path, final_page, max_page_bytes=args.max_page_bytes)

        # ── Forbidden-section filter (体现铁律 2+3) ──────────────────────────
        if args.forbidden_filter:
            filter_dry_run_batched = args.dry_run or args.forbidden_filter_dry_run
            cleaned_batched = _clean_forbidden_sections(
                final_page, dry_run=filter_dry_run_batched)
            if cleaned_batched != final_page:
                final_page = cleaned_batched
                print(
                    f"[daily_info_compile] forbidden-section filter applied "
                    f"({len(final_page)} chars)",
                    file=sys.stderr,
                )

        # ── Volume gate (体现铁律 2+3) ─────────────────────────────────────
        volume_dry_run_batched = args.dry_run
        volume_result_batched = _check_page_volume(
            final_page,
            target_date,
            page_root=page_root,
            max_page_bytes=args.max_page_bytes,
            dry_run=volume_dry_run_batched,
            check_only=args.max_page_bytes_only,
        )

        # ── Structure audit is handled by the cron wrapper ──────────────
        # The cron wrapper (daily_info_daily_cron.py L396) independently calls
        # _run_structure_audit AFTER this compile subprocess exits.  Running
        # the audit *inside* the compile subprocess is redundant and was the
        # root cause of rc=124 timeouts: the 2-model fallback audit chain adds
        # up to 2 × 120s × 5 retries = 1200s, which together with shard
        # compilation + reduce exceeds the cron wrapper's 1800s timeout.
        # Removed: the old L1195-1215 block that called _run_structure_audit here.

        # ── Empty-content protection ──────────────────────────────────────
        # Don't overwrite a substantial existing page with near-empty output
        # (e.g. when data source temporarily has no items).
        _skip_write = False
        if page_path.exists() and len(final_body) < 500:
            _existing_len = len(page_path.read_text(encoding="utf-8"))
            if _existing_len > 10000:
                print(
                    f"[daily_info_compile] WARNING: output too short ({len(final_body)} chars) "
                    f"vs existing page ({_existing_len} chars) — preserving existing content",
                    file=sys.stderr,
                )
                _skip_write = True

        if not _skip_write:
            if args.dry_run:
                out_path = write_dry_run_page(output_state_root, target_date, final_page)
                print(f"[daily_info_compile] DRY-RUN: wrote to {out_path} ({len(final_page)} chars)",
                      file=sys.stderr)
            elif volume_result_batched is not None:
                written_paths = volume_result_batched
                print(f"[daily_info_compile] Wrote compiled page(s): {[str(p) for p in written_paths]} "
                      f"({len(final_page)} chars)", file=sys.stderr)
            else:
                written_paths = split_large_page(page_path, final_page, max_size=args.max_page_size)
                print(f"[daily_info_compile] Wrote compiled page(s): {[str(p) for p in written_paths]} "
                      f"({len(final_page)} chars)", file=sys.stderr)

    # Report
    report = {
        "ok": final_body is not None and not any_failed,
        "date": target_date,
        "mode": "source-map-reduce",
        "total_items": total_items,
        "total_shards": total_shards,
        "batch_count": len(batch_results),
        "batch_statuses": {br["batch_name"]: br.get("status") for br in batch_results},
        "sources": source_counts,
        "dry_run": args.dry_run,
        "compiled_dir": str(compiled_dir),
        "raw_page_path": str(raw_stage_path),
    }
    print(json.dumps(report, ensure_ascii=False))

    # 编译成功且非 dry_run：刷新 finance 域 index.md/log.md（修复历史 stale 问题）
    if final_body is not None and not args.dry_run:
        _refresh_finance_index_after_compile(
            target_date,
            compiled_items=[{"compiled": str(p)} for p in (volume_result_batched or [page_path])],
        )

    return 0 if final_body is not None else 1


# ── LLM call ───────────────────────────────────────────────────────────────

_PROMPT_DIR = Path(__file__).parent / "prompts" / "daily_info_compile"


def _load_system_prompt() -> str:
    """Load the system prompt from prompts/daily_info_compile/system.md.

    Falls back to the hardcoded SYSTEM_PROMPT constant if the file
    does not exist or cannot be read.
    """
    prompt_file = _PROMPT_DIR / "system.md"
    try:
        if prompt_file.exists():
            text = prompt_file.read_text(encoding="utf-8")
            if text:
                return text.rstrip("\n")
    except OSError:
        pass
    return SYSTEM_PROMPT


SYSTEM_PROMPT = """\
你是一位专业的金融信息编译编辑。你的任务是将当天的原始信息汇总（raw dump）提炼为结构清晰、信息密度高、便于复盘的每日信息汇总。

## 输出格式硬约束

1. 只输出 Markdown 正文，不要输出 YAML frontmatter（脚本会自动添加）。
2. 不要使用三反引号代码围栏包裹全文；输出内容必须是可直接渲染的 Markdown。
3. 正文必须以 `<!-- AUTO-GENERATED:WIKI-MANAGER START -->` 开始，以 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 结束。
4. 严格保留顶部结构：标题、数据来源、生成时间、`---` 分隔线。
5. 根据当天原始素材实际覆盖的主题内容输出合理数量的主题章节，每章用 `## 一、` `## 二、` `## 三、` ... 编号（中文数字顺序）。最少不强制，最多不超过 12 个章节。切勿输出第十三个及以后章节。
6. 只输出主题章节；不要输出板块归类、摘要、关键信息、来源锚点等额外章节，不要输出任何投资风险或法律声明文字。
7. 不要输出 END 标记之后的内容。如果原始素材有「小作文/段子群总结」「当日编译记录」等直接引用，可以保留作为附注章节。

## 子章节编号规则

- 每章只允许 `### X.Y` 格式的子章节，其中 Y 必须是 1 到 9 之间的整数（即 Y=1~9）。
- 禁止出现 Y>=10 的子章节（例如 `### 2.10` 或 `### 10.10`），如果素材过多请合并到前 9 个子节内。

## 目标 Markdown 骨架

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 每日信息汇总 YYYY-MM-DD

> 数据来源：XXX（NN条） | YYY（NN条）
> 生成时间：YYYY-MM-DD HH:MM

---

## 一、宏观与流动性 — [当日核心摘要]

### 1.1 [子主题]

[提炼后的摘要文字，保留关键数据、机构观点、事件背景、影响链条。]

- **标的A（代码）**：要点说明
- **标的B（代码）**：要点说明

## 二、AI与算力产业链 — [当日核心摘要]

### 2.1 [子主题]

[提炼后的摘要文字。]

## 三、物理AI与机器人 — [当日核心摘要]

### 3.1 [子主题]

[提炼后的摘要文字。]

## 四、商业航天 — [当日核心摘要]

### 4.1 [子主题]

[提炼后的摘要文字。]

## 五、工程机械与船舶 — [当日核心摘要]

### 5.1 [子主题]

[提炼后的摘要文字。]

## 六、能源与化工 — [当日核心摘要]

### 6.1 [子主题]

[提炼后的摘要文字。]

## 七、消费与食品饮料 — [当日核心摘要]

### 7.1 [子主题]

[提炼后的摘要文字。]

## 八、医药与生物科技 — [当日核心摘要]

### 8.1 [子主题]

[提炼后的摘要文字。]

## 九、金融与策略 — [当日核心摘要]

### 9.1 [子主题]

[提炼后的摘要文字。]

## 十、AI应用与软件 — [当日核心摘要]

### 10.1 [子主题]

[提炼后的摘要文字。]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## 编译原则

1. **主题聚类**：将原始条目按产业链和市场逻辑归类到合理数量的一级章节。根据当天素材实际覆盖的主题灵活决定章节数量和标题，不能生造不存在的主题。章节标题合并同类、去重，确保每个章节有实质内容。
2. **主题聚类映射规则**：原始信息必须根据其产业属性归入对应的章节。参考映射（注意这是指导性不是穷举）：
   - 宏观政策、央行、利率、汇率、PMI、CPI/PPI、GDP、财政政策 → ## 一、宏观与流动性
   - 英伟达、GPU、算力租赁、光模块、PCB、HBM、液冷、AI芯片、大模型训练 → ## 二、AI与算力产业链
   - 人形机器人、自动驾驶、智能驾驶、工业机器人、传感器 → ## 三、物理AI与机器人
   - 火箭、卫星、星链、低空经济、无人机 → ## 四、商业航天
   - 挖掘机、起重机、船舶、重卡、工程设备 → ## 五、工程机械与船舶
   - 石油、天然气、煤炭、锂电、光伏、风电、核电、氢能、化工 → ## 六、能源与化工
   - 白酒、食品、调味品、乳业、餐饮、家电、零售、旅游 → ## 七、消费与食品饮料
   - 创新药、CXO、医疗器械、疫苗、基因、中药 → ## 八、医药与生物科技
   - 证券市场、保险、银行、策略观点、监管政策 → ## 九、金融与策略
   - AI应用产品、办公AI、设计AI、AI视频、SaaS、AI终端 → ## 十、AI应用与软件
   无法完全匹配上述映射的信息，根据内容最接近的产业链原则归入合适的章节，不要为无法匹配的信息自创新章节标题。
3. **去重合并**：同一事件、同一标的、同一机构观点的重复信息合并，不逐条机械复述。
4. **保留关键数据**：股票代码、涨跌幅、市值、订单、产能、价格、时间点、机构观点等定量和可核验信息必须保留。
5. **提炼逻辑**：输出产业链逻辑、市场影响和标的映射，不输出来源路径、不输出测试路径、不输出调试记录。
6. **标的格式**：首次出现使用 `**名称（代码）**`，无代码时可只写名称；不要在标题或 tags 中输出 Markdown 加粗列表。
7. **子主题格式**：每章可设 `### X.Y` 子主题，Y取值范围1~9，禁止Y>=10。
8. **中文输出**。
"""

# ── DeepSeek audit hook ─────────────────────────────────────────────────────
#
# Called after finality_scan in the cron wrapper.  Reviews the final compiled
# page for template drift (10‑chapter structure, forbidden sections, code
# fences, frontmatter pollution, topic‑clustering sanity).  Returns a
# structured dict — does NOT modify the page text, does NOT re‑write.

_AUDIT_SYSTEM_PROMPT = """\
你是 daily_info 金融 Wiki 编译产物的质量审查员，不是改写员。
你的任务是审查给定 Markdown 是否严格符合模板和金融主题聚类要求。

硬规则：
1. 只能输出一个 JSON 对象，不能输出 Markdown、代码围栏、解释性前后缀。
2. 不要改写原文，不要补充新事实，不要生成新的编译正文。
3. 如果无法确定，按失败处理，并在 issues 中说明 reason。
4. suggested_fix 只允许给"修复建议摘要"，不要输出完整修正版正文。本任务 repair_mode=false。
5. 你必须同时检查结构硬约束和金融行业主题聚类逻辑。

JSON schema：
{
  "pass": true/false,
  "severity": "none" | "warning" | "blocking",
  "issues": [
    {
      "code": "string",
      "severity": "warning" | "blocking",
      "message": "中文说明",
      "evidence": "原文中可定位的短片段或行/标题"
    }
  ],
  "checks": {
    "has_exactly_10_h2_sections": true/false,
    "h2_numbering_is_chinese_one_to_ten": true/false,
    "h2_heading_format_ok": true/false,
    "forbidden_sections_absent": true/false,
    "no_code_fence_wrapper": true/false,
    "frontmatter_tags_clean": true/false,
    "frontmatter_owner_absent": true/false,
    "no_content_after_end_marker": true/false,
    "topic_clustering_financially_coherent": true/false
  },
  "section_headings": ["提取到的 ## 标题，按顺序"],
  "suggested_fix": "简短修复建议，不超过 500 字；不要输出完整正文"
}
"""

_AUDIT_USER_PROMPT_TEMPLATE = """\
请审查以下 daily_info 编译产物 Markdown。

白名单附注章节（PRESERVED_APPEND_HEADINGS）：
- 「## 当日编译记录」是 compile 流程在 END marker 之后刻意保留的来源索引表（时间戳/分类/raw wiki 链接），
  属于设计内的溯源元数据，不是 LLM 编译产物。审查时对该章节豁免规则 3、5、8。

目标模板硬约束：
1. Markdown 可以包含 YAML frontmatter，但正文必须是 daily_info 编译正文。
2. 正文必须以 <!-- AUTO-GENERATED:WIKI-MANAGER START --> 开始，并以 <!-- AUTO-GENERATED:WIKI-MANAGER END --> 结束。
3. END marker 之后只允许出现白名单附注章节（当日编译记录）；其他非空内容均违规。
4. 一级主题章节标题必须使用中文数字编号（`## 一、` `## 二、` `## 三、` ...），编号需顺序递增且无重复。
5. 禁止出现额外一级章节或等价 section，包括但不限于：板块归类、摘要、关键信息、来源锚点、免责声明、风险提示、法律声明。（白名单附注章节豁免）
6. 禁止用 ``` 三反引号代码围栏包裹全文或大段正文。
7. YAML frontmatter 中不得出现 owner 字段；tags 中不得包含 Markdown 加粗 **、反引号、换行污染或明显说明性句子。
8. 不得出现测试路径、pytest/tmp 路径、调试记录。（「当日编译记录」表格内的 `[[macraw/...]]` wiki 链接属于溯源锚点，豁免）
9. 主题聚类必须符合金融行业逻辑：同一事件/同一标的应归入合理产业链章节；章节标题与内容不得明显错配；不得用空泛小作文替代信息摘要。

判定规则：
- 子节编号溢出（Y>=10） → pass=true，severity=warning（仅日志不截停）。
- 子节编号格式非 `X.Y` → pass=true，severity=warning（仅日志不截停）。
- 出现额外一级章节 / 禁止章节 → pass=true，severity=warning（仅日志不截停）。
- 主题聚类明显错配或大量空泛自由发挥 → pass=true，severity=warning（仅日志不截停）。
- 轻微措辞问题但不影响模板和金融逻辑 → pass=true，severity=warning。
- 只输出 JSON，不要输出 Markdown，不要输出代码围栏。

以下是待审查 Markdown：

<DAILY_INFO_MARKDOWN_START>
{page_text}
<DAILY_INFO_MARKDOWN_END>
"""

_AUDIT_MAX_RETRIES = 3               # total attempts (including first)
_AUDIT_BACKOFF_SECONDS = (1, 2, 0)   # exponential: 1s, 2s, then done


def _parse_deepseek_audit_json(raw: str) -> dict[str, Any] | None:
    """Parse DeepSeek audit JSON, tolerating optional ```json code fences."""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        # Drop opening fence (```json or just ```)
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        # Drop closing fence
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        obj = json.loads(text)
        if not isinstance(obj, dict):
            return None
        return obj
    except json.JSONDecodeError:
        return None


def _run_structure_audit(day: str, compiled_page_text: str) -> dict[str, Any]:
    """Run structure audit on the final compiled page.

    Fallback chain: zai/glm-5-turbo → deepseek/deepseek-v4-flash.
    Each model gets a single full call (call_llm already retries 4× internally);
    on ok=False OR JSON-parse-failure we move to the next model instead of
    retrying the same one. This replaces the previous "3 outer × 4 inner retries
    on zai alone" loop, which proved fail-closed when zai hit sustained
    TimeoutError bursts (cron 97ed15dc-… 2026-06-23 incident).

    Returns dict with fields:
        ok, pass, severity, issues, checks, section_headings,
        suggested_fix, model, retries, error, raw_response
    """
    from skills.rainevo.core.llm_config import call_llm

    system_prompt = _AUDIT_SYSTEM_PROMPT
    user_prompt = _AUDIT_USER_PROMPT_TEMPLATE.format(page_text=compiled_page_text)

    _AUDIT_FALLBACK_CHAIN = ("zai/glm-5-turbo", "deepseek/deepseek-v4-flash")

    last_error: str | None = None
    last_raw = ""
    model_used = _AUDIT_FALLBACK_CHAIN[0]
    total_retries = 0

    for model in _AUDIT_FALLBACK_CHAIN:
        result = call_llm(
            prompt=user_prompt,
            system_prompt=system_prompt,
            max_tokens=8192,
            temperature=0.0,
            model=model,
            route=None,  # explicit model → chain=[model]; route is ignored when model is set
            timeout=180,
        )
        total_retries += result.get("retries", 0)
        model_used = result.get("model", model)

        if not result.get("ok"):
            last_error = result.get("error", "api_error")
            last_raw = ""
            print(
                f"[daily_info_compile] structure audit: {model} failed ({last_error}); trying next",
                file=sys.stderr,
            )
            continue

        raw_content = result.get("content", "") or ""
        last_raw = raw_content

        parsed = _parse_deepseek_audit_json(raw_content)
        if parsed is not None:
            return {
                "ok": True,
                "pass": bool(parsed.get("pass", False)),
                "severity": parsed.get("severity", "none"),
                "issues": parsed.get("issues", []),
                "checks": parsed.get("checks", {}),
                "section_headings": parsed.get("section_headings", []),
                "suggested_fix": parsed.get("suggested_fix", ""),
                "model": model_used,
                "retries": total_retries,
                "error": None,
                "raw_response": raw_content[-2000:],
            }

        # JSON parse failure — try next model instead of retrying same one
        last_error = "llm_parse_error"
        print(
            f"[daily_info_compile] structure audit: {model} returned non-JSON; trying next",
            file=sys.stderr,
        )

    # All models in fallback chain failed — fail closed
    return {
        "ok": False,
        "pass": False,
        "severity": "high",
        "issues": [
            {
                "code": last_error or "audit_failed",
                "severity": "blocking",
                "message": (
                    f"Structure audit failed across {len(_AUDIT_FALLBACK_CHAIN)} "
                    f"model(s); last error: {last_error or 'unknown'}"
                ),
            }
        ],
        "checks": {},
        "section_headings": [],
        "suggested_fix": "",
        "model": model_used,
        "retries": total_retries,
        "error": last_error,
        "raw_response": last_raw[-2000:] if last_raw else "",
    }


def compile_with_llm(raw_content: str, target_date: str, sources_line: str) -> str:
    """Send raw content to LLM and get compiled version."""
    # Lazy import to avoid startup cost
    from skills.rainevo.core.llm_config import call_llm_str

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    user_prompt = f"""\
请将以下 {target_date} 的原始信息汇总 raw dump 编译为结构化的专题摘要。

{sources_line}
生成时间：{now_str}

---以下是原始数据---

{raw_content}

---原始数据结束---

请严格按照系统指令中的输出格式，将以上原始信息编译为高质量的专题摘要。"""

    print(f"[daily_info_compile] Sending to LLM: {len(raw_content)} chars ...", file=sys.stderr)

    result = call_llm_str(
        prompt=user_prompt,
        system_prompt=_load_system_prompt(),
        max_tokens=16384,
        timeout=180,
    )

    if not result.strip():
        raise RuntimeError("LLM returned empty content")

    # Strip any leading/trailing whitespace the LLM might add
    result = result.strip()

    # If LLM already produced the full page with frontmatter, strip it
    if result.startswith("---"):
        # Remove YAML frontmatter if present
        end_fm = result.find("---", 3)
        if end_fm != -1:
            result = result[end_fm + 3:].strip()

    # Ensure markers are present
    if "<!-- AUTO-GENERATED:WIKI-MANAGER START -->" not in result:
        result = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->\n" + result
    if "<!-- AUTO-GENERATED:WIKI-MANAGER END -->" not in result:
        result = result.rstrip() + "\n<!-- AUTO-GENERATED:WIKI-MANAGER END -->"

    return result


# ── main ───────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    # Route to batched mode if requested
    if args.batch_mode:
        return main_batched(args)

    target_date = resolve_date(args.target_date)

    state_root = Path(args.state_root)
    page_root = Path(args.page_root)
    page_path = page_root / f"{target_date}.md"
    raw_page_path = raw_page_path_for(args, target_date)

    if not raw_page_path.exists():
        print(f"[daily_info_compile] ERROR: raw stage page not found: {raw_page_path}", file=sys.stderr)
        return 1

    raw_content = raw_page_path.read_text("utf-8")
    print(f"[daily_info_compile] Loaded raw stage page: {raw_page_path} ({len(raw_content)} chars)", file=sys.stderr)

    # Collect source stats
    source_stats = collect_source_stats(state_root, target_date)
    item_source_counts, all_items = load_daily_items(state_root, target_date)
    if not source_stats:
        source_stats = item_source_counts
    src_line = sources_line_from_stats(source_stats)

    # Compile via LLM
    try:
        compiled_body = compile_with_llm(raw_content, target_date, src_line)
    except Exception as exc:
        print(f"[daily_info_compile] ERROR: LLM compile failed: {exc}", file=sys.stderr)
        print(json.dumps({
            "ok": False,
            "date": target_date,
            "error": str(exc),
            "page_path": str(page_path),
            "raw_page_path": str(raw_page_path),
            "dry_run": args.dry_run,
        }, ensure_ascii=False))
        return 1

    # Assemble final page
    # Extract tags from compiled_body and all_items
    _body_tags = extract_tags_from_final_body(compiled_body)
    _item_tags = extract_tags_from_all_items(all_items)
    _deduped_tags: list[str] = []
    _seen: set[str] = set()
    for t in _body_tags + _item_tags:
        if t not in _seen:
            _seen.add(t)
            _deduped_tags.append(t)
    frontmatter = page_frontmatter(target_date, src_line, tags=_deduped_tags)
    final_page = frontmatter + "\n" + compiled_body + "\n"
    final_page = preserve_append_sections(
        page_path, final_page, max_page_bytes=args.max_page_bytes)

    # ── Forbidden-section filter (体现铁律 2+3) ──────────────────────────
    if args.forbidden_filter:
        filter_dry_run = args.dry_run or args.forbidden_filter_dry_run
        cleaned = _clean_forbidden_sections(
            final_page, dry_run=filter_dry_run)
        if cleaned != final_page:
            final_page = cleaned
            print(
                f"[daily_info_compile] forbidden-section filter applied "
                f"({len(final_page)} chars)",
                file=sys.stderr,
            )

    # ── Volume gate (体现铁律 2+3) ─────────────────────────────────────
    volume_dry_run = args.dry_run
    volume_result = _check_page_volume(
        final_page,
        target_date,
        page_root=page_root,
        max_page_bytes=args.max_page_bytes,
        dry_run=volume_dry_run,
        check_only=args.max_page_bytes_only,
    )

    if args.dry_run:
        out_path = write_dry_run_page(state_root, target_date, final_page)
        print(f"[daily_info_compile] DRY-RUN: wrote to {out_path} ({len(final_page)} chars)", file=sys.stderr)
    elif volume_result is not None:
        # Volume gate did the writing (split into shards)
        written_paths = volume_result
        print(f"[daily_info_compile] Wrote compiled page(s): {[str(p) for p in written_paths]} "
              f"({len(final_page)} chars)", file=sys.stderr)
    else:
        written_paths = split_large_page(page_path, final_page, max_size=args.max_page_size)
        print(f"[daily_info_compile] Wrote compiled page(s): {[str(p) for p in written_paths]} "
              f"({len(final_page)} chars)", file=sys.stderr)

    # Report
    report = {
        "ok": True,
        "date": target_date,
        "raw_chars": len(raw_content),
        "compiled_chars": len(final_page),
        "sources": source_stats,
        "tag_item_count": len(all_items),
        "dry_run": args.dry_run,
        "page_path": str(page_path),
        "raw_page_path": str(raw_page_path),
    }
    print(json.dumps(report, ensure_ascii=False))

    # 编译成功且非 dry_run：刷新 finance 域 index.md/log.md（修复历史 stale 问题）
    if not args.dry_run:
        _refresh_finance_index_after_compile(
            target_date,
            compiled_items=[{"compiled": str(p)} for p in (volume_result or [page_path])],
        )

    return 0
