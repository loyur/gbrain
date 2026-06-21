# -*- coding: utf-8 -*-
"""
行业概念分析（Part 1）。

流程：
  1. 获取个股所属行业（from fetcher / wiki frontmatter）
  2. 检索 wiki 中该行业/概念的 compiled 页面
  3. 提取行业走势描述、景气度判断、估值分位
  4. 提取相关概念板块走势
  5. 组装 Markdown 段落
  6. 任一环节失败降级，不阻断
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any, List, Optional, Tuple

from ..models import PartResult

# ── 路径引导（与 stock_fundamental.py 一致） ──────────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
for _p in (_PROJECT_ROOT, _PROJECT_ROOT.parent, _PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)


# ════════════════════════════════════════════════════════════════════════
# 辅助函数
# ════════════════════════════════════════════════════════════════════════


def _trim(s: str, limit: int = 500) -> str:
    if len(s) <= limit:
        return s
    return s[: limit - 3].rstrip() + "..."


def _safe_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _is_placeholder(summary: str) -> bool:
    """判断是否为迁移占位模板/无内容页。"""
    placeholder_words = [
        "此页承接原细分目录", "素材不足", "无法形成有效摘要",
        "未提供可提炼的具体事实", "已从原细分目录迁移",
    ]
    return any(w in summary for w in placeholder_words)


# ════════════════════════════════════════════════════════════════════════
# Wiki 行业/概念扫描
# ════════════════════════════════════════════════════════════════════════

# 概念性/行业性目录（与 wiki_context.py 中的 CONCEPT_DIRS 一致）
CONCEPT_DIRS: Tuple[str, ...] = (
    "AI算力", "新能源", "周期行业", "金融地产", "消费医药",
    "高端制造", "宏观研究", "行业基本面研究", "方法论", "政策",
)

# 行业名 → 候选 wiki 目录映射（宽松映射，覆盖子行业和大类）
_INDUSTRY_DIR_MAP: dict[str, Tuple[str, ...]] = {
    # 消费医药
    "白酒": ("消费医药", "行业基本面研究"),
    "食品饮料": ("消费医药", "行业基本面研究"),
    "消费": ("消费医药", "行业基本面研究"),
    "医药": ("消费医药", "行业基本面研究"),
    "医药生物": ("消费医药",),
    "生物医药": ("消费医药",),
    "零售": ("消费医药",),
    # 新能源
    "新能源": ("新能源", "行业基本面研究"),
    "电气设备": ("新能源",),
    "光伏": ("新能源",),
    "光伏设备": ("新能源",),
    "锂电池": ("新能源", "行业基本面研究"),
    "电力设备": ("新能源",),
    "风电": ("新能源",),
    "储能": ("新能源", "行业基本面研究"),
    # AI/科技
    "AI": ("AI算力", "宏观研究", "行业基本面研究"),
    "人工智能": ("AI算力", "宏观研究", "行业基本面研究"),
    "计算机": ("AI算力", "宏观研究"),
    "电子": ("AI算力",),
    "半导体": ("行业基本面研究", "周期行业"),
    "芯片": ("行业基本面研究", "周期行业"),
    "通信": ("AI算力",),
    "算力": ("AI算力",),
    "软件": ("AI算力",),
    "互联网": ("AI算力", "宏观研究"),
    # 周期行业
    "化工": ("周期行业", "行业基本面研究"),
    "钢铁": ("周期行业",),
    "有色": ("周期行业",),
    "有色金属": ("周期行业",),
    "煤炭": ("周期行业",),
    "石油": ("周期行业",),
    "建材": ("周期行业",),
    "机械": ("周期行业", "行业基本面研究"),
    "军工": ("周期行业", "宏观研究"),
    "国防军工": ("周期行业", "宏观研究"),
    "船舶": ("周期行业",),
    "交通运输": ("周期行业",),
    # 金融地产
    "银行": ("金融地产",),
    "保险": ("金融地产",),
    "证券": ("金融地产",),
    "地产": ("金融地产",),
    "房地产": ("金融地产",),
    # 高端制造
    "汽车": ("高端制造", "行业基本面研究"),
    "新能源汽车": ("高端制造", "新能源"),
    "机器人": ("高端制造", "行业基本面研究"),
    "高端制造": ("高端制造",),
    # 宏观
    "宏观": ("宏观研究",),
    "策略": ("宏观研究",),
    "政策": ("政策", "宏观研究"),
}


def _find_compiled_dir() -> Optional[Path]:
    candidates = [
        Path("/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled"),
        Path("/Users/loyuruan/.hermes/profiles/xuanwu/skills/rainevo/memory/MacClaw/finance/compiled"),
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def _scan_industry_pages(
    industry_name: str,
    compiled_dir: Path,
    max_files: int = 20,
) -> List[Path]:
    """扫描行业/概念目录，收集与 industry_name 相关的 .md 页面。

    匹配策略（双向包含匹配）：
      行业名（如"白酒"）⊆ 文件名，或 文件名 ⊆ 行业名。
    同时收集候选目录下所有"行业分析"类文件。
    """
    candidate_dirs: List[str] = []
    for keyword, dirs in _INDUSTRY_DIR_MAP.items():
        if keyword in industry_name or industry_name in keyword:
            candidate_dirs.extend(dirs)
    if not candidate_dirs:
        for keyword, dirs in _INDUSTRY_DIR_MAP.items():
            if keyword in industry_name:
                candidate_dirs.extend(dirs)
    if not candidate_dirs:
        candidate_dirs = list(CONCEPT_DIRS)
    # 去重保序
    seen_dirs: set = set()
    deduped_dirs: List[str] = []
    for d in candidate_dirs:
        if d not in seen_dirs:
            seen_dirs.add(d)
            deduped_dirs.append(d)

    industry_lower = industry_name.lower()
    found: List[Path] = []
    seen_paths: set = set()

    for dir_name in deduped_dirs:
        parent = compiled_dir / dir_name
        if not parent.exists():
            continue
        for p in sorted(parent.glob("*.md")):
            if p.name.startswith(".") or p.stem.lower() in (
                "readme", "hot", "log", "index", "市场沉淀",
            ):
                continue
            name_lower = p.stem.lower()
            # 双向包含匹配：行业名在文件名中，或文件名在行业名中
            matched = (
                industry_lower in name_lower
                or name_lower in industry_lower
            )
            # 也收录"行业分析"类通用文件（如消费食品饮料-行业分析.md）
            if not matched and "行业分析" in name_lower:
                # 检查 frontmatter category 是否匹配
                try:
                    head = p.read_text(encoding="utf-8", errors="replace")[:1024]
                    for kw in [industry_lower, "消费", "行业"]:
                        m = re.search(rf"^category:\s*(.*{kw}.*)$", head, re.MULTILINE | re.IGNORECASE)
                        if m:
                            matched = True
                            break
                except Exception:
                    pass
            if matched and p not in seen_paths:
                seen_paths.add(p)
                found.append(p)
        if len(found) >= max_files:
            break

    return found[:max_files]


def _load_markdown(path: Path) -> Tuple[dict, str]:
    """加载 .md 文件，返回 (frontmatter_dict, body_text)。"""
    try:
        from ..wiki_context import _load_markdown_local
        return _load_markdown_local(path)
    except Exception:
        pass
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        return {}, text
    except Exception:
        return {}, ""


def _extract_section(body: str, heading: str, limit: int = 300) -> str:
    """提取 body 中指定 heading 后的内容（不含子节）。"""
    lines = body.splitlines()
    found_idx = -1
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("## ") and heading in s:
            found_idx = i
            break
    if found_idx < 0:
        return ""
    result: List[str] = []
    for j in range(found_idx + 1, len(lines)):
        nl = lines[j]
        if nl.strip().startswith("## "):
            break
        result.append(nl)
        if sum(len(x) for x in result) > limit:
            break
    out = re.sub(r"\s+", " ", " ".join(result)).strip()
    if len(out) > limit:
        out = out[:limit].rstrip() + "…"
    return out


def _extract_bold_paragraphs(body: str, limit_lines: int = 12) -> List[str]:
    """提取 body 中 **加粗段落**（行业关键信息常用格式）。"""
    blocks: List[str] = []
    lines = body.splitlines()
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("**") and "**" in s[2:]:
            blocks.append(s)
        if len(blocks) >= limit_lines:
            break
    return blocks


# ════════════════════════════════════════════════════════════════════════
# 行业信息提取
# ════════════════════════════════════════════════════════════════════════


def _extract_industry_trend(pages: List[Path]) -> str:
    """从行业页面中提取走势/板块表现。

    优先从文件名含"行业分析"或页面有"## 每日信息汇总"段落的页面提取。
    """
    # 先找"每日信息汇总"式段落 —— 这类页面有最直接的行业走势更新
    for p in pages:
        if "每日信息汇总" in p.stem or "白酒消费" in p.stem:
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            # 提取所有加粗头部的段落
            bold_lines = _extract_bold_paragraphs(text, limit_lines=5)
            trend_lines = []
            for bl in bold_lines:
                # 排除纯模板行
                if bl.startswith("**来源**") or bl.startswith("**关联知识**"):
                    continue
                trend_lines.append(bl)
            if trend_lines:
                return "\n".join(trend_lines[:3])

    # fallback: 从行业分析页面的摘要提取
    for p in pages:
        if "行业分析" in p.stem or "分析" in p.stem:
            _, body = _load_markdown(p)
            summary = _extract_section(body, "摘要", limit=300)
            if summary and not _is_placeholder(summary):
                return summary
    return ""


def _extract_industry_sentiment(pages: List[Path]) -> str:
    """从行业页面提取景气度/基本面判断。"""
    for p in pages:
        if "行业分析" in p.stem:
            _, body = _load_markdown(p)
            summary = _extract_section(body, "摘要", limit=300)
            if summary and not _is_placeholder(summary) and len(summary) > 10:
                return summary
    for p in pages:
        if "分析" in p.stem:
            _, body = _load_markdown(p)
            summary = _extract_section(body, "摘要", limit=300)
            if summary and not _is_placeholder(summary) and len(summary) > 10:
                return summary
    for p in pages:
        if "消费板块" in p.stem or "板块分析" in p.stem:
            _, body = _load_markdown(p)
            summary = _extract_section(body, "摘要", limit=300)
            if summary and not _is_placeholder(summary) and len(summary) > 10:
                return summary
    return ""


def _extract_valuation_info(pages: List[Path]) -> str:
    """从行业页面提取估值信息。

    搜索"估值"相关段落（只搜有意义的句子，排除时间线、来源锚点段落）。
    """
    valuation_hints = ["估值", "PE", "PB", "市盈率", "市净率", "分位"]
    for p in pages:
        # 优先从 白酒消费.md 这种有针对性的页面提取
        if "白酒消费" in p.stem or "消费板块" in p.stem:
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            # 跳过 --- frontmatter ---
            idx = text.find("---\n", 3)
            if idx > 3:
                body_start = text.find("\n", idx + 4)
                body = text[body_start:] if body_start > 0 else text
            else:
                body = text
            lines = body.splitlines()
            for line in lines:
                s = line.strip()
                if any(kw in s for kw in valuation_hints) and not s.startswith("#"):
                    # 排除来源锚点和时间线
                    if "来源" in s and "S" in s:
                        continue
                    if s.startswith("- 2026-") or s.startswith("### 2026-"):
                        continue
                    return s[:300]
    return ""


# ════════════════════════════════════════════════════════════════════════
# 网络搜索补充
# ════════════════════════════════════════════════════════════════════════


def _web_search_industry(industry_name: str) -> dict[str, str]:
    """通过搜索引擎搜索行业走势和景气度。"""
    result: dict[str, str] = {}
    try:
        import requests
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        }
        # 搜索行业走势
        try:
            q = f"{industry_name} 行业走势 2026"
            url = f"https://www.baidu.com/s?wd={requests.utils.quote(q)}"
            resp = requests.get(url, headers=headers, timeout=10)
            resp.raise_for_status()
            html = resp.text
            for pat in [
                rf"{re.escape(industry_name)}.*?(?:走势|板块|指数).*?(?:[。，])",
                rf"(?:走势|板块|指数).*?{re.escape(industry_name)}.*?(?:[。，])",
            ]:
                m = re.search(pat, html)
                if m:
                    result["trend"] = _trim(m.group(0), 300)
                    break
            if not result.get("trend"):
                result["trend"] = f"[网络搜索] {industry_name} 行业走势信息待核实"
            result["source"] = "网络搜索"
        except Exception as e:
            logger.warning(f"web search trend failed: {e}")

        # 搜索景气度
        try:
            q2 = f"{industry_name} 景气度 基本面 2026"
            url2 = f"https://www.baidu.com/s?wd={requests.utils.quote(q2)}"
            resp2 = requests.get(url2, headers=headers, timeout=10)
            resp2.raise_for_status()
            html2 = resp2.text
            for pat in [
                rf"{re.escape(industry_name)}.*?(?:景气度|基本面|判断).*?(?:[。，])",
                rf"(?:景气度|基本面).*?{re.escape(industry_name)}.*?(?:[。，])",
            ]:
                m = re.search(pat, html2)
                if m:
                    result["sentiment"] = _trim(m.group(0), 300)
                    break
        except Exception as e:
            logger.warning(f"web search sentiment failed: {e}")
    except Exception as e:
        logger.warning(f"_web_search_industry failed: {e}")
    return result


# ════════════════════════════════════════════════════════════════════════
# 核心分析函数
# ════════════════════════════════════════════════════════════════════════


def analyze(code: str) -> PartResult:
    """执行行业概念分析，返回 PartResult。

    Args:
        code: A 股 ts_code，如 "600519.SH"

    Returns:
        PartResult with phase="industry_concept", title="## 一、行业概念分析"
    """
    industry_name = ""
    stock_name = ""
    wiki_concepts: List[str] = []
    wiki_related: List[Any] = []
    industry_pages: List[Path] = []
    has_wiki = False

    # ── 1) 获取行业归属 ──────────────────────────────────────────────
    try:
        from ..fetcher import fetch_stock_info
        info = fetch_stock_info(code)
        industry_name = info.get("industry", "") or ""
        stock_name = info.get("name", "") or ""
    except Exception as e:
        logger.warning(f"fetch_stock_info failed: {e}")

    # ── 2) 加载 Wiki 上下文（概念摘要 + 相关页） ─────────────────────
    try:
        from ..wiki_context import load_finance_wiki_context
        wiki_ctx = load_finance_wiki_context(code)
        if wiki_ctx and wiki_ctx.has_content:
            has_wiki = True
            wiki_concepts = wiki_ctx.concept_summaries
            wiki_related = wiki_ctx.related_pages
            if wiki_ctx.stock_page:
                stock_name = stock_name or wiki_ctx.stock_page.title or ""
    except Exception as e:
        logger.warning(f"load_finance_wiki_context failed: {e}")

    if not industry_name:
        industry_name = "综合"

    # ── 3) 扫描 wiki 行业页面 ────────────────────────────────────────
    compiled_dir = _find_compiled_dir()
    if compiled_dir and industry_name:
        try:
            industry_pages = _scan_industry_pages(industry_name, compiled_dir)
        except Exception as e:
            logger.warning(f"scan_industry_pages failed: {e}")

    # ── 4) 从 wiki 页面提取关键信息 ────────────────────────────────────
    wiki_trend = ""
    wiki_sentiment = ""
    wiki_valuation = ""

    if industry_pages:
        try:
            wiki_trend = _extract_industry_trend(industry_pages)
        except Exception as e:
            logger.warning(f"_extract_industry_trend failed: {e}")
        try:
            wiki_sentiment = _extract_industry_sentiment(industry_pages)
        except Exception as e:
            logger.warning(f"_extract_industry_sentiment failed: {e}")
        try:
            wiki_valuation = _extract_valuation_info(industry_pages)
        except Exception as e:
            logger.warning(f"_extract_valuation_info failed: {e}")

    # ── 5) 网络补充 ──────────────────────────────────────────────────
    web_data: dict[str, str] = {}
    need_web = not wiki_trend and not wiki_sentiment
    if need_web and industry_name:
        try:
            web_data = _web_search_industry(industry_name)
        except Exception as e:
            logger.warning(f"_web_search_industry failed: {e}")

    # ── 6) 组装 Markdown ──────────────────────────────────────────────
    markdown = _build_markdown(
        code=code,
        stock_name=stock_name,
        industry_name=industry_name,
        wiki_concepts=wiki_concepts,
        wiki_trend=wiki_trend,
        wiki_sentiment=wiki_sentiment,
        wiki_valuation=wiki_valuation,
        industry_page_count=len(industry_pages),
        web_data=web_data,
        has_wiki=has_wiki,
    )

    return PartResult(
        phase="industry_concept",
        title="## 一、行业概念分析",
        markdown=markdown,
        meta={
            "code": code,
            "stock_name": stock_name,
            "industry_name": industry_name,
            "has_wiki": has_wiki,
            "industry_page_count": len(industry_pages),
            "has_web": bool(web_data.get("trend")),
        },
    )


# ════════════════════════════════════════════════════════════════════════
# Markdown 构建
# ════════════════════════════════════════════════════════════════════════


def _build_markdown(
    code: str,
    stock_name: str,
    industry_name: str,
    wiki_concepts: List[str],
    wiki_trend: str,
    wiki_sentiment: str,
    wiki_valuation: str,
    industry_page_count: int,
    web_data: dict[str, str],
    has_wiki: bool,
) -> str:
    lines: List[str] = []

    # ── 所属行业 ──
    name_part = f"（{stock_name}）" if stock_name and stock_name != code else ""
    lines.append(f"**所属行业：** {industry_name}{name_part}")
    lines.append("")

    # ── 行业景气度 ──
    if wiki_sentiment:
        lines.append(f"**行业景气度：** {_trim(wiki_sentiment, 400)}")
        lines.append("")
    elif web_data.get("sentiment"):
        lines.append(f"**行业景气度：** {web_data['sentiment']}")
        lines.append("")
    else:
        lines.append("**行业景气度：** 暂无明确判断（可参考下方行业基本面信息）")
        lines.append("")

    # ── 行业走势 ──
    if wiki_trend:
        lines.append("**行业走势：**")
        lines.append("")
        lines.append(wiki_trend)
        lines.append("")
    elif web_data.get("trend"):
        lines.append(f"**行业走势：** {web_data['trend']}")
        lines.append("")
    else:
        lines.append("**行业走势：** 暂无行业走势数据")
        lines.append("")

    # ── 估值分位 ──
    if wiki_valuation:
        lines.append(f"**估值分位：** {_trim(wiki_valuation, 300)}")
        lines.append("")

    # ── 相关概念（来自 wiki 概念摘要） ──
    if wiki_concepts:
        lines.append("**相关概念/板块：**")
        lines.append("")
        for c in wiki_concepts:
            lines.append(c)
        lines.append("")

    # ── 行业基本面页面索引 ──
    if industry_page_count > 0:
        lines.append(f"**行业基本面（来自 Finance Wiki，共 {industry_page_count} 篇相关页面）：**")
        lines.append("")
        compiled_dir = _find_compiled_dir()
        if compiled_dir:
            pages_shown = _scan_industry_pages(industry_name, compiled_dir, max_files=4)
            for p in pages_shown:
                try:
                    rel_path = str(p.relative_to(compiled_dir))
                except ValueError:
                    rel_path = p.name
                _, body = _load_markdown(p)
                summary = _extract_section(body, "摘要", limit=150)
                if summary and not _is_placeholder(summary):
                    lines.append(f"- `{rel_path}`：{summary}")
                elif not summary:
                    # 尝试从 H1 后首段取
                    lines.append(f"- `{rel_path}`")
                else:
                    lines.append(f"- `{rel_path}`")
                if len(lines) >= 12:  # 限制展示数量
                    break
            if industry_page_count > len(pages_shown):
                lines.append(f"  - ... 还有 {industry_page_count - len(pages_shown)} 篇")
            lines.append("")

    # ── 来源说明 ──
    data_sources: List[str] = []
    if has_wiki:
        data_sources.append("Finance Wiki")
    if web_data.get("trend"):
        data_sources.append("网络搜索补")
    if data_sources:
        lines.append(f"> 数据来源：{' / '.join(data_sources)}")
        lines.append("")
    else:
        lines.append("> 数据来源：Tushare 行业归属")
        lines.append("")

    return "\n".join(lines)
