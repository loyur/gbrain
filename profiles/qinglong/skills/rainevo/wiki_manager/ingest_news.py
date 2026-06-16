"""Sync rows from public.news_data into Rainevo wiki raw markdown files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterable


SCRIPT_NAME = "skills.rainevo.wiki_manager ingest-news"
SOURCE_ID_PREFIX = "news_data:"
SUPPORTED_DOMAINS = {"ai", "finance", "reading"}

from ._shared import WORKSPACE_ROOT as WORKSPACE_ROOT  # noqa: E402

# Classification rules loaded from config/wiki_classification.yaml
# Falls back to hardcoded defaults if config file is unavailable
_CLASSIFICATION_CFG: dict = {}
try:
    import yaml as _yaml
    _CLASSIFICATION_CONFIG_PATH = WORKSPACE_ROOT / "config" / "wiki_classification.yaml"
    if _CLASSIFICATION_CONFIG_PATH.exists():
        with open(_CLASSIFICATION_CONFIG_PATH, "r", encoding="utf-8") as _cf:
            _CLASSIFICATION_CFG = _yaml.safe_load(_cf) or {}
except (ImportError, Exception):
    _CLASSIFICATION_CFG = {}

def _load_cat_rules() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Load finance category rules from config, with fallback."""
    rules = _CLASSIFICATION_CFG.get("category_rules", {}).get("finance", {})
    if not rules:
        # Fallback hardcoded rules
        return (
            ("AI算力", ("算力", "光模块", "光通信", "cpo", "gpu", "hbm", "ai服务器", "数据中心", "半导体", "芯片", "pcb")),
            ("新能源", ("新能源", "光伏", "锂电", "储能", "风电", "电动车", "电池", "碳酸锂")),
            ("消费医药", ("医药", "药品", "cro", "创新药", "消费", "白酒", "食品饮料", "零售")),
            ("高端制造", ("机器人", "军工", "航天", "低空经济", "机床", "自动化", "智能制造", "设备")),
            ("周期行业", ("化工", "有色", "钢铁", "煤炭", "石油", "稀有金属", "材料", "期货")),
            ("金融地产", ("银行", "券商", "保险", "地产", "房地产", "非银")),
            ("宏观研究", ("宏观", "政策", "央行", "利率", "汇率", "cpi", "gdp", "财政", "出口", "关税")),
            ("市场热点", ("涨停", "板块", "指数", "etf", "行情", "资金", "题材", "概念", "异动")),
        )
    result = []
    for category, keywords in rules.items():
        kw = tuple(keywords) if isinstance(keywords, list) else (keywords,)
        result.append((category, kw))
    return tuple(result)

FINANCE_CATEGORY_RULES = _load_cat_rules()

READING_KEYWORDS = (
    "读书",
    "书评",
    "摘录",
    "豆瓣",
    "douban",
    "reading",
)

FINANCE_SOURCE_MARKERS = (
    "东方财富",
    "新浪财经",
    "韭研公社",
    "知识星球",
    "发现报告",
    "证券",
    "期货",
    "财经",
)

AI_SYSTEM_KEYWORDS = (
    "openclaw",
    "rainevo",
    "gbrain",
    "codex",
    "agent",
    "wiki编译",
    "记忆系统",
    "模型配置",
    "tool call",
    "工具链",
)

STOCK_REF_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?P<code>\d{6})\.(?P<exchange>SZ|SH|BJ)|(?P<prefix>SZ|SH|BJ)(?P<code2>\d{6}))(?![A-Za-z0-9])",
    re.IGNORECASE,
)

# Known A-share code segment prefixes
_SZ_PREFIXES = ("000", "001", "002", "003", "200", "300", "301")
_SH_PREFIXES = ("600", "601", "603", "605", "688", "689")
_BJ_PREFIXES = (
    "400", "830", "831", "832", "833", "834", "835", "836", "837",
    "838", "839", "840", "841", "842", "843", "844", "845", "846",
    "847", "848", "849", "850", "851", "852", "853", "854", "855",
    "856", "857", "858", "859", "860", "861", "862", "863", "864",
    "865", "866", "867", "868", "869", "870", "920",
)

# Title markers that indicate a stock_name is actually a title
_STOCK_NAME_TITLE_MARKERS = (
    "报告", "专题", "研究", "公告", "丨", "——", "！", "？", "、", "。",
)


def _correct_exchange(digits: str) -> str | None:
    """Return the correct exchange suffix for a 6-digit stock code, or None if unknown.

    Only corrects codes where the exchange is unambiguously known and the
    common misassignment pattern exists. Currently only 920xxx → BJ.
    For all other known segments, returns the expected exchange but callers
    should NOT blindly override an explicit exchange — only use this for
    bare digits without an explicit exchange suffix.
    """
    if digits.startswith(_SZ_PREFIXES):
        return "SZ"
    if digits.startswith(_SH_PREFIXES):
        return "SH"
    if digits.startswith(_BJ_PREFIXES):
        return "BJ"
    return None


def _is_valid_stock_name(name: str) -> bool:
    """Check if a stock_name looks like a real stock name (not a title).

    Real stock names are short (<=20 chars), contain no title punctuation,
    and do not look like report headings or full company legal names.
    We reject only clearly non-stock patterns like full company suffixes
    (ending with "有限公司") not substrings like "集团" that commonly
    appear in legitimate stock names.
    """
    if not name:
        return False
    if len(name) > 20:
        return False
    if any(marker in name for marker in _STOCK_NAME_TITLE_MARKERS):
        return False
    if "：" in name or ":" in name:
        return False
    # Reject full company-name suffix patterns (not substrings)
    # e.g. "腾讯控股有限公司" is a company, not a stock short name
    if name.endswith(("有限公司", "股份有限", "有限责任公司")):
        return False
    return True

def _load_industry_rules() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Load industry rules from config sectors, with fallback."""
    sectors = _CLASSIFICATION_CFG.get("sectors", {})
    if sectors:
        result = []
        for sector, keywords in sectors.items():
            kw = tuple(keywords) if isinstance(keywords, list) else (keywords,)
            result.append((sector, kw))
        if result:
            return tuple(result)
    return (
        ("半导体", ("半导体", "芯片", "晶圆", "封装", "存储", "dram", "hbm", "mlcc", "pcb", "abf", "玻璃基板")),
        ("通信", ("通信", "光模块", "光通信", "cpo", "硅光", "交换芯片", "光芯片", "光材料")),
        ("AI算力", ("算力", "gpu", "ai服务器", "数据中心", "液冷", "服务器", "rubin", "英伟达", "token")),
        ("机器人", ("机器人", "具身智能", "物理ai", "灵巧手", "丝杠")),
        ("商业航天", ("商业航天", "spacex", "星舰", "卫星", "低轨")),
        ("储能", ("储能", "电网", "变压器", "电力设备")),
        ("光伏", ("光伏", "硅片", "组件")),
        ("锂电", ("锂电", "电池", "碳酸锂", "固态电池", "钠电池")),
        ("汽车", ("汽车", "智能驾驶", "fsd", "车企", "整车", "电动车")),
        ("化工", ("化工", "电子化学品", "磷化工", "农药化肥")),
        ("有色黄金", ("有色", "黄金", "铜", "稀有金属")),
        ("消费食品饮料", ("消费", "食品", "白酒", "饮料", "零售")),
        ("医药", ("医药", "创新药", "cro", "药品", "医疗")),
        ("金融", ("银行", "券商", "保险", "非银", "证券")),
        ("房地产", ("地产", "房地产", "土拍", "二手房")),
    )

FINANCE_INDUSTRY_RULES = _load_industry_rules()

FINANCE_CATEGORY_TO_INDUSTRY = {
    "AI算力": "AI算力",
    "新能源": "储能",
    "消费医药": "消费食品饮料",
    "高端制造": "高端制造",
    "周期行业": "化工",
    "金融地产": "金融",
    "行业基本面研究": "行业基本面研究",
}


@dataclass(frozen=True)
class NewsRow:
    id: int
    msg_id: str
    source: str
    title: str
    content: str
    pub_date: datetime | None
    created_at: datetime | None
    url: str
    category: str
    stock_codes: tuple[str, ...]
    stock_names: tuple[str, ...]
    content_hash: str
    extended_fields: dict[str, Any]


@dataclass(frozen=True)
class WikiTarget:
    domain: str
    category: str
    path: Path
    title: str
    target_kind: str
    stock_code: str = ""
    stock_name: str = ""
    industry: str = ""
    related_stocks: tuple[str, ...] = ()


WIKI_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw"


def clean_text(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    return text.strip()


def one_line(value: Any) -> str:
    return re.sub(r"\s+", " ", clean_text(value)).strip()


def normalize_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple, set)):
        return tuple(one_line(item) for item in value if one_line(item))
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ()
        if text.startswith("{") and text.endswith("}"):
            text = text[1:-1]
        return tuple(one_line(item) for item in re.split(r"[,，;；]", text) if one_line(item))
    return (one_line(value),) if one_line(value) else ()


def normalize_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return {}
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return loaded if isinstance(loaded, dict) else {}
    return {}


def crawler_preprocess_fields(row: NewsRow) -> dict[str, Any]:
    fields = normalize_dict(row.extended_fields)
    preprocess = fields.get("llm_preprocess") or fields.get("llm_preprocess_8b")
    if not isinstance(preprocess, dict):
        return {}

    result = dict(preprocess)
    for key in (
        "llm_preprocess_model",
        "llm_preprocess_model_name",
        "llm_preprocess_backend",
    ):
        if fields.get(key) not in (None, ""):
            result[key] = fields[key]
    return result


def stable_hash(row: NewsRow) -> str:
    if row.content_hash:
        raw_hash = row.content_hash
        return raw_hash if raw_hash.startswith("sha256:") else f"sha256:{raw_hash}"
    payload = "\n".join(
        [
            str(row.msg_id or row.id),
            row.source,
            row.title,
            row.content,
            row.url,
            row.pub_date.isoformat(sep=" ", timespec="seconds") if row.pub_date else "",
        ]
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def slugify(value: str, limit: int = 48) -> str:
    text = one_line(value).lower()
    text = re.sub(r"[^\w\u4e00-\u9fff.-]+", "-", text, flags=re.UNICODE)
    text = re.sub(r"-+", "-", text).strip("-._")
    if not text:
        return "untitled"
    return text[:limit].strip("-._") or "untitled"


def _is_url_tail_code(text: str) -> bool:
    """Detect patterns like .shtml, .html, or URL fragment tails that look
    like 6-digit stock codes but are actually page identifiers."""
    # Common news URL extensions that produce false-positive 6-digit codes
    return bool(re.search(r'\.s?html?|/\d{6,}[_.\-/]|\.\d{6,}$', text, re.IGNORECASE))


def normalize_stock_code(value: Any) -> str:
    """Normalize a stock code string to NNNNNN.{SZ|SH|BJ} format.

    For codes with explicit exchange suffixes, validates the code segment
    against known A-share prefix rules and auto-corrects misassignments
    (920xxx.SH → .BJ). Rejects clearly bogus inputs (URL tails, overly
    long text, unknown code segments with explicit exchange).
    For bare 6-digit codes without exchange, infers from known prefixes.
    Returns empty string for unrecognizable inputs.
    """
    raw = str(value or "").strip()
    text = one_line(raw).upper()
    if not text:
        return ""
    # Reject overly long inputs — real stock codes are short
    if len(raw) > 30:
        return ""
    # Reject inputs that look like URL tails (e.g. ".shtml", ".html")
    if _is_url_tail_code(raw):
        return ""
    match = STOCK_REF_RE.search(text)
    if match:
        code = match.group("code") or match.group("code2") or ""
        exchange = match.group("exchange") or match.group("prefix") or ""
        if not code or not exchange:
            return ""
        # Correct known misassignments only:
        # 920xxx is always BSE, regardless of what suffix was provided
        if code.startswith("920"):
            return f"{code}.BJ"
        # Validate suffixed code against known segment prefixes
        correct = _correct_exchange(code)
        if correct is None:
            # Code has explicit exchange but digits don't match any
            # known segment — reject (e.g. 700668.SH is bogus)
            return ""
        return f"{code}.{exchange.upper()}"
    digits = re.sub(r"\D", "", text)
    if len(digits) != 6:
        return ""
    # Bare digits: infer exchange using broad prefix rules
    # (0/3 → SZ, 6 → SH, 4/8 → BJ — matches original behavior)
    first = digits[0]
    if first in ("0", "3"):
        return f"{digits}.SZ"
    if first == "6":
        return f"{digits}.SH"
    if first in ("4", "8"):
        return f"{digits}.BJ"
    # 1xx/5xx/9xx with no explicit exchange — try known segments
    correct_exchange = _correct_exchange(digits)
    if correct_exchange is not None:
        return f"{digits}.{correct_exchange}"
    # Truly unknown bare digits — reject
    return ""


def stock_pairs(row: NewsRow) -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for index, raw_code in enumerate(row.stock_codes):
        code = normalize_stock_code(raw_code)
        if not code or code in seen:
            continue
        seen.add(code)
        raw_name = row.stock_names[index] if index < len(row.stock_names) else ""
        name = one_line(raw_name) or ""
        # Reject title-like stock names; fall back to code
        if not _is_valid_stock_name(name):
            name = code
        pairs.append((code, name))
    return tuple(pairs)


def yaml_quote(value: Any) -> str:
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def yaml_list(values: Iterable[str]) -> str:
    return json.dumps([str(value) for value in values if str(value)], ensure_ascii=False)


def row_haystack(row: NewsRow) -> str:
    return f"{row.source} {row.category} {row.title} {row.content[:2400]}".lower()


def classify_domain(row: NewsRow) -> str:
    haystack = row_haystack(row)
    source = row.source.lower()
    if any(marker.lower() in source for marker in FINANCE_SOURCE_MARKERS):
        return "finance"
    has_stock_context = bool(row.stock_codes) or any(
        token in haystack for token in ("股票", "a股", "证券", "研报", "板块", "涨停", "东方财富", "韭研公社")
    )
    title_source = f"{row.source} {row.category} {row.title}".lower()
    if any(keyword in title_source for keyword in READING_KEYWORDS) and not has_stock_context:
        return "reading"
    if any(keyword in haystack for keyword in AI_SYSTEM_KEYWORDS) and not has_stock_context:
        return "ai"
    return "finance"


def classify_finance_category(row: NewsRow) -> str:
    explicit = one_line(row.category)
    if explicit in {"宏观研究", "AI算力", "新能源", "消费医药", "高端制造", "周期行业", "金融地产", "行业基本面研究", "个股分析", "市场热点", "方法论/知识"}:
        return explicit
    if len(row.stock_codes) == 1 and any(token in row.source for token in ("研报", "知识星球", "韭研公社")):
        return "个股分析"
    haystack = row_haystack(row)
    for category, keywords in FINANCE_CATEGORY_RULES:
        if any(keyword in haystack for keyword in keywords):
            return category
    if "发现报告" in row.source or "研报" in row.source:
        return "行业基本面研究" if row.stock_codes else "宏观研究"
    if row.stock_codes:
        return "个股分析"
    return "宏观研究"


def classify_category(row: NewsRow, domain: str) -> str:
    if domain == "finance":
        return classify_finance_category(row)
    if domain == "ai":
        haystack = row_haystack(row)
        if any(token in haystack for token in ("rainevo", "wiki", "记忆", "gbrain")):
            return "记忆系统"
        if any(token in haystack for token in ("交易", "qmt", "股票", "finance")):
            return "金融系统"
        if any(token in haystack for token in ("skill", "工具", "模型")):
            return "技能模块"
        return "系统架构"
    if domain == "reading":
        haystack = row_haystack(row)
        if any(token in haystack for token in ("投资", "理财", "巴菲特", "股票")):
            return "投资理财"
        if any(token in haystack for token in ("商业", "管理", "创业", "战略", "营销")):
            return "商业管理"
        if any(token in haystack for token in ("科技", "技术", "ai", "算法")):
            return "科技前沿"
        if any(token in haystack for token in ("历史", "哲学", "文化", "社会", "心理")):
            return "人文历史"
        if any(token in haystack for token in ("成长", "效率", "学习", "认知", "决策")):
            return "个人成长"
        return "随笔杂记"
    raise ValueError(f"unsupported domain: {domain}")


def output_path(row: NewsRow, domain: str, category: str, target_date: date) -> Path:
    filename = f"news_data-{target_date.isoformat()}-{row.id}-{slugify(row.title)}.md"
    return WIKI_ROOT / domain / "raw" / category / filename


def classify_finance_industry(row: NewsRow, category: str) -> str:
    haystack = row_haystack(row)
    for industry, keywords in FINANCE_INDUSTRY_RULES:
        if any(keyword.lower() in haystack for keyword in keywords):
            return industry
    return FINANCE_CATEGORY_TO_INDUSTRY.get(category, category or "市场热点")


def finance_targets(row: NewsRow, target_date: date) -> tuple[WikiTarget, ...]:
    category = classify_finance_category(row)
    pairs = stock_pairs(row)
    # Only route to 个股分析 when exactly ONE verified stock is present
    if len(pairs) == 1:
        code, name = pairs[0]
        filename = f"news_data-{target_date.isoformat()}-{code}-{slugify(name)}.md"
        return (
            WikiTarget(
                domain="finance",
                category="个股分析",
                path=WIKI_ROOT / "finance" / "raw" / "个股分析" / filename,
                title=f"{code} {name} news_data {target_date.isoformat()}",
                target_kind="stock",
                stock_code=code,
                stock_name=name,
            ),
        )
    # Multiple valid stocks: write related_stocks, do NOT write single stock_code
    if len(pairs) > 1:
        industry = classify_finance_industry(row, category)
        related_codes = tuple(code for code, _name in pairs)
        if industry in {"个股分析", "宏观研究", "市场热点"} or category in {"个股分析", "宏观研究", "市场热点"}:
            return (
                WikiTarget(
                    domain="finance",
                    category="市场热点",
                    path=WIKI_ROOT / "finance" / "raw" / "市场热点" / "每日复盘" / f"每日资讯摘要-{target_date.isoformat()}.md",
                    title=f"每日资讯摘要 - {target_date.isoformat()}",
                    target_kind="daily_market",
                    industry="市场热点",
                    related_stocks=related_codes,
                ),
            )
        return (
            WikiTarget(
                domain="finance",
                category="行业基本面研究",
                path=WIKI_ROOT / "finance" / "raw" / "finance_raw" / "行业基本面研究" / f"{industry}-行业分析.md",
                title=f"{industry} 行业分析",
                target_kind="industry",
                industry=industry,
                related_stocks=related_codes,
            ),
        )
    industry = classify_finance_industry(row, category)
    if industry in {"个股分析", "宏观研究", "市场热点"} or category in {"个股分析", "宏观研究", "市场热点"}:
        return (
            WikiTarget(
                domain="finance",
                category="市场热点",
                path=WIKI_ROOT / "finance" / "raw" / "市场热点" / "每日复盘" / f"每日资讯摘要-{target_date.isoformat()}.md",
                title=f"每日资讯摘要 - {target_date.isoformat()}",
                target_kind="daily_market",
                industry="市场热点",
            ),
        )
    return (
        WikiTarget(
            domain="finance",
            category="行业基本面研究",
            path=WIKI_ROOT / "finance" / "raw" / "finance_raw" / "行业基本面研究" / f"{industry}-行业分析.md",
            title=f"{industry} 行业分析",
            target_kind="industry",
            industry=industry,
        ),
    )


def render_crawler_preprocess_section(row: NewsRow, *, level: int = 2) -> list[str]:
    preprocess = crawler_preprocess_fields(row)
    if not preprocess:
        return []

    heading = "#" * level
    summary = one_line(preprocess.get("summary"))
    keywords = normalize_list(preprocess.get("keywords"))
    stock_codes = normalize_list(preprocess.get("stock_codes"))
    sentiment = one_line(preprocess.get("sentiment"))
    relevance = one_line(preprocess.get("relevance"))
    backend = one_line(preprocess.get("llm_preprocess_backend"))
    model = one_line(preprocess.get("llm_preprocess_model_name") or preprocess.get("llm_preprocess_model"))

    lines = [
        f"{heading} 爬虫预处理",
        "",
        "> 本段来自 crawler-8b 预处理，仅作 Wiki 编译候选元信息，不替代原文证据。",
    ]
    if model or backend:
        model_text = model or "-"
        backend_text = backend or "-"
        lines.append(f"- 模型: {model_text} / backend: {backend_text}")
    if summary:
        lines.append(f"- 摘要: {summary}")
    if keywords:
        lines.append(f"- 关键词: {', '.join(keywords)}")
    if sentiment or relevance:
        lines.append(f"- 情绪/相关度: {sentiment or '-'} / {relevance or '-'}")
    if stock_codes:
        lines.append(f"- 候选股票代码: {', '.join(stock_codes)}")

    lines.append("")
    return lines


def render_markdown(row: NewsRow, domain: str, category: str, target_date: date) -> str:
    source_id = f"{SOURCE_ID_PREFIX}{row.id}"
    tags = ["news_data", "auto_sync", domain, category]
    if row.source:
        tags.append(row.source)
    published = row.pub_date or row.created_at
    title = row.title or f"news_data {row.id}"
    lines = [
        "---",
        f"title: {yaml_quote(title)}",
        'type: "source"',
        f"domain: {yaml_quote(domain)}",
        f"category: {yaml_quote(category)}",
        f"source: {yaml_quote(row.source or 'news_data')}",
        f"source_id: {yaml_quote(source_id)}",
        f"news_id: {row.id}",
        f"msg_id: {yaml_quote(row.msg_id)}",
        f"url: {yaml_quote(row.url)}",
        f"pubDate: {yaml_quote(published.isoformat(sep=' ', timespec='seconds') if published else target_date.isoformat())}",
        f"ingestedAt: {yaml_quote(datetime.now().isoformat(timespec='seconds'))}",
        f"tags: {yaml_list(tags)}",
        f"stockCodes: {yaml_list(row.stock_codes)}",
        f"stockNames: {yaml_list(row.stock_names)}",
        f"contentHash: {yaml_quote(stable_hash(row))}",
        f"generated_by: {yaml_quote(SCRIPT_NAME)}",
        "status: raw",
        "---",
        "",
        f"# {title}",
        "",
        "## 摘要元信息",
        f"- 来源: {row.source or 'news_data'}",
        f"- news_data.id: {row.id}",
        f"- msg_id: {row.msg_id or '-'}",
        f"- 发布时间: {published.isoformat(sep=' ', timespec='seconds') if published else '-'}",
        f"- URL: {row.url or '-'}",
        f"- 股票代码: {', '.join(row.stock_codes) if row.stock_codes else '-'}",
        f"- 股票名称: {', '.join(row.stock_names) if row.stock_names else '-'}",
        "",
        *render_crawler_preprocess_section(row, level=2),
        "## 原文",
        "",
        row.content or row.title or "",
        "",
    ]
    return "\n".join(lines)


def render_target_frontmatter(target: WikiTarget, target_date: date) -> str:
    tags = ["news_data", "auto_sync", target.domain, target.category, target.target_kind]
    if target.industry:
        tags.append(target.industry)
    lines = [
        "---",
        f"title: {yaml_quote(target.title)}",
        'type: "source"',
        f"domain: {yaml_quote(target.domain)}",
        f"category: {yaml_quote(target.category)}",
        'source: "news_data"',
        f"ingestedAt: {yaml_quote(datetime.now().isoformat(timespec='seconds'))}",
        f"tags: {yaml_list(tags)}",
        f"generated_by: {yaml_quote(SCRIPT_NAME)}",
        "status: raw",
    ]
    if target.stock_code:
        lines.append(f"stock_code: {yaml_quote(target.stock_code)}")
    if target.stock_name:
        lines.append(f"stock_name: {yaml_quote(target.stock_name)}")
    if target.industry:
        lines.append(f"industry: {yaml_quote(target.industry)}")
    if target.related_stocks:
        lines.append(f"related_stocks: {yaml_list(target.related_stocks)}")
    lines.extend(["---", "", f"# {target.title}", ""])
    if target.target_kind == "stock":
        lines.append(f"> news_data 日聚合素材；编译时应归入 `{target.stock_code}` canonical_stock 页面。")
    elif target.target_kind == "industry":
        lines.append("> news_data 行业聚合素材；编译时应更新对应行业分析页。")
    else:
        lines.append("> news_data 每日市场聚合素材；编译时应形成当日市场摘要。")
    lines.extend(["", f"## {target_date.isoformat()} news_data 增量", ""])
    return "\n".join(lines)


def render_news_entry(row: NewsRow) -> str:
    published = row.pub_date or row.created_at
    title = row.title or f"news_data {row.id}"
    source_id = f"{SOURCE_ID_PREFIX}{row.id}"
    pairs = stock_pairs(row)
    metadata = [
        f"- source_id: {source_id}",
        f"- contentHash: {stable_hash(row)}",
        f"- 来源: {row.source or 'news_data'}",
        f"- 发布时间: {published.isoformat(sep=' ', timespec='seconds') if published else '-'}",
        f"- URL: {row.url or '-'}",
        f"- 股票代码: {', '.join(code for code, _name in pairs) if pairs else '-'}",
        f"- 股票名称: {', '.join(row.stock_names) if row.stock_names else '-'}",
    ]
    return "\n".join(
        [
            f"### {title}",
            "",
            *metadata,
            "",
            *render_crawler_preprocess_section(row, level=4),
            row.content or row.title or "",
            "",
        ]
    )


def append_entries(path: Path, target: WikiTarget, rows: list[NewsRow], target_date: date, *, dry_run: bool) -> bool:
    if not rows:
        return False
    if dry_run:
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = "\n".join(render_news_entry(row).rstrip() for row in rows).rstrip() + "\n"
    if path.exists():
        current = path.read_text(encoding="utf-8")
        separator = "\n\n" if current.strip() else ""
        path.write_text(current.rstrip() + separator + entries, encoding="utf-8")
    else:
        path.write_text(render_target_frontmatter(target, target_date).rstrip() + "\n\n" + entries, encoding="utf-8")
    return True


def default_db_url() -> str:
    for key in ("NEWS_TO_WIKI_DB_URL", "DATABASE_URL"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    try:
        sys.path.insert(0, str(WORKSPACE_ROOT))
        from skills.SupremeFormless.core.settings import get_db_url  # type: ignore

        return get_db_url()
    except Exception:
        return "postgresql://localhost:5432/stock"


def date_range(target_date: date) -> tuple[datetime, datetime]:
    start = datetime.combine(target_date, time.min)
    return start, start + timedelta(days=1)


def connect(db_url: str) -> Any:
    try:
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(db_url, row_factory=dict_row)
    except ImportError:
        import psycopg2
        import psycopg2.extras

        return psycopg2.connect(db_url, cursor_factory=psycopg2.extras.RealDictCursor)


def fetch_rows(
    *,
    db_url: str,
    target_date: date,
    date_field: str,
    limit: int | None,
    source: str | None,
    include_duplicates: bool,
) -> list[NewsRow]:
    if date_field not in {"pub_date", "created_at", "fetched_at"}:
        raise ValueError("--date-field must be one of pub_date, created_at, fetched_at")
    start, end = date_range(target_date)
    filters = [f"{date_field} >= %s", f"{date_field} < %s"]
    params: list[Any] = [start, end]
    if source:
        filters.append("source = %s")
        params.append(source)
    if not include_duplicates:
        filters.append("COALESCE(is_duplicate, false) = false")
    limit_sql = "LIMIT %s" if limit else ""
    if limit:
        params.append(limit)
    sql = f"""
        SELECT id, msg_id, source, title, content, pub_date, created_at,
               COALESCE(source_url, url, '') AS url, category,
               stock_codes, stock_names, content_hash, extended_fields
          FROM public.news_data
         WHERE {' AND '.join(filters)}
         ORDER BY COALESCE(pub_date, created_at) ASC NULLS LAST, id ASC
         {limit_sql}
    """
    rows: list[NewsRow] = []
    with connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            for raw in cur.fetchall():
                row = dict(raw)
                rows.append(
                    NewsRow(
                        id=int(row.get("id")),
                        msg_id=one_line(row.get("msg_id")),
                        source=one_line(row.get("source") or "news_data"),
                        title=one_line(row.get("title")),
                        content=clean_text(row.get("content")),
                        pub_date=row.get("pub_date"),
                        created_at=row.get("created_at"),
                        url=one_line(row.get("url")),
                        category=one_line(row.get("category")),
                        stock_codes=normalize_list(row.get("stock_codes")),
                        stock_names=normalize_list(row.get("stock_names")),
                        content_hash=one_line(row.get("content_hash")),
                        extended_fields=normalize_dict(row.get("extended_fields")),
                    )
                )
    return rows


def scan_existing_index(domains: Iterable[str]) -> tuple[set[str], set[str]]:
    source_ids: set[str] = set()
    hashes: set[str] = set()
    source_re = re.compile(r'^source_id:\s*["\']?(news_data:\d+)["\']?\s*$', re.MULTILINE)
    hash_re = re.compile(r'^contentHash:\s*["\']?(sha256:[0-9a-fA-F]+|[0-9a-fA-F]{32,64})["\']?\s*$', re.MULTILINE)
    for domain in domains:
        raw_dir = WIKI_ROOT / domain / "raw"
        if not raw_dir.exists():
            continue
        for path in raw_dir.rglob("*.md"):
            try:
                head = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            source_ids.update(source_re.findall(head))
            for value in hash_re.findall(head):
                hashes.add(value if value.startswith("sha256:") else f"sha256:{value}")
    return source_ids, hashes


def sync_rows(args: argparse.Namespace) -> dict[str, Any]:
    target_date = datetime.strptime(args.target_date, "%Y-%m-%d").date() if args.target_date else date.today()
    db_url = args.db_url or default_db_url()
    rows = fetch_rows(
        db_url=db_url,
        target_date=target_date,
        date_field=args.date_field,
        limit=args.limit,
        source=args.source,
        include_duplicates=args.include_duplicates,
    )
    requested_domains = SUPPORTED_DOMAINS if args.domain == "auto" else {args.domain}
    existing_source_ids, existing_hashes = scan_existing_index(requested_domains)
    stats: dict[str, Any] = {
        "date": target_date.isoformat(),
        "fetched": len(rows),
        "written": 0,
        "skipped": 0,
        "dry_run": bool(args.dry_run),
        "by_domain": {},
        "by_target_kind": {},
        "files": [],
    }
    grouped: dict[Path, tuple[WikiTarget, list[NewsRow]]] = {}
    for row in rows:
        inferred_domain = classify_domain(row)
        domain = inferred_domain if args.domain == "auto" else args.domain
        if domain not in requested_domains:
            stats["skipped"] += 1
            continue
        source_id = f"{SOURCE_ID_PREFIX}{row.id}"
        row_hash = stable_hash(row)
        if domain != "finance":
            category = classify_category(row, domain)
            path = output_path(row, domain, category, target_date)
            domain_stats = stats["by_domain"].setdefault(domain, {"written": 0, "skipped": 0})
            if source_id in existing_source_ids or row_hash in existing_hashes or path.exists():
                stats["skipped"] += 1
                domain_stats["skipped"] += 1
                continue
            stats["files"].append(str(path.relative_to(WORKSPACE_ROOT)))
            if not args.dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(render_markdown(row, domain, category, target_date), encoding="utf-8")
                existing_source_ids.add(source_id)
                existing_hashes.add(row_hash)
            stats["written"] += 1
            domain_stats["written"] += 1
            continue

        targets = finance_targets(row, target_date)
        domain_stats = stats["by_domain"].setdefault(domain, {"written": 0, "skipped": 0})
        if source_id in existing_source_ids or row_hash in existing_hashes:
            stats["skipped"] += 1
            domain_stats["skipped"] += 1
            continue
        for target in targets:
            current = grouped.setdefault(target.path, (target, []))
            current[1].append(row)
        stats["written"] += 1
        domain_stats["written"] += 1

    touched_files: set[str] = set()
    for path, (target, target_rows) in grouped.items():
        if append_entries(path, target, target_rows, target_date, dry_run=bool(args.dry_run)):
            rel = str(path.relative_to(WORKSPACE_ROOT))
            touched_files.add(rel)
            kind_stats = stats["by_target_kind"].setdefault(target.target_kind, {"rows": 0, "targets": 0})
            kind_stats["rows"] += len(target_rows)
            kind_stats["targets"] += 1
            if not args.dry_run:
                for row in target_rows:
                    existing_source_ids.add(f"{SOURCE_ID_PREFIX}{row.id}")
                    existing_hashes.add(stable_hash(row))
    stats["files"] = sorted(touched_files)
    return stats


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync public.news_data rows into Rainevo wiki raw markdown.")
    parser.add_argument("--date", dest="target_date", help="Target date in YYYY-MM-DD; defaults to local today.")
    parser.add_argument("--db-url", help="PostgreSQL DSN. Defaults to NEWS_TO_WIKI_DB_URL, DATABASE_URL, then SupremeFormless settings.")
    parser.add_argument("--date-field", default="pub_date", choices=("pub_date", "created_at", "fetched_at"))
    parser.add_argument("--domain", default="auto", choices=("auto", "ai", "finance", "reading"))
    parser.add_argument("--source", help="Optional exact source filter.")
    parser.add_argument("--limit", type=int, help="Optional maximum rows to read.")
    parser.add_argument("--include-duplicates", action="store_true", help="Include rows marked is_duplicate=true.")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing files.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    stats = sync_rows(args)
    print(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True))
    return 0
