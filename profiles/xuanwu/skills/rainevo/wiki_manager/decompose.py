"""Decompose long-form group-chat/self-media articles into stock/industry insights.

When the finance wiki compile gate encounters a long-form article (e.g.
"25个炒股群周末围观记录"), instead of compiling it as a single wiki page,
this module:

1. Detects the article as a decomposable long-form piece
2. Uses LLM to extract stock-specific views and industry judgments
3. Writes extracted insights as separate raw files in appropriate directories
4. The original article is then skipped during compilation

This ensures stock views go to ``finance/raw/stock/<code>/`` and industry
themes go to ``finance/raw/<category>/`` rather than creating a standalone
wiki page for the whole article.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from ._shared import WORKSPACE_ROOT, DomainConfig, ensure_dir, load_markdown, markdown_title, now_iso, today_str
from .classification import get_classification_rules
from .llm_adapter import call_with_fallback, fallback_stats
from .normalizers import _normalize_generated
from .renderer import _wiki_relative
from .stock_merge import STOCK_CODE_REF_RE

# ── Detection patterns ──────────────────────────────────────────────

# Title patterns that indicate long-form group-chat / self-media articles
_DECOMPOSABLE_TITLE_PATTERNS = [
    re.compile(r"炒股群", re.IGNORECASE),
    re.compile(r"群聊总结", re.IGNORECASE),
    re.compile(r"围观记录", re.IGNORECASE),
    re.compile(r"自媒体长文", re.IGNORECASE),
    re.compile(r"周末.*大事件", re.IGNORECASE),
    re.compile(r"突发.*事件", re.IGNORECASE),
    re.compile(r"市场小段子", re.IGNORECASE),
    re.compile(r"群友.*观点", re.IGNORECASE),
]

# Minimum content size (bytes) to consider decomposition
_MIN_DECOMPOSABLE_BYTES = 8000

# Minimum unique stock codes to consider decomposition
_MIN_STOCK_CODES = 3

# Maximum insights to extract per article
_MAX_INSIGHTS = 12

# State file for tracking decomposed articles
_DECOMPOSE_STATE_FILE = "decompose_state.json"

# ── Detection ───────────────────────────────────────────────────────


def is_decomposable_article(
    raw_path: Path,
    fm: dict[str, Any],
    body: str,
) -> bool:
    """Return True if this raw file is a long-form article that should be decomposed."""
    title = markdown_title(fm, body, raw_path.stem)

    # Check title patterns
    title_match = any(p.search(title) for p in _DECOMPOSABLE_TITLE_PATTERNS)

    # Check content size
    content_bytes = len(body.encode("utf-8"))
    large_content = content_bytes >= _MIN_DECOMPOSABLE_BYTES

    # Check stock code density
    stock_codes = set(STOCK_CODE_REF_RE.findall(body))
    # Flatten tuples from named groups
    flat_codes = set()
    for code_tuple in stock_codes:
        if isinstance(code_tuple, tuple):
            for c in code_tuple:
                if c:
                    flat_codes.add(c)
        else:
            flat_codes.add(code_tuple)
    multi_stock = len(flat_codes) >= _MIN_STOCK_CODES

    # Must match title pattern AND (large content OR many stocks)
    return title_match and (large_content or multi_stock)


# ── LLM extraction ─────────────────────────────────────────────────

_EXTRACT_SYSTEM_PROMPT = """\
你是一位专业的金融信息编辑。你的任务是从长篇文章（如"炒股群围观记录"、"自媒体长文"）中提取个股观点和行业判断，将内容拆解为可独立编译的结构化片段。

## 输出格式

请严格输出 JSON，格式如下：

```json
{
  "insights": [
    {
      "title": "洞察标题（简短，反映核心观点）",
      "content": "完整的 Markdown 内容，包含：\\n### 核心观点\\n...\\n### 涉及标的\\n- **名称（代码）**：要点\\n### 关键数据\\n...\\n### 来源说明\\n...",
      "stock_codes": ["000001", "600000"],
      "stock_names": ["平安银行", "浦发银行"],
      "industries": ["银行", "金融"],
      "confidence": "high"
    }
  ]
}
```

## 规则

1. 每个 insight 聚焦一个主题/板块/逻辑线
2. stock_codes 只包含 A 股代码（6位数字），不含交易所后缀
3. industries 使用以下标准分类：AI算力、新能源、消费医药、高端制造、周期行业、金融地产、宏观研究、市场热点、个股分析
4. content 必须是完整的 Markdown，可直接作为 wiki 页面内容
5. 保留原文中的关键数据（涨跌幅、市值、出货量等）
6. 不要遗漏原文中的重要标的和观点
7. confidence: high = 原文明确提及且逻辑清晰; medium = 推断合理; low = 不确定
8. 最多提取 """ + str(_MAX_INSIGHTS) + """ 个 insights
9. 只输出 JSON，不要输出其他内容
"""


def _extract_insights_llm(
    title: str,
    body: str,
    source_info: str,
) -> list[dict[str, Any]] | None:
    """Use LLM to extract structured insights from a long-form article."""
    # Truncate body if too long for LLM context
    max_body_chars = 24000
    truncated_body = body[:max_body_chars]
    if len(body) > max_body_chars:
        truncated_body += f"\n\n[原文截断，共 {len(body)} 字符]"

    user_prompt = f"""\
请从以下长篇文章中提取个股观点和行业判断，输出结构化的 insights 列表。

文章标题：{title}
来源：{source_info}

---文章内容---
{truncated_body}
---文章结束---

请按照系统指令中的 JSON 格式输出。"""

    raw_stats_key = f"decompose:{title}"
    generated, provider_used = call_with_fallback(
        user_prompt,
        max_tokens=8000,
        system_context=_EXTRACT_SYSTEM_PROMPT,
        raw_path=raw_stats_key,
    )

    if not generated.strip():
        return None

    # Parse JSON from LLM output
    try:
        # Try to extract JSON from the response
        text = generated.strip()
        # Remove markdown code fences if present
        if text.startswith("```"):
            fence_end = text.find("```", 3)
            if fence_end != -1:
                text = text[3:fence_end].strip()
            if text.startswith("json"):
                text = text[4:].strip()

        data = json.loads(text)
        if isinstance(data, dict) and "insights" in data:
            insights = data["insights"]
        elif isinstance(data, list):
            insights = data
        else:
            return None

        # Validate and clean insights
        valid_insights = []
        for insight in insights:
            if not isinstance(insight, dict):
                continue
            content = str(insight.get("content") or "").strip()
            if not content:
                continue
            # Normalize stock codes to 6-digit strings
            raw_codes = insight.get("stock_codes") or []
            clean_codes = []
            for code in raw_codes:
                code_str = str(code).strip()
                # Extract just the 6-digit code
                match = re.search(r"(\d{6})", code_str)
                if match:
                    clean_codes.append(match.group(1))

            valid_insights.append({
                "title": str(insight.get("title") or "未命名洞察"),
                "content": content,
                "stock_codes": clean_codes,
                "stock_names": [str(n) for n in (insight.get("stock_names") or [])],
                "industries": [str(i) for i in (insight.get("industries") or [])],
                "confidence": str(insight.get("confidence") or "medium"),
            })

        return valid_insights if valid_insights else None

    except (json.JSONDecodeError, KeyError, TypeError):
        return None


# ── Routing ─────────────────────────────────────────────────────────


def _stock_raw_path(
    stock_code: str,
    stock_name: str,
    raw_root: Path,
    source_slug: str = "",
) -> Path:
    """Return the raw file path for a stock insight."""
    # Use the stock_merge naming convention with source disambiguation
    slug = f"{stock_code}-{stock_name}" if stock_name else stock_code
    # Sanitize slug
    slug = re.sub(r"[^\w\-.]", "-", slug)
    slug = re.sub(r"-+", "-", slug).strip("-")
    if source_slug:
        safe_source = re.sub(r"[^\w\-.]", "-", source_slug)[:40]
        safe_source = re.sub(r"-+", "-", safe_source).strip("-")
        slug = f"{slug}-{safe_source}"
    return raw_root / "个股分析" / f"{slug}.md"


def _industry_raw_path(
    industry: str,
    title_slug: str,
    raw_root: Path,
    source_slug: str = "",
) -> Path:
    """Return the raw file path for an industry insight."""
    # Map industry to subdirectory
    rules = get_classification_rules()
    category_aliases = rules.finance_category_aliases()
    target_category = category_aliases.get(industry, industry)

    # Sanitize: enforce allow-list and strip path separators to prevent traversal
    safe_category = re.sub(r"[^\w\-.\u4e00-\u9fff]", "-", target_category)
    safe_category = re.sub(r"-+", "-", safe_category).strip("-")
    if not safe_category or safe_category.startswith("."):
        safe_category = "市场热点"

    # Sanitize title slug
    safe_slug = re.sub(r"[^\w\-.]", "-", title_slug)
    safe_slug = re.sub(r"-+", "-", safe_slug).strip("-")
    if source_slug:
        safe_source = re.sub(r"[^\w\-.]", "-", source_slug)[:40]
        safe_source = re.sub(r"-+", "-", safe_source).strip("-")
        safe_slug = f"{safe_slug}-{safe_source}"
    return raw_root / safe_category / f"insight-{safe_slug}.md"


def _build_insight_raw_file(
    insight: dict[str, Any],
    source_title: str,
    source_path: str,
    source_url: str,
    category: str | None = None,
) -> str:
    """Build a raw markdown file for a single extracted insight."""
    now = now_iso()[:10]
    codes = insight.get("stock_codes", [])
    names = insight.get("stock_names", [])
    industries = insight.get("industries", [])
    # Resolve category: caller passes the routed destination category
    final_category = category if category else ("个股分析" if codes else "市场热点")

    fm_lines = [
        "---",
        f'title: "{insight["title"]}"',
        f'type: "raw"',
        f'domain: "finance"',
        f'category: "{final_category}"',
        f'source: "群聊总结拆解"',
        f'created: "{now}"',
        f'updated: "{now}"',
        f'status: "draft"',
        f'confidence: "{insight.get("confidence", "medium")}"',
        f'generated_by: "decompose.py"',
    ]
    if codes:
        fm_lines.append(f'related_stocks: {json.dumps(codes, ensure_ascii=False)}')
    if names:
        fm_lines.append(f'related_stock_names: {json.dumps(names, ensure_ascii=False)}')
    if industries:
        fm_lines.append(f'related_industries: {json.dumps(industries, ensure_ascii=False)}')
    fm_lines.extend([
        f"provenance:",
        f'  source_file: "{source_path}"',
        f'  source_title: "{source_title}"',
        f'  source_url: "{source_url}"',
        f'  decomposed_at: "{now_iso()}"',
        f'  workflow: "decompose"',
        "---",
        "",
    ])

    body = insight.get("content", "")
    # Ensure body starts with a heading
    if not body.lstrip().startswith("#"):
        body = f"# {insight['title']}\n\n{body}"

    return "\n".join(fm_lines) + body + "\n"


# ── Main entry point ────────────────────────────────────────────────


def _load_decompose_state() -> dict[str, Any]:
    """Load the decompose state file."""
    state_path = WORKSPACE_ROOT / "state" / _DECOMPOSE_STATE_FILE
    if not state_path.exists():
        return {"version": 1, "decomposed": {}}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "decomposed" in data:
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {"version": 1, "decomposed": {}}


def _save_decompose_state(state: dict[str, Any]) -> None:
    """Save the decompose state file."""
    state_path = WORKSPACE_ROOT / "state" / _DECOMPOSE_STATE_FILE
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, state_path)


def _article_content_hash(body: str) -> str:
    """Return a short content hash for idempotency checks."""
    import hashlib
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def decompose_long_form_articles(
    raw_files: list[Path],
    config: DomainConfig,
    source_root: Path,
    *,
    dry_run: bool = False,
) -> tuple[list[Path], list[dict[str, Any]]]:
    """Detect and decompose long-form articles in the raw file list.

    Returns:
        (remaining_files, decompose_results)
        - remaining_files: raw files that should proceed with normal compilation
          (excludes decomposed originals)
        - decompose_results: list of dicts with decomposition metadata
    """
    if config.domain != "finance":
        return raw_files, []

    remaining: list[Path] = []
    results: list[dict[str, Any]] = []
    decompose_state = _load_decompose_state()
    decomposed_map = decompose_state.get("decomposed", {})
    state_changed = False

    for raw_path in raw_files:
        try:
            fm, body = load_markdown(raw_path)
        except Exception:
            remaining.append(raw_path)
            continue

        if not is_decomposable_article(raw_path, fm, body):
            remaining.append(raw_path)
            continue

        # Idempotency check: skip if already decomposed with same content
        raw_key = _wiki_relative(raw_path)
        content_hash = _article_content_hash(body)
        prev = decomposed_map.get(raw_key)
        if isinstance(prev, dict) and prev.get("content_hash") == content_hash:
            # Check if ALL previously written files still exist AND are within raw_root
            written_paths = prev.get("written_paths", [])
            raw_root_resolved = config.raw_dir.resolve()
            existing_written = []
            for wp in written_paths:
                p = Path(wp)
                # Validate: must exist AND be under current raw_root (root-boundary check)
                try:
                    p_resolved = p.resolve()
                    p_resolved.relative_to(raw_root_resolved)
                    if p.exists():
                        existing_written.append(p)
                except (ValueError, OSError):
                    # Path outside raw_root or invalid — treat as stale
                    existing_written = []
                    break
            if written_paths and len(existing_written) == len(written_paths):
                print(f"[decompose] SKIP: {raw_path.name} already decomposed (hash match)", flush=True)
                remaining.extend(existing_written)
                continue
            else:
                # Stale state: some or all written paths missing or out-of-scope, invalidate and re-decompose
                missing = len(written_paths) - len(existing_written)
                print(f"[decompose] STALE: {raw_path.name} hash match but {missing}/{len(written_paths)} written paths missing or out-of-scope, re-decomposing", flush=True)
                del decomposed_map[raw_key]
                state_changed = True

        title = markdown_title(fm, body, raw_path.stem)
        print(f"[decompose] Detected long-form article: {title} ({raw_path.name})", flush=True)

        # Extract insights via LLM
        source_url = ""
        provenance = fm.get("provenance")
        if isinstance(provenance, dict):
            source_url = str(provenance.get("source_url") or "")
        if not source_url:
            source_url = str(fm.get("url") or fm.get("source_url") or "")

        insights = _extract_insights_llm(
            title=title,
            body=body,
            source_info=f"{fm.get('source', 'unknown')} | {source_url}",
        )

        if not insights:
            print(f"[decompose] WARN: LLM extraction failed for {raw_path.name}, keeping as-is", flush=True)
            remaining.append(raw_path)
            continue

        print(f"[decompose] Extracted {len(insights)} insights from {raw_path.name}", flush=True)

        # Route each insight to appropriate raw file
        raw_root = config.raw_dir
        written_paths: list[str] = []
        seen_paths: set[str] = set()
        # Create a source slug from the original article for filename disambiguation
        source_slug = re.sub(r"[^\w\-.]", "-", raw_path.stem)[:40]
        source_slug = re.sub(r"-+", "-", source_slug).strip("-")

        for insight in insights:
            stock_codes = insight.get("stock_codes", [])
            industries = insight.get("industries", [])

            # Determine target path and category
            if stock_codes:
                # Route to stock raw directory
                code = stock_codes[0]
                name = insight["stock_names"][0] if insight.get("stock_names") else code
                target = _stock_raw_path(code, name, raw_root, source_slug=source_slug)
                target_category = "个股分析"
            elif industries:
                # Route to industry raw directory
                slug = re.sub(r"[^\w]", "-", insight["title"])[:60]
                target = _industry_raw_path(industries[0], slug, raw_root, source_slug=source_slug)
                rules = get_classification_rules()
                target_category = rules.finance_category_aliases().get(industries[0], industries[0])
            else:
                # Fallback: route to market hot topics
                slug = re.sub(r"[^\w]", "-", insight["title"])[:60]
                target = raw_root / "市场热点" / f"insight-{slug}-{source_slug}.md"
                target_category = "市场热点"

            target_str = target.as_posix()
            if target_str in seen_paths:
                # Append to existing file
                if not dry_run and target.exists():
                    existing = target.read_text(encoding="utf-8")
                    separator = f"\n\n---\n\n> 来源拆解：{title}\n\n"
                    target.write_text(existing + separator + insight["content"] + "\n", encoding="utf-8")
                written_paths.append(target_str)
                continue

            seen_paths.add(target_str)

            # Build and write raw file
            content = _build_insight_raw_file(
                insight,
                source_title=title,
                source_path=_wiki_relative(raw_path),
                source_url=source_url,
                category=target_category,
            )

            if not dry_run:
                ensure_dir(target.parent)
                target.write_text(content, encoding="utf-8")
                print(f"[decompose]   -> {target.name} (stocks={stock_codes}, industries={industries})", flush=True)
            else:
                print(f"[decompose]   DRY-RUN: would write {target.name}", flush=True)

            written_paths.append(target_str)

        results.append({
            "original_raw": _wiki_relative(raw_path),
            "title": title,
            "insight_count": len(insights),
            "written_paths": written_paths,
            "dry_run": dry_run,
        })

        if dry_run:
            remaining.append(raw_path)
            continue

        # Add written files to remaining for compilation
        for wp in written_paths:
            p = Path(wp)
            if p.exists() and p not in remaining:
                remaining.append(p)

        # Persist decompose state for idempotency
        if not dry_run and written_paths:
            decomposed_map[_wiki_relative(raw_path)] = {
                "content_hash": content_hash,
                "written_paths": written_paths,
                "insight_count": len(insights),
                "decomposed_at": now_iso(),
            }
            state_changed = True

    if state_changed and not dry_run:
        decompose_state["decomposed"] = decomposed_map
        _save_decompose_state(decompose_state)

    return remaining, results
