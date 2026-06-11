"""Section-aware incremental merge for stock canonical compiled pages.

This module provides structured extraction, deduplication, and section-level
merge capabilities so that incremental compilation of stock pages融合新增 raw
到正文对应章节, rather than blindly appending to the bottom.

Key concepts:
  - ``SectionTree`` — parsed view of a compiled body with AUTO/MANUAL boundary.
  - ``SourceFact`` / ``Claim`` / ``Event`` — structured units extracted from raw.
  - ``MergePlan`` — per-section action plan (insert / update / conflict / archive).
  - ``finalize_sections()`` — deterministic rebuild of 来源锚点/时间线/关联知识.

Idempotency: running the same merge twice produces identical output.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .normalizers import (
    AUTO_START,
    AUTO_END,
    _append_to_markdown_heading,
    _has_markdown_heading,
    _heading_has_substantive_content,
    _heading_name,
    _markdown_heading_content,
    _normalize_timeline_date,
    _source_anchor_lines,
    _stock_source_anchor_lines,
    _timeline_events_from_sources,
    TIMELINE_DATE_RE,
)
from .finance_compiled_cleaner import STOCK_CODE_RE, normalize_stock_code

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

# Keyword routing for stock canonical sections
SECTION_ROUTE_KEYWORDS: dict[str, list[str]] = {
    "当前有效结论": [
        "看多", "看空", "买入", "卖出", "增持", "减持", "目标价",
        "建议", "仓位", "持有", "回避", "投资逻辑", "催化",
        "结论", "判断", "预期", "展望",
    ],
    "关键信息": [
        "营收", "收入", "净利润", "利润", "毛利率", "净利率",
        "产能", "产量", "订单", "客户", "产品", "业务",
        "估值", "PE", "PB", "PS", "市值", "EV/EBITDA",
        "ROE", "ROA", "负债", "现金流", "分红", "回购",
        "销售额", "装机", "出货", "中标", "合同",
    ],
    "时间线": [
        "公告", "发布", "召开", "举行", "获批", "通过",
        "业绩", "财报", "年报", "季报", "半年报",
        "调研", "访谈", "会议", "发布会",
    ],
    "冲突与待核实": [
        "冲突", "矛盾", "不一致", "偏差", "差异",
        "待核实", "存疑", "争议", "纠正",
    ],
    "已过期/仅历史参考": [
        "已过期", "旧", "此前", "历史", "曾经",
    ],
}

# Subsection topic keywords for 关键信息
KEY_INFO_SUBTOPIC_KEYWORDS: dict[str, list[str]] = {
    "业务": ["业务", "产品", "服务", "主营", "营收构成", "收入结构"],
    "财务": ["营收", "收入", "净利润", "利润", "毛利率", "净利率", "ROE", "ROA", "负债", "现金流", "EPS"],
    "产能": ["产能", "产量", "出货", "装机", "产能利用率"],
    "客户": ["客户", "订单", "合同", "中标", "下游"],
    "估值": ["估值", "PE", "PB", "PS", "市值", "EV/EBITDA", "目标价"],
    "催化": ["催化", "题材", "热点", "风口", "政策受益"],
}


@dataclass
class Section:
    """A single ## section in a compiled body."""
    heading: str
    content: str
    start: int = 0  # offset in original body
    end: int = 0


@dataclass
class SectionTree:
    """Parsed section structure of a compiled body."""
    pre_auto: str          # content before AUTO_START
    auto_body: str         # content inside AUTO boundaries
    post_auto: str         # content after AUTO_END (manual notes etc.)
    sections: list[Section] = field(default_factory=list)
    raw_body: str = ""     # original body for reference

    def get_section(self, heading: str) -> Section | None:
        """Return the first section matching *heading* (case-insensitive)."""
        target = heading.strip().lower()
        for sec in self.sections:
            if sec.heading.strip().lower() == target:
                return sec
        return None

    def section_headings(self) -> list[str]:
        return [sec.heading for sec in self.sections]


@dataclass
class SourceFact:
    """A single structured fact extracted from a raw source."""
    raw_path: str
    source_index: int       # 1-based [S1], [S2] ...
    text: str               # original line/paragraph
    fact_type: str = "info"  # "info" | "claim" | "event" | "conflict"
    subject: str = ""        # e.g. stock_code
    metric: str = ""         # e.g. "营收" / "目标价"
    value: str = ""          # e.g. "10亿"
    date: str = ""           # ISO date if extractable
    target_section: str = ""  # routed section
    target_subsection: str = ""  # routed subsection within target_section
    dedupe_key: str = ""     # computed dedup key


@dataclass
class MergeAction:
    """A single action in a merge plan."""
    action: str  # "insert" | "update" | "conflict" | "archive" | "ignore"
    section: str
    subsection: str = ""
    fact: SourceFact | None = None
    content: str = ""
    reason: str = ""


@dataclass
class MergePlan:
    """Planned changes to sections."""
    actions: list[MergeAction] = field(default_factory=list)
    affected_sections: set[str] = field(default_factory=set)
    dedupe_keys: set[str] = field(default_factory=set)


# ---------------------------------------------------------------------------
# Section tree parser
# ---------------------------------------------------------------------------

def parse_section_tree(body: str) -> SectionTree:
    """Parse a compiled body into a ``SectionTree``.

    Splits on ``## `` headings inside the AUTO-GENERATED region.
    Preserves ``pre_auto`` / ``post_auto`` (manual notes).
    """
    raw_body = body
    pre_auto = ""
    auto_body = body
    post_auto = ""

    if AUTO_START in body and AUTO_END in body:
        s = body.index(AUTO_START)
        e = body.index(AUTO_END, s) + len(AUTO_END)
        pre_auto = body[:s]
        auto_body = body[s + len(AUTO_START):e - len(AUTO_END)]
        post_auto = body[e:]
    elif AUTO_START in body:
        s = body.index(AUTO_START)
        pre_auto = body[:s]
        auto_body = body[s + len(AUTO_START):]
        post_auto = ""
    elif AUTO_END in body:
        e = body.index(AUTO_END) + len(AUTO_END)
        auto_body = body[:e - len(AUTO_END)]
        post_auto = body[e:]

    auto_body = auto_body.strip()
    sections: list[Section] = []
    _parse_sections_into(auto_body, sections)

    return SectionTree(
        pre_auto=pre_auto,
        auto_body=auto_body,
        post_auto=post_auto,
        sections=sections,
        raw_body=raw_body,
    )


def _parse_sections_into(text: str, sections: list[Section]) -> None:
    """Populate *sections* from ``## `` headings in *text*."""
    heading_re = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
    matches = list(heading_re.finditer(text))
    if not matches:
        return
    for i, match in enumerate(matches):
        heading = match.group(1).strip().rstrip("：:")
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        content = text[start:end].strip()
        sections.append(Section(
            heading=heading,
            content=content,
            start=match.start(),
            end=end,
        ))


# ---------------------------------------------------------------------------
# Fact extraction & dedup
# ---------------------------------------------------------------------------

_NORMALIZE_RE = re.compile(r"[\s\d\[\]\u3010\u3011()\uff08\uff09\u300c\u300d\u201c\u201d::\uff1a\uff0c\u3002.!\uff01?\uff1f\-\u2014+/\u5e74\u6708\u65e5]")


def _normalize_text_for_dedup(text: str) -> str:
    """Normalize text for dedup comparison: strip whitespace, digits, punct."""
    return _NORMALIZE_RE.sub("", text.lower()).strip()


def _content_hash(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:16]


def _dedupe_key(fact: SourceFact) -> str:
    """Compute a semantic dedup key for a SourceFact."""
    if fact.subject and fact.metric and fact.date:
        return f"{fact.subject}:{fact.metric}:{fact.date}"
    normalized = _normalize_text_for_dedup(fact.text)
    return f"text:{_content_hash(normalized)}"


def _route_section(text: str) -> tuple[str, str]:
    """Route a fact to its target section/subsection via keyword matching.

    Returns (section, subsection).
    """
    lowered = text.lower()

    # Check 冲突 first (highest priority)
    for kw in SECTION_ROUTE_KEYWORDS["冲突与待核实"]:
        if kw in text:
            return "冲突与待核实", ""

    # Check 已过期
    for kw in SECTION_ROUTE_KEYWORDS["已过期/仅历史参考"]:
        if kw in text:
            return "已过期/仅历史参考", ""

    # Check 当前有效结论 (investment thesis)
    for kw in SECTION_ROUTE_KEYWORDS["当前有效结论"]:
        if kw in text:
            return "当前有效结论", ""

    # Check 时间线 (date events)
    if TIMELINE_DATE_RE.search(text):
        return "时间线", ""
    # Keyword-based timeline fallback (when date regex doesn't match)
    for kw in SECTION_ROUTE_KEYWORDS["时间线"]:
        if kw in text:
            return "时间线", ""

    # Default: 关键信息 with subsection routing
    subsection = ""
    for sub, keywords in KEY_INFO_SUBTOPIC_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in lowered:
                subsection = sub
                break
        if subsection:
            break

    return "关键信息", subsection


def extract_facts_from_raw(raw_content: str, raw_path: str, source_index: int = 1, stock_code: str = "") -> list[SourceFact]:
    """Extract structured SourceFacts from raw markdown content.

    Splits content into paragraph-like units, routes each to a target section.
    Skips empty lines, headings, and frontmatter.
    Filters units that contain foreign stock codes not matching the target.
    """
    target_normalized = normalize_stock_code(stock_code)
    target_upper = target_normalized.upper() if target_normalized else None

    facts: list[SourceFact] = []
    # Strip frontmatter
    content = raw_content
    fm_match = re.match(r"^---\n.*?\n---\n", content, re.DOTALL)
    if fm_match:
        content = content[fm_match.end():]

    # Split into meaningful units: paragraphs and bullet lines
    units: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # Skip headings (we extract content under them)
        if stripped.startswith("#") and not stripped.startswith("##"):
            continue
        # Skip metadata-like lines
        if stripped.startswith("<!--") or stripped.startswith("-->"):
            continue
        # Bullet or numbered items are individual units
        if stripped.startswith(("- ", "* ", "+ ")) or re.match(r"^\d+\.", stripped):
            units.append(stripped.lstrip("-*+0123456789. ").strip())
        elif len(stripped) > 8:
            units.append(stripped)

    seen_keys: set[str] = set()
    for unit in units:
        if target_upper:
            codes_in_unit = {normalize_stock_code(m.group(0)) for m in STOCK_CODE_RE.finditer(unit)}
            codes_in_unit.discard(None)
            unit_belongs_to_foreign_stock = codes_in_unit and target_upper not in codes_in_unit
            if unit_belongs_to_foreign_stock:
                continue

        date_match = TIMELINE_DATE_RE.search(unit)
        date_str = _normalize_timeline_date(unit) if date_match else ""

        section, subsection = _route_section(unit)
        fact = SourceFact(
            raw_path=raw_path,
            source_index=source_index,
            text=unit,
            subject=stock_code,
            date=date_str,
            target_section=section,
            target_subsection=subsection,
        )
        fact.dedupe_key = _dedupe_key(fact)
        if fact.dedupe_key in seen_keys:
            continue
        seen_keys.add(fact.dedupe_key)
        facts.append(fact)

    return facts


def extract_facts_from_loaded(
    loaded_files: list[dict[str, Any]],
    *,
    stock_code: str = "",
) -> list[SourceFact]:
    """Extract facts from loaded_files (as prepared by stock_merge)."""
    all_facts: list[SourceFact] = []
    seen_keys: set[str] = set()
    for idx, item in enumerate(loaded_files, start=1):
        raw_path = str(item.get("raw_path", ""))
        body = str(item.get("body") or "")
        facts = extract_facts_from_raw(body, raw_path, idx, stock_code)
        for f in facts:
            if f.dedupe_key not in seen_keys:
                seen_keys.add(f.dedupe_key)
                all_facts.append(f)
    return all_facts


# ---------------------------------------------------------------------------
# Merge plan
# ---------------------------------------------------------------------------

def generate_merge_plan(tree: SectionTree, facts: list[SourceFact]) -> MergePlan:
    """Generate a MergePlan mapping facts to section actions.

    For each fact:
      - If its dedupe_key already present in existing section content → ignore.
      - Otherwise route to target section with action=insert.
    """
    plan = MergePlan()

    # Build existing dedupe keys from section contents
    existing_text_normalized: dict[str, str] = {}
    for sec in tree.sections:
        existing_text_normalized[sec.heading.lower()] = _normalize_text_for_dedup(sec.content)

    for fact in facts:
        # Check if fact text already present in target section
        target_lower = fact.target_section.lower()
        existing = existing_text_normalized.get(target_lower, "")
        fact_norm = _normalize_text_for_dedup(fact.text)
        if fact_norm and len(fact_norm) > 3 and fact_norm in existing:
            plan.actions.append(MergeAction(
                action="ignore", section=fact.target_section,
                fact=fact, reason="duplicate text in existing section",
            ))
            continue

        plan.actions.append(MergeAction(
            action="insert", section=fact.target_section,
            subsection=fact.target_subsection,
            fact=fact,
            content=f"- {fact.text}（来源：[S{fact.source_index}]）",
        ))
        plan.affected_sections.add(fact.target_section)
        plan.dedupe_keys.add(fact.dedupe_key)

    return plan


# ---------------------------------------------------------------------------
# Apply merge plan
# ---------------------------------------------------------------------------

def apply_merge_plan(body: str, plan: MergePlan) -> str:
    """Apply a MergePlan to body text, returning updated body.

    Only inserts into affected sections; unmodified sections preserved.
    """
    text = body
    # Group insert actions by section
    section_inserts: dict[str, list[MergeAction]] = {}
    for action in plan.actions:
        if action.action == "insert":
            section_inserts.setdefault(action.section, []).append(action)

    for section, actions in section_inserts.items():
        # Group by subsection
        subsection_items: dict[str, list[str]] = {}
        plain_items: list[str] = []
        for action in actions:
            if action.subsection:
                subsection_items.setdefault(action.subsection, []).append(action.content)
            else:
                plain_items.append(action.content)

        addition_parts: list[str] = []
        for sub, items in subsection_items.items():
            # Dedup items within subsection
            seen: set[str] = set()
            unique = []
            for item in items:
                norm = _normalize_text_for_dedup(item)
                if norm not in seen:
                    seen.add(norm)
                    unique.append(item)
            addition_parts.append(f"### {sub}\n" + "\n".join(unique))

        if plain_items:
            seen_p: set[str] = set()
            unique_p = []
            for item in plain_items:
                norm = _normalize_text_for_dedup(item)
                if norm not in seen_p:
                    seen_p.add(norm)
                    unique_p.append(item)
            addition_parts.append("\n".join(unique_p))

        addition = "\n\n".join(addition_parts)

        if _has_markdown_heading(text, section):
            text = _append_to_markdown_heading(text, section, addition)
        else:
            text = text.rstrip() + f"\n\n## {section}\n\n{addition}\n"

    return text


# ---------------------------------------------------------------------------
# Deterministic finalizer
# ---------------------------------------------------------------------------

def finalize_sections(
    body: str,
    raw_sources: list[dict[str, Any]],
    *,
    stock_code: str | None = None,
    target_root: Path | None = None,
    target_path: Path | None = None,
    category: str = "个股分析",
    frontmatter: dict[str, Any] | None = None,
) -> str:
    """Rebuild deterministic sections (来源锚点/时间线/关联知识) idempotently.

    This replaces existing 来源锚点/时间线/关联知识 sections with fresh
    deterministic content, eliminating accumulated duplicates.
    """
    from .normalizers import (
        _ensure_stock_canonical_sections,
        _enrich_compiled_body,
        _normalize_source_heading_aliases,
    )

    text = _normalize_source_heading_aliases(body.strip())

    # 1. Replace 来源锚点 with fresh rebuild
    source_lines = _stock_source_anchor_lines(raw_sources)
    text = replace_section(text, "来源锚点", "\n".join(source_lines))

    # 2. Replace 时间线 sub-sections with fresh rebuild
    timeline_lines = _timeline_events_from_sources(raw_sources)
    if timeline_lines:
        timeline_content = "### 自动提取时间线\n\n" + "\n".join(timeline_lines)
        text = replace_section(text, "时间线", timeline_content)

    # 3. Rebuild 关联知识 if we have cross-link info
    if target_root is not None and target_path is not None and frontmatter is not None:
        # Remove existing 自动交叉链接 subsection to prevent duplication
        text = _remove_subsection(text, "关联知识", "自动交叉链接")
        # Re-enrich with fresh cross links
        cross_link_lines = _build_cross_link_lines_safe(
            target_root=target_root,
            target_path=target_path,
            category=category,
            frontmatter=frontmatter,
            stock_code=stock_code,
        )
        if cross_link_lines:
            addition = "### 自动交叉链接\n\n" + "\n".join(cross_link_lines)
            if _has_markdown_heading(text, "关联知识"):
                text = _append_to_markdown_heading(text, "关联知识", addition)
            else:
                text = text.rstrip() + f"\n\n## 关联知识\n\n{addition}\n"

    # 4. Remove duplicate ## headings (keep first occurrence)
    text = _dedup_duplicate_headings(text)

    return text.strip() + "\n"


def _build_cross_link_lines_safe(**kwargs: Any) -> list[str]:
    """Wrapper to call stock_merge._build_cross_link_lines safely."""
    try:
        from .stock_merge import _build_cross_link_lines
        return _build_cross_link_lines(**kwargs)
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------

def replace_section(body: str, heading: str, new_content: str) -> str:
    """Replace the content under ``## heading`` with *new_content*.

    If the heading doesn't exist, appends a new section.
    Idempotent: replacing with the same content yields the same result.
    """
    heading_re = re.compile(rf"^##\s+{re.escape(heading)}[ \t]*$", re.MULTILINE)
    match = heading_re.search(body)
    if not match:
        return body.rstrip() + f"\n\n## {heading}\n\n{new_content.strip()}\n"

    # Find next ## heading
    after_heading = body[match.end():]
    next_match = re.search(r"^##\s+", after_heading, re.MULTILINE)
    if next_match:
        replace_end = match.end() + next_match.start()
        suffix = body[replace_end:]
    else:
        replace_end = len(body)
        suffix = ""

    return body[:match.end()] + "\n\n" + new_content.strip() + "\n\n" + suffix.lstrip()


def upsert_unique_section_items(body: str, heading: str, items: list[str]) -> str:
    """Insert items into a section, skipping items already present.

    Each item is checked against existing section content (normalized).
    """
    existing_content = _markdown_heading_content(body, heading)
    existing_norm = _normalize_text_for_dedup(existing_content)

    new_items: list[str] = []
    seen: set[str] = set()
    for item in items:
        norm = _normalize_text_for_dedup(item)
        if norm in existing_norm:
            continue
        if norm in seen:
            continue
        seen.add(norm)
        new_items.append(item)

    if not new_items:
        return body

    addition = "\n".join(new_items)
    if _has_markdown_heading(body, heading):
        return _append_to_markdown_heading(body, heading, addition)
    return body.rstrip() + f"\n\n## {heading}\n\n{addition}\n"


def _remove_subsection(body: str, section_heading: str, subsection_keyword: str) -> str:
    """Remove a ### subsection that contains *subsection_keyword* in its heading."""
    pattern = re.compile(
        rf"^(##\s+{re.escape(section_heading)}\s*$(?:.*?))^###\s+{re.escape(subsection_keyword)}.*?(?=^##|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(body)
    if not match:
        return body
    # Keep content before the subsection, remove the subsection
    before_section = body[:match.end(1)]
    after_subsection = body[match.end():]
    # Remove the matched subsection text (between end(1) and match.end())
    return before_section + after_subsection


def _dedup_duplicate_headings(body: str) -> str:
    """Remove duplicate ## headings, keeping the first occurrence and merging content."""
    heading_re = re.compile(r"^(##\s+(.+?)\s*)$", re.MULTILINE)
    seen_headings: dict[str, int] = {}
    lines = body.split("\n")
    result: list[str] = []
    skip_until_next_heading = False
    current_dup_heading: str | None = None

    for i, line in enumerate(lines):
        m = heading_re.match(line)
        if m:
            heading_name = m.group(2).strip().rstrip("：:").lower()
            if heading_name in seen_headings:
                # Skip this duplicate heading and its content until next ##
                skip_until_next_heading = True
                current_dup_heading = heading_name
                continue
            seen_headings[heading_name] = i
            skip_until_next_heading = False
            current_dup_heading = None
            result.append(line)
        elif skip_until_next_heading:
            # Check if we've reached a new ## heading
            if line.startswith("## "):
                m2 = heading_re.match(line)
                if m2:
                    heading_name = m2.group(2).strip().rstrip("：:").lower()
                    if heading_name not in seen_headings:
                        seen_headings[heading_name] = i
                        skip_until_next_heading = False
                        current_dup_heading = None
                        result.append(line)
                    else:
                        # Another duplicate
                        continue
            # else: skip content under duplicate heading
        else:
            result.append(line)

    return "\n".join(result)


# ---------------------------------------------------------------------------
# High-level merge entry point
# ---------------------------------------------------------------------------

def merge_sections(
    existing_body: str,
    loaded_files: list[dict[str, Any]],
    *,
    stock_code: str = "",
    generated_body: str = "",
    raw_sources: list[dict[str, Any]] | None = None,
    target_root: Path | None = None,
    target_path: Path | None = None,
    category: str = "个股分析",
    frontmatter: dict[str, Any] | None = None,
) -> str:
    """High-level entry: merge new raw facts into existing compiled body.

    Steps:
      1. Parse section tree from generated_body (or existing_body if no generated).
      2. Extract structured facts from loaded_files.
      3. Generate and apply merge plan.
      4. Finalize deterministic sections.
      5. Preserve manual notes.

    Returns the new compiled body text (AUTO region only, without frontmatter).
    """
    # Work on the generated body if provided, else existing body
    base_body = generated_body if generated_body.strip() else existing_body

    # Parse to understand existing structure
    tree = parse_section_tree(base_body)

    # Extract facts from new raw sources
    facts = extract_facts_from_loaded(loaded_files, stock_code=stock_code)

    # Generate and apply merge plan
    plan = generate_merge_plan(tree, facts)
    merged = apply_merge_plan(base_body, plan)

    # Finalize deterministic sections
    sources_for_finalize = raw_sources or loaded_files
    finalized = finalize_sections(
        merged,
        sources_for_finalize,
        stock_code=stock_code,
        target_root=target_root,
        target_path=target_path,
        category=category,
        frontmatter=frontmatter,
    )

    return finalized
