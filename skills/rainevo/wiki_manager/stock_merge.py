from __future__ import annotations

import json
import os
import re
import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, NamedTuple

from ._shared import DomainConfig, WORKSPACE_ROOT, _make_compile_marker, dump_markdown, ensure_dir, get_domain_config, get_quality_gate_mode, get_llm_route_enabled, get_llm_cleaner_enabled, load_markdown, markdown_title, normalize_frontmatter, now_iso, today_str, write_quality_gate_failure, write_pending_route
from .classification import get_classification_rules
from .llm_adapter import call_with_fallback, fallback_stats
from .normalizers import (
    _apply_subcategory,
    _assert_category_allowed,
    _build_unified_prompt,
    _coerce_str_list,
    _compiled_target_path,
    _enrich_compiled_body,
    _ensure_stock_canonical_sections,
    _finance_concept_candidate,
    _finance_frontmatter_hint,
    _infer_subcategory,
    _manual_notes,
    _normalize_generated,
    _render_generated,
    _resolve_category,
)
from .batch import _format_attempt_errors, _run_quality_gate, _stock_size_strategy, _extract_required_sections
from .llm_stages import llm_route_raw, llm_incremental_merge, route_shadow_diff, make_route_result, build_target_manifest, _compute_body_hash
from .finance_compiled_cleaner import clean_stock_compiled_body
from .renderer import _compiled_page_link, _obsidian_link_target, _wiki_relative
from .size_gate import enforce_compiled_size
from .state_index import StateIndex


DAILY_INFO_CATEGORY = "每日信息汇总"
DAILY_COMPILE_RECORD_HEADING = "## 当日编译记录"

_PYTEST_TMP_MARKERS = (
    "/private/var/folders/",
    "pytest-of-",
    "/tmp/pytest-",
)


def _is_pytest_or_tmp_path(path: Path) -> bool:
    """Check if a path is a pytest temporary path or system tmp path."""
    p = str(path.resolve())
    return any(marker in p for marker in _PYTEST_TMP_MARKERS)


def _append_finance_daily_compile_record(
    *,
    config: DomainConfig,
    target_path: Path,
    raw_sources: list[str],
    category: str,
    title: str,
) -> None:
    if config.domain != "finance" or category == DAILY_INFO_CATEGORY:
        return

    day = today_str()
    daily_path = config.compiled_dir / DAILY_INFO_CATEGORY / f"{day}.md"
    if daily_path.resolve() == target_path.resolve():
        return

    # Guard: reject pytest/tmp paths to avoid polluting production wiki
    if _is_pytest_or_tmp_path(target_path):
        return
    for src in raw_sources:
        if _is_pytest_or_tmp_path(Path(src)):
            return

    target_rel = _wiki_relative(target_path)
    marker = _make_compile_marker(target_rel, raw_sources)
    if daily_path.exists():
        text = daily_path.read_text(encoding="utf-8")
    else:
        now = now_iso()
        text = "\n".join(
            [
                "---",
                f"title: 每日信息汇总 {day}",
                "type: compiled",
                "domain: finance",
                f"category: {DAILY_INFO_CATEGORY}",
                "status: published",
                "confidence: medium",
                f"created: '{day}'",
                f"updated: '{now}'",
                "---",
                "",
                f"# 每日信息汇总 {day}",
                "",
            ]
        )

    if marker in text:
        return

    if f"\n{DAILY_COMPILE_RECORD_HEADING}\n" not in text:
        text = text.rstrip() + f"\n\n{DAILY_COMPILE_RECORD_HEADING}\n\n"
    else:
        text = text.rstrip() + "\n"

    alias = (title or target_path.stem).replace("|", "/")
    line = (
        f"- `{now_iso()}` | `{category}` | [[{target_rel}|{alias}]] "
        f"| raw: {len(raw_sources)} raw file(s)\n{marker}\n"
    )
    ensure_dir(daily_path.parent)
    daily_path.write_text(text + line, encoding="utf-8")


STOCK_MERGE_CATEGORY = "个股分析"
STOCK_MARKET_SUBDIR_BY_SUFFIX = {
    "HK": "港股",
    "US": "美股和其他",
    "BJ": "北交所",
    "TW": "台湾股",
}
STOCK_CANONICAL_REL_DIRS = (
    (STOCK_MERGE_CATEGORY,),
    (STOCK_MERGE_CATEGORY, "港股"),
    (STOCK_MERGE_CATEGORY, "北交所"),
    (STOCK_MERGE_CATEGORY, "美股和其他"),
    (STOCK_MERGE_CATEGORY, "台湾股"),
)
STOCK_CANONICAL_PAGE_KIND = "canonical_stock"
STOCK_CANONICAL_AGGREGATION_POLICY = "canonical_stock_timeline"

# Tags that are noisy/redundant for stock compiled pages and should be filtered out
_STOCK_NOISE_TAGS: set[str] = {
    "知识星球",
    "韭研公社",
    "个股分析",  # Already captured by category field
}

# Ambiguous stock name denylist: skip names that are too short or too generic
# to reliably match. Two-char or fewer names and industry-generic terms.
_STOCK_AMBIGUOUS_NAMES: set[str] = {
    # Single-char Chinese numerals
    "一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
    "百", "千", "万", "亿",
    # Two-char generic terms
    "科技", "电子", "信息", "股份", "集团", "公司", "实业", "发展",
    "中国", "上海", "北京", "深圳", "广州", "山东", "浙江", "江苏",
    "四川", "陕西", "湖南", "河南", "河北", "湖北", "安徽", "福建",
    "投资", "控股", "能源", "材料", "化工", "机械", "制造", "建设",
    "医药", "生物", "健康", "食品", "农业", "交通", "物流", "金融",
    "证券", "保险", "银行", "地产", "物业", "酒店", "旅游", "文化",
    "传媒", "游戏", "网络", "通信", "软件", "服务", "设备", "系统",
    "智能", "数字", "数据", "创新", "高新", "环保",
}


class StockNameAlias(NamedTuple):
    """A stock name/alias mapped to a canonical stock code."""
    name: str
    stock_code: str
    stock_name: str  # canonical full name
    source: str  # "frontmatter" | "title" | "filename"


# Provenance merge detail fields that are redundant for stock compiled pages
# (RAW folder is the authoritative backup)
# NOTE: raw_files and source_count are KEPT for canonical stock provenance
# as expected by quality audit.
_STOCK_PROVENANCE_MERGE_FIELDS_TO_STRIP = frozenset({
    "llm_attempts",
})

RAW_STOCK_INDEX_NAME = "wiki_raw_stock_index_finance.json"
RAW_STOCK_INDEX_VERSION = 2
STOCK_CODE_REF_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?P<code>\d{4,6})\.(?P<exchange>SZ|SH|BJ|HK|TW)|(?P<us_code>[A-Z]{1,6})\.(?P<us_exchange>US)|(?P<prefix>sz|sh|bj|hk|tw)(?P<code2>\d{4,6}))(?![A-Za-z0-9])",
    re.IGNORECASE,
)

# A-share code segment validation
_SZ_PREFIXES = ("000", "001", "002", "003", "200", "300", "301")
_SH_PREFIXES = ("600", "601", "603", "605", "688", "689")
_BJ_PREFIXES = (
    "400", "830", "831", "832", "833", "834", "835", "836", "837",
    "838", "839", "840", "841", "842", "843", "844", "845", "846",
    "847", "848", "849", "850", "851", "852", "853", "854", "855",
    "856", "857", "858", "859", "860", "861", "862", "863", "864",
    "865", "866", "867", "868", "869", "870", "920",
)

# Ambiguous stock names that should not be used for name-only matching
_AMBIGUOUS_STOCK_NAMES = frozenset({"机器人", "中国卫星", "卫星", "软件", "科技", "电子", "信息", "能源"})


def _stock_concept_note(item: dict[str, Any], *, code: str, name: str) -> str:
    raw_ref = _wiki_relative(item["raw_path"])
    title = str(item.get("title") or item["raw_path"].stem).strip()
    body = str(item.get("body") or "").strip()
    preview = " ".join(body.split())[:360] if body else "素材正文为空。"
    return (
        f"### {today_str()} - {code}-{name}：{title}\n\n"
        f"- 相关个股：{code}-{name}\n"
        f"- 来源：{raw_ref}\n"
        f"- 概念线索：{preview}\n"
    )




def _append_stock_concept_targets(
    concept_targets: list[dict[str, str]],
    loaded_items: list[dict[str, Any]],
    *,
    target_root: Path,
    config: DomainConfig,
    code: str,
    name: str,
    dry_run: bool,
) -> list[Path]:
    if config.domain != "finance" or not concept_targets:
        return []
    items_by_raw = {str(item.get("raw_path")): item for item in loaded_items}
    updated: list[Path] = []
    for target in concept_targets:
        raw_ref = target.get("raw", "")
        item = items_by_raw.get(raw_ref)
        if not item:
            continue
        category = target.get("category", "")
        subcategory = target.get("subcategory", "")
        if not category or not subcategory:
            continue
        # ALLOW-LIST 闸门 (2026-06-29): 此前 concept 落盘直接 target_root/category 拼接
        # + mkdir, 绕过 _compiled_target_path 的 allow-list 校验。一旦上游 (yaml 漂移 /
        # LLM route) 产生非法 category, 会直接在 macwiki 建野目录。统一走闸门拒绝。
        _assert_category_allowed(config.domain, category)
        concept_path = target_root / category / f"{subcategory}.md"
        note = _stock_concept_note(item, code=code, name=name)
        if not dry_run:
            # Use batch's skeleton creation for the initial page (type: concept)
            from .batch import _ensure_concept_skeleton_page
            _ensure_concept_skeleton_page(
                target_path=concept_path,
                category=category,
                concept_name=subcategory,
                domain=config.domain,
                dry_run=dry_run,
            )
            # Read existing page (may have been skeleton or pre-existing)
            existing = concept_path.read_text(encoding="utf-8") if concept_path.exists() else ""
            if "## 个股关联编译记录" not in existing:
                existing = existing.rstrip() + "\n\n## 个股关联编译记录\n"
            if note not in existing:
                existing = existing.rstrip() + "\n\n" + note
                concept_path.write_text(existing.rstrip() + "\n", encoding="utf-8")
        updated.append(target)
    return updated


def _filter_stock_source_summary_body(
    body: str,
    frontmatter: dict[str, Any],
    *,
    stock_code: str,
    stock_name: str,
) -> str:
    """Keep source-summary table rows scoped to the canonical stock owner."""
    if str(frontmatter.get("type") or "").strip() != "source-summary":
        return body
    code_digits = stock_code.split(".", 1)[0]
    tokens = {stock_code, code_digits, stock_name}
    related = {
        _normalize_stock_ref(item) or str(item or "").strip()
        for item in _coerce_str_list(frontmatter.get("related_stocks"))
    }
    if related and stock_code not in related and code_digits not in related:
        return body

    kept_lines: list[str] = []
    removed = 0
    for line in body.splitlines():
        stripped = line.strip()
        keep_structural = (
            not stripped
            or stripped.startswith("#")
            or "原始内容" in stripped
            or stripped.startswith("成交日期 |")
            or set(stripped) <= {"-", "|", " "}
        )
        if keep_structural or any(token and token in line for token in tokens):
            kept_lines.append(line)
        elif "|" in line:
            removed += 1
        else:
            kept_lines.append(line)
    if not removed:
        return body
    note = (
        f"\n\n> [!note] canonical_stock 编译已过滤同一 source-summary 表中"
        f"非 {stock_code}-{stock_name} 的明细行。"
    )
    return "\n".join(kept_lines).rstrip() + note + "\n"


def _frontmatter_source_refs(frontmatter: dict[str, Any]) -> set[str]:
    refs = set(_coerce_str_list(frontmatter.get("sources")))
    refs.update(_coerce_str_list(frontmatter.get("raw_files")))
    provenance = frontmatter.get("provenance")
    if isinstance(provenance, dict):
        refs.update(_coerce_str_list(provenance.get("raw_files")))
        raw_file = provenance.get("raw_file")
        if isinstance(raw_file, str):
            refs.update(item for item in raw_file.split(";") if item)
    return refs
STOCK_FILENAME_RE = re.compile(
    r"^(?:(?P<code>\d{4,6})\.(?P<exchange>SZ|SH|BJ|HK|TW)|(?P<us_code>[A-Z]{1,6})\.(?P<us_exchange>US)|(?P<prefix>sz|sh|bj|hk|tw)(?P<code2>\d{4,6}))-(?P<name>.+?)(?:\.from_sources)?$",
    re.IGNORECASE,
)
BARE_US_STOCK_FILENAME_RE = re.compile(
    r"^(?P<ticker>[A-Z]{1,6})-(?P<name>.+?)(?:\.from_sources)?$",
    re.IGNORECASE,
)


def _raw_state_key(raw_path: Path) -> str:
    from .compiler import _raw_state_key as raw_state_key

    return raw_state_key(raw_path)


def _validate_stock_code(code: str) -> str | None:
    """Validate and correct exchange suffix for a normalized stock code.

    Only corrects codes where the exchange is unambiguously known and
    commonly misassigned (currently: 920xxx → .BJ). For all other codes
    with explicit exchanges, preserves them as-is for backward compatibility.
    Returns None only for clearly invalid patterns (non-matching format).
    """
    m = re.match(r"^(\d{4,6})\.(SZ|SH|BJ|HK|TW)$", code, re.IGNORECASE)
    if not m:
        # Could be US stock like AAPL.US — accept as-is
        if re.match(r"^[A-Z]{1,6}\.US$", code, re.IGNORECASE):
            return code
        return None
    digits, exchange = m.groups()
    exchange = exchange.upper()
    if exchange == "HK" and len(digits) == 5:
        return f"{digits}.HK"
    if exchange == "TW" and len(digits) == 4:
        return f"{digits}.TW"
    if len(digits) != 6:
        return None
    # Correct known misassignments only:
    # 920xxx is always BSE
    if exchange in {"SZ", "SH", "BJ"} and digits.startswith("920"):
        return f"{digits}.BJ"
    # Preserve explicit exchange for all other codes
    return code


def _stock_market_subdir(stock_code: str) -> str:
    suffix = str(stock_code or "").rsplit(".", 1)[-1].upper()
    return STOCK_MARKET_SUBDIR_BY_SUFFIX.get(suffix, "")


def _stock_compiled_dir(target_root: Path, stock_code: str) -> Path:
    stock_dir = target_root / STOCK_MERGE_CATEGORY
    market_subdir = _stock_market_subdir(stock_code)
    return stock_dir / market_subdir if market_subdir else stock_dir


def _normalize_stock_ref(value: Any) -> str | None:
    match = STOCK_CODE_REF_RE.search(str(value or ""))
    if not match:
        return None
    code = match.group("code") or match.group("code2") or match.group("us_code")
    exchange = match.group("exchange") or match.group("prefix") or match.group("us_exchange")
    if not code or not exchange:
        return None
    normalized = f"{code}.{exchange.upper()}"
    # Validate A-share codes (6 digits)
    if len(code) == 6 and code.isdigit():
        validated = _validate_stock_code(normalized)
        if validated is None:
            return None  # Reject unknown code segments
        return validated
    return normalized


def _stock_identity_from_compiled(path: Path, frontmatter: dict[str, Any]) -> tuple[str, str] | None:
    stock_code = _normalize_stock_ref(frontmatter.get("stock_code"))
    stock_name = str(frontmatter.get("stock_name") or "").strip()
    match = STOCK_FILENAME_RE.match(path.stem)
    if match:
        if match.group("code") and match.group("exchange"):
            code = f"{match.group('code')}.{match.group('exchange').upper()}"
        elif match.group("us_code") and match.group("us_exchange"):
            code = f"{match.group('us_code').upper()}.{match.group('us_exchange').upper()}"
        else:
            code = f"{match.group('code2')}.{match.group('prefix').upper()}"
        # Validate filename-extracted code — reject bogus codes like 700668.SH
        validated_code = _validate_stock_code(code)
        if validated_code is None:
            return None
        code = validated_code
        name = match.group("name").strip().strip(".-_")
        return stock_code or code, stock_name or name
    if stock_code:
        return stock_code, stock_name or path.stem
    return None


def _stock_compiled_path(target_root: Path, stock_ref: str) -> Path | None:
    normalized = _normalize_stock_ref(stock_ref)
    if not normalized:
        return None
    canonical = _canonical_stock_by_code(target_root, normalized)
    if canonical is not None:
        return canonical[2]
    stock_dir = _stock_compiled_dir(target_root, normalized)
    if not stock_dir.exists():
        return None
    exact_matches = sorted(stock_dir.glob(f"{normalized}-*.md"))
    if exact_matches:
        return exact_matches[0]
    for path in sorted(stock_dir.glob("*.md")):
        if path.name != "index.md" and _normalize_stock_ref(path.stem) == normalized:
            return path
    return None


def _related_sector_pages(target_root: Path, stock_code: str, current_path: Path) -> list[Path]:
    normalized = _normalize_stock_ref(stock_code)
    if not normalized or not target_root.exists():
        return []
    matches: list[Path] = []
    for path in sorted(target_root.rglob("*.md")):
        if path == current_path or path.name == "index.md" or STOCK_MERGE_CATEGORY in path.parts:
            continue
        try:
            fm, _ = load_markdown(path)
        except Exception:
            continue
        related = {_normalize_stock_ref(item) for item in _coerce_str_list(fm.get("related_stocks"))}
        if normalized in related:
            # Fix 3: only trust sector links written by wiki_manager itself
            prov = fm.get("provenance", {})
            if isinstance(prov, dict):
                workflow = prov.get("workflow", "")
                final_compile = prov.get("final_compile", "")
            else:
                workflow = ""
                final_compile = ""
            generated_by = fm.get("generated_by", "")
            if not (
                "compile_stock_merge" in workflow
                or "wiki_manager" in generated_by
                or final_compile == "llm"
            ):
                continue
            matches.append(path)
    return matches[:12]


def _build_cross_link_lines(
    *,
    target_root: Path,
    target_path: Path,
    category: str,
    frontmatter: dict[str, Any],
    stock_code: str | None = None,
) -> list[str]:
    lines: list[str] = []
    seen_targets: set[str] = set()

    def add(label: str, path: Path) -> None:
        if not path.exists() or path == target_path:
            return
        target = _obsidian_link_target(_wiki_relative(path))
        if not target or target in seen_targets:
            return
        seen_targets.add(target)
        lines.append(f"- {label}: {_compiled_page_link(path)}")

    add("领域索引", target_root / "index.md")
    category_dirs = [category]
    if category:
        aliases = get_classification_rules().finance_category_aliases()
        category_dirs.extend(alias for alias, canonical in aliases.items() if canonical == category and alias not in category_dirs)
    for category_dir in category_dirs:
        category_readme = target_root / category_dir / "README.md"
        category_index = category_readme if category_readme.exists() else target_root / category_dir / "index.md"
        before_count = len(lines)
        add("分类索引", category_index)
        if len(lines) > before_count:
            break

    for stock_ref in _coerce_str_list(frontmatter.get("related_stocks"))[:30]:
        stock_page = _stock_compiled_path(target_root, stock_ref)
        if stock_page:
            add("关联个股", stock_page)

    if stock_code:
        for sector_page in _related_sector_pages(target_root, stock_code, target_path):
            add("所属板块", sector_page)

    return lines


def _stock_identity_from_raw_path(raw_path: Path) -> tuple[str, str] | None:
    match = STOCK_FILENAME_RE.match(raw_path.stem)
    if match:
        if match.group("code") and match.group("exchange"):
            code = f"{match.group('code')}.{match.group('exchange').upper()}"
        elif match.group("us_code") and match.group("us_exchange"):
            code = f"{match.group('us_code').upper()}.{match.group('us_exchange').upper()}"
        else:
            code = f"{match.group('code2')}.{match.group('prefix').upper()}"
        name = match.group("name").strip().strip(".-_")
    else:
        stem = raw_path.stem
        # Guard: filenames starting with "note-" (e.g. "note-个股-捷佳伟创...")
        # must not be misidentified as bare US tickers (NOTE.US).
        if stem.lower().startswith("note-"):
            return None
        bare_match = BARE_US_STOCK_FILENAME_RE.match(stem)
        if not bare_match or STOCK_MERGE_CATEGORY not in raw_path.parts:
            return None
        name = bare_match.group("name").strip().strip(".-_")
        if not name or name[:1].isdigit():
            return None
        code = f"{bare_match.group('ticker').upper()}.US"
    if not name:
        return None
    # Validate extracted code — reject bogus codes like 700668.SH
    validated = _validate_stock_code(code)
    if validated is None:
        return None
    return validated, name


def _canonical_stock_page_identity(path: Path, frontmatter: dict[str, Any]) -> tuple[str, str] | None:
    provenance = frontmatter.get("provenance")
    workflow = str(provenance.get("workflow") if isinstance(provenance, dict) else "").strip()
    page_kind = str(frontmatter.get("page_kind") or "").strip()
    if page_kind != STOCK_CANONICAL_PAGE_KIND and workflow != "wiki_manager.compile_stock_merge":
        return None
    return _stock_identity_from_compiled(path, frontmatter)


@lru_cache(maxsize=16)
def _canonical_stock_pages(target_root_text: str) -> tuple[tuple[str, str, str], ...]:
    target_root = Path(target_root_text)
    if not target_root.exists():
        return ()
    pages: list[tuple[str, str, str]] = []
    for rel_dir in STOCK_CANONICAL_REL_DIRS:
        stock_root = target_root.joinpath(*rel_dir)
        if not stock_root.exists():
            continue
        for path in sorted(stock_root.rglob("*.md")):
            if not path.is_file() or path.name == "index.md":
                continue
            try:
                frontmatter, _body = load_markdown(path)
            except Exception:
                continue
            identity = _canonical_stock_page_identity(path, frontmatter)
            if identity is None:
                continue
            code, name = identity
            pages.append((code, name, path.as_posix()))
    return tuple(pages)


def _is_ambiguous_name(name: str) -> bool:
    """Check if a name is too short or too generic to be useful for matching."""
    stripped = name.strip()
    if len(stripped) <= 2:
        return True
    if stripped in _STOCK_AMBIGUOUS_NAMES:
        return True
    return False


@lru_cache(maxsize=8)
def _canonical_stock_name_index(target_root: Path) -> dict[str, list[StockNameAlias]]:
    """Build name/alias -> stock_code mapping from compiled stock pages.

    Two-pass approach:
    1. _canonical_stock_pages() — pages with page_kind=canonical_stock or
       compile_stock_merge workflow (canonical, high confidence).
    2. Filename pattern scan — all files matching NNNNNN.XX-名称.md in the
       stock category dir, covering legacy pages without canonical metadata.

    Returns a dict mapping each name/alias to a list of StockNameAlias entries.
    A name can map to multiple stocks if there are collisions (caller should skip).
    Skips ambiguous names (<=2 chars or in denylist).
    """
    index: dict[str, list[StockNameAlias]] = {}
    seen_codes: set[str] = set()

    # Pass 1: canonical registry (page_kind=canonical_stock or stock_merge workflow)
    canonical = _canonical_stock_pages(target_root.as_posix())
    for code, name, path_str in canonical:
        seen_codes.add(code)
        if not name or _is_ambiguous_name(name):
            continue
        index.setdefault(name, []).append(
            StockNameAlias(name=name, stock_code=code,
                           stock_name=name, source="canonical_registry")
        )
        # Also read frontmatter for explicit aliases
        try:
            fm, _ = load_markdown(Path(path_str))
        except Exception:
            continue
        aliases = fm.get("aliases", [])
        if isinstance(aliases, str):
            aliases = [a.strip() for a in aliases.split(",") if a.strip()]
        if not isinstance(aliases, list):
            aliases = []
        for alias in aliases:
            alias = alias.strip()
            if alias and not _is_ambiguous_name(alias):
                index.setdefault(alias, []).append(
                    StockNameAlias(name=alias, stock_code=code,
                                   stock_name=name, source="frontmatter")
                )

    # Pass 2: filename pattern scan for legacy pages (no page_kind/workflow)
    compiled_root = target_root / STOCK_MERGE_CATEGORY
    if compiled_root.exists():
        for p in compiled_root.glob("*.md"):
            match = STOCK_FILENAME_RE.match(p.stem)
            if not match:
                continue
            # Reconstruct code
            if match.group("code") and match.group("exchange"):
                code = f'{match.group("code")}.{match.group("exchange").upper()}'
            elif match.group("us_code") and match.group("us_exchange"):
                code = f'{match.group("us_code").upper()}.{match.group("us_exchange").upper()}'
            else:
                code = f'{match.group("code2")}.{match.group("prefix").upper()}'
            validated = _validate_stock_code(code)
            if validated is None:
                continue
            code = validated
            if code in seen_codes:
                continue  # Already covered by pass 1
            name = match.group("name").strip().strip(".-_")
            if not name or _is_ambiguous_name(name):
                continue
            index.setdefault(name, []).append(
                StockNameAlias(name=name, stock_code=code,
                               stock_name=name, source="filename_pattern")
            )

    return index


def _canonical_stock_by_code(target_root: Path, stock_code: str) -> tuple[str, str, Path] | None:
    normalized = _normalize_stock_ref(stock_code)
    if not normalized:
        return None
    for code, name, path_text in _canonical_stock_pages(target_root.as_posix()):
        if code == normalized:
            return code, name, Path(path_text)
    return None


def _stock_codes_in_text(text: str) -> list[str]:
    codes: list[str] = []
    for match in STOCK_CODE_REF_RE.finditer(text or ""):
        code = match.group("code") or match.group("code2")
        exchange = match.group("exchange") or match.group("prefix")
        if not code or not exchange:
            continue
        normalized = f"{code}.{exchange.upper()}"
        # Validate A-share codes
        if len(code) == 6 and code.isdigit():
            validated = _validate_stock_code(normalized)
            if validated is None:
                continue  # Skip unknown code segments
            normalized = validated
        if normalized not in codes:
            codes.append(normalized)
    return codes


def _frontmatter_stock_identity(frontmatter: dict[str, Any], target_root: Path | None = None) -> tuple[str, str] | None:
    for key in ("stock_code", "security_code", "ticker", "code"):
        stock_code = _normalize_stock_ref(frontmatter.get(key))
        if not stock_code:
            continue
        canonical = _canonical_stock_by_code(target_root, stock_code) if target_root is not None else None
        stock_name = str(
            frontmatter.get("stock_name")
            or frontmatter.get("security_name")
            or frontmatter.get("name")
            or ""
        ).strip()
        source_type = str(frontmatter.get("type") or frontmatter.get("source_type") or "").strip().lower()
        # Title-like name filtering: only for source-type docs where names
        # are commonly misextracted from news titles
        _TITLE_MARKERS = ("报告", "专题", "pdf", "行业", "：", ":", "丨", "—", "！", "？", "、", "。")
        is_title_name = len(stock_name) > 24 or any(token in stock_name for token in _TITLE_MARKERS)
        if is_title_name:
            if canonical is not None:
                # Use canonical name instead of title
                return canonical[0], canonical[1]
            if source_type == "source":
                # Source docs with title-like names and no canonical → skip
                continue
            # Non-source docs: try to extract usable name (prefix before colon)
            clean_name = stock_name.split("：")[0].split(":")[0].strip()
            if clean_name and len(clean_name) <= 20:
                return stock_code, clean_name
            return stock_code, stock_code
        if canonical is not None:
            return canonical[0], stock_name or canonical[1]
        return stock_code, stock_name or stock_code
    return None


def _stock_identities_from_raw_content(
    raw_path: Path,
    target_root: Path,
    *,
    frontmatter: Optional[dict] = None,
    title: Optional[str] = None,
    body: Optional[str] = None,
) -> list[dict]:
    """Identify ALL stock targets for a raw file. Returns a list of identity dicts:

    [{"stock_code": "002600.SZ", "match_method": "stock_code_pattern",
      "match_scope": "filename"}, ...]

    Match levels (P0 > P1 > P2):
    - P0: explicit stock code in filename/frontmatter
    - P1: stock name/alias in filename, title, fm.title, source_title
    - P2: stock name/alias in body (context-dependent, for note wiki + stock subcategory)
    """
    if frontmatter is None:
        frontmatter, body = load_markdown(raw_path)
        title = markdown_title(frontmatter, body, raw_path.name)

    if title is None:
        title = markdown_title(frontmatter, body, raw_path.name)
    if body is None:
        _, body = load_markdown(raw_path)

    found: set[str] = set()  # stock_codes already found
    identities: list[dict] = []

    # P0: explicit stock code (from frontmatter or filename pattern)
    explicit_identity = _frontmatter_stock_identity(frontmatter, target_root)
    if explicit_identity:
        code = explicit_identity[0]
        identities.append({
            "stock_code": code,
            "match_method": "stock_code_pattern",
            "match_scope": "filename" if STOCK_CODE_REF_RE.search(raw_path.name) else "frontmatter",
        })
        found.add(code)
    else:
        # Also check for stock codes in filename/title text
        strong_text = " ".join(str(x or "") for x in [raw_path.stem, title, frontmatter.get("title"), frontmatter.get("source_title")])
        strong_codes = _stock_codes_in_text(strong_text)
        if len(strong_codes) >= 1:
            for code in strong_codes:
                if code not in found:
                    identities.append({
                        "stock_code": code,
                        "match_method": "stock_code_pattern",
                        "match_scope": "filename",
                    })
                    found.add(code)

    # Build name index for name-based matching
    name_index = _canonical_stock_name_index(target_root)
    if not name_index:
        return identities

    # Only keep unambiguous names (mapping to exactly one stock)
    unique_name_index: dict[str, StockNameAlias] = {}
    for stock_name, aliases in name_index.items():
        if len(aliases) == 1:
            unique_name_index[stock_name] = aliases[0]

    # P1: filename / title / fm fields matching stock name
    fm_hint = _finance_frontmatter_hint(frontmatter) if frontmatter else ""
    fm_title = str((frontmatter or {}).get("title", "") or "")
    fm_source_title = str((frontmatter or {}).get("source_title", "") or "")
    name_text = raw_path.name + " " + (title or "") + " " + fm_title + " " + fm_source_title + " " + fm_hint
    # Normalize: remove common non-alpha chars for matching
    name_text_clean = re.sub(r'[^a-zA-Z\u4e00-\u9fff0-9]', ' ', name_text)

    for stock_name, alias_entry in unique_name_index.items():
        if alias_entry.stock_code in found:
            continue
        if stock_name in name_text_clean:
            identities.append({
                "stock_code": alias_entry.stock_code,
                "stock_name": alias_entry.stock_name,
                "match_method": "stock_name_match",
                "match_scope": "filename" if stock_name in raw_path.name else "title",
            })
            found.add(alias_entry.stock_code)

    # P2: body matching — only for raw files without a stronger primary owner.
    # If filename/frontmatter/title already identify a stock, body mentions are
    # cross-reference context, not ownership of the raw for another stock page.
    if found:
        return identities

    # P2: body matching — only for note wiki or stock subcategory with context words
    in_stock_subcategory = STOCK_MERGE_CATEGORY in raw_path.parts
    in_note_wiki = "note" in str(raw_path).lower()

    if (in_stock_subcategory or in_note_wiki) and body:
        body_text = body[:8000]  # Limit body scan to avoid long-text perf issues
        # Context keywords that increase confidence of body-level matching
        context_keywords = ["股价", "市值", "财报", "季报", "年报", "业绩", "涨停", "跌停",
                           "股东", "分红", "回购", "融资", "融券", "建仓", "加仓", "减仓",
                           "买入", "卖出", "持仓", "仓位", "目标价", "预期", "预测",
                           "机构", "券商", "研报", "评级", "上调", "下调",
                           "板块", "概念", "行业", "龙头", "二线", "题材",
                           "公告", "互动", "调研", "交流", "纪要",
                           "订单", "营收", "利润", "净利", "产能",
                           "量产", "放量", "利好", "利空", "风险", "机会"]

        for stock_name, alias_entry in unique_name_index.items():
            if alias_entry.stock_code in found:
                continue
            if stock_name in body_text:
                # For note wiki or stock subcategory, body mention is sufficient
                if in_stock_subcategory or in_note_wiki:
                    identities.append({
                        "stock_code": alias_entry.stock_code,
                        "stock_name": alias_entry.stock_name,
                        "match_method": "body_name_match",
                        "match_scope": "body",
                    })
                    found.add(alias_entry.stock_code)
                else:
                    # Require at least one context keyword in body
                    has_context = any(kw in body_text for kw in context_keywords)
                    if has_context:
                        identities.append({
                            "stock_code": alias_entry.stock_code,
                            "stock_name": alias_entry.stock_name,
                            "match_method": "body_name_match_with_context",
                            "match_scope": "body",
                        })
                        found.add(alias_entry.stock_code)

    return identities


def _stock_identity_from_raw_content(
    raw_path: Path,
    target_root: Path | None = None,
    *,
    frontmatter: dict[str, Any] | None = None,
    title: str | None = None,
    body: str | None = None,
) -> tuple[str, str] | None:
    """Infer canonical stock identity from raw metadata/content conservatively."""
    identity = _stock_identity_from_raw_path(raw_path)
    if identity is not None:
        return identity

    fm = frontmatter
    raw_body = body
    raw_title = title
    if fm is None or raw_body is None or raw_title is None:
        try:
            fm, raw_body = load_markdown(raw_path)
            raw_title = markdown_title(fm, raw_body, raw_path.stem)
        except Exception:
            return None

    explicit_identity = _frontmatter_stock_identity(fm, target_root)
    if explicit_identity is not None:
        return explicit_identity

    if target_root is None:
        return None

    strong_text = " ".join(
        str(item or "")
        for item in (
            raw_path.stem,
            raw_title,
            fm.get("title"),
            fm.get("source_title"),
        )
    )
    strong_codes = _stock_codes_in_text(strong_text)
    if len(strong_codes) == 1:
        code = strong_codes[0]
        code_prefix = code.split(".")[0]
        canonical = _canonical_stock_by_code(target_root, code)
        if canonical is not None:
            return canonical[0], canonical[1]
        # Fallback: try to extract company name from frontmatter fields
        # (stock_name, security_name, title pattern "公司名 (CODE)")
        name = str(fm.get("stock_name") or fm.get("security_name") or "").strip()
        if not name:
            # Try to extract from title like "华洋赛车 (920058.BJ)"
            title_text = str(fm.get("title") or raw_title or "")
            title_match = re.search(rf"^(.+?)\s*\(\s*{re.escape(code_prefix)}\b", title_text)
            if title_match:
                name = title_match.group(1).strip()
        if not name:
            # Try to extract from the body's first heading line
            body_line = (raw_body or "").split("\n")[0] if raw_body else ""
            body_match = re.search(rf"^#\s*(.+?)\s*[\(（]\s*{re.escape(code_prefix)}\b", body_line)
            if body_match:
                name = body_match.group(1).strip()
        if not name:
            # Still no name — safe fallback to avoid code-code duplication
            return code, f"stock_{code.replace('.', '_')}"
        return code, name

    strong_name_matches: list[tuple[str, str]] = []
    seen_name_matches: set[tuple[str, str]] = set()
    for code, name, _path_text in _canonical_stock_pages(target_root.as_posix()):
        if len(name) < 2:
            continue
        # Skip ambiguous stock names that commonly appear in non-stock contexts
        if name in _AMBIGUOUS_STOCK_NAMES:
            continue
        match = (code, name)
        if name in strong_text and match not in seen_name_matches:
            seen_name_matches.add(match)
            strong_name_matches.append(match)
    if len(strong_name_matches) == 1:
        code, name = strong_name_matches[0]
        return code, name
    return None


def _stock_group_key(raw_path: Path, target_root: Path | None = None) -> str | None:
    """Return the first (highest-priority) stock code for a raw file.
    Backward compat wrapper — callers wanting all targets should use _stock_identities_from_raw_content."""
    identities = _stock_identities_from_raw_content(raw_path, target_root) if target_root else []
    if identities:
        return identities[0].get("stock_code")
    # Fallback to old single-target for cases without target_root
    identity = _stock_identity_from_raw_content(raw_path, target_root)
    return identity[0] if identity else None


def _raw_stock_index_path() -> Path:
    return WORKSPACE_ROOT / "state" / RAW_STOCK_INDEX_NAME


def _raw_stock_cache_key(raw_path: Path) -> str:
    try:
        return raw_path.resolve().relative_to(WORKSPACE_ROOT).as_posix()
    except ValueError:
        return raw_path.resolve().as_posix()


def _raw_stock_signature(raw_path: Path, target_root: Path | None, canonical_count: int) -> str:
    stat = raw_path.stat()
    target = target_root.resolve().as_posix() if target_root is not None else ""
    return f"{stat.st_mtime_ns}:{stat.st_size}:{target}:{canonical_count}"


def _load_raw_stock_index() -> dict[str, Any]:
    path = _raw_stock_index_path()
    if not path.exists():
        return {"version": RAW_STOCK_INDEX_VERSION, "files": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"version": RAW_STOCK_INDEX_VERSION, "files": {}}
    if not isinstance(payload, dict):
        return {"version": RAW_STOCK_INDEX_VERSION, "files": {}}
    if payload.get("version") != RAW_STOCK_INDEX_VERSION:
        return {"version": RAW_STOCK_INDEX_VERSION, "files": {}}
    files = payload.get("files")
    if not isinstance(files, dict):
        payload["files"] = {}
    payload["version"] = RAW_STOCK_INDEX_VERSION
    return payload


def _save_raw_stock_index(index: dict[str, Any]) -> None:
    path = _raw_stock_index_path()
    ensure_dir(path.parent)
    # Use PID in tmp name to avoid race between concurrent compile processes
    # that all write to the same domain's stock index.
    tmp = path.with_suffix(f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        os.replace(tmp, path)
    except FileNotFoundError:
        # Another process may have already replaced this tmp; that's fine
        # as long as the final .json exists (written by the winner).
        if not path.exists():
            raise


def _stock_merged_compiled_path(raw_path: Path, target_root: Path) -> Path | None:
    identity = _stock_identity_from_raw_content(raw_path, target_root)
    if not identity:
        return None
    code, name = identity
    canonical = _canonical_stock_by_code(target_root, code)
    if canonical is not None:
        return canonical[2]
    return _stock_compiled_dir(target_root, code) / f"{code}-{name}.md"


def _path_is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _candidate_compiled_paths(
    raw_path: Path,
    target_root: Path,
    state_index: StateIndex | None = None,
    *,
    domain: str | None = None,
    source_root: Path | None = None,
    category: str | None = None,
) -> list[Path]:
    stock_path = _stock_merged_compiled_path(raw_path, target_root)
    candidates = [stock_path] if stock_path is not None else [target_root / raw_path.name]
    if stock_path is None and domain == "finance":
        concept_path = _finance_concept_compiled_path(raw_path, target_root, source_root, category)
        if concept_path is not None and concept_path not in candidates:
            candidates.append(concept_path)
    if state_index is not None:
        for raw_key in (_raw_state_key(raw_path), raw_path.name, raw_path.stem):
            for path_text in state_index.get_compiled_for_raw(raw_key):
                candidate = state_index.resolve_path(path_text)
                if _path_is_relative_to(candidate, target_root) and candidate not in candidates:
                    candidates.append(candidate)
    return candidates


def _finance_concept_compiled_path(
    raw_path: Path,
    target_root: Path,
    source_root: Path | None,
    category: str | None,
) -> Path | None:
    try:
        fm, body = load_markdown(raw_path)
    except Exception:
        return None
    config = get_domain_config("finance")
    raw_root = source_root or config.raw_dir
    sibling_raw = target_root.parent / "raw"
    if source_root is None and sibling_raw.exists() and _path_is_relative_to(raw_path, sibling_raw):
        raw_root = sibling_raw
    title = markdown_title(fm, body, raw_path.stem)
    resolved_category = _resolve_category(config, raw_path, raw_root, title, fm, body, category)
    subcategory = _infer_subcategory(raw_path, resolved_category, title, body)
    return _compiled_target_path(target_root, "finance", resolved_category, raw_path, subcategory)


def _stock_raw_groups(
    raw_files: list[Path],
    target_root: Path | None = None,
    *,
    autosave_index: bool = True,
) -> dict[str, list[Path]]:
    """Group raw files by stock code. Supports multi-target (one raw → multiple codes).

    Returns dict[stock_code, list[Path]] for backward compat.
    Cache schema: stock_targets [{stock_code, match_method, match_scope}] + registry_digest.
    """
    groups: dict[str, list[Path]] = {}
    index = _load_raw_stock_index()
    files_index = index.setdefault("files", {})
    if not isinstance(files_index, dict):
        files_index = {}
        index["files"] = files_index
    canonical_count = len(_canonical_stock_pages(target_root.as_posix())) if target_root is not None else 0

    # Compute canonical registry digest — changes when stock names/aliases change
    name_index = _canonical_stock_name_index(target_root) if target_root is not None else {}
    registry_digest = hashlib.md5(
        json.dumps(
            {k: [(a.stock_code, a.stock_name, a.source) for a in v]
             for k, v in sorted(name_index.items())},
            sort_keys=True, ensure_ascii=False,
        ).encode(),
    ).hexdigest()[:12]

    changed = False
    for raw_path in raw_files:
        cache_key = _raw_stock_cache_key(raw_path)
        signature = _raw_stock_signature(raw_path, target_root, canonical_count)
        entry = files_index.get(cache_key)

        stock_targets = None
        if isinstance(entry, dict) and entry.get("signature") == signature:
            # New schema: stock_targets list
            if "stock_targets" in entry:
                cached_targets = entry.get("stock_targets", [])
                if isinstance(cached_targets, list) and entry.get("registry_digest") == registry_digest:
                    stock_targets = cached_targets
                else:
                    # registry_digest changed (aliases updated) — need re-scan
                    stock_targets = None
            else:
                # Legacy schema backward compat: read stock_code/stock_name
                cached_code = str(entry.get("stock_code") or "").strip()
                cached_name = str(entry.get("stock_name") or "").strip()
                if cached_code:
                    stock_targets = [{
                        "stock_code": cached_code,
                        "match_method": "stock_code_pattern",
                        "match_scope": "cached",
                    }]

        if stock_targets is None:
            # Compute targets from content
            identities = _stock_identities_from_raw_content(raw_path, target_root) if target_root else []
            stock_targets = [
                {
                    "stock_code": ident.get("stock_code", ""),
                    "match_method": ident.get("match_method", "unknown"),
                    "match_scope": ident.get("match_scope", "unknown"),
                }
                for ident in identities
                if ident.get("stock_code")
            ]
            files_index[cache_key] = {
                "signature": signature,
                "stock_targets": stock_targets,
                "registry_digest": registry_digest,
            }
            changed = True

        for target in stock_targets:
            code = target.get("stock_code")
            if code:
                groups.setdefault(code, []).append(raw_path)

    if changed and autosave_index:
        _save_raw_stock_index(index)
    return {code: sorted(paths) for code, paths in groups.items()}


def _stock_group_keys(target_root: Path) -> list[str]:
    """Get list of stock codes that have compiled pages (group keys)."""
    canonical = _canonical_stock_pages(target_root.as_posix())
    return [code for code, _name, _path in canonical]


def _group_compile_inputs(
    raw_files: list[Path],
    all_raw_files: list[Path],
    config: DomainConfig,
    target_root: Path | None = None,
    *,
    autosave_index: bool = True,
) -> tuple[list[list[Path]], list[Path]]:
    if config.domain != "finance":
        return [], raw_files

    stock_index = _stock_raw_groups(all_raw_files, target_root, autosave_index=autosave_index)
    stock_groups: list[list[Path]] = []
    non_stock_files: list[Path] = []
    seen_codes: set[str] = set()

    for raw_path in raw_files:
        code = _stock_group_key(raw_path, target_root)
        if not code:
            non_stock_files.append(raw_path)
            continue
        if code in seen_codes:
            continue
        seen_codes.add(code)
        stock_groups.append(stock_index.get(code) or [raw_path])

    # Also pick up multi-target stocks: a raw may belong to codes not represented
    # in the primary pass above. For each code in stock_index not yet seen, include it.
    for code, paths in stock_index.items():
        if code not in seen_codes and paths:
            seen_codes.add(code)
            stock_groups.append(paths)

    return stock_groups, non_stock_files


def _process_stock_raw_group(
    raw_paths: list[Path],
    config,
    source_root,
    target_root,
    category,
    compile_state,
    state_lock,
    dry_run,
    inter_file_delay: float = 0,
    system_context: str = "",
    *,
    content_hash: Callable[[Path], str],
    record_compiled_state: Callable[..., None],
    process_raw_file: Callable[..., Any],
    wait_inter_file: Callable[[float], None],
):
    """Merge all raw files for one stock code into a single compiled page."""
    import sys

    raw_paths = [path for path in sorted(raw_paths) if path.name != "index.md" and path.exists()]
    if not raw_paths:
        return None

    primary_identity = _stock_identity_from_raw_content(raw_paths[0], target_root)
    if not primary_identity:
        return process_raw_file(
            raw_paths[0], config, source_root, target_root, category,
            compile_state, state_lock, dry_run, inter_file_delay, system_context,
        )

    code, name = primary_identity
    print(f"[compile] processing stock merge: {code} ({len(raw_paths)} raw files)...", flush=True)
    wait_inter_file(inter_file_delay)
    sys.stdout.flush()

    try:
        loaded_files: list[dict[str, Any]] = []
        # Build validation token set for target stock (Fix 2+4)
        code_prefix = code.split(".")[0] if "." in code else code  # e.g. "000001" from "000001.SZ"
        check_tokens = {code, code_prefix, name}
        for raw_path in raw_paths:
            fm, body = load_markdown(raw_path)
            title = markdown_title(fm, body, raw_path.stem)
            body = _filter_stock_source_summary_body(
                body,
                fm,
                stock_code=code,
                stock_name=name,
            )
            # ── Fix 2+4: content consistency & frontmatter validation ──
            raw_type = fm.get("type", "")
            raw_tags = _coerce_str_list(fm.get("tags", []))
            is_source_summary = (
                raw_type == "source-summary"
                or "source-summary" in raw_tags
            )
            body_has_token = any(tok in body for tok in check_tokens)
            fm_related = _coerce_str_list(fm.get("related_stocks", []))
            fm_related_codes = {_normalize_stock_ref(s) for s in fm_related}
            fm_has_target = _normalize_stock_ref(code) in fm_related_codes
            if not is_source_summary and not body_has_token and not fm_has_target:
                print(f"[compile] SKIP raw_content_mismatch: {raw_path.name} "
                      f"(code={code}, name={name}, type={raw_type})", flush=True)
                continue
            # ── End Fix 2+4 ──
            identity = _stock_identity_from_raw_content(
                raw_path,
                target_root,
                frontmatter=fm,
                title=title,
                body=body,
            )
            resolved_category = _resolve_category(config, raw_path, source_root, title, fm, body, category)
            subcategory = _infer_subcategory(raw_path, resolved_category, title, body) if config.domain == "finance" else None
            loaded_files.append({
                "raw_path": raw_path,
                "frontmatter": fm,
                "body": body,
                "title": title,
                "category": resolved_category,
                "subcategory": subcategory,
                "stock_identity": identity,
            })

        # ── LLM Route (shadow mode + enabled mode) for stock merge ──────────
        llm_route_result: dict[str, Any] | None = None
        shadow_mismatch: dict[str, Any] | None = None
        route_warning: str = ""
        route_pending = False

        route_shadow_active = os.environ.get("WIKI_COMPILE_LLM_ROUTE_SHADOW") == "1"
        route_enabled = get_llm_route_enabled(config)

        if (route_shadow_active or route_enabled) and loaded_files:
            first = loaded_files[0]
            allowed_cats = (
                getattr(config, "domain_categories", None)
                or get_classification_rules().domain_categories(config.domain)
            ) if config.domain else []
            allowed_concepts = []
            if config.domain == "finance":
                subcats = get_classification_rules().finance_subcategories()
                for cat_subcats in subcats.values():
                    allowed_concepts.extend(cat_subcats)
                # 路径C: 注入 tushare 概念名作为 LLM 可选标签
                from .normalizers import _load_tushare_sector_map
                _tushare_map = _load_tushare_sector_map()
                for concept_name, sector in _tushare_map.items():
                    if sector != "排除" and concept_name not in allowed_concepts:
                        allowed_concepts.append(concept_name)
            try:
                llm_route_result = llm_route_raw(
                    raw_path=first["raw_path"],
                    frontmatter=first["frontmatter"],
                    title=first["title"],
                    raw_excerpt=(first.get("body") or "")[:2000],
                    allowed_categories=allowed_cats or [],
                    allowed_concepts=allowed_concepts,
                    stock_registry_summary=f"{code}-{name} (canonical stock)",
                )
            except Exception as route_exc:
                print(
                    f"[compile] STOCK LLM ROUTE FAIL: {code}: "
                    f"{type(route_exc).__name__}: {route_exc}",
                    file=sys.stderr, flush=True,
                )
                llm_route_result = None

        if route_enabled and llm_route_result is not None:
            # ── P3: LLM route enabled — apply route decision ────────────
            llm_confidence = str(llm_route_result.get("confidence", "low")).lower()
            llm_stock_targets = llm_route_result.get("stock_targets", [])
            if llm_confidence == "high":
                # Adopt LLM route for stock grouping
                if llm_stock_targets:
                    # Verify stock targets match this canonical stock
                    matched = any(
                        t.get("code", "").lower() == code.lower()
                        for t in llm_stock_targets
                    )
                    if not matched:
                        route_warning = (
                            f"LLM route stock_targets do not include {code}: "
                            f"{[t.get('code') for t in llm_stock_targets]}"
                        )
                print(
                    f"[compile] STOCK LLM ROUTE HIGH: {code} "
                    f"targets={len(llm_stock_targets)}",
                    flush=True,
                )
            elif llm_confidence == "medium":
                route_warning = (
                    f"LLM route medium confidence for {code}: "
                    f"reason={llm_route_result.get('reason', '')}"
                )
                print(
                    f"[compile] STOCK LLM ROUTE MEDIUM: {code} (warning)",
                    flush=True,
                )
            else:
                # Low confidence — write to pending
                route_pending = True
                write_pending_route(
                    raw_path=_wiki_relative(loaded_files[0]["raw_path"]) if loaded_files else "",
                    llm_route_result=llm_route_result,
                    script_category=STOCK_MERGE_CATEGORY,
                    script_subcategory=None,
                )
                print(
                    f"[compile] STOCK LLM ROUTE LOW: {code} -> pending review",
                    flush=True,
                )
        elif route_shadow_active and llm_route_result is not None:
            # ── Legacy shadow mode — just log diff ──────────────────────
            first = loaded_files[0]
            shadow_mismatch = route_shadow_diff(
                script_category=first["category"],
                script_subcategory=first.get("subcategory"),
                llm_result=llm_route_result,
            )
            if shadow_mismatch.get("diff_category") or shadow_mismatch.get("diff_subcategory"):
                print(
                    f"[compile] STOCK ROUTE SHADOW: {code}: "
                    f"script={first['category']}/{first.get('subcategory') or ''}, "
                    f"llm={llm_route_result.get('category', '')}/{llm_route_result.get('subcategory', '') or ''}",
                    flush=True,
                )
        # ── End LLM Route ──────────────────────────────────────────────────

        if route_pending:
            # Low-confidence route — skip compiled write, pending human review
            first_raw_ref = _wiki_relative(loaded_files[0]["raw_path"]) if loaded_files else ""
            print(
                f"[compile] SKIP: stock {code} reason=llm_route_low_confidence_pending",
                flush=True,
            )
            return {
                "raw": first_raw_ref,
                "category": STOCK_MERGE_CATEGORY,
                "stock_code": code,
                "skipped": True,
                "skip_reason": "llm_route_low_confidence_pending",
                "llm_route": llm_route_result,
            }

        preferred = next(
            (item for item in loaded_files if item.get("stock_identity") and item["stock_identity"][0] == code),
            None,
        ) or next(
            (item for item in loaded_files if STOCK_MERGE_CATEGORY in item["raw_path"].parts),
            None,
        ) or (loaded_files[0] if loaded_files else None)
        if preferred is None:
            print(f"[compile] SKIP: stock {code} — no valid raw files after content filtering", flush=True)
            return {"status": "skipped", "code": code, "reason": "all_raws_filtered"}
        title = markdown_title(
            preferred["frontmatter"],
            preferred["body"],
            f"{name} ({code})",
        )
        _market_subdir = _stock_market_subdir(code)
        if _market_subdir:
            resolved_category = _market_subdir
        else:
            resolved_category = STOCK_MERGE_CATEGORY
        target_path = _stock_merged_compiled_path(preferred["raw_path"], target_root)
        if target_path is None:
            target_path = target_root / STOCK_MERGE_CATEGORY / f"{code}-{name}.md"
        ensure_dir(target_path.parent)

        existing_fm = {}
        existing_body = ""
        if target_path.exists():
            existing_fm, existing_body = load_markdown(target_path)

        raw_sources = [_wiki_relative(item["raw_path"]) for item in loaded_files]
        raw_source_short = [
            # Keep only the relative path basename-ish: finance/raw/.../xxx.md
            # Drop any path deeper than 'finance/' prefix to stay short.
            ref.split("/finance/", 1)[-1] if "/finance/" in ref else ref
            for ref in raw_sources
        ]
        # Distinct short refs
        seen_short: set[str] = set()
        raw_source_short = [r for r in raw_source_short if not (r in seen_short or seen_short.add(r))]
        raw_total_chars = sum(len(item.get("body") or "") for item in loaded_files)
        stale_existing = False
        existing_source_refs = _frontmatter_source_refs(existing_fm)
        if existing_source_refs and not existing_source_refs.issubset(set(raw_sources)):
            stale_existing = True
            existing_body = _manual_notes(existing_body)
            existing_fm["provenance"] = {}
        concept_targets: list[dict[str, str]] = []
        seen_concept_targets: set[str] = set()
        for item in loaded_files:
            concept_candidate = _finance_concept_candidate(
                item["raw_path"],
                f"{item['title']} {_finance_frontmatter_hint(item.get('frontmatter'))}",
                "",
                config=config,
            ) if config.domain == "finance" else None
            if not concept_candidate:
                continue
            concept_category, concept_subcategory = concept_candidate
            concept_path = _compiled_target_path(
                target_root,
                config.domain,
                concept_category,
                item["raw_path"],
                concept_subcategory,
            )
            concept_ref = _wiki_relative(concept_path)
            if concept_ref in seen_concept_targets:
                continue
            seen_concept_targets.add(concept_ref)
            concept_targets.append({
                "raw": _wiki_relative(item["raw_path"]),
                "category": concept_category,
                "subcategory": concept_subcategory,
                "compiled": concept_ref,
                "mode": "extract_concept",
            })

        # Incremental prompt: avoid sending all raw history in full
        MAX_FULL_RAW = 5
        existing_summary_parts = []
        if existing_body and len(loaded_files) > MAX_FULL_RAW:
            try:
                from .normalizers import _extract_section as _norm_extract
            except ImportError:
                _norm_extract = None
            if _norm_extract is not None:
                existing_summary = _norm_extract(existing_body, "摘要", "summary")
                existing_key_info = _norm_extract(existing_body, "关键信息", "key_info", "key insights")
                if existing_summary:
                    existing_summary_parts.append("### 已编译页摘要\n" + existing_summary.strip())
                if existing_key_info:
                    existing_summary_parts.append("### 已编译关键信息\n" + existing_key_info.strip())
        existing_block = "\n\n".join(existing_summary_parts) if existing_summary_parts else "无现有编译内容。"

        all_items = list(enumerate(loaded_files, start=1))
        if len(all_items) > MAX_FULL_RAW:
            historical_items = all_items[:-MAX_FULL_RAW]
            recent_items = all_items[-MAX_FULL_RAW:]
        else:
            historical_items = []
            recent_items = all_items

        parts = []
        if historical_items:
            hist_entries = []
            for idx, item in historical_items:
                full_text = (item["body"] or "").strip()
                preview = full_text[:300].replace("\n", " ") + ("..." if len(full_text) > 300 else "")
                hist_entries.append(
                    "### Raw S%i (历史来源): %s\n- 原始分类: %s\n- 原始标题: %s\n- 内容预览: %s\n- 完整内容仅用于溯源\n" % (
                        idx, _wiki_relative(item["raw_path"]), item["category"], item["title"], preview
                    )
                )
            parts.append("## 历史 raw 来源（摘要预览）\n\n" + "\n\n".join(hist_entries))

        recent_entries = []
        for idx, item in recent_items:
            recent_entries.append(
                "## Raw 来源 S%i: %s\n- 原始分类: %s\n- 原始标题: %s\n\n%s" % (
                    idx, _wiki_relative(item["raw_path"]), item["category"], item["title"], item["body"].strip()
                )
            )
        parts.append("## 最新 raw 来源（完整内容）\n\n" + "\n\n---\n\n".join(recent_entries))

        # Full compilation path — inject existing compiled content (fix: existing body missing)
        if existing_body:
            existing_for_prompt = existing_body[:8000] if len(existing_body) > 8000 else existing_body
            merged_body = (
                "### 已有 compiled 页面内容（必须完整保留，不可丢弃任何 section）\n"
                f"{existing_for_prompt}\n\n"
                "### 新增 raw 素材（请整合到上方已有页面中，保留已有内容，追加/更新新信息）\n"
                + existing_block + "\n\n---\n\n" + "\n\n---\n\n".join(parts)
            )
        else:
            merged_body = existing_block + "\n\n---\n\n" + "\n\n---\n\n".join(parts)
        manual_notes = _manual_notes(existing_body)

        prompt = _build_unified_prompt(
            config.domain, title, resolved_category, merged_body, raw_sources, manual_notes, existing_body=existing_body
        )
        raw_stats_key = ",".join(raw_sources)
        generated, provider_used = call_with_fallback(
            prompt,
            max_tokens=8000,
            system_context=system_context,
            raw_path=raw_stats_key,
        )
        attempts = fallback_stats.records_for_path(raw_stats_key)
        used_generation_fallback = False
        if not generated.strip():
            used_generation_fallback = True
            print(
                f"[compile] WARN: stock merge compilation failed for {code}; "
                f"not writing compiled page; {_format_attempt_errors(attempts)}",
                file=sys.stderr, flush=True,
            )
            return {
                "raw": raw_sources[0],
                "raw_files": raw_sources,
                "compiled": _wiki_relative(target_path),
                "category": resolved_category,
                "stock_code": code,
                "error": "llm_empty_output",
                "used_fallback": used_generation_fallback,
                "llm_provider": provider_used,
                "llm_attempts": [
                    {
                        "provider": item.provider,
                        "model": item.model,
                        "ok": item.success,
                        "error": item.error,
                        "latency_ms": round(item.latency_ms, 2),
                    }
                    for item in attempts
                ],
            }

        generated = _normalize_generated(title, generated)
        generated = _ensure_stock_canonical_sections(generated, loaded_files)
        if "## 当前有效结论" not in generated:
            generated = generated.rstrip() + "\n\n## 当前有效结论\n\n### 看多逻辑\n- 素材不足，等待新增材料确认。\n\n### 风险点\n- 素材不足，等待新增材料确认。\n\n### 退出条件\n- 素材不足，等待人工补充。\n"
        # Apply section-aware merge to integrate raw facts into proper sections
        from .section_merge import merge_sections
        generated = merge_sections(
            existing_body,
            loaded_files,
            stock_code=code,
            generated_body=generated,
            raw_sources=loaded_files,
            target_root=target_root,
            target_path=target_path,
            category=resolved_category,
            frontmatter=existing_fm,
        )
        normalized_fm = normalize_frontmatter(
            frontmatter={**existing_fm, **preferred["frontmatter"]},
            title=title, domain=config.domain, category=resolved_category,
            doc_type="compiled", generated_by="wiki_manager",
        )
        preferred_subcategory = (
            _infer_subcategory(
                preferred["raw_path"],
                resolved_category,
                preferred["title"],
                preferred["body"],
            )
            if config.domain == "finance"
            else None
        )
        _apply_subcategory(normalized_fm, preferred_subcategory)
        normalized_fm["sources"] = raw_source_short
        normalized_fm["raw_files"] = raw_source_short
        normalized_fm["page_kind"] = STOCK_CANONICAL_PAGE_KIND
        normalized_fm["stock_code"] = code
        normalized_fm["stock_name"] = name
        normalized_fm["updated"] = today_str()
        compiled_at = now_iso()
        normalized_fm["compiled_at"] = compiled_at
        provenance = normalized_fm.get("provenance") or {}
        if stale_existing or not isinstance(provenance, dict):
            provenance = {"workflow": "wiki_manager"}
        provenance.update({
            "workflow": "wiki_manager.compile_stock_merge",
            "aggregation_policy": STOCK_CANONICAL_AGGREGATION_POLICY,
            "final_compile": "llm",
            "final_compiler_role": "wiki_manager_llm",
            "compiled_at": compiled_at,
            "llm_provider": provider_used or "unknown",
            "raw_file": raw_source_short[0] if raw_source_short else "",
            "raw_files": raw_source_short,
            "source_hashes": [
                hashlib.sha256(str(item.get("body", "")).encode("utf-8")).hexdigest()
                for item in loaded_files
            ],
            "source_count": len(raw_source_short),
            "stock_code": code,
            "stock_name": name,
            "page_kind": STOCK_CANONICAL_PAGE_KIND,
        })
        try:
            from ._shared import get_llm_thesis_enabled
            from .thesis_tracker import append_thesis_log, detect_thesis_contradictions

            llm_thesis_active = get_llm_thesis_enabled(config)
            if llm_thesis_active:
                from .llm_stages import llm_thesis_check

                thesis_section = ""
                if "## 当前有效结论" in existing_body:
                    import re as _re
                    _m = _re.search(r"^## 当前有效结论\s*$", existing_body, _re.MULTILINE)
                    if _m:
                        _next = _re.search(r"^##\s+", existing_body[_m.end():], _re.MULTILINE)
                        _end = _m.end() + _next.start() if _next else len(existing_body)
                        thesis_section = existing_body[_m.end():_end].strip()

                llm_result = llm_thesis_check(
                    stock_code=code,
                    old_thesis=thesis_section or existing_body[:4000],
                    new_raw_content=merged_body[:6000],
                    compiled_body=existing_body[:8000],
                )
                thesis_report = {
                    "stock_code": code,
                    "raw_file": ";".join(raw_sources),
                    "compiled_file": _wiki_relative(target_path),
                    "checked_at": now_iso(),
                    "contradictions": llm_result.get("contradictions", []),
                    "new_risks": llm_result.get("new_risks", []),
                    "exit_triggers": [
                        _e.get("condition", "") for _e in llm_result.get("exit_conditions_triggered", [])
                    ],
                }
            else:
                thesis_report = detect_thesis_contradictions(
                    stock_code=code,
                    compiled_body=existing_body,
                    raw_body=merged_body,
                    raw_file=";".join(raw_sources),
                    compiled_file=_wiki_relative(target_path),
                )
            if thesis_report.get("contradictions") or thesis_report.get("new_risks") or thesis_report.get("exit_triggers"):
                # Keep only a compact summary in frontmatter (avoid bloating)
                compact_report = {
                    "checked_at": thesis_report.get("checked_at"),
                    "compiled_file": thesis_report.get("compiled_file"),
                    "stock_code": thesis_report.get("stock_code"),
                    "contradictions": thesis_report.get("contradictions", [])[:5],
                    "new_risks": thesis_report.get("new_risks", [])[:5],
                    "exit_triggers": thesis_report.get("exit_triggers", [])[:5],
                }
                provenance["contradictions"] = compact_report
                if not dry_run:
                    append_thesis_log(thesis_report)
        except Exception as exc:
            # 2026-06-11: don't surface thesis_check_error in frontmatter
            # (clutters pages; logged via stderr if needed elsewhere)
            import sys as _sys
            print(f"[thesis_check] WARN: {type(exc).__name__}: {exc}", file=_sys.stderr, flush=True)
        normalized_fm["provenance"] = provenance

        # Filter tags: keep only meaningful classification tags for stock pages
        raw_tags = normalized_fm.get("tags", [])
        if isinstance(raw_tags, str):
            raw_tags = [raw_tags] if raw_tags.strip() else []
        if isinstance(raw_tags, list):
            filtered_tags = [
                t for t in raw_tags
                if isinstance(t, str) and t.strip() and t.strip() not in _STOCK_NOISE_TAGS
                and t.strip() != code and t.strip() != name
            ]
            normalized_fm["tags"] = filtered_tags
        
        # Strip redundant merge detail from provenance (RAW folder is the backup)
        for stripped_key in _STOCK_PROVENANCE_MERGE_FIELDS_TO_STRIP:
            provenance.pop(stripped_key, None)
        # 2026-06-11: also strip fields that bloated frontmatter (kept in audit log only)
        for stripped_key in (
            "thesis_check_error",
        ):
            provenance.pop(stripped_key, None)
        normalized_fm["provenance"] = provenance

        if "## 摘要" not in generated and manual_notes.strip() not in ("", "## Manual Notes"):
            notes_body = manual_notes.replace("## Manual Notes", "").strip()
            summary = notes_body[:200] + ("..." if len(notes_body) > 200 else "")
            generated += f"\n\n## 摘要\n\n{summary}\n\n## 关键信息\n\n{notes_body[:500]}\n\n## 来源锚点\n\n素材不足\n\n## 板块归类\n\n素材不足\n"

        generated = _enrich_compiled_body(
            generated,
            target_root=target_root,
            target_path=target_path,
            category=resolved_category,
            frontmatter=normalized_fm,
            source_infos=loaded_files,
            stock_code=code,
            config=config,
        )

        rendered_body = _render_generated(generated) + "\n" + _manual_notes(existing_body)
        clean_result = clean_stock_compiled_body(
            rendered_body,
            frontmatter=normalized_fm,
            compiled_root=target_root,
        )
        rendered_body = clean_result.text

        # ── LLM Cleaner (Stock Pollution Judge) ──────────────────────────
        if get_llm_cleaner_enabled(config):
            from .batch import _apply_llm_cleaner_if_enabled
            rendered_body = _apply_llm_cleaner_if_enabled(
                rendered_body,
                clean_result=clean_result,
                frontmatter=normalized_fm,
                config=config,
            )
        # ── End LLM Cleaner ─────────────────────────────────────────────

        # ── LLM Quality Gate ──────────────────────────────────────────────
        qg_mode = get_quality_gate_mode(config)
        qg_result: dict[str, Any] | None = None
        if qg_mode in ("shadow", "soft", "hard"):
            try:
                qg_sections = _extract_required_sections(config.domain, resolved_category)
                qg_raw_bundle = [item.get("body", "")[:3000] for item in loaded_files]
                qg_result = _run_quality_gate(
                    raw_bundle=qg_raw_bundle,
                    generated_body=rendered_body,
                    route_decision=llm_route_result,
                    required_sections=qg_sections,
                    mode=qg_mode,
                    run_id=compile_state.get("run_id", "") if isinstance(compile_state, dict) else "",
                    raw_path_str=raw_sources[0] if raw_sources else "",
                    compiled_path_str=_wiki_relative(target_path),
                )
                # Handle hard mode block
                if qg_result and qg_result.get("_blocked"):
                    print(
                        f"[quality_gate] HARD BLOCK: stock {code} {_wiki_relative(target_path)} "
                        f"not writing compiled page",
                        file=sys.stderr, flush=True,
                    )
                    return {
                        "raw": raw_sources[0],
                        "raw_files": raw_sources,
                        "compiled": _wiki_relative(target_path),
                        "category": resolved_category,
                        "stock_code": code,
                        "error": "quality_gate_hard_blocked",
                        "quality_gate": qg_result,
                    }
                # Handle repaired body from hard mode
                if qg_result and qg_result.get("_repaired_body"):
                    rendered_body = qg_result["_repaired_body"]
            except Exception as qg_exc:
                print(
                    f"[quality_gate] ERROR: stock {code}: {type(qg_exc).__name__}: {qg_exc}",
                    file=sys.stderr, flush=True,
                )
        # ── End LLM Quality Gate ──────────────────────────────────────────

        content = dump_markdown(normalized_fm, rendered_body)
        size_gate_result = enforce_compiled_size(
            target_path,
            content,
            dry_run=dry_run,
            max_bytes=getattr(config, "compiled_max_bytes", None),
            strategy=_stock_size_strategy(config, target_path),
        )
        if not size_gate_result.ok:
            return {
                "raw": raw_sources[0],
                "raw_files": raw_sources,
                "compiled": _wiki_relative(target_path),
                "category": resolved_category,
                "stock_code": code,
                "error": f"compiled_size_gate:{size_gate_result.error}",
                "size_gate": size_gate_result.as_dict(),
            }

        if not dry_run:
            with state_lock:
                for item in loaded_files:
                    record_compiled_state(
                        compile_state, raw_path=item["raw_path"], target_path=target_path,
                        domain=config.domain, category=resolved_category,
                    )
            updated_concept_targets = _append_stock_concept_targets(
                concept_targets,
                loaded_files,
                target_root=target_root,
                config=config,
                code=code,
                name=name,
                dry_run=dry_run,
            )
            try:
                _append_finance_daily_compile_record(
                    config=config,
                    target_path=target_path,
                    raw_sources=raw_sources,
                    category=resolved_category,
                    title=f"{code}-{name}" if name else code,
                )
            except Exception:
                pass  # daily overview is best-effort

        result = {
            "raw": raw_sources[0],
            "raw_files": raw_sources,
            "compiled": _wiki_relative(target_path),
            "category": resolved_category,
            "subcategory": normalized_fm.get("subcategory"),
            "stock_code": code,
            "concept_targets": concept_targets,
            "concept_targets_updated": updated_concept_targets,
            "merged": True,
            "used_fallback": used_generation_fallback,
            "llm_provider": provider_used,
            "size_gate": size_gate_result.as_dict(),
        }
        if qg_result is not None:
            result["quality_gate"] = qg_result
        if shadow_mismatch is not None:
            result["route_shadow"] = shadow_mismatch
        if llm_route_result is not None:
            result["llm_route"] = llm_route_result
        if route_warning:
            result["route_warning"] = route_warning
        print(f"[compile] SUCCESS: stock {code} -> {result['compiled']} ({len(raw_sources)} sources)", flush=True)
        return result

    except Exception as exc:
        import traceback as _tb
        _tb.print_exc()
        failure = {
            "raw": _wiki_relative(raw_paths[0]),
            "error": f"{type(exc).__name__}: {exc}",
            "stock_code": code,
        }
        print(f"[compile] FAIL: stock {code} error={failure['error']}", file=sys.stderr, flush=True)
        return failure
