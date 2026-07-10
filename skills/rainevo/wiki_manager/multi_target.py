"""
multi_target.py — 多目标编译编排。

默认关闭（shadow 模式）。通过 config.multi_target_enabled 或环境变量 WIKI_COMPILE_MULTI_TARGET=1 开启。

核心函数：
- resolve_multi_targets(raw_path, body, fm, config, compiled_root) -> list[CompileTarget]
- compile_to_target(raw_path, body, target, config, compiled_root, dry_run) -> dict
- check_compile_idempotent(raw_path, target, idempotency) -> bool
- record_compile_idempotent(raw_path, target, idempotency)
- load_idempotency() / save_idempotency()

流程：
1. resolve_multi_targets(): 1× LLM 调用 → 识别所有实体
2. per target: 读 → 分析 → 融合 → 写回（复用现有 compile 核心）

关键约束：
- 四条铁律不可违反：先读再编译、不覆盖必须融合、最后编译必须经过 LLM 分析
- multi_target_enabled 默认 False（不改变现有行为）
- 不修改 stock_merge.py 的核心编译逻辑 — 仅复用其 section_merge 机制
- 不修改 daily_info_compile.py — 每日信息汇总保持一对一
- 所有 concept 的 sector_category 必须通过 _domain_category_allowed() 验证
- 幂等表以 content_hash 为准，不是 mtime
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._shared import (
    DomainConfig,
    ensure_dir,
    now_iso,
    today_str,
    dump_markdown,
    normalize_frontmatter,
    load_markdown,
)
from .llm_adapter import call_with_fallback, fallback_stats
from .normalizers import (
    _assert_category_allowed,
    _build_unified_prompt,
    _compiled_target_path,
    _manual_notes,
    _normalize_generated,
    _render_generated,
    _resolve_category,
)
from .renderer import _wiki_relative
from .size_gate import enforce_compiled_size

logger = logging.getLogger(__name__)

# ── Quality gate: tracked entities and keywords ──────────────────────────────

# Tracked individual stock entities (names/keywords that indicate direct company relevance)
_TRACKED_ENTITIES: set[str] = {
    # 持仓 / 重点跟踪个股
    "高测", "高测股份",
    "九丰", "九丰能源",
    "酷特", "酷特智能",
    "佳创", "佳创视讯",
    "华邦健康",
    "上海银行",
    "柳工",
    "中科曙光",
    "澜起科技",
    "立讯精密",
    "蓝思科技",
    "工业富联",
    "中际旭创",
    "新易盛",
    "天孚通信",
    "沪电股份",
    "胜宏科技",
    "东山精密",
    "鹏鼎控股",
    "深南电路",
    "景旺电子",
    "兴森科技",
}

# Concept / sector / policy keywords for coverage scoring
_QUALITY_CONCEPT_KEYWORDS: set[str] = {
    "碳化硅", "SiC",
    "CPO", "共封装光学",
    "商业航天",
    "低空经济",
    "eVTOL",
    "人形机器人",
    "量子计算",
    "固态电池",
    "钠离子电池",
    "钙钛矿",
    "HBM", "高带宽内存",
    "先进封装",
    "CoWoS",
    "AI算力", "算力",
    "数据中心",
    "光模块",
    "液冷",
    "信创",
    "国产替代",
    "半导体",
    "芯片",
    "光刻机",
    "华为产业链",
    "苹果产业链",
    "特斯拉产业链",
    "新能源",
    "光伏",
    "风电",
    "储能",
    "电网",
    "特高压",
    "新能源汽车",
    "智能驾驶",
    "自动驾驶",
    "机器人",
    "工业母机",
    "军工",
    "大飞机",
    "国产大飞机",
    "C919",
    "卫星互联网",
    "星链",
    "6G",
    "AI应用",
    "大模型",
    "多模态",
    "Sora",
    "GPT",
    "鸿蒙",
    "欧拉",
    "昇腾",
    "鲲鹏",
    "创新药",
    "中药",
    "医疗器械",
    "CXO",
    "房地产",
    "城中村改造",
    "化债",
    "特别国债",
    "专项债",
    "消费品以旧换新",
    "设备更新",
    "出海",
    "一带一路",
}

# ── Idempotency file paths ──────────────────────────────────────────────────

# The idempotency file sits in WORKSPACE_ROOT / ".state" / "multi_target_idempotency.json"
_WORKSPACE_ROOT: Path | None = None


def _get_workspace_root() -> Path:
    global _WORKSPACE_ROOT
    if _WORKSPACE_ROOT is None:
        from ._shared import WORKSPACE_ROOT as _ws
        _WORKSPACE_ROOT = _ws
    return _WORKSPACE_ROOT


def _idempotency_path() -> Path:
    return _get_workspace_root() / ".state" / "multi_target_idempotency.json"


# ── CompileTarget dataclass ──────────────────────────────────────────────────


@dataclass
class CompileTarget:
    """A single compilation target for multi-target compile."""

    kind: str  # "stock" | "concept" | "sector" | "policy" | "daily_info"
    target_path: str  # relative to compiled_root, e.g. "个股分析/688556.SH-高测股份"
    category: str  # resolved category
    subcategory: str = ""  # optional
    stock_code: str = ""  # only for stock kind
    stock_name: str = ""  # only for stock kind
    concept: str = ""  # only for concept/sector kind
    confidence: str = "medium"
    reason: str = ""


# ── Prompt loading ───────────────────────────────────────────────────────────


def _load_multi_target_prompt() -> str:
    """Load the multi-target entity recognition prompt template."""
    prompt_dir = Path(__file__).resolve().parent / "prompts" / "stages"
    prompt_path = prompt_dir / "multi_target_route.md"
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8")
    logger.warning("multi_target_route.md not found at %s; using fallback", prompt_path)
    return _FALLBACK_PROMPT


_FALLBACK_PROMPT = """# Multi-Target Route Stage Prompt — 实体识别与多目标路由

你是财经内容分析专家。给定一篇财经 raw 文章，请分析它关联的所有编译目标。

## 输入

- **标题**：{title}
- **raw 素材摘要**（前 3000 字符）：
{raw_excerpt}
- **允许的 categories 列表**：{allowed_categories}
- **允许的概念/行业板块列表**：{allowed_concepts}

## 约束

1. 置信度 >= medium 的目标才出现在输出中
2. stock 类必须有明确的股票代码或可映射的唯一名称
3. concept 的 sector_category 必须在白名单内
4. 每个 raw 至少输出 1 个目标（兜底 daily_info）
5. max_targets: 5
6. 个股代码必须标准化为 {{6位数字}}.{{SZ|SH|BJ|HK}} 格式
7. 只分析 raw 内容本身，不要用外部常识补充

## 输出 JSON Schema

```json
{{
  "targets": [
    {{
      "kind": "stock|concept|sector|policy|daily_info",
      "stock_code": "",
      "stock_name": "",
      "concept": "",
      "sector_category": "",
      "reason": "识别理由",
      "confidence": "high|medium"
    }}
  ],
  "summary": "文章内容概要，不超过 100 字",
  "provenance": {{
    "analysis_model": "deepseek/deepseek-v4-flash",
    "analyzed_at": "{now_iso_value}"
  }}
}}
```

直接输出 JSON，不要 Markdown 代码块包裹，不要思考过程。"""


# ── Content hashing ──────────────────────────────────────────────────────────


def _content_hash(path: Path) -> str:
    """Compute SHA-256 hex digest of file contents."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ── Target path helpers ─────────────────────────────────────────────────────


def _get_stock_target_path(
    stock_code: str,
    stock_name: str,
    compiled_root: Path,
) -> str:
    """Build the compiled target path for a stock target.

    Returns relative path like "个股分析/688556.SH-高测股份".
    """
    from .stock_merge import STOCK_MERGE_CATEGORY
    code = stock_code.strip().upper()
    name = stock_name.strip()
    if not code:
        return ""
    return f"{STOCK_MERGE_CATEGORY}/{code}-{name}.md"


def _get_concept_target_path(
    concept: str,
    sector_category: str,
    compiled_root: Path,
) -> str:
    """Build the compiled target path for a concept target.

    Returns relative path like "AI算力/碳化硅".
    """
    safe_stem = re.sub(r"[\\/:*?\"<>|]+", "_", concept.strip())
    if not safe_stem:
        safe_stem = "未命名概念"
    return f"{sector_category}/{safe_stem}.md"


def _get_sector_target_path(
    sector_category: str,
    title: str,
    compiled_root: Path,
) -> str:
    """Build the compiled target path for a sector target.

    Returns relative path like "AI算力/sector-summary".
    """
    safe_stem = re.sub(r"[\\/:*?\"<>|]+", "_", title.strip())
    if not safe_stem:
        safe_stem = "sector-summary"
    return f"{sector_category}/{safe_stem}.md"


def _get_policy_target_path(
    policy_title: str,
    compiled_root: Path,
) -> str:
    """Build the compiled target path for a policy target.

    Returns relative path like "政策/policy-title".
    """
    safe_stem = re.sub(r"[\\/:*?\"<>|]+", "_", policy_title.strip())
    if not safe_stem:
        safe_stem = "policy-unknown"
    return f"政策/{safe_stem}.md"


def _get_daily_info_target_path(
    compiled_root: Path,
) -> str:
    """Build the compiled target path for a daily_info fallback."""
    day = today_str()
    return f"每日信息汇总/{day}.md"


# ── Allow-list validation ───────────────────────────────────────────────────


def _domain_category_allowed(domain: str, category: str) -> bool:
    """Validate that a category is in the domain's allow-list."""
    try:
        _assert_category_allowed(domain, category)
        return True
    except (ValueError, AttributeError):
        return False


# ── LLM Entity Resolution ────────────────────────────────────────────────────


def _resolve_multi_targets(
    raw_path: Path,
    body: str,
    fm: dict[str, Any],
    config: DomainConfig,
    compiled_root: Path,
) -> list[CompileTarget]:
    """Single LLM call to identify all compile targets for a raw file.

    Returns a list of CompileTarget objects. Returns empty list on failure,
    so the caller can safely fall through to existing single-target logic.
    """
    from .classification import get_classification_rules
    from .normalizers import _load_tushare_sector_map

    title = str(fm.get("title") or raw_path.stem).strip()

    # Build allow-lists for the LLM
    allowed_cats = get_classification_rules().domain_categories(config.domain)

    allowed_concepts: list[str] = []
    if config.domain == "finance":
        subcats = get_classification_rules().finance_subcategories()
        for cat_subcats in subcats.values():
            allowed_concepts.extend(cat_subcats)
        # Also inject tushare concept names
        try:
            _tushare_map = _load_tushare_sector_map()
            for concept_name, sector in _tushare_map.items():
                if sector != "排除" and concept_name not in allowed_concepts:
                    allowed_concepts.append(concept_name)
        except Exception:
            pass

    # Build the prompt
    now = now_iso()
    prompt_template = _load_multi_target_prompt()
    raw_excerpt = body[:3000]

    # We need to do a safe substitution because the template contains {json
    # schema braces}. Use a controlled string.Template approach:
    import string as _string
    template = _string.Template(prompt_template)
    try:
        prompt = template.safe_substitute(
            title=title,
            raw_excerpt=raw_excerpt,
            allowed_categories=json.dumps(allowed_cats, ensure_ascii=False),
            allowed_concepts=json.dumps(allowed_concepts, ensure_ascii=False),
            stock_registry_summary="",
            now_iso=now,
        )
    except Exception:
        # Fall back to simple concatenation
        prompt = prompt_template.replace("{title}", title[:100]) \
            .replace("{raw_excerpt}", raw_excerpt[:3000]) \
            .replace("{allowed_categories}", json.dumps(allowed_cats[:50], ensure_ascii=False)) \
            .replace("{allowed_concepts}", json.dumps(allowed_concepts[:100], ensure_ascii=False)) \
            .replace("{stock_registry_summary}", "") \
            .replace("{now_iso}", now)

    # Call LLM
    try:
        response, provider = call_with_fallback(
            prompt,
            max_tokens=2000,
            raw_path=_wiki_relative(raw_path),
        )
    except Exception as exc:
        logger.warning("multi_target LLM call failed: %s: %s", raw_path.name, exc)
        return []

    if not response.strip():
        logger.warning("multi_target LLM returned empty response: %s", raw_path.name)
        return []

    # Parse JSON response
    targets_data = _parse_json_response(response)
    if not targets_data or "targets" not in targets_data:
        logger.warning("multi_target LLM returned invalid structure: %s", raw_path.name)
        return []

    raw_targets = targets_data["targets"]
    if not isinstance(raw_targets, list) or len(raw_targets) == 0:
        return []

    # Cap at 5 targets
    raw_targets = raw_targets[:5]

    # Validate and convert to CompileTarget objects
    valid_targets: list[CompileTarget] = []
    for raw_t in raw_targets:
        if not isinstance(raw_t, dict):
            continue

        kind = str(raw_t.get("kind") or "").strip().lower()
        if kind not in ("stock", "concept", "sector", "policy", "daily_info"):
            continue

        confidence = str(raw_t.get("confidence") or "medium").strip().lower()
        if confidence not in ("high", "medium"):
            continue

        reason = str(raw_t.get("reason") or "").strip()
        stock_code = str(raw_t.get("stock_code") or "").strip().upper()
        stock_name = str(raw_t.get("stock_name") or "").strip()
        concept = str(raw_t.get("concept") or "").strip()
        sector_category = str(raw_t.get("sector_category") or "").strip()

        # Skip stock without valid code
        if kind == "stock":
            from .stock_merge import _normalize_stock_ref
            normalized_code = _normalize_stock_ref(stock_code)
            if not normalized_code:
                continue
            stock_code = normalized_code
            if not stock_name:
                stock_name = stock_code
            target_path = _get_stock_target_path(stock_code, stock_name, compiled_root)
            if not target_path:
                continue
            if not _domain_category_allowed(config.domain, sector_category or "个股分析"):
                continue
            valid_targets.append(CompileTarget(
                kind="stock",
                target_path=target_path,
                category=sector_category or "个股分析",
                stock_code=stock_code,
                stock_name=stock_name,
                confidence=confidence,
                reason=reason,
            ))
            continue

        # For concept/sector: validate sector_category is in allow-list
        if kind == "concept" or kind == "sector":
            if not sector_category or not _domain_category_allowed(config.domain, sector_category):
                continue
            if not concept:
                continue
            if kind == "concept":
                target_path = _get_concept_target_path(concept, sector_category, compiled_root)
            else:
                target_path = _get_sector_target_path(sector_category, concept or title, compiled_root)
            valid_targets.append(CompileTarget(
                kind=kind,
                target_path=target_path,
                category=sector_category,
                subcategory=concept,
                concept=concept,
                confidence=confidence,
                reason=reason,
            ))
            continue

        # Policy target
        if kind == "policy":
            policy_title = concept or title
            target_path = _get_policy_target_path(policy_title, compiled_root)
            if not _domain_category_allowed(config.domain, "政策"):
                continue
            valid_targets.append(CompileTarget(
                kind="policy",
                target_path=target_path,
                category="政策",
                concept=policy_title,
                confidence=confidence,
                reason=reason,
            ))
            continue

        # Daily info (fallback)
        if kind == "daily_info":
            target_path = _get_daily_info_target_path(compiled_root)
            valid_targets.append(CompileTarget(
                kind="daily_info",
                target_path=target_path,
                category="每日信息汇总",
                confidence=confidence,
                reason=reason or "兜底分类",
            ))

    return valid_targets


def _parse_json_response(response: str) -> dict[str, Any] | None:
    """Parse LLM JSON response, handling markdown code fences and trailing text."""
    text = response.strip()

    # Strip markdown code fences (```json ... ``` or ``` ... ```)
    fence_match = re.search(
        r"```(?:json)?\s*\n?(.*?)\n?```",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if fence_match:
        text = fence_match.group(1).strip()

    # Find first { and last }
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start:end + 1]

    try:
        result = json.loads(text)
        if isinstance(result, dict):
            return result
    except json.JSONDecodeError:
        pass

    return None


# ── Per-target compile ────────────────────────────────────────────────────────


def _compile_to_target(
    raw_path: Path,
    raw_body: str,
    target: CompileTarget,
    config: DomainConfig,
    compiled_root: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Compile a single raw file to a single compile target.

    Follows the read → analyze → merge → write contract.

    Args:
        raw_path: Path to the raw file.
        raw_body: The raw body text.
        target: The CompileTarget to compile to.
        config: DomainConfig for the finance domain.
        compiled_root: Root of the compiled output.
        dry_run: If True, skip writing.

    Returns:
        A dict describing the result (same shape as batch._process_raw_file return).
    """
    target_file = compiled_root / target.target_path
    rel_raw = _wiki_relative(raw_path)

    # ── Read existing compiled page ──────────────────────────────────────────
    existing_body = ""
    existing_fm: dict[str, Any] = {}
    if target_file.exists():
        try:
            existing_fm, existing_body = load_markdown(target_file)
        except Exception as exc:
            logger.warning("multi_target: failed to read existing %s: %s", target.target_path, exc)
            existing_body = ""
            existing_fm = {}

    # ── Build unified prompt ─────────────────────────────────────────────────
    # Use the existing _build_unified_prompt infrastructure, injecting
    # the target's specific category/subcategory.
    # We create a synthetic frontmatter for the target context.
    target_fm: dict[str, Any] = {
        "title": target.stock_name or target.concept or Path(target.target_path).stem,
        "domain": config.domain,
        "category": target.category,
    }
    if target.stock_code:
        target_fm["stock_code"] = target.stock_code
    if target.stock_name:
        target_fm["stock_name"] = target.stock_name

    title = target.stock_name or target.concept or Path(target.target_path).stem
    sources = [_wiki_relative(raw_path)]
    manual_notes = _manual_notes(existing_body)

    body_with_context = raw_body
    if existing_body:
        existing_for_prompt = existing_body[:8000] if len(existing_body) > 8000 else existing_body
        body_with_context = (
            f"### 已有 compiled 页面内容（必须完整保留，不可丢弃任何 section）\n"
            f"{existing_for_prompt}\n\n"
            f"### 新增 raw 素材（请整合到上方已有页面中，保留已有内容，追加/更新新信息）\n"
            f"{raw_body}"
        )

    # Inject target stock code info into the prompt (fix ⑥: P2 per-stock context)
    if target.stock_code:
        body_with_context += (
            f"\n\n### Target Stock Info\n"
            f"本页面的目标股票是 {target.stock_name}（{target.stock_code}）。\n"
            f"只提取与 {target.stock_name} 直接相关的信息。其他股票的资讯不要写入此页面。\n"
        )

    prompt = _build_unified_prompt(
        config.domain,
        title,
        target.category,
        body_with_context,
        sources,
        manual_notes,
        existing_body=existing_body,
    )

    # ── LLM call ─────────────────────────────────────────────────────────────
    try:
        generated, provider_used = call_with_fallback(
            prompt,
            max_tokens=6000,
            raw_path=rel_raw,
        )
    except Exception as exc:
        return {
            "raw": rel_raw,
            "target": target.target_path,
            "kind": target.kind,
            "error": f"LLM call failed: {type(exc).__name__}: {exc}",
        }

    if not generated.strip():
        return {
            "raw": rel_raw,
            "target": target.target_path,
            "kind": target.kind,
            "error": "llm_empty_output",
        }

    # ── Normalize + enrich ───────────────────────────────────────────────────
    generated = _normalize_generated(title, generated)

    # Strip cross_references and related fields from existing_fm before merge.
    # These are maintained separately by crossrefs.py and must not enter the
    # compile merge chain — they caused a YAML escape-explosion bug when a
    # nested dict was serialized as flow YAML, parsed back as a string, then
    # re-serialized, gaining extra backslash layers each cycle.
    # (normalize_frontmatter also strips these via CROSSREFS_EXCLUSIVE_KEYS,
    # but we strip here too as defense-in-depth before the ** merge.)
    from ._shared import CROSSREFS_EXCLUSIVE_KEYS
    existing_fm = {k: v for k, v in existing_fm.items() if k not in CROSSREFS_EXCLUSIVE_KEYS}

    normalized_fm = normalize_frontmatter(
        frontmatter={**existing_fm, **target_fm},
        title=title,
        domain=config.domain,
        category=target.category,
        doc_type="compiled",
        generated_by="wiki_manager",
    )
    normalized_fm["updated"] = today_str()
    provenance = normalized_fm.get("provenance") or {}
    if not isinstance(provenance, dict):
        provenance = {}
    provenance.update({
        "workflow": "wiki_manager.multi_target",
        "final_compile": "llm",
        "final_compiler_role": "wiki_manager_llm",
        "compiled_at": now_iso(),
        "raw_file": rel_raw,
        "llm_provider": provider_used or "unknown",
        "target_kind": target.kind,
    })
    normalized_fm["provenance"] = provenance
    rendered_body = _render_generated(generated) + "\n" + _manual_notes(existing_body)

    # ── Write ────────────────────────────────────────────────────────────────
    content = dump_markdown(normalized_fm, rendered_body)

    size_gate_result = enforce_compiled_size(
        target_file,
        content,
        dry_run=dry_run,
    )
    if not size_gate_result.ok:
        return {
            "raw": rel_raw,
            "target": target.target_path,
            "kind": target.kind,
            "error": f"compiled_size_gate:{size_gate_result.error}",
            "size_gate": size_gate_result.as_dict(),
        }

    if not dry_run:
        ensure_dir(target_file.parent)
        try:
            target_file.write_text(content, encoding="utf-8")
            logger.info(
                "multi_target WRITE: %s <- %s (kind=%s)",
                target.target_path,
                rel_raw,
                target.kind,
            )
        except Exception as exc:
            return {
                "raw": rel_raw,
                "target": target.target_path,
                "kind": target.kind,
                "error": f"write_failed: {type(exc).__name__}: {exc}",
            }

    return {
        "raw": rel_raw,
        "compiled": target.target_path,
        "kind": target.kind,
        "category": target.category,
        "is_new": not target_file.exists(),
        "llm_provider": provider_used,
        "size_gate": size_gate_result.as_dict(),
    }


# ── Quality Gate Scoring ─────────────────────────────────────────────────────


def _quality_score(body: str, fm: dict) -> tuple[str, float]:
    """Score content quality to determine multi-target compilation routing.

    Returns (grade, confidence_threshold):
    - "high"   → threshold=0.5 (proceed with LLM entity recognition → multi-target)
    - "medium" → threshold=0.7 (fallback to single-target compile, route to 青龙)
    - "low"    → threshold=1.0 (flash news / generic noise → return [], fallback to mechanical append)

    Scoring dimensions:
    1. Information density: numeric data (≥4 digits), stock codes, institution names
    2. Stock association: mentions tracked/portfolio entities
    3. Concept coverage: sector/concept/policy keywords
    4. Timeliness value: short (<200 chars) fragment → low
    """
    if not body:
        return "low", 1.0

    score = 0.0
    max_score = 10.0

    title = str(fm.get("title") or "").strip()
    combined = title + " " + body

    # ── Dimension 1: Information density (max 4.0) ──────────────────────
    info_score = 0.0

    # Stock code pattern: 6 digits + .SH/.SZ/.BJ
    stock_code_matches = re.findall(r"\d{6}\.(SH|SZ|BJ)", body, re.IGNORECASE)
    if stock_code_matches:
        info_score += min(len(stock_code_matches) * 1.5, 3.0)

    # Numeric data ≥ 4 digits (prices, percentages, amounts)
    big_numbers = re.findall(r"\d{4,}", body)
    if big_numbers:
        info_score += min(len(big_numbers) * 0.3, 1.5)

    # Institution / analyst references
    institution_patterns = [
        r"证券研报", r"研报", r"券商", r"研究所",
        r"分析师", r"评级", r"目标价",
        r"同比增长", r"环比增长", r"营业收入", r"净利润",
        r"亿", r"亿元", r"万", r"万元",
        r"市盈率", r"市净率", r"PE", r"PB",
        r"涨停", r"跌停", r"涨幅", r"跌幅",
    ]
    for pat in institution_patterns:
        if re.search(pat, body):
            info_score += 0.3
    info_score = min(info_score, 4.0)

    # ── Dimension 2: Stock association (max 3.0) ────────────────────────
    stock_score = 0.0

    # Check title first (higher weight — title carries strong signal)
    for entity in _TRACKED_ENTITIES:
        if entity in title:
            stock_score += 2.5
            break
    else:
        # Check body
        for entity in _TRACKED_ENTITIES:
            if entity in body:
                stock_score += 1.5
                break

    # General stock code present (even if not tracked)
    if not stock_score and stock_code_matches:
        stock_score += 0.5

    stock_score = min(stock_score, 3.0)

    # ── Dimension 3: Concept coverage (max 2.0) ─────────────────────────
    concept_score = 0.0
    seen_concepts: set[str] = set()
    for keyword in _QUALITY_CONCEPT_KEYWORDS:
        if keyword in combined and keyword not in seen_concepts:
            concept_score += 0.4
            seen_concepts.add(keyword)
    concept_score = min(concept_score, 2.0)

    # ── Dimension 4: Timeliness / density penalty (max 1.0) ──────────────
    # Penalty applies only when body is extremely short and title has no signal.
    # Short bodies with strong title signal should NOT be penalized.
    time_score = 1.0
    body_len = len(body)

    # Check if title carries signal (entity/concept mention in title)
    title_has_signal = any(e in title for e in _TRACKED_ENTITIES) or \
        any(kw in title for kw in _QUALITY_CONCEPT_KEYWORDS)

    if body_len < 50:
        # Extremely short body → penalty unless title carries signal
        time_score = 0.5 if title_has_signal else 0.0
    elif body_len < 200:
        # Short body → mild penalty
        time_score = 0.7
    elif body_len < 500:
        # Medium → minor penalty
        time_score = 0.9

    # ── Final score ──────────────────────────────────────────────────────
    score = info_score + stock_score + concept_score + time_score

    # Normalize to 0..1
    normalized = score / max_score

    # Classify
    # High: ≥0.30 (tracked entity in title, stock code with financial terms)
    # Medium: ≥0.12 (thematic content with concept keywords)
    # Low: <0.12 (fragments, pure noise)
    if normalized >= 0.30:
        grade = "high"
        threshold = 0.5
    elif normalized >= 0.12:
        grade = "medium"
        threshold = 0.7
    else:
        grade = "low"
        threshold = 1.0

    logger.debug(
        "Quality score for '%s': %.2f/%.0f (normalized=%.3f, grade=%s, threshold=%.1f) "
        "info=%.1f stock=%.1f concept=%.1f time=%.1f body_len=%d",
        title or "(untitled)", score, max_score, normalized, grade, threshold,
        info_score, stock_score, concept_score, time_score, body_len,
    )

    return grade, threshold


# ── Public API ────────────────────────────────────────────────────────────────


def resolve_multi_targets(
    raw_path: Path,
    body: str,
    fm: dict[str, Any],
    config: DomainConfig,
    compiled_root: Path,
) -> list[CompileTarget]:
    """Public entry: resolve all compile targets for a raw file.

    Includes a quality gate at the entry: low/medium grade content returns
    an empty list immediately, letting the caller fall through to the
    single-target (or mechanical append) path.

    Returns a list of CompileTarget objects. Returns empty list when:
    - Quality gate rejects (low or medium grade)
    - multi_target is not enabled (caller should check config first)
    - LLM call fails
    - No qualifying targets found
    """
    # ── Quality gate: score content before proceeding ────────────────────
    grade, _threshold = _quality_score(body, fm)
    if grade in ("low", "medium"):
        logger.debug(
            "Quality gate rejected '%s': grade=%s → returning []",
            fm.get("title", raw_path.name), grade,
        )
        return []

    return _resolve_multi_targets(raw_path, body, fm, config, compiled_root)


def compile_to_target(
    raw_path: Path,
    raw_body: str,
    target: CompileTarget,
    config: DomainConfig,
    compiled_root: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Public entry: compile a single raw file to a single target."""
    return _compile_to_target(raw_path, raw_body, target, config, compiled_root, dry_run)


# ── Idempotency ──────────────────────────────────────────────────────────────


def load_idempotency() -> dict[str, Any]:
    """Load the multi-target idempotency table.

    Structure:
    {
        "version": 1,
        "raw_to_targets": {
            "finance/raw/xxx.md": {
                "targets": ["finance/个股分析/688556.SH-高测股份", "finance/AI算力/碳化硅"],
                "compiled_at": "2026-07-07T21:00:00Z",
                "content_hash": "sha256:xxxx"
            }
        }
    }
    """
    path = _idempotency_path()
    if not path.exists():
        return {"version": 1, "raw_to_targets": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("version", 1)
            data.setdefault("raw_to_targets", {})
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {"version": 1, "raw_to_targets": {}}


def save_idempotency(idempotency: dict[str, Any]) -> None:
    """Save the multi-target idempotency table."""
    path = _idempotency_path()
    ensure_dir(path.parent)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(
            json.dumps(idempotency, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp.rename(path)  # atomic
    except OSError:
        path.write_text(
            json.dumps(idempotency, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def check_compile_idempotent(
    raw_path: Path,
    target: CompileTarget,
    idempotency: dict[str, Any],
) -> bool:
    """Check if a raw→target pair has already been compiled with the same content.

    Uses content_hash to detect content changes. Returns True if the pair
    has been compiled and the raw content has not changed.
    """
    raw_key = _wiki_relative(raw_path)
    raw_to_targets = idempotency.get("raw_to_targets", {})
    entry = raw_to_targets.get(raw_key)
    if not entry:
        return False

    targets_list = entry.get("targets", [])
    if target.target_path not in targets_list:
        return False

    # Check content unchanged
    try:
        current_hash = _content_hash(raw_path)
        recorded_hash = entry.get("content_hash", "")
        if current_hash == recorded_hash:
            return True
    except OSError:
        pass

    return False


def record_compile_idempotent(
    raw_path: Path,
    target: CompileTarget,
    idempotency: dict[str, Any],
) -> None:
    """Record that a raw→target pair has been compiled.

    Updates the in-memory idempotency dict. Caller is responsible for
    calling save_idempotency() to persist.
    """
    raw_key = _wiki_relative(raw_path)
    raw_to_targets = idempotency.setdefault("raw_to_targets", {})

    try:
        content_hash = _content_hash(raw_path)
    except OSError:
        content_hash = ""

    entry = raw_to_targets.get(raw_key)
    if entry:
        if target.target_path not in entry.get("targets", []):
            entry.setdefault("targets", []).append(target.target_path)
        entry["compiled_at"] = now_iso()
        entry["content_hash"] = content_hash
    else:
        raw_to_targets[raw_key] = {
            "targets": [target.target_path],
            "compiled_at": now_iso(),
            "content_hash": content_hash,
        }

    save_idempotency(idempotency)
