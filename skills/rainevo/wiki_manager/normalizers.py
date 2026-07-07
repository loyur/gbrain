from __future__ import annotations

import json
import logging
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .classification import get_classification_rules
from ._shared import WORKSPACE_ROOT, DomainConfig, infer_category
from .renderer import _obsidian_link_target, _wiki_relative

# ---------------------------------------------------------------------------
# tushare 概念路由缓存（路径A：股票代码→概念→板块）
# ---------------------------------------------------------------------------
_TUSHARE_SECTOR_MAP: dict[str, str] | None = None
_TUSHARE_STOCK_CONCEPT_MAP: dict[str, list[str]] | None = None

# tushare 板块 → wiki compiled category 映射缓存
# 从 wiki_classification.yaml finance.concept_map.tushare 加载
# 覆盖 _tushare_concept_route 和 _tushare_concept_text_match 的路由偏差:
# tushare sector 名不一定等于 wiki domain_categories 分类名
# (例如 tushare 的"数字经济"板块应路由到 wiki 的"AI算力"分类)。
_TUSHARE_SECTOR_TO_WIKI_CATEGORY: dict[str, str] | None = None


def _load_tushare_sector_to_wiki_category() -> dict[str, str]:
    """加载 tushare 板块 → wiki compiled category 映射。

    从 wiki_classification.yaml finance.concept_map.tushare 构建反向映射:
      每个 concept_map 条目都是 {tushare概念名: {category: ..., concept: ...}},
      取所有条目的 category 作为板块→分类映射依据。

    对 concept_map.tushare 中没有明确映射的 tushare sector 兜底:
      1. 若 sector 名本身就在 domain_categories allow-list 内, 直接通过
      2. 否则映射到由 aggregation_rules / pending_concept_policy 指定的分类,
         或使用 map 中该 sector 下第一个概念的 category 来推断
    """
    global _TUSHARE_SECTOR_TO_WIKI_CATEGORY
    if _TUSHARE_SECTOR_TO_WIKI_CATEGORY is not None:
        return _TUSHARE_SECTOR_TO_WIKI_CATEGORY
    rules = get_classification_rules()
    allowed = set(rules.domain_categories("finance"))
    result: dict[str, str] = {}

    # 从 concept_map.tushare 构建: {概念名: wiki_category}
    tushare_map = rules.finance_concept_map().get("tushare", {})
    for concept, mapping in tushare_map.items():
        wiki_cat = mapping.get("category", "")
        if wiki_cat:
            result[concept] = wiki_cat

    # 从 concept_wikis 构建: sector → category (如果一个 sector 下的所有概念
    # 都属于同一 wiki category, 就用它; 否则取最频繁的)
    sector_concept_cats: dict[str, dict[str, int]] = {}
    sector_map = _load_tushare_sector_map()
    for concept, sector in sector_map.items():
        wiki_cat = result.get(concept)
        if wiki_cat:
            sector_concept_cats.setdefault(sector, {})
            sector_concept_cats[sector][wiki_cat] = sector_concept_cats[sector].get(wiki_cat, 0) + 1
    for sector, cat_counts in sector_concept_cats.items():
        if sector in allowed:
            continue
        best_cat = max(cat_counts, key=lambda k: cat_counts[k])  # type: ignore[arg-type]
        result[sector] = best_cat

    # 硬编码补丁: tushare sector 名 ≠ wiki category 的例外
    # (concept_map.tushare 中部分概念映射了, 但 sector 本身无明确映射)
    _SECTOR_OVERRIDES: dict[str, str] = {
        "数字经济": "AI算力",
    }
    for sector, wiki_cat in _SECTOR_OVERRIDES.items():
        if sector not in allowed and wiki_cat in allowed:
            result[sector] = wiki_cat

    _TUSHARE_SECTOR_TO_WIKI_CATEGORY = result
    return result


def _tushare_sector_to_wiki_category(sector: str) -> str:
    """Translate a tushare sector name to a wiki compiled category.

    Fallthrough strategy (precedence order):
      1. If sector is already a valid domain category, return as-is.
      2. Look up from the tushare→wiki mapping built from concept_map.tushare.
      3. Return original sector — the caller's allow-list gate handles rejection.
    """
    allowed = set(get_classification_rules().domain_categories("finance"))
    if sector in allowed:
        return sector
    mapping = _load_tushare_sector_to_wiki_category()
    return mapping.get(sector, sector)


def _load_tushare_sector_map() -> dict[str, str]:
    """加载概念→板块映射表。返回 {概念名: 板块名}，排除概念不包含。"""
    global _TUSHARE_SECTOR_MAP
    if _TUSHARE_SECTOR_MAP is not None:
        return _TUSHARE_SECTOR_MAP
    map_path = WORKSPACE_ROOT / "config" / "tushare_concept_sector_map.yaml"
    if not map_path.exists():
        _TUSHARE_SECTOR_MAP = {}
        return _TUSHARE_SECTOR_MAP
    try:
        import yaml
        with open(map_path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except Exception as e:
        import sys
        print(f"[WARN] 加载 tushare sector map 失败: {e}", file=sys.stderr)
        _TUSHARE_SECTOR_MAP = {}
        return _TUSHARE_SECTOR_MAP
    result: dict[str, str] = {}
    for sector, concepts in data.get("classifications", {}).items():
        if sector == "排除":
            continue
        if isinstance(concepts, list):
            for c in concepts:
                result[c] = sector
    _TUSHARE_SECTOR_MAP = result
    return _TUSHARE_SECTOR_MAP


def _load_tushare_stock_concept_map() -> dict[str, list[str]]:
    """加载股票→概念反向映射。返回 {股票代码: [概念名]}。"""
    global _TUSHARE_STOCK_CONCEPT_MAP
    if _TUSHARE_STOCK_CONCEPT_MAP is not None:
        return _TUSHARE_STOCK_CONCEPT_MAP
    map_path = WORKSPACE_ROOT / "state" / "rainevo" / "tushare_stock_concept_map.json"
    if not map_path.exists():
        _TUSHARE_STOCK_CONCEPT_MAP = {}
        return _TUSHARE_STOCK_CONCEPT_MAP
    try:
        with open(map_path, encoding="utf-8") as f:
            loaded: dict[str, list[str]] = json.load(f)
        _TUSHARE_STOCK_CONCEPT_MAP = loaded
    except Exception as e:
        import sys
        print(f"[WARN] 加载 tushare stock-concept map 失败: {e}", file=sys.stderr)
        _TUSHARE_STOCK_CONCEPT_MAP = {}
    return _TUSHARE_STOCK_CONCEPT_MAP


_TUSHARE_LONG_CONCEPTS: list[str] | None = None
_TUSHARE_LONG_CONCEPT_MAP: dict[str, str] | None = None  # concept_name -> sector

# 路径B排除的泛词（短且在新闻中频繁出现的词/短语）
_GENERIC_WORDS = frozenset({
    "昨日涨停", "今日涨停", "连续涨停", "涨停板",
    "ST板块", "*ST", "风险警示",
    "昨曾涨停", "曾涨停",
})


def _load_tushare_long_concepts() -> tuple[list[str], dict[str, str] | None]:
    """加载 ≥5 字非泛词概念名列表及其板块映射（路径B用）"""
    global _TUSHARE_LONG_CONCEPTS, _TUSHARE_LONG_CONCEPT_MAP
    if _TUSHARE_LONG_CONCEPTS is not None:
        return _TUSHARE_LONG_CONCEPTS, _TUSHARE_LONG_CONCEPT_MAP
    sector_map = _load_tushare_sector_map()
    if not sector_map:
        _TUSHARE_LONG_CONCEPTS = []
        _TUSHARE_LONG_CONCEPT_MAP = {}
        return _TUSHARE_LONG_CONCEPTS, _TUSHARE_LONG_CONCEPT_MAP
    long_concepts = []
    concept_to_sector = {}
    for name, sector in sector_map.items():
        if sector == "排除":
            continue
        if name in _GENERIC_WORDS:
            continue
        if len(name) >= 5:
            long_concepts.append(name)
            concept_to_sector[name] = sector
    # 按名称长度降序排列（长概念优先匹配，减少子串冲突）
    _TUSHARE_LONG_CONCEPTS = sorted(long_concepts, key=len, reverse=True)
    _TUSHARE_LONG_CONCEPT_MAP = concept_to_sector
    return _TUSHARE_LONG_CONCEPTS, _TUSHARE_LONG_CONCEPT_MAP


def _tushare_concept_text_match(title: str, body: str) -> tuple[str, str] | None:
    """路径B: 受限正文匹配 — 仅 ≥5 字非泛词概念名。

    在 title + body[:800] 中查找 tushare 概念名子串匹配。
    作为路径A的弱信号补充，不独立决策。
    """
    long_concepts, concept_to_sector = _load_tushare_long_concepts()
    if not long_concepts or concept_to_sector is None:
        return None
    haystack = f"{title} {body[:800]}".lower()
    for name in long_concepts:
        if name.lower() in haystack:
            sector = concept_to_sector[name]
            # 板块→wiki category 翻译 (与 _tushare_concept_route 一致)
            wiki_category = _tushare_sector_to_wiki_category(str(sector))
            return (wiki_category, name)
    return None


_STOCK_CODE_RE = re.compile(r"\b(\d{6})\.(?:SZ|SH)\b")


def _tushare_concept_route(
    title: str,
    body: str,
) -> tuple[str, str] | None:
    """
    路径A：从正文中提取股票代码 → 查 tushare 反向映射 → 概念名 → 板块映射。
    返回 (category, subcategory) 或 None。
    优先级高于现有 _finance_concept_candidate()。
    """
    sector_map = _load_tushare_sector_map()
    stock_map = _load_tushare_stock_concept_map()
    if not sector_map or not stock_map:
        return None

    # 从正文提取股票代码
    haystack = f"{title} {body[:3000]}"
    codes = set(_STOCK_CODE_RE.findall(haystack))
    if not codes:
        return None

    # 查反向映射：每个代码→概念名列表→板块
    sector_votes: dict[str, int] = {}
    concept_hits: list[str] = []
    for code in codes:
        concepts = stock_map.get(code, [])
        for concept_name in concepts:
            sector = sector_map.get(concept_name)
            if sector:
                sector_votes[sector] = sector_votes.get(sector, 0) + 1
                concept_hits.append(concept_name)

    if not sector_votes:
        return None

    # 取票数最多的板块
    best_sector = max(sector_votes, key=lambda k: sector_votes[k])
    # 取该板块下命中的第一个概念名作为 subcategory
    subcategory: str | None = None
    for cn in concept_hits:
        if sector_map.get(cn) == best_sector:
            subcategory = cn
            break

    if not subcategory:
        return None

    # 板块→wiki category 翻译 (2026-07-07): tushare sector 名不一定等于
    # wiki domain_categories 分类名。例如 tushare 的"数字经济"应映射到
    # wiki 的"AI算力"分类。不翻译的话 _assert_category_allowed 会拒掉
    # 不在 allow-list 的 sector 名。
    wiki_category = _tushare_sector_to_wiki_category(best_sector)
    if wiki_category != best_sector:
        print(
            f"[_tushare_concept_route] sector={best_sector!r} → "
            f"wiki_category={wiki_category!r}",
            file=sys.stderr,
        )
    return (wiki_category, subcategory)


FINANCE_SOURCE_CATEGORY_MAP_FALLBACK = get_classification_rules().finance_source_category_map()
FINANCE_CATEGORY_ALIASES_FALLBACK = get_classification_rules().finance_category_aliases()
FINANCE_SUBCATEGORIES: dict[str, list[str]] = get_classification_rules().finance_subcategories()

AUTO_START = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"
AUTO_END = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
SEMANTIC_RISK_TERMS = ("冲突", "矛盾", "错位", "不一致", "素材不足", "待核实", "过期")
SOURCE_HEADING_ALIASES = ("摘录", "材料", "Evidence", "evidence", "来源", "Source", "Sources", "source", "sources")
TIMELINE_DATE_FIELDS = ("event_date", "published_at", "publish_date", "date", "source_date")
TIMELINE_DATE_RE = re.compile(
    r"(?P<year>20\d{2})[年/-](?P<month>0?[1-9]|1[0-2])[月/-](?P<day>0?[1-9]|[12]\d|3[01])日?"
)
FINANCE_PENDING_CATEGORY = "__pending__"
# ai 域共用同一 pending 标记, _compiled_target_path 的 pending 放行 (actual_category
# in ("pending", FINANCE_PENDING_CATEGORY)) 对两者都生效: 不落盘、不报错。
AI_PENDING_CATEGORY = "__pending__"
FINANCE_PATH_STRICT_CATEGORIES = {"交易规则", "系统运维"}
FINANCE_STOCK_REF_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:\d{5,6})\.(?:SZ|SH|BJ|HK)|[A-Z]{1,6}\.US|(?:sz|sh|bj|hk)\d{5,6})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# 港股/北交所/无后缀个股代码的补充强信号 (FINANCE_STOCK_REF_RE 要求 .SZ/.HK 等后缀,
# 匹配不到 01651 / 04335 这类纯数字代码):
#   - stem 整体为纯 4-6 位数字 (个股文件名, 如 04335.md / 002877.md)
#   - 括号内 4-6 位数字 (港股/A股/北交所), 如 "津上机床中国 (01651)"
#   - .HK / .US 后缀代码 (无前缀边界要求, 文件名/stem 常见), 如 00856.HK
# 不认括号内纯字母 (美股代码在 title 里会被 OECD/IGN 等机构缩写污染,
# 美股个股靠 related_stocks 字段里的 .US 后缀或字母代码兜住)。
FINANCE_STOCK_LOOSE_RE = re.compile(
    r"(?:\(([0-9]{4,6})(?:\.(?:SZ|SH|BJ|HK|US))?\))|(?<![A-Za-z0-9])([0-9]{4,6})\.(?:HK|US)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
FINANCE_STOCK_DIGIT_STEM_RE = re.compile(r"^[0-9]{4,6}$")

LOGGER = logging.getLogger(__name__)

# 2026-06-11: Block personal securities trading ledger rows from entering
# any Wiki section (timeline, key info, sources, conflict notes). These are
# private trading records (委托编号/账户余额/资金余额/证券买卖等) that must
# never appear in a stock analysis Wiki.
_TRADE_FLOW_LINE_PATTERNS: tuple[str, ...] = (
    "证券卖出", "证券买入", "买入担保品", "卖出担保品",
    "融资开仓", "融资平仓", "融券卖出", "融券偿还",
    "委托编号", "账户余额", "资金余额", "深市A股",
    "成交均价", "印花税", "过户费",
)


def _is_trade_flow_line(line: str) -> bool:
    """Return True if *line* looks like a personal securities trading ledger row."""
    if not line:
        return False
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.startswith("成交日期 |") or stripped.startswith("成交日期|"):
        return True
    if "|" in stripped and any(kw in stripped for kw in _TRADE_FLOW_LINE_PATTERNS):
        return True
    # Tabular settlement row: lots of pipes + 6+ digits + market label
    if stripped.count("|") >= 4 and "深市A股" in stripped:
        return True
    return False

CONTEXT_SEED_SECTION_HEADINGS = (
    "目录规范",
    "Frontmatter",
    "Frontmatter 标准",
    "Frontmatter 模板",
    "输出结构",
    "输出结构要求",
    "禁止编造事实",
    "验收标准",
)

DEFAULT_RAINEVO_COMPILE_CONTEXT = """## 目录规范
- raw 素材位于 `skills/rainevo/memory/macraw/<domain>/raw/`。
- compiled 输出位于 `skills/rainevo/memory/macwiki/<domain>/<category>/`；Finance 大类索引使用 `README.md`。
- finance compiled 的大类目录下不再创建细分目录；非个股细分行业/概念沉淀到 `<category>/<concept>.md`，个股沉淀到 `个股分析/<stock>.md`。
- 编译输出的 category 和 finance concept 必须使用当前解析出的固定分类/概念页，不得自行创造目录或分类。

## Frontmatter 标准
- 编译器负责生成/规范 compiled 页 frontmatter；LLM 正文不得输出 frontmatter。
- compiled 页 frontmatter 需保持 title、type、domain、category、sources、provenance、created、updated、status、confidence、generated_by 等标准字段语义。

## 输出结构要求
- 正文必须使用中文 Markdown。
- 必须包含 `## 摘要`、`## 关键信息`、`## 来源锚点`、`## 板块归类`。
- 不要输出代码块包裹，不要重复输出 H1 标题。

## 验收标准
- 严格只基于输入 raw 素材、已有人工备注和编译前结构化分析。
- 禁止引入外部事实；禁止编造来源、数字、因果关系或结论。
- 如果素材不足，明确写“素材不足”。
- 如果结构化分析与 raw 素材冲突，以 raw 素材为准，并标注张力。"""


def _build_cross_link_lines(**kwargs: Any) -> list[str]:
    from .stock_merge import _build_cross_link_lines as build_cross_link_lines

    return build_cross_link_lines(**kwargs)


def _prompt_overlay_name(category: str | None) -> str:
    if not category:
        return ""
    return re.sub(r"[\\/]+", "_", str(category).strip())


def _load_prompt(domain: str, category: str | None = None) -> str:
    prompt_root = Path(__file__).with_name("prompts")
    prompt_path = prompt_root / f"{domain}.md"
    prompt = prompt_path.read_text(encoding="utf-8")
    overlay_name = _prompt_overlay_name(category)
    if not overlay_name:
        return prompt
    overlay_path = prompt_root / domain / f"{overlay_name}.md"
    if not overlay_path.exists():
        return prompt
    overlay = overlay_path.read_text(encoding="utf-8").strip()
    return f"{prompt.rstrip()}\n\n{overlay}\n"


def _heading_name(line: str) -> str | None:
    match = re.match(r"^##\s+(.+?)\s*$", line.strip())
    if not match:
        return None
    return match.group(1).strip().rstrip("：:")


def extract_context_seed_sections(seed_text: str) -> str:
    """Extract stable rainevo compile rules from a dispatch seed.

    The full seed can contain volatile task context and operational hints.  Only
    stable sections are safe to inject into the LLM system context.
    """
    allowed = {heading.lower() for heading in CONTEXT_SEED_SECTION_HEADINGS}
    sections: list[str] = []
    current: list[str] = []
    collecting = False
    for line in seed_text.splitlines():
        heading = _heading_name(line)
        if heading is not None:
            if collecting and current:
                sections.append("\n".join(current).strip())
            collecting = heading.lower() in allowed
            current = [line.rstrip()] if collecting else []
            continue
        if collecting:
            current.append(line.rstrip())
    if collecting and current:
        sections.append("\n".join(current).strip())
    return "\n\n".join(section for section in sections if section).strip()


def load_context_seed_context(context_seed: str | Path | None) -> str:
    if not context_seed:
        return ""
    seed_path = Path(context_seed).expanduser()
    if not seed_path.is_absolute():
        seed_path = WORKSPACE_ROOT / seed_path
    seed_text = seed_path.read_text(encoding="utf-8")
    extracted = extract_context_seed_sections(seed_text)
    if extracted:
        return extracted
    return DEFAULT_RAINEVO_COMPILE_CONTEXT


def _strip_old_generated(body: str) -> str:
    # 2026-06-13: when LLM output embeds the literal AUTO_START/AUTO_END markers
    # inside its merged_body payload (e.g. {"merged_body": "<!-- ... -->"}),
    # `body.index(AUTO_END, start)` finds the *inner* END first, leaving the
    # outer marker block in place. Subsequent compile runs then accumulate the
    # outer block plus the residual Manual Notes anchor — which manifests as
    # `duplicate_paragraphs` warnings in the finance quality gate (e.g. the
    # 2026-06-13 17:20 parallel-finance run on finance/compiled/AI算力/光模块.md).
    # Switch to `rfind` so we always peel the *outermost* AUTO block; the
    # change is a no-op on well-formed bodies (only one AUTO pair present).
    if AUTO_START in body and AUTO_END in body:
        start = body.index(AUTO_START)
        end = body.rfind(AUTO_END)
        if end <= start:
            # Fallback: markers exist but are out of order; treat as no-op.
            return body.strip()
        return (body[:start] + body[end + len(AUTO_END):]).strip()
    return body.strip()


def _manual_notes(body: str) -> str:
    cleaned = _strip_old_generated(body)
    if "## Manual Notes" in cleaned:
        idx = cleaned.index("## Manual Notes")
        return cleaned[idx:].strip()
    return "## Manual Notes\n\n"


def _render_generated(summary: str) -> str:
    return f"{AUTO_START}\n{summary.strip()}\n{AUTO_END}\n"


def _build_unified_prompt(
    domain: str,
    title: str,
    category: str,
    raw_body: str,
    sources: list[str],
    existing_manual_notes: str,
    existing_body: str = "",
) -> str:
    """Single-pass compilation prompt with prefill to suppress preamble.

    The trailing `\n# ` forces the model to start generating the title heading
    immediately, skipping common "好的，我将编译..." or 思考过程 preambles.
    Combined with the direct-output instruction in domain templates, this
    eliminates nearly all thinking tokens from the generation.
    """
    template = _load_prompt(domain, category)
    # Extract stock name/code from title for template placeholders
    # Title pattern: "公司名称 (CODE)" e.g. "方大集团 (000055.SZ)"
    _stock_code_hint = ""
    _stock_name_hint = title
    _m = re.search(r"\(([\dA-Z]{6}\.[A-Z]{2})\)", title)
    if _m:
        _stock_code_hint = _m.group(1)
        _stock_name_hint = title[:_m.start()].strip()
    _today = date.today().isoformat()
    _fmt_kwargs = {
        "title": title,
        "category": category,
        "raw_content": raw_body[:12000],
        "sources": json.dumps(sources, ensure_ascii=False),
        "manual_notes": existing_manual_notes[:2000],
        "analysis": "（内嵌分析模式：请在输出前自行评估素材质量，如素材不足请在对应章节标注。如有冲突或矛盾点，在关键信息中注明。）",
        "股票名称": _stock_name_hint,
        "股票代码": _stock_code_hint,
        "today_date": _today,
    }
    # Safe format: only substitute known keys, leave unmatched {placeholders} as-is
    # This handles template examples (e.g. {一句话定位}) that are not intended for substitution
    def _safe_substitute(text, kw):
        for k, v in kw.items():
            text = text.replace("{" + k + "}", str(v))
        return text
    prompt = _safe_substitute(template, _fmt_kwargs)
    # Compile core rule: read-then-compile
    if existing_body:
        prompt += (
            "\n\n【编译核心规则 — 先读再编译】\n"
            "本次编译为增量更新模式。raw 素材中已包含已有 compiled 页面的完整内容。"
            "你必须：\n"
            "1. 完整保留已有 compiled 页面的所有 section，不可丢弃任何已有章节或内容。\n"
            "2. 将新 raw 素材整合到已有页面中：新信息追加到对应 section，矛盾信息标注冲突。\n"
            "3. 如已有页面没有新素材涉及的内容，原样保留，不做删减。\n"
            "4. 不可执行覆盖式重写——输出必须是「已有内容 + 新增量」的合并结果。\n"
        )
    # Fix 6: inject target stock identity into prompt for cross-stock filtering
    if _stock_code_hint:
        prompt += (
            f"\n\n【编译约束】以下 raw 中只有与 {_stock_name_hint}"
            f"({_stock_code_hint}) 直接相关的段落可以编译，"
            f"其他公司的招股书、行业综合分析、跨股票资讯必须忽略。"
        )
    # Prefill technique: the model starts from `# `, immediately outputting the
    # title heading. This prevents LLM preamble/thinking text generation.
    return prompt + "\n# "


def _heuristic_compile(title: str, category: str, raw_body: str, sources: list[str]) -> str:
    raise RuntimeError("_heuristic_compile is forbidden at runtime. All compilation must use LLM.")


def _has_markdown_heading(body: str, heading: str) -> bool:
    pattern = re.compile(rf"^##\s+{re.escape(heading)}\s*$", re.MULTILINE)
    return bool(pattern.search(body or ""))


def _normalize_source_heading_aliases(body: str) -> str:
    """Normalize source-section aliases without changing generated facts."""
    if not body:
        return body
    alias_pattern = "|".join(re.escape(alias) for alias in SOURCE_HEADING_ALIASES)
    return re.sub(
        rf"^##\s*(?:{alias_pattern})(?:\s+\[S\d+\])?\s*$",
        "## 来源锚点",
        body,
        flags=re.MULTILINE,
    )


def _source_anchor_lines(source_infos: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for idx, item in enumerate(source_infos, start=1):
        raw_path = item.get("raw_path")
        raw_ref = _wiki_relative(raw_path) if isinstance(raw_path, Path) else str(raw_path or "").strip()
        title = str(item.get("title") or Path(raw_ref).stem or f"S{idx}").strip()
        category = str(item.get("category") or "").strip() or "未分类"
        link_target = _obsidian_link_target(raw_ref)
        if link_target:
            lines.append(f"- [S{idx}] [[{link_target}|{title}]] — `{raw_ref}` — 原始分类：{category}")
        else:
            lines.append(f"- [S{idx}] {title} — 原始分类：{category}")
    return lines


def _stock_source_anchor_lines(loaded_files: list[dict[str, Any]]) -> list[str]:
    """Compact stock source anchors: `- [Sx] {title}` (no path/category noise)."""
    lines: list[str] = []
    for idx, item in enumerate(loaded_files, start=1):
        raw_ref = _wiki_relative(item["raw_path"]) if item.get("raw_path") else ""
        title = str(item.get("title") or Path(raw_ref).stem or f"S{idx}").strip()
        # 2026-06-11: short format only — no path, no 原始分类
        # (already kept in frontmatter sources list and prose body)
        lines.append(f"- [S{idx}] {title}")
    return lines


def _append_to_markdown_heading(body: str, heading: str, addition: str) -> str:
    pattern = re.compile(rf"^##\s+{re.escape(heading)}\s*$", re.MULTILINE)
    match = pattern.search(body)
    if not match:
        return body.rstrip() + f"\n\n## {heading}\n\n{addition.strip()}\n"
    next_heading = re.search(r"^##\s+", body[match.end():], re.MULTILINE)
    insert_at = match.end() + next_heading.start() if next_heading else len(body)
    return body[:insert_at].rstrip() + "\n\n" + addition.strip() + "\n\n" + body[insert_at:].lstrip()


def replace_section(body: str, heading: str, new_content: str) -> str:
    """Replace content under ``## heading`` with *new_content*.

    Idempotent: replacing with the same content yields the same result.
    If the heading doesn't exist, appends a new section.
    """
    heading_re = re.compile(rf"^##\s+{re.escape(heading)}[ \t]*$", re.MULTILINE)
    match = heading_re.search(body)
    if not match:
        return body.rstrip() + f"\n\n## {heading}\n\n{new_content.strip()}\n"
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


_NORMALIZE_DEDUP_RE = re.compile(r"[\s\d\[\]\u3010\u3011()\uff08\uff09\u300c\u300d\u201c\u201d::\uff1a\uff0c\u3002.!\uff01?\uff1f\-\u2014+/\u5e74\u6708\u65e5]")


def _normalize_text_for_dedup(text: str) -> str:
    """Normalize text for dedup comparison: strip whitespace, digits, punct."""
    return _NORMALIZE_DEDUP_RE.sub("", text.lower()).strip()


def _markdown_heading_content(body: str, heading: str) -> str:
    pattern = re.compile(rf"^##\s+{re.escape(heading)}\s*$", re.MULTILINE)
    match = pattern.search(body or "")
    if not match:
        return ""
    next_heading = re.search(r"^##\s+", body[match.end():], re.MULTILINE)
    end = match.end() + next_heading.start() if next_heading else len(body)
    return body[match.end():end].strip()


def _heading_has_substantive_content(body: str, heading: str) -> bool:
    content = _markdown_heading_content(body, heading)
    if not content:
        return False
    return bool(re.sub(r"<!--.*?-->", "", content, flags=re.DOTALL).strip())


def _normalize_timeline_date(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    match = TIMELINE_DATE_RE.search(text)
    if not match:
        return None
    try:
        parsed = datetime(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None
    return parsed.date().isoformat()


def _clean_timeline_summary(line: str, *, fallback: str) -> str:
    cleaned = re.sub(r"\s+", " ", line.strip().strip("|")).strip()
    cleaned = re.sub(r"^[-*]\s+", "", cleaned)
    cleaned = cleaned or fallback
    if len(cleaned) > 180:
        cleaned = cleaned[:177].rstrip() + "..."
    return cleaned


def _timeline_events_from_sources(source_infos: list[dict[str, Any]], *, limit: int = 16) -> list[str]:
    events: list[tuple[str, int, str]] = []
    seen: set[tuple[str, str]] = set()
    for idx, item in enumerate(source_infos, start=1):
        raw_path = item.get("raw_path")
        raw_ref = _wiki_relative(raw_path) if isinstance(raw_path, Path) else str(raw_path or "").strip()
        title = str(item.get("title") or Path(raw_ref).stem or f"S{idx}").strip()
        link_target = _obsidian_link_target(raw_ref)
        source_link = f"[[{link_target}|{title}]]" if link_target else title
        fallback = f"{title}（来源：[S{idx}] {source_link}）"
        frontmatter = item.get("frontmatter")
        if isinstance(frontmatter, dict):
            for key in TIMELINE_DATE_FIELDS:
                normalized = _normalize_timeline_date(frontmatter.get(key))
                if normalized:
                    summary = _clean_timeline_summary(f"{key}: {frontmatter.get(key)}", fallback=fallback)
                    dedupe_key = (normalized, summary)
                    if dedupe_key not in seen:
                        seen.add(dedupe_key)
                        events.append((normalized, idx, f"- {normalized} — {summary}（来源：[S{idx}] {source_link}）"))
                    break

        for raw_line in str(item.get("body") or "").splitlines():
            # 2026-06-11: filter out personal securities trading ledger rows
            if _is_trade_flow_line(raw_line):
                continue
            normalized = _normalize_timeline_date(raw_line)
            if not normalized:
                continue
            summary = _clean_timeline_summary(raw_line, fallback=fallback)
            dedupe_key = (normalized, summary)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            events.append((normalized, idx, f"- {normalized} — {summary}（来源：[S{idx}] {source_link}）"))
            if len(events) >= limit:
                break
        if len(events) >= limit:
            break
    return [line for _, _, line in sorted(events, key=lambda item: (item[0], item[1], item[2]))[:limit]]


def _coerce_str_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple, set)):
        values = value
    else:
        values = [value]
    result: list[str] = []
    for item in values:
        text = str(item).strip().strip('"').strip("'")
        if text:
            result.append(text)
    return result


def _ensure_source_anchors(generated: str, source_infos: list[dict[str, Any]]) -> str:
    """Idempotently rebuild 来源锚点 section with all source anchors.

    Uses replace_section to avoid accumulated duplicates on re-compile.
    """
    if not source_infos:
        return generated
    source_lines = _source_anchor_lines(source_infos)
    return replace_section(generated, "来源锚点", "\n".join(source_lines))


def _ensure_category_section(generated: str, category: str) -> str:
    addition = f"- 当前板块：{category}"
    if not _has_markdown_heading(generated, "板块归类"):
        return generated.rstrip() + f"\n\n## 板块归类\n\n{addition}\n"
    if not _heading_has_substantive_content(generated, "板块归类"):
        return _append_to_markdown_heading(generated, "板块归类", addition)
    return generated


def _ensure_semantic_risk_section(generated: str) -> str:
    if _has_markdown_heading(generated, "冲突与待核实") and _heading_has_substantive_content(generated, "冲突与待核实"):
        return generated
    if any(term in generated for term in SEMANTIC_RISK_TERMS):
        addition = "- 正文包含风险词，建议人工核实并记录。"
        if _has_markdown_heading(generated, "冲突与待核实"):
            return _append_to_markdown_heading(generated, "冲突与待核实", addition)
        return generated.rstrip() + "\n\n## 冲突与待核实\n\n" + addition + "\n"
    return generated


def _ensure_thesis_section(text: str) -> str:
    """Legacy thesis section stub. 2026-06-11: V3 pages no longer auto-add this.

    Kept for backward compatibility with legacy wiki pages. New V3-compiled
    stock pages should not include the 当前有效结论 placeholder section.
    """
    # If the section already exists, fill missing sub-items idempotently
    if _has_markdown_heading(text, "当前有效结论"):
        additions: list[str] = []
        if "### 看多逻辑" not in text:
            additions.append("### 看多逻辑\n- 素材不足，等待新增 raw 证据补充。")
        if "### 风险因素" not in text:
            additions.append("### 风险因素\n- 暂无自动识别风险。")
        if "### 退出条件" not in text:
            additions.append("### 退出条件\n- 素材不足，等待人工补充。")
        if not additions:
            return text
        return _append_to_markdown_heading(text, "当前有效结论", "\n\n".join(additions))
    # Don't add new 当前有效结论 section — V3 pages don't need this stub
    return text


def _remove_cross_link_subsection(text: str) -> str:
    """Remove existing 自动交叉链接 subsection to allow idempotent rebuild."""
    pattern = re.compile(
        r"^###\s+自动交叉链接\s*\n.*?(?=^##|^###|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    return pattern.sub("", text)


def _build_candidate_related_pages(
    *,
    target_root: Path,
    target_path: Path,
    category: str,
    frontmatter: dict[str, Any],
    stock_code: str | None = None,
) -> list[dict[str, Any]]:
    """Build a candidate list of related pages for LLM enrich to select from.

    Returns list of dicts, each with keys: target (page link), reason (auto-detected).
    """
    from .renderer import _obsidian_link_target, _compiled_page_link

    pages: list[dict[str, Any]] = []
    seen_targets: set[str] = set()

    def add(label: str, path: Path) -> None:
        if not path.exists() or path == target_path:
            return
        link = _compiled_page_link(path)
        p_target = _obsidian_link_target(_wiki_relative(path))
        if not p_target or p_target in seen_targets:
            return
        seen_targets.add(p_target)
        pages.append({
            "target": link,
            "reason": label,
            "path": str(path),
        })

    add("领域索引", target_root / "index.md")
    category_readme = target_root / category / "README.md" if category else None
    if category_readme and category_readme.exists():
        add("分类索引", category_readme)
    else:
        category_index = target_root / category / "index.md" if category else None
        if category_index:
            add("分类索引", category_index)

    # Related stocks from frontmatter
    for stock_ref in _coerce_str_list(frontmatter.get("related_stocks"))[:30]:
        stock_page = target_root / "个股分析" / f"{stock_ref}.md"
        if stock_page.exists():
            add("关联个股", stock_page)

    return pages


def _enrich_compiled_body(
    generated: str,
    *,
    target_root: Path,
    target_path: Path,
    category: str,
    frontmatter: dict[str, Any],
    source_infos: list[dict[str, Any]],
    stock_code: str | None = None,
    config: object | None = None,
) -> str:
    """Add deterministic wiki links and dated timeline entries before writing.

    2026-06-11: When *stock_code* is set, 来源锚点 was already written by
    ``_ensure_stock_canonical_sections`` using the short format. Re-running
    the legacy ``_ensure_source_anchors`` here would overwrite it with the
    verbose path/category format, so we skip that step for stock pages.

    When *config* has llm_enrich_enabled=True (or env WIKI_COMPILE_LLM_ENRICH=1),
    uses LLM to generate source anchors, timeline, related links instead of
    script-generated candidate lists.
    """
    from .llm_stages import llm_enrich_links
    from ._shared import get_llm_enrich_enabled

    llm_enrich_active = get_llm_enrich_enabled(config)

    if llm_enrich_active:
        # Build candidate source list
        candidate_sources = []
        for idx, item in enumerate(source_infos, start=1):
            raw_ref = _wiki_relative(item["raw_path"]) if item.get("raw_path") else ""
            candidate_sources.append({
                "ref": f"S{idx}",
                "raw_path": raw_ref,
                "title": str(item.get("title") or Path(raw_ref).stem or f"S{idx}").strip(),
                "category": str(item.get("category") or "").strip() or "未分类",
                "type": str(item.get("frontmatter", {}).get("type", "") or "").strip(),
                "date": str(item.get("frontmatter", {}).get("event_date", item.get("frontmatter", {}).get("published_at", "")) or "").strip(),
            })

        # Build candidate related pages list
        candidate_related_pages = _build_candidate_related_pages(
            target_root=target_root,
            target_path=target_path,
            category=category,
            frontmatter=frontmatter,
            stock_code=stock_code,
        )

        # Build raw dates from source_infos
        raw_dates = []
        for item in source_infos:
            fm = item.get("frontmatter", {}) or {}
            for key in TIMELINE_DATE_FIELDS:
                val = fm.get(key)
                if val:
                    raw_dates.append({"date": str(val), "source": str(fm.get("title", ""))})
                    break

        enrich_result = llm_enrich_links(
            compiled_body=generated,
            candidate_sources=candidate_sources,
            candidate_related_pages=candidate_related_pages,
            raw_dates=raw_dates,
        )

        text = _normalize_source_heading_aliases(generated.strip())

        # Replace source anchors section
        if enrich_result.get("source_anchors"):
            anchor_lines = []
            for anchor in enrich_result["source_anchors"]:
                ref = str(anchor.get("ref", ""))
                desc = str(anchor.get("description", ""))
                rel = str(anchor.get("relation", ""))
                line = f"- [{ref}] {desc}"
                if rel:
                    line += f"（{rel}）"
                anchor_lines.append(line)
            if anchor_lines:
                text = replace_section(text, "来源锚点", "\n".join(anchor_lines))

        # Replace timeline section
        if enrich_result.get("timeline"):
            timeline_lines = []
            for entry in enrich_result["timeline"]:
                date = str(entry.get("date", ""))
                event = str(entry.get("event", ""))
                sig = str(entry.get("significance", ""))
                line = f"- {date} — {event}"
                if sig:
                    line += f"（{sig}）"
                timeline_lines.append(line)
            if timeline_lines:
                timeline_content = "### 自动提取时间线\n\n" + "\n".join(timeline_lines)
                text = replace_section(text, "时间线", timeline_content)

        # Replace related links section
        if enrich_result.get("related_links"):
            link_lines = []
            for link in enrich_result["related_links"]:
                target = str(link.get("target", ""))
                reason = str(link.get("reason", ""))
                line = f"- {target}"
                if reason:
                    line += f" — {reason}"
                link_lines.append(line)
            if link_lines:
                addition = "### 自动交叉链接\n\n" + "\n".join(link_lines)
                if _has_markdown_heading(text, "关联知识"):
                    text = _remove_cross_link_subsection(text)
                    text = _append_to_markdown_heading(text, "关联知识", addition)
                else:
                    text = text.rstrip() + "\n\n## 关联知识\n\n" + addition + "\n"

        # Add conflicts section
        if enrich_result.get("conflicts"):
            conflict_lines = []
            for conflict in enrich_result["conflicts"]:
                fact = str(conflict.get("fact", ""))
                sources = conflict.get("sources", [])
                resolution = str(conflict.get("resolution", ""))
                sources_str = " / ".join(str(s) for s in sources)
                line = f"- {fact}（来源：{sources_str}）"
                if resolution:
                    line += f" → {resolution}"
                conflict_lines.append(line)
            if conflict_lines:
                text = replace_section(text, "冲突与待核实", "\n".join(conflict_lines))

        text = _ensure_category_section(text, category)
        _enrich_log = {
            "source_anchors": len(enrich_result.get("source_anchors", [])),
            "timeline_entries": len(enrich_result.get("timeline", [])),
            "related_links": len(enrich_result.get("related_links", [])),
            "conflicts": len(enrich_result.get("conflicts", [])),
        }
        LOGGER.info("_enrich_compiled_body: LLM enrich: %s", _enrich_log)
        return text.strip() + "\n"

    # Original script-based enrichment (unchanged)
    if stock_code:
        # Stock pages: 来源锚点 already done in _ensure_stock_canonical_sections
        text = _normalize_source_heading_aliases(generated.strip())
    else:
        text = _ensure_source_anchors(_normalize_source_heading_aliases(generated.strip()), source_infos)
    text = _ensure_category_section(text, category)

    timeline_lines = _timeline_events_from_sources(source_infos)
    if timeline_lines:
        timeline_content = "### 自动提取时间线\n\n" + "\n".join(timeline_lines)
        text = replace_section(text, "时间线", timeline_content)

    cross_link_lines = _build_cross_link_lines(
        target_root=target_root,
        target_path=target_path,
        category=category,
        frontmatter=frontmatter,
        stock_code=stock_code,
    )
    cross_link_lines = [line for line in cross_link_lines if line not in text]
    if cross_link_lines:
        addition = "### 自动交叉链接\n\n" + "\n".join(cross_link_lines)
        if _has_markdown_heading(text, "关联知识"):
            # Remove existing 自动交叉链接 subsection to prevent duplication
            text = _remove_cross_link_subsection(text)
            text = _append_to_markdown_heading(text, "关联知识", addition)
        else:
            text = text.rstrip() + "\n\n## 关联知识\n\n" + addition + "\n"

    text = _ensure_semantic_risk_section(text)

    return text.strip() + "\n"


# Standard canonical_stock sections (领益智造模板)
_CANONICAL_STOCK_REQUIRED_SECTIONS = [
    "公司概况",
    "核心业务与竞争力",
    "财务数据",
    "估值",
    "成长路径与目标",
    "风险因素",
    "时间线",
    "来源锚点",
    "关联知识",
    "冲突与待核实",
    "Manual Notes",
]


def _ensure_stock_canonical_sections(generated: str, loaded_files: list[dict[str, Any]]) -> str:
    """Keep canonical stock pages readable in Obsidian and traceable by tools.

    2026-06-11: V3 template uses 5 chapter headings (这家公司靠什么赚钱 / 现在赚得
    怎么样 / 未来增长点在哪 / 有什么风险 / 现在值得关注吗). The legacy skeleton
    (公司概况/核心业务与竞争力/财务数据/估值/成长路径与目标/风险因素) is only
    appended when the LLM output is empty/legacy. For V3-compiled pages we keep
    来源锚点/时间线/关联知识/冲突与待核实/Manual Notes but skip the legacy
    skeleton to avoid polluting the page with empty placeholder sections.

    Uses replace_section for idempotent writes on deterministic sections
    to prevent accumulated duplicates on re-compile.
    """
    text = _normalize_source_heading_aliases(generated.strip())
    source_lines = _stock_source_anchor_lines(loaded_files)
    additions: list[str] = []

    # Detect whether this looks like a V3-compiled page (5 main chapter headings).
    v3_headings = (
        "这家公司靠什么赚钱",
        "现在赚得怎么样",
        "未来增长点在哪",
        "有什么风险",
        "现在值得关注吗",
    )
    v3_hits = sum(1 for h in v3_headings if _has_markdown_heading(text, h))
    is_v3_page = v3_hits >= 3

    # 来源锚点: idempotent rebuild via replace_section
    text = replace_section(text, "来源锚点", "\n".join(source_lines))

    # 时间线: create if missing (enrich will fill details)
    if not _has_markdown_heading(text, "时间线"):
        additions.append(
            "## 时间线\n\n"
            + "\n".join(
                f"- [S{idx}] {_wiki_relative(item['raw_path'])}"
                for idx, item in enumerate(loaded_files, start=1)
            )
        )

    # 关联知识: ensure exists
    if not _has_markdown_heading(text, "关联知识"):
        additions.append(
            "## 关联知识\n\n"
            "- 领域索引: [[finance/compiled/index|FINANCE Compiled 索引]]\n"
            "- 分类索引: [[finance/compiled/个股分析/README|个股分析索引]]"
        )

    # 冲突与待核实: ensure exists
    if not _has_markdown_heading(text, "冲突与待核实"):
        additions.append("## 冲突与待核实\n\n- 暂无。如 raw 之间出现口径不一致，优先在此保留并标注来源编号。")
    elif not _heading_has_substantive_content(text, "冲突与待核实"):
        text = replace_section(
            text,
            "冲突与待核实",
            "- 暂无。如 raw 之间出现口径不一致，优先在此保留并标注来源编号。",
        )

    # Manual Notes: ensure exists (this is the freeform user-annotation slot)
    if not _has_markdown_heading(text, "Manual Notes"):
        additions.append("## Manual Notes")

    # 2026-06-11: Only append legacy skeleton sections when the LLM output
    # does NOT look like a V3 page. For V3-compiled pages, those skeleton
    # headings are redundant and pollute the page with empty placeholder rows.
    if not is_v3_page:
        missing = [s for s in _CANONICAL_STOCK_REQUIRED_SECTIONS
                   if not _has_markdown_heading(text, s) and s not in (
                       "时间线", "关联知识", "冲突与待核实", "Manual Notes",
                   )]
        if missing:
            additions.append(f"## 待补充章节\n\n以下章节素材不足：{', '.join(missing)}。")

    if additions:
        text = text.rstrip() + "\n\n" + "\n\n".join(additions)
    return text.strip() + "\n"


def _normalize_generated(title: str, generated: str) -> str:
    """Strip code fences, thinking artifacts, and LLM internal monologue.

    The model may output thinking preamble ("好的，用户需要我作为...", etc.)
    after the # title line but before the actual ## 摘要 section.
    This function strips everything up to the first expected section heading.

    With the prefill technique (`# ` appended to prompt), the model output
    should start directly with the title heading. Only minimal cleanup needed.
    """
    text = generated.strip()
    # Strip code fence wrappers if present
    text = re.sub(r"^```(?:markdown)?\s*\n?", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\n?```\s*$", "", text)

    # Ensure output starts with a heading
    if not text.startswith("#"):
        # Model ignored prefill — strip preamble up to first heading
        match = re.search(r"^#\s", text, re.MULTILINE)
        if match:
            text = text[match.start():]

    # Strip LLM thinking/narrative that appears after # title but before ## 摘要
    # Pattern: # Title\n\n<thinking paragraph>\n\n## 摘要
    # We want: # Title\n\n## 摘要
    lines = text.split("\n")
    if len(lines) >= 3 and lines[0].startswith("# "):
        title_end = 1  # after # title line
        # Skip blank lines after title
        while title_end < len(lines) and not lines[title_end].strip():
            title_end += 1
        # If next non-blank line is NOT a section heading (##), strip intervening text
        if title_end < len(lines):
            line = lines[title_end].strip()
            if not line.startswith("##"):
                # We have thinking text between title and first section
                # Find first section heading ##
                section_start = None
                for i in range(title_end, len(lines)):
                    if re.match(r"^##\s", lines[i]):
                        section_start = i
                        break
                if section_start is not None:
                    # Rebuild: title + blank line + content from first section onward
                    text = "\n".join(lines[:1] + [""] + lines[section_start:])

    # LLMs sometimes repeat the page H1 inside section content. Keep the first
    # H1 and drop later H1 lines so downstream heading parsers see one title.
    normalized_lines: list[str] = []
    seen_h1 = False
    for line in text.split("\n"):
        if line.strip().startswith("# "):
            if seen_h1:
                continue
            seen_h1 = True
        normalized_lines.append(line)
    text = "\n".join(normalized_lines).strip()

    return _normalize_source_heading_aliases(text)


def _finance_category_allowed(category: str, config: DomainConfig) -> bool:
    return bool(category and category in config.categories)


def _finance_normalize_category(category: str, config: DomainConfig) -> str:
    normalized = get_classification_rules().finance_category_aliases().get(category, category)
    return normalized if _finance_category_allowed(normalized, config) else ""


def _domain_category_allowed(category: str, config: DomainConfig) -> bool:
    """Allow-list check for any domain (not just finance)."""
    return bool(category and category in config.categories)


def _ai_normalize_category(category: str, config: DomainConfig) -> str:
    """Mirror of _finance_normalize_category for the ai domain.

    Applies ai category_aliases then checks the ai allow-list. Returns "" when
    the category (even after alias resolution) is not a legal ai compiled
    category — caller should treat empty as pending to avoid ValueError in
    _compiled_target_path.
    """
    if config.domain != "ai":
        return ""
    rules = get_classification_rules()
    normalized = rules.domain_category_aliases("ai").get(category, category)
    return normalized if _domain_category_allowed(normalized, config) else ""


def _finance_has_stock_signal(raw_path: Path, title: str, fm: dict[str, Any] | None = None, body: str = "") -> bool:
    fm = fm or {}
    for key in ("stock_code", "security_code", "ticker", "code", "related_stocks", "related_stock", "stocks"):
        value = fm.get(key)
        if isinstance(value, (list, tuple)):
            value = " ".join(str(item or "") for item in value)
        if FINANCE_STOCK_REF_RE.search(str(value or "")):
            return True
    strong_text = " ".join(
        str(item or "")
        for item in (
            raw_path.stem,
            title,
            fm.get("title"),
            fm.get("source_title"),
        )
    )
    if FINANCE_STOCK_REF_RE.search(strong_text):
        return True
    # 港股/北交所/无后缀纯数字代码 (01651/04335 等): stem 整体纯数字, 或括号/后缀形态
    if FINANCE_STOCK_DIGIT_STEM_RE.match(raw_path.stem):
        return True
    if FINANCE_STOCK_LOOSE_RE.search(strong_text):
        return True
    source_type = str(fm.get("source_type") or fm.get("type") or "").lower()
    if "stock" in source_type or "个股" in source_type:
        return True
    return bool(FINANCE_STOCK_REF_RE.search((body or "")[:1200]))


def _finance_subcategory_strong_match(
    raw_path: Path,
    title: str,
    subcategory: str | None,
    category: str | None = None,
) -> bool:
    if not subcategory:
        return False
    strong_haystack = f"{raw_path.name} {title}".lower()
    tokens = [subcategory, *_subcategory_path_parts(subcategory)]
    if category:
        tokens.extend(_subcategory_keyword_map(category).get(subcategory, ()))
    return any(token and token.lower() in strong_haystack for token in tokens)


def _finance_frontmatter_hint(fm: dict[str, Any] | None) -> str:
    fm = fm or {}
    values: list[str] = []
    for key in ("tags", "concepts", "concept", "industry", "sector", "theme", "subcategory"):
        raw = fm.get(key)
        if isinstance(raw, (list, tuple, set)):
            values.extend(str(item).strip() for item in raw if str(item).strip())
        elif raw:
            values.append(str(raw).strip())
    return " ".join(values)


def _finance_raw_parent_category(raw_path: Path, raw_root: Path, title: str, body: str, config: DomainConfig) -> str:
    path_text = raw_path.as_posix()
    if "新能源" in path_text or "光伏" in path_text:
        return "新能源"
    """Return a standard Finance category inferred from the raw path only.

    This preserves the compile priority chain (CLI > frontmatter > raw parent >
    infer_category) while preventing source subdirectories such as cls/cninfo
    from leaking into compiled/ as categories.
    """
    try:
        rel_parts = raw_path.relative_to(raw_root).parts
    except ValueError:
        rel_parts = raw_path.parts
    parent_names = list(rel_parts[:-1])
    if not parent_names:
        return ""

    haystack = f"{raw_path.name} {title} {body[:1600]}".lower()
    rules = get_classification_rules()
    source_category_map = rules.finance_source_category_map()
    category_aliases = rules.finance_category_aliases()
    source_special = rules.finance_source_special()
    for part in reversed(parent_names):
        if part in source_special:
            special = source_special[part]
            stock_tokens = [str(token).lower() for token in special.get("stock_tokens", [])]
            if any(token in haystack for token in stock_tokens):
                return str(special.get("stock_category") or "").strip()
            return str(special.get("default_category") or "").strip()
        if part in source_category_map:
            return source_category_map[part]

    for part in parent_names:
        if part in config.categories:
            if part == "个股分析" and not _finance_has_stock_signal(raw_path, title, body=body):
                continue
            return part
        if part in category_aliases:
            resolved = category_aliases[part]
            if resolved == "个股分析" and not _finance_has_stock_signal(raw_path, title, body=body):
                continue
            if _finance_category_allowed(resolved, config):
                return resolved
    return ""


def _ai_raw_parent_category(raw_path: Path, raw_root: Path, config: DomainConfig) -> str:
    """Infer an ai-domain compiled category from the raw path.

    Mirrors _finance_raw_parent_category but for the ai domain. Uses
    ai.source_category_map and ai.category_aliases (from wiki_classification.yaml)
    to map raw subdirectory names to legal ai compiled categories. Returns "" when
    no mapping applies, so the caller can fall back to infer_category / pending.
    """
    try:
        rel_parts = raw_path.relative_to(raw_root).parts
    except ValueError:
        rel_parts = raw_path.parts
    parent_names = list(rel_parts[:-1])
    if not parent_names:
        return ""
    rules = get_classification_rules()
    source_category_map = rules.domain_source_category_map("ai")
    category_aliases = rules.domain_category_aliases("ai")
    # 1. explicit source_category_map (highest priority)
    for part in reversed(parent_names):
        if part in source_category_map:
            mapped = source_category_map[part]
            if _domain_category_allowed(mapped, config):
                return mapped
    # 2. direct allow-list hit
    for part in parent_names:
        if part in config.categories:
            return part
    # 3. alias resolution
    for part in parent_names:
        if part in category_aliases:
            resolved = category_aliases[part]
            if _domain_category_allowed(resolved, config):
                return resolved
    return ""


def _resolve_category(config: DomainConfig, raw_path: Path, raw_root: Path, title: str, fm: dict[str, Any], body: str, category: str | None) -> str:
    if config.domain == "finance":
        fm_category = str(fm.get("category") or "").strip()
        if fm_category and not _finance_normalize_category(fm_category, config):
            return FINANCE_PENDING_CATEGORY
        path_text = raw_path.as_posix()
        haystack = f"{path_text} {title} {body[:1600]}".lower()
        if "宏观研究" in path_text:
            return "宏观研究"
        if "新能源" in path_text or "光伏" in path_text:
            return "新能源"
        if "QMT实盘" in path_text or "QMT实盘" in title:
            return "交易规则"
        if "个股分析" in path_text and _finance_has_stock_signal(raw_path, title, fm, body):
            return "个股分析"
        if any(token in haystack for token in ("商业航天", "火箭", "卫星", "船舶")):
            return "高端制造"
        # AI应用 → AI算力 仅在 raw 来源本身就是 AI算力/AI板块, 或标题明确为
        # "AI应用" 时才强制归并; 否则交给下方 parent_category 分支按 raw 目录强映射
        # 分类 (避免正文偶现 "ai"+"应用" 字样的无关新闻被劫持进 AI算力,
        # 2026-06-30 修复)。
        title_ai_app = "ai应用" in title.lower() or ("ai" in title.lower() and "应用" in title)
        path_ai_src = ("AI算力" in path_text) or ("AI板块" in path_text)
        if path_ai_src and (("ai" in haystack and "应用" in haystack) or title_ai_app):
            return "AI算力"
    if category:
        if config.domain == "finance":
            return _finance_normalize_category(category, config) or FINANCE_PENDING_CATEGORY
        if config.domain == "ai":
            return _ai_normalize_category(category, config) or AI_PENDING_CATEGORY
        return category
    fm_category = str(fm.get("category") or "").strip()
    if fm_category:
        if config.domain == "finance":
            normalized = _finance_normalize_category(fm_category, config)
            if normalized == "个股分析" and not _finance_has_stock_signal(raw_path, title, fm, body):
                normalized = ""
                concept_candidate = _finance_concept_candidate(raw_path, title, body, config=config)
                if concept_candidate:
                    return concept_candidate[0]
            if normalized:
                concept_candidate = _finance_concept_candidate(raw_path, title, body, config=config)
                normalized_subcategory = _infer_subcategory(raw_path, normalized, title, body)
                if (
                    concept_candidate
                    and concept_candidate[0] != normalized
                    and normalized in {"宏观研究"}
                    and not _finance_subcategory_strong_match(raw_path, title, normalized_subcategory, normalized)
                ):
                    return concept_candidate[0]
                return normalized
            return FINANCE_PENDING_CATEGORY
        if config.domain == "ai":
            return _ai_normalize_category(fm_category, config) or AI_PENDING_CATEGORY
        return fm_category
    if config.domain == "finance":
        parent_category = _finance_raw_parent_category(raw_path, raw_root, title, body, config)
        if parent_category:
            if parent_category in FINANCE_PATH_STRICT_CATEGORIES:
                return parent_category
            if parent_category == "个股分析" and _finance_has_stock_signal(raw_path, title, fm, body):
                return parent_category
            parent_subcategory = _infer_subcategory(raw_path, parent_category, title, body)
            # 非概念页板块 (每日信息汇总/政策/散户情绪/方法论/个股分析 等, 无 concept_wikis)
            # 的 parent 一旦由 source_category_map 强映射确定, 不应被正文弱命中的
            # concept_candidate 覆盖 —— 否则正文偶现 "算力"/"芯片" 的新闻会被劫持进
            # AI算力 等概念板块 (2026-06-30 修复: 概念弱匹配不覆盖强映射 parent)。
            parent_is_concept_category = bool(
                get_classification_rules().finance_subcategories().get(parent_category)
            )
            if parent_subcategory or not parent_is_concept_category:
                return parent_category
            concept_candidate = _finance_concept_candidate(raw_path, title, body, config=config)
            if _finance_subcategory_strong_match(raw_path, title, parent_subcategory, parent_category):
                return parent_category
            if concept_candidate and concept_candidate[0] != parent_category:
                return concept_candidate[0]
            if concept_candidate:
                return concept_candidate[0]
            return parent_category
    else:
        # ai / reading 域: 用域专属的 raw parent 映射 (source_category_map/aliases)
        # 替代裸父目录名, 避免野目录父名被原样当 category → ValueError。
        if config.domain == "ai":
            parent_category = _ai_raw_parent_category(raw_path, raw_root, config)
        else:
            parent_category = raw_path.parent.name if raw_path.parent.name not in ("raw",) else ""
    if config.domain == "finance":
        concept_candidate = _finance_concept_candidate(raw_path, title, body, config=config)
        if concept_candidate:
            return concept_candidate[0]
        inferred = parent_category or infer_category(config.domain, raw_path, title, body)
        normalized = _finance_normalize_category(inferred, config)
        if normalized:
            return normalized
        return FINANCE_PENDING_CATEGORY
    if config.domain == "ai":
        # ai 域补 pending 兜底: parent/infer 结果不在 ai allow-list → 落 pending
        # (不落盘、不报错), 与 finance 行为对齐。此前 ai 域无此兜底, 野目录直接 ValueError。
        inferred = parent_category or infer_category(config.domain, raw_path, title, body)
        normalized = _ai_normalize_category(inferred, config)
        if normalized:
            return normalized
        return AI_PENDING_CATEGORY
    inferred = parent_category or infer_category(config.domain, raw_path, title, body)
    return inferred


def _path_part_options(value: str) -> list[tuple[str, ...]]:
    normalized = value.replace("\\", "/").strip("/")
    if not normalized:
        return []
    return [tuple(part for part in normalized.split("/") if part)]


def _match_path_parts(parts: tuple[str, ...], candidate: tuple[str, ...], start: int) -> bool:
    end = start + len(candidate)
    return end <= len(parts) and parts[start:end] == candidate


def _finance_category_path_options(category: str) -> list[tuple[str, ...]]:
    labels = [category]
    category_aliases = get_classification_rules().finance_category_aliases()
    labels.extend(
        alias
        for alias, canonical in category_aliases.items()
        if canonical == category
    )
    options: list[tuple[str, ...]] = []
    for label in labels:
        for option in _path_part_options(label):
            if option not in options:
                options.append(option)
    return options


def _subcategory_path_parts(subcategory: str) -> tuple[str, ...]:
    return tuple(part for part in subcategory.replace("\\", "/").strip("/").split("/") if part)


FINANCE_CONCEPT_ALIASES: dict[tuple[str, str], str] = {
    ("AI算力", "液冷散热"): "液冷",
    ("AI算力", "综合/液冷散热"): "液冷",
    ("AI算力", "高速铜连接"): "铜缆高速连接",
    ("AI算力", "铜连接"): "铜缆高速连接",
}


def _finance_concept_wiki_stem(category: str, subcategory: str | None) -> str | None:
    if not subcategory:
        return None
    normalized = subcategory.replace("\\", "/").strip("/")
    if not normalized:
        return None
    return FINANCE_CONCEPT_ALIASES.get((category, normalized)) or normalized.split("/")[-1]


def _subcategory_keyword_map(category: str) -> dict[str, tuple[str, ...]]:
    rules: dict[str, tuple[str, ...]] = {
        "券商研报": ("ima-", "研报", "证券研究", "行业专题", "深度报告", "白皮书", "research report"),
        "每日资讯": ("news_data", "daily-news", "每日资讯", "盘前资讯", "早报", "快讯"),
        "每日复盘": ("每日复盘", "交易总结", "交易汇总", "盘后", "复盘"),
        "题材轮动": ("题材", "轮动", "热点", "概念"),
        "资金流向": ("资金流向", "资金", "北向", "成交额"),
        "宏观经济": ("宏观", "gdp", "cpi", "pmi", "利率", "汇率", "经济数据", "央行"),
        "政策研判": ("政策", "监管", "国务院", "发改委", "证监会", "央行政策"),
        "AI芯片": ("ai芯片", "gpu", "hbm", "半导体", "先进封装", "晶圆", "算力芯片"),
        "光模块": ("光模块", "cpo", "光通信", "光器件", "硅光", "交换机"),
        "CPO": ("cpo", "共封装光学", "co-packaged optics"),
        "数据中心": ("数据中心", "idc", "pcb", "云计算", "算力中心"),
        "服务器": ("服务器", "机柜", "整机"),
        "AI服务器": ("ai服务器", "gpu服务器", "训练服务器", "推理服务器"),
        "算力租赁": ("算力租赁", "智算租赁", "gpu租赁", "算力服务"),
        "PCB": ("pcb", "印制电路板", "高多层板", "服务器板"),
        "铜缆高速连接": ("铜缆", "高速铜缆", "高速连接", "copper cable", "dac"),
        "HBM": ("hbm", "高带宽内存", "存储芯片"),
        "SiC第三代半导体": ("sic", "第三代半导体", "碳化硅"),
        "液冷": ("液冷", "冷板", "浸没式", "散热"),
        "玻璃基板": ("玻璃基板", "玻璃核心基板", "先进封装基板"),
        "铜箔": ("铜箔", "复合铜箔", "电解铜箔"),
        "AI产业": ("ai产业", "人工智能", "大模型", "ai应用", "智谱", "minimax"),
        "半导体": ("半导体", "芯片", "先进封装", "晶圆", "存储", "mlcc"),
        "新能源": ("新能源", "光伏", "锂电", "储能", "风电"),
        "消费": ("消费", "白酒", "零售", "电商", "食品饮料"),
        "医药": ("医药", "医疗", "biotech", "药", "cro", "cxo"),
        "通信": ("通信", "光通信", "运营商", "卫星互联网"),
        "周期": ("周期", "化工", "有色", "钢铁", "煤炭", "能源"),
        "机器人": ("机器人", "人形机器人", "具身", "灵巧手", "丝杠"),
        "军工": ("军工", "航天", "卫星", "火箭", "国防", "商业航天", "船舶", "大飞机", "航空"),
        "系统部署": ("部署", "环境", "安装", "上线", "配置"),
        "交易策略": ("策略", "择时", "信号", "买入", "卖出"),
        "风控": ("风控", "风险", "止损", "回撤"),
        "每日感悟": ("感悟", "日记", "每日感悟", "随想"),
    }
    allowed = get_classification_rules().finance_subcategories().get(category, [])
    return {subcategory: rules.get(subcategory, ()) for subcategory in allowed}


def _finance_concept_candidate(
    raw_path: Path,
    title: str = "",
    body: str = "",
    *,
    config: DomainConfig | None = None,
) -> tuple[str, str] | None:
    """Return a conservative Finance category/concept candidate from content."""
    # 路径A: tushare 反向映射优先
    tushare_result = _tushare_concept_route(title, body)
    if tushare_result:
        return tushare_result
    # 路径B: 受限正文匹配（仅≥5字非泛词概念）
    text_match_result = _tushare_concept_text_match(title, body)
    if text_match_result:
        return text_match_result
    rules = get_classification_rules()
    categories = set(config.categories) if config is not None else set(rules.domain_categories("finance"))
    strict_categories_in_path = categories.intersection(FINANCE_PATH_STRICT_CATEGORIES).intersection(raw_path.parts)
    if strict_categories_in_path:
        categories = strict_categories_in_path
    strong_haystack = f"{raw_path.name} {title}".lower()
    weak_haystack = str(body[:1600]).lower()
    matches: list[tuple[int, str, str]] = []

    industry_concepts = rules.finance_subcategories().get("AI算力", [])
    if (
        "AI算力" in categories
        and "AI产业" in industry_concepts
        and "ai" in strong_haystack
        and "应用" in strong_haystack
    ):
        return "AI算力", "AI产业"

    def match_score(token: str, *, label: bool) -> int:
        lowered = token.lower()
        if not lowered:
            return 0
        if lowered in strong_haystack:
            return len(token) + (100 if label else 60)
        if lowered in weak_haystack:
            return len(token) + (20 if label else 10)
        return 0

    for category, allowed in rules.finance_subcategories().items():
        if category not in categories:
            continue
        if category in FINANCE_PATH_STRICT_CATEGORIES and category not in raw_path.parts:
            continue
        keyword_map = _subcategory_keyword_map(category)
        for subcategory in allowed:
            sub_parts = _subcategory_path_parts(subcategory)
            label_tokens = [subcategory, *sub_parts]
            for token in label_tokens:
                score = match_score(token, label=True)
                if score:
                    matches.append((score, category, subcategory))
                    break
            else:
                for keyword in keyword_map.get(subcategory, ()):
                    if keyword.lower() in {"ima-", "研报", "证券研究", "行业专题", "深度报告", "白皮书", "报告"}:
                        continue
                    score = match_score(keyword, label=False)
                    if score:
                        matches.append((score, category, subcategory))
                        break
    if not matches:
        return None
    _score, category, subcategory = max(matches, key=lambda item: item[0])
    return category, subcategory


def _finance_category_is_pending(category: str | None) -> bool:
    return str(category or "").strip() == FINANCE_PENDING_CATEGORY


def _infer_subcategory(raw_path: Path, category: str, title: str = "", body: str = "") -> str | None:
    if category == "宏观研究" and any(token in f"{raw_path.name} {title} {body}" for token in ("券商", "研报")):
        return "券商研报"
    if category == "高端制造" and any(token in f"{raw_path.name} {title} {body}" for token in ("商业航天", "火箭", "卫星", "船舶")):
        return "军工"
    if category == "新能源" and "光伏" in raw_path.parts:
        return "光伏"
    """
    从 raw 文件路径推断 Finance 概念页。
    优先从路径格式 .../{大类}/{概念}/{文件名}.md 推断；若 raw
    暂时落在大类根目录，则用标题/文件名/正文前缀做保守关键词归类。
    返回概念名称，若无法推断则返回 None。
    """
    allowed = get_classification_rules().finance_subcategories().get(category, [])
    if not allowed:
        return None

    strong_haystack = f"{raw_path.name} {title}".lower()
    if category == "AI算力" and "AI产业" in allowed and "ai" in strong_haystack and "应用" in strong_haystack:
        return "AI产业"

    parts = raw_path.parts
    category_options = _finance_category_path_options(category)
    if not category_options:
        return None

    try:
        for i in range(len(parts)):
            category_match = next(
                (option for option in category_options if _match_path_parts(parts, option, i)),
                None,
            )
            if category_match is None:
                continue
            sub_start = i + len(category_match)
            if sub_start >= len(parts) or parts[sub_start] == raw_path.name:
                continue

            remaining = parts[sub_start:-1]
            for subcategory in allowed:
                sub_parts = _subcategory_path_parts(subcategory)
                if sub_parts and len(remaining) >= len(sub_parts) and remaining[:len(sub_parts)] == sub_parts:
                    return subcategory

            sub = parts[sub_start]
            allowed_prefixes = {
                item.replace("\\", "/").strip("/").split("/", 1)[0]
                for item in allowed
                if item.strip()
            }
            if sub in allowed_prefixes:
                return sub
    except (IndexError, ValueError):
        pass

    haystack = f"{raw_path.name} {title} {body[:1600]}".lower()
    for subcategory in allowed:
        sub_parts = _subcategory_path_parts(subcategory)
        label_tokens = [subcategory, *sub_parts]
        if any(token and token.lower() in haystack for token in label_tokens):
            return subcategory

    for subcategory, keywords in _subcategory_keyword_map(category).items():
        if any(keyword.lower() in haystack for keyword in keywords):
            return subcategory
    return None


def _apply_subcategory(frontmatter: dict[str, Any], subcategory: str | None) -> None:
    if subcategory:
        frontmatter["subcategory"] = subcategory
    else:
        frontmatter.pop("subcategory", None)


def _compiled_target_dir(target_root: Path, domain: str, category: str, subcategory: str | None = None) -> Path:
    """Return the compiled target directory for a category.

    Per rules/wiki/compile_prompts.md (lines 104-112), compiled directories
    must NOT create subdirectories beyond the top-level category. All concept
    pages are flattened into <category>/<concept>.md.
    
    SAFEGUARD: Raise error if subcategory would create deep path.
    """
    if subcategory:
        raise ValueError(
            f"Deep path detected: category={category}, subcategory={subcategory}. "
            f"Compiled directory must be flat. Do not pass subcategory to _compiled_target_dir."
        )
    return target_root / category


def _assert_category_allowed(
    domain: str,
    category: str,
    *,
    actual_category: str | None = None,
) -> None:
    """HARD WALL allow-list gate for compiled category directories.

    Extracted from _compiled_target_path so every write path (stock_merge
    concept, compiler plan concept, etc.) can enforce the same rule instead of
    re-implementing mkdir without the gate. Raises ValueError when the category
    is not in the domain's allow-list. Pending markers are passed through (they
    never land on disk — compiler clears target_candidates at plan stage).

    Args:
        domain: ai / finance / reading.
        category: the requested category (used as fallback for actual_category).
        actual_category: the real top-level dir extracted from a resolved path
            (parts[0]). When None, falls back to ``category``.
    """
    if domain not in ("ai", "finance", "reading"):
        return
    resolved = (actual_category or category or "").strip()
    if resolved in ("pending", FINANCE_PENDING_CATEGORY, AI_PENDING_CATEGORY):
        return
    allowed = get_classification_rules().domain_categories(domain)
    if allowed and resolved not in allowed:
        raise ValueError(
            f"compiled 目录 [{resolved}] 不在 {domain} 域 allow-list "
            f"(共 {len(allowed)} 个合法分类); 不准新建目录。"
            f"如需新增分类, 请先更新 index.md + wiki_classification.yaml 并获授权。"
        )


def _compiled_target_path(
    target_root: Path,
    domain: str,
    category: str,
    raw_path: Path,
    subcategory: str | None = None,
) -> Path:
    # 小作文/段子 归入「每日信息汇总」(2026-06-22 主公明确: 以 index.md 为准,
    # finance 只允许 index.md 列出的分类; 小作文是「每日信息汇总」的 alias)
    if domain == "finance" and category == "小作文":
        category = "每日信息汇总"
    target_dir = _compiled_target_dir(target_root, domain, category)
    if domain == "finance" and category == "每日信息汇总":
        target = target_dir / f"{datetime.now().date().isoformat()}.md"
    else:
        target = target_dir / (raw_path.stem + ".md")
    concept_stem = _finance_concept_wiki_stem(category, subcategory) if domain == "finance" else None
    if concept_stem:
        target = target_dir / f"{concept_stem}.md"
    # COMPILED-LAYER GUARD (2026-06-28): 旧架构曾有 macwiki/<domain>/compiled/<category>/
    # 这层, 已扁平化为 macwiki/<domain>/<category>/。若 target_root 仍带 compiled 前缀,
    # relative_to 会把 compiled 当 root 吃掉, 导致 allow-list 校验失效 (场景B 漏洞:
    # root=macwiki/finance/compiled + category=散户情绪 → 放行 compiled/散户情绪/ 非法路径)。
    # 在路径计算前直接拦截: 最终路径绝不允许出现 compiled 段。
    if "compiled" in Path(target).parts:
        raise ValueError(
            f"compiled 层已扁平化去除, 最终路径禁止含 compiled 段: {target}。"
            f"请检查 target_root ({target_root}) 是否误带 compiled 前缀。"
        )
    # HARD WALL: compiled 不允许二级以上子目录
    compiled_base = target_root
    parts = Path(target).relative_to(compiled_base).parts
    if len(parts) > 2:
        raise ValueError(
            f"compiled 禁止二级以上子目录：{target}"
        )
    # ALLOW-LIST 总闸 (2026-06-22 主公铁律): compiled 目录必须严格对应 index.md
    # 现有分类, 不准新建目录。category 不在 domain allow-list → 拒绝写入。
    # 校验落在最终路径上, 覆盖 LLM/script/stock_merge/直传所有来源。
    # 放行 "pending": 内部暂存标记, compiler.py 在 target_candidates 阶段会清空,
    # 实际不落盘 (不会创建 compiled/pending/ 目录)。
    if domain in ("ai", "finance", "reading"):
        actual_category = parts[0] if parts else category
        if actual_category in ("pending", FINANCE_PENDING_CATEGORY):
            return target
        _assert_category_allowed(domain, category, actual_category=actual_category)
    return target
