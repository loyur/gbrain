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


# 概念别名表：key → 该概念的所有别名，用于文件名模糊匹配
_CONCEPT_ALIASES: dict[str, Tuple[str, ...]] = {
    "光伏": ("光伏", "光伏设备", "光伏行业", "光伏-行业分析", "行业-光伏"),
    "光伏设备": ("光伏", "光伏设备", "光伏-行业分析", "太空光伏"),
    "太空光伏": ("太空光伏", "太空", "太空算力", "行业-太空光伏"),
    "人形机器人": ("机器人", "人形机器人", "机器人零部件", "灵巧手"),
    "半导体": ("半导体", "芯片", "半导体设备"),
    "碳化硅": ("碳化硅", "SiC", "第三代半导体"),
    "储能": ("储能", "储能-行业分析"),
    "锂电": ("锂电", "锂电池", "锂电-行业分析"),
    "白酒": ("白酒", "白酒消费", "消费-白酒"),
}


# ════════════════════════════════════════════════════════════════════════
# Stock taxonomy extraction
# ════════════════════════════════════════════════════════════════════════


def _resolve_stock_page_path(code: str, compiled_dir: Path) -> Optional[Path]:
    """解析个股 compiled 页路径，用于提取 taxonomy。"""
    for sub in ["个股分析"]:
        parent = compiled_dir / sub
        if not parent.exists():
            continue
        for p in sorted(parent.glob(f"{code}-*.md")):
            return p
    return None


def _extract_stock_taxonomy(
    code: str, stock_name: str, compiled_dir: Path
) -> List[str]:
    """从个股 compiled 页的 frontmatter/body 中提取行业标签列表。

    查找 frontmatter 中的 tags/category 字段，以及 body 中
    "板块归类" 段落的标签（格式如"光伏设备、太空光伏、人形机器人"）。
    """
    page_path = _resolve_stock_page_path(code, compiled_dir)
    if page_path is None:
        return []
    try:
        fm, body = _load_markdown(page_path)
    except Exception:
        return []

    tags: List[str] = []

    # 1) 从 frontmatter.tags 取
    raw_tags = fm.get("tags")
    if isinstance(raw_tags, list):
        tags.extend(str(t).strip() for t in raw_tags if str(t).strip())
    elif isinstance(raw_tags, str) and raw_tags.strip():
        tags.extend(t.strip() for t in raw_tags.replace(",", "、").split("、") if t.strip())

    # 2) 从 frontmatter.category 取
    cat = fm.get("category", "")
    if isinstance(cat, str) and cat.strip():
        tags.append(cat.strip())

    # 3) 从 body 中 "板块归类" 段落提取
    if body:
        # 匹配 ### 板块归类 或 ## 板块归类 后的 bullet 内容
        m = re.search(r"^#{1,4}\s*板块归类\s*$", body, re.MULTILINE)
        if m:
            rest = body[m.end():]
            end_match = re.search(r"^#{1,3}\s+\S", rest, re.MULTILINE)
            section = rest[:end_match.start()] if end_match else rest[:500]
            # 提取 "当前板块：xxx" 格式
            bm = re.search(r"当前板块[：:]\s*(.+)", section)
            if bm:
                val = bm.group(1).strip()
                if val and val != "个股分析":
                    tags.extend(t.strip() for t in val.replace(",", "、").split("、") if t.strip())

            # 提取 bullet 列表中的概念
            for line in section.splitlines():
                line = line.strip()
                if line.startswith("- "):
                    item = line[2:].strip()
                    if item and item != "当前板块：个股分析":
                        tags.extend(t.strip() for t in item.replace(",", "、").split("、") if t.strip())

    # 4) 从 body 中通过 _CONCEPT_ALIASES 推断行业标签
    #    排除 cross_references/same_sector 等交叉引用段
    if body:
        # 只取 cross_references 之前的内容
        body_for_scan = body
        cut_markers = [
            "## cross_references", "## cross_references",
            "## Cross References", "## Cross references",
            "cross_references:", "same_sector",
            "## 关联个股", "## 来源锚点",
        ]
        for marker in cut_markers:
            idx = body_for_scan.find(marker)
            if idx > 0:
                body_for_scan = body_for_scan[:idx]
                break

        for concept_key, aliases in _CONCEPT_ALIASES.items():
            # 检查 concept_key 或其别名在正文中出现频率
            total_hits = sum(1 for alias in aliases if alias in body_for_scan)
            # 至少出现 2 个别名或 concept_key 本身出现 ≥3 次
            if concept_key in body_for_scan and body_for_scan.count(concept_key) >= 3:
                if concept_key not in tags:
                    tags.append(concept_key)
            elif total_hits >= 2 and concept_key not in tags:
                tags.append(concept_key)

    return list(dict.fromkeys(t for t in tags if t not in ("个股分析", "")))  # 去重保序，排除无意义标签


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


def _score_industry_page(
    path: Path,
    queries: List[str],
    compiled_dir: Path,
    stock_name: str = "",
    code: str = "",
) -> int:
    """为行业/概念页面评分。

    Args:
        path: 候选页面路径
        queries: 搜索关键词列表（行业名 + taxonomy 标签 + alias）
        compiled_dir: compiled 根目录
        stock_name: 个股名称
        code: 个股代码

    Returns:
        评分（>=60 高质量，>=40 且含 stock_name/code 也可入选）
    """
    score = 0
    stem = path.stem
    stem_lower = stem.lower()
    bare_code = code.split(".")[0] if "." in code else code

    # ── 加分项 ──

    # 1. 文件名/标题精确匹配 query
    best_query_match = ""
    for q in queries:
        if q.lower() == stem_lower or q.lower() in stem_lower or stem_lower in q.lower():
            best_query_match = q
            break
    # 更精确检查：文件名就是 query
    for q in queries:
        if q.lower() == stem_lower:
            score += 100
            break
        elif q.lower() in stem_lower:
            score += 70
            break
        elif stem_lower in q.lower():
            score += 60
            break

    # 2. frontmatter concept/subcategory/industry/tags 精确匹配
    try:
        fm, body = _load_markdown(path)
    except Exception:
        fm, body = {}, ""

    for q in queries:
        for field in ("concept", "subcategory", "industry", "tags"):
            val = fm.get(field, "")
            if isinstance(val, list):
                val = " ".join(str(v) for v in val)
            if isinstance(val, str) and q.lower() in val.lower():
                score += 80
                break

    # 3. title 含 query
    title = str(fm.get("title", "")).strip() or _first_h1_from_body(body) or ""
    if title:
        for q in queries:
            if q.lower() in title.lower():
                score += 70
                break

    # 4. path/stem 含 query（已在上面处理 +60）

    # 5. 正文 H1-H3 含 query
    if body:
        h_re = re.compile(r"^#{1,3}\s+(.+?)\s*$", re.MULTILINE)
        for hm in h_re.finditer(body):
            heading_text = hm.group(1).lower()
            for q in queries:
                if q.lower() in heading_text:
                    score += 50
                    break

    # 6. 所在目录是 candidate_dirs
    parent_name = path.parent.name
    # 查找 industry_name 或 alias 在 _INDUSTRY_DIR_MAP 中映射的目录
    mapped_dirs: set = set()
    for keyword, dirs in _INDUSTRY_DIR_MAP.items():
        for q in queries:
            if q.lower() in keyword.lower() or keyword.lower() in q.lower():
                mapped_dirs.update(dirs)
                break
    if parent_name in mapped_dirs:
        score += 40

    # 7. 正文核心段落提 stock_name/code
    if body:
        if stock_name and stock_name in body:
            score += 30
        if bare_code and bare_code in body:
            score += 20

    # 8. related_stocks 含 code
    if body:
        if code and code in body:
            score += 20

    # ── 扣分项 ──

    # placeholder/素材不足
    placeholder_words = [
        "此页承接原细分目录", "素材不足", "无法形成有效摘要",
        "未提供可提炼的具体事实", "已从原细分目录迁移",
    ]
    if body and any(w in body for w in placeholder_words):
        score -= 120

    # 只在 related_stocks 出现 code（不扣分太重，只是轻微）
    if body and code:
        lines_with_code = [l for l in body.splitlines() if code in l or bare_code in l]
        non_related = [
            l for l in lines_with_code
            if "related_stocks" not in l.lower()
            and "关联个股" not in l
            and "same_sector" not in l
            and "cross_references" not in l
            and not l.strip().startswith("- [")
        ]
        if lines_with_code and not non_related:
            score -= 80

    # index/readme/hot/log
    if stem_lower in ("readme", "hot", "log", "index", "市场沉淀"):
        score -= 50

    # 内容过短
    try:
        full_text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        full_text = body
    if len(full_text) < 200:
        score -= 40

    # "行业分析"泛匹配但不含具体 query → 轻微扣分
    if "行业分析" in stem_lower and not best_query_match:
        score -= 30

    return score


def _first_h1_from_body(body: str) -> str:
    """返回 body 中第一个 H1 标题。"""
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()
    return ""


def _build_queries(industry_name: str, taxonomy_tags: List[str]) -> List[str]:
    """构建搜索关键词列表：行业名 + taxonomy 标签 + 别名。"""
    queries: List[str] = []
    seen: set = set()

    def _add(q: str):
        q = q.strip()
        if q and q not in seen:
            seen.add(q)
            queries.append(q)

    # 行业名本身
    _add(industry_name)

    # taxonomy 标签
    for tag in taxonomy_tags:
        _add(tag)

    # 别名扩展
    for q in list(queries):
        for key, aliases in _CONCEPT_ALIASES.items():
            if q == key or q in aliases:
                for alias in aliases:
                    _add(alias)

    return queries


def _scan_industry_pages(
    industry_name: str,
    compiled_dir: Path,
    stock_name: str = "",
    code: str = "",
    max_files: int = 20,
) -> List[Tuple[Path, int]]:
    """扫描行业/概念目录，收集与 industry_name 相关的 .md 页面（带评分）。

    返回 List[Tuple[Path, int]]，按 score 降序排列。
    使用评分制替代原有的双向包含匹配 + "行业分析"泛匹配。
    """
    # 先尝试从 taxonomy 提取标签
    taxonomy_tags: List[str] = []
    if code and stock_name:
        try:
            taxonomy_tags = _extract_stock_taxonomy(code, stock_name, compiled_dir)
        except Exception:
            pass

    queries = _build_queries(industry_name, taxonomy_tags)

    # 确定 candidate_dirs
    candidate_dirs: List[str] = []
    for keyword, dirs in _INDUSTRY_DIR_MAP.items():
        for q in queries:
            if q.lower() in keyword.lower() or keyword.lower() in q.lower():
                candidate_dirs.extend(dirs)
                break
    if not candidate_dirs:
        for q in queries:
            for keyword, dirs in _INDUSTRY_DIR_MAP.items():
                if q.lower() in keyword.lower():
                    candidate_dirs.extend(dirs)
                    break
            if candidate_dirs:
                break
    if not candidate_dirs:
        candidate_dirs = list(CONCEPT_DIRS)

    # 去重保序
    seen_dirs: set = set()
    deduped_dirs: List[str] = []
    for d in candidate_dirs:
        if d not in seen_dirs:
            seen_dirs.add(d)
            deduped_dirs.append(d)

    scored: List[Tuple[Path, int]] = []
    seen_paths: set = set()

    for dir_name in deduped_dirs:
        parent = compiled_dir / dir_name
        if not parent.exists():
            continue
        for p in sorted(parent.rglob("*.md")):
            if p in seen_paths:
                continue
            if p.name.startswith(".") or p.stem.lower() in (
                "readme", "hot", "log", "index", "市场沉淀",
            ):
                continue
            score = _score_industry_page(p, queries, compiled_dir, stock_name, code)

            # 入选条件
            bare_code = code.split(".")[0] if "." in code else code
            try:
                head = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                head = ""
            body_has_target = (
                (stock_name and stock_name in head)
                or (bare_code and bare_code in head)
            )
            if score >= 60 or (score >= 40 and body_has_target):
                seen_paths.add(p)
                scored.append((p, score))

        if len(scored) >= max_files:
            break

    # 按分数降序排列
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:max_files]


# Keep backward-compatible overload (returns List[Path])
def _scan_industry_pages_simple(
    industry_name: str,
    compiled_dir: Path,
    max_files: int = 20,
) -> List[Path]:
    """简化版：只返回路径列表，保持向后兼容。"""
    results = _scan_industry_pages(industry_name, compiled_dir, max_files=max_files)
    return [p for p, _ in results]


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
    跳过 placeholder 页面。
    """
    # 先找"每日信息汇总"式段落 —— 这类页面有最直接的行业走势更新
    for p in pages:
        if "每日信息汇总" in p.stem or "白酒消费" in p.stem:
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            # 跳过 placeholder
            if any(w in text for w in [
                "此页承接原细分目录", "素材不足", "无法形成有效摘要",
                "未提供可提炼的具体事实", "已从原细分目录迁移",
            ]):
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
    """从行业页面提取景气度/基本面判断。跳过 placeholder 页面。"""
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
# fxbaogao 行业研报补充（优先于百度搜索）
# ════════════════════════════════════════════════════════════════════════

# fxbaogao 行业搜索关键词扩展：某些行业名在研报里常用别名
_INDUSTRY_SEARCH_ALIASES: dict[str, tuple[str, ...]] = {
    "光伏": ("光伏", "光伏设备"),
    "光伏设备": ("光伏设备", "光伏"),
    "储能": ("储能", "锂电池"),
    "锂电": ("锂电池", "储能"),
    "白酒": ("白酒", "食品饮料"),
    "食品饮料": ("食品饮料", "白酒"),
    "半导体": ("半导体", "芯片"),
    "芯片": ("半导体", "芯片"),
    "银行": ("银行", "金融"),
    "证券": ("证券", "金融"),
    "地产": ("房地产", "地产"),
    "房地产": ("房地产", "地产"),
    "医药": ("医药生物", "医药"),
    "医药生物": ("医药生物", "医药"),
    "化工": ("基础化工", "化工"),
    "基础化工": ("基础化工", "化工"),
    "机械": ("机械设备", "机械"),
    "汽车": ("汽车", "新能源汽车"),
    "电气设备": ("电气设备", "电力设备"),
    "电力设备": ("电力设备", "电气设备"),
}


def _strip_em_tags(text: str) -> str:
    """去除 fxbaogao summary 中的 <em>...</em> HTML 标签，保留内容。"""
    if not text:
        return text
    return re.sub(r"</?em>", "", text)


def _run_fxbaogao_cli(*args: str, timeout: int = 30) -> dict | None:
    """调用 fxbaogao CLI，返回解析后的 JSON dict，失败返回 None。

    要求环境变量 FXBAOGAO_API_KEY 已配置（从 ~/.hermes/.env 加载）。
    """
    import json as _json
    import os
    import shutil
    import subprocess

    # key 缺失时尝试从 ~/.hermes/.env 加载
    if not os.environ.get("FXBAOGAO_API_KEY"):
        env_file = Path("/Users/loyuruan/.hermes/.env")
        if env_file.exists():
            try:
                for line in env_file.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("FXBAOGAO_API_KEY="):
                        os.environ["FXBAOGAO_API_KEY"] = line.split("=", 1)[1].strip().strip('"').strip("'")
                        break
            except Exception:
                pass
    if not os.environ.get("FXBAOGAO_API_KEY"):
        logger.debug("fxbaogao: FXBAOGAO_API_KEY 未配置，跳过")
        return None

    cli = shutil.which("fxbaogao") or str(Path.home() / ".local/bin/fxbaogao")
    if not Path(cli).exists():
        logger.debug(f"fxbaogao: CLI 不存在于 {cli}")
        return None

    try:
        proc = subprocess.run(
            [cli, *args],
            capture_output=True, text=True, timeout=timeout,
            env=os.environ.copy(),
        )
        if proc.returncode != 0:
            logger.debug(f"fxbaogao {' '.join(args)} 失败 rc={proc.returncode}: {proc.stderr[:200]}")
            return None
        return _json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        logger.warning(f"fxbaogao {' '.join(args[:2])} 超时 {timeout}s")
        return None
    except Exception as e:
        logger.debug(f"fxbaogao 调用异常: {e}")
        return None


def _is_summary_relevant(summary: str, industry_term: str) -> bool:
    """检查 fxbaogao summary 是否与目标行业强相关（防偏题研报）。

    fxbaogao 的 industryName 分类有时较粗（如把"光纤光缆原材料"
    归为"基础化工"），导致 title 含行业词但内容偏离。

    判定逻辑：
      - 行业本体词命中次数（含别名）>= 2 → 相关
      - 若命中 < 2 且 summary 含明显偏题高频词 → 不相关
      - 其它情况默认相关（不过度过滤）
    """
    if not summary or not industry_term:
        return True  # 无信息时不阻断

    aliases = _INDUSTRY_SEARCH_ALIASES.get(industry_term, (industry_term,))
    # 行业本体词命中次数
    industry_hits = sum(1 for a in aliases if a in summary)

    # 明显偏题信号：summary 主要讲另一个行业
    # （这些词在化工研报中出现频率高即说明内容偏移）
    off_topic_markers = {
        "化工": ("光纤", "光缆", "数据中心", "AI算力", "硅光"),
        "基础化工": ("光纤", "光缆", "数据中心", "AI算力", "硅光"),
    }
    markers = off_topic_markers.get(industry_term, ())
    off_topic_hits = sum(1 for m in markers if m in summary) if markers else 0

    if industry_hits >= 2:
        return True
    if industry_hits < 1 and off_topic_hits >= 3:
        return False
    if industry_hits == 1 and off_topic_hits >= 4:
        return False
    return True


def _fxbaogao_industry_research(industry_name: str, max_reports: int = 2) -> dict[str, str]:
    """通过 fxbaogao CLI 搜索行业研报并提取结构化摘要。

    数据源降级链中位于「wiki 行业页」之后、「百度搜索」之前。
    单次调用约 3-6s（search + 1-2 次 paragraph）。

    Args:
        industry_name: 行业名（如 "化工"、"光伏设备"）
        max_reports: 最多取几篇研报的 summary

    Returns:
        dict，可能含字段：
          - viewpoint: 结构化 markdown 摘要（核心观点/关键数据/风险）
          - source: 来源标注（如 "发现报告（国信证券）"）
        无数据时返回空 dict。
    """
    if not industry_name or industry_name == "综合":
        return {}

    # 构建搜索关键词组合：精确匹配优先，模糊包含次之
    search_terms = _INDUSTRY_SEARCH_ALIASES.get(industry_name)
    if not search_terms:
        # 模糊匹配：industry_name 包含别名表某个 key（如 "化工原料" 含 "化工"）
        for key, aliases in _INDUSTRY_SEARCH_ALIASES.items():
            if key in industry_name or industry_name in key:
                search_terms = aliases
                break
    if not search_terms:
        search_terms = (industry_name,)
    primary_term = search_terms[0]

    # Step 1: search 取最新 reportId 列表
    search_result = _run_fxbaogao_cli(
        "search", f"{primary_term} 行业景气度",
        "--time", "last3mon", "--json",
    )
    if not search_result or search_result.get("code") != 0:
        return {}
    reports = search_result.get("data", []) or []
    if not reports:
        return {}

    # 清理 <em> 标签后用于筛选（fxbaogao 返回的字段含高亮标签）
    def _clean(s: str) -> str:
        return _strip_em_tags(s or "")

    # 优先级筛选：title 明确含行业本体的研报优先（避免偏题研报）
    # 例：搜"基础化工"返回了 AI 光纤研报（industryName 标为基础化工但内容偏题）
    primary_clean = _clean(primary_term)
    title_strong = [r for r in reports if primary_clean in _clean(r.get("title", ""))]
    # 第二优先：industryName 精确等于 primary_term
    industry_exact = [
        r for r in reports
        if _clean(r.get("industryName", "")) == primary_clean
        and r not in title_strong
    ]
    ranked = title_strong + industry_exact
    if not ranked:
        ranked = reports

    # 按发布时间降序；候选池扩大（前 2*max_reports + max_reports 篇），
    # 因为部分研报可能偏题被后置过滤掉，需要更多候选才能凑够 max_reports 篇
    ranked = sorted(ranked, key=lambda r: r.get("pubTime", 0), reverse=True)
    candidates = ranked[: max(6, max_reports * 3)]

    # Step 2: 对每篇候选研报调 paragraph 取 summary，凑够 max_reports 篇合格的
    summaries: list[tuple[str, str]] = []  # (org_name, summary_text)
    for rpt in candidates:
        if len(summaries) >= max_reports:
            break
        rid = rpt.get("reportId")
        org = rpt.get("orgName", "")
        if rid is None:
            continue
        para_result = _run_fxbaogao_cli(
            "paragraph", str(rid),
            "--keyword", primary_term, "--json",
        )
        if not para_result or para_result.get("code") != 0:
            continue
        data = para_result.get("data", {}) or {}
        summary = data.get("summary", "")
        if not summary or len(summary) < 50:
            continue
        # 后置相关性检查：避免拿到"挂羊头卖狗肉"的研报
        # （如 title 含"基础化工"但内容是光纤光缆）
        if not _is_summary_relevant(summary, primary_term):
            logger.debug(f"fxbaogao: 研报 {rid} summary 偏题，跳过")
            continue
        summary = _strip_em_tags(summary).strip()
        # 去除 markdown 代码块包裹（部分 summary 用 ```markdown ... ``` 包裹）
        summary = re.sub(r"^```(?:markdown)?\s*\n", "", summary)
        summary = re.sub(r"\n```\s*$", "", summary)
        # 降级 summary 内的 heading：避免污染主报告的 H2 结构
        # fxbaogao summary 常含 ##/### 子标题，统一降为 ####（Part 内层级）
        summary = re.sub(r"^#{2,3}\s+", "#### ", summary, flags=re.MULTILINE)
        summaries.append((org, summary))

    if not summaries:
        return {}

    # 合并多篇：取第一篇为主体，第二篇摘要的"风险提示"段补充
    primary_org, primary_summary = summaries[0]
    merged = primary_summary
    if len(summaries) > 1:
        for org, s in summaries[1:]:
            # 提取"风险提示"或"**风险**"段落
            risk_match = re.search(
                r"(\*\*(?:风险提示|风险)\*\*[^\n]*(?:\n(?!\*\*)[^\n]+)*)",
                s,
            )
            if risk_match:
                merged = merged.rstrip() + "\n\n" + risk_match.group(1)
                break

    # 截断控制（避免单段过长）
    if len(merged) > 1500:
        merged = merged[:1500].rstrip() + "…"

    orgs = "、".join(dict.fromkeys(o for o, _ in summaries if o))
    source = f"发现报告（{orgs}）" if orgs else "发现报告"

    return {"viewpoint": merged, "source": source}


# ════════════════════════════════════════════════════════════════════════
# 个股细分题材（tushare 概念反查 + fxbaogao 个股研报）
# ════════════════════════════════════════════════════════════════════════


# 宽基/风格/全市场指数过滤词：这些不是细分题材，从结果中排除
# 注意：用精确匹配（子串包含），避免误杀真题材（如"国企改革"不该被"国企"过滤）
_BROAD_INDEX_KEYWORDS: tuple[str, ...] = (
    "全A", "主板", "科创板", "创业板", "沪股通", "深股通", "陆股通", "港股通",
    "大盘", "小盘", "中盘", "等权", "加权", "除金融", "除科创", "沪深", "沪京深",
    "茅指数", "宁组合", "金仓", "低动量", "高动量", "高盈利", "均衡", "全收益",
    "高股息", "低估值", "高估值", "红利", "风格", "市值",
    "上证指数", "深证成指", "沪深300", "中证500", "中证1000",
    "QFII", "社保", "机构重仓", "证金持股", "融资融券", "漂亮100", "出海50",
    "同花顺", "样本股", "成份股", "行业龙头",
    # "(A股)" 后缀的国际分类（GICS 二三级行业），信息密度低
    "(A股)",
)


def _tushare_stock_concepts(code: str) -> dict[str, list[str]]:
    """通过 tushare ths_member 反查个股所属概念题材。

    使用 con_code 参数反查（一次调用），再用 ths_index 翻译板块代码→名称。
    过滤掉宽基/风格/全市场指数，只保留真正的细分题材概念。

    Args:
        code: A 股代码，如 "600309.SH"

    Returns:
        dict：
          - themes: 题材概念名列表（已过滤宽基），如 ["聚氨酯","煤化工概念","POE胶膜"]
          - all_concepts: 全部概念（含宽基，备用）
        无数据时返回空 dict。
    """
    try:
        from skills.SupremeFormless.core.settings import ensure_project_paths
        ensure_project_paths()
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
    except Exception as e:
        logger.debug(f"tushare import 失败: {e}")
        return {}

    # Step 1: 反查个股所属概念板块
    try:
        boards = call_tushare("ths_member", con_code=code)
    except Exception as e:
        logger.warning(f"tushare ths_member 反查失败 {code}: {e}")
        return {}
    if not boards:
        return {}

    board_codes = [b["ts_code"] for b in boards if b.get("ts_code")]

    # Step 2: 翻译板块代码→名称
    try:
        all_boards = call_tushare("ths_index")
    except Exception as e:
        logger.warning(f"tushare ths_index 失败: {e}")
        return {}
    if not all_boards:
        return {}

    name_map = {b["ts_code"]: b.get("name", "") for b in all_boards}

    # Step 3: 分类 —— 题材概念 vs 宽基/风格
    themes: list[str] = []
    broad: list[str] = []
    for bcode in board_codes:
        name = name_map.get(bcode, "")
        if not name:
            continue
        if any(kw in name for kw in _BROAD_INDEX_KEYWORDS):
            broad.append(name)
        else:
            themes.append(name)

    # 去重保序
    themes = list(dict.fromkeys(themes))
    broad = list(dict.fromkeys(broad))

    if not themes and not broad:
        return {}

    return {"themes": themes, "all_concepts": broad}


def _fxbaogao_stock_themes(code: str, stock_name: str, max_reports: int = 2) -> dict[str, str]:
    """通过 fxbaogao 个股研报提取细分题材动态。

    与 _fxbaogao_industry_research 的区别：
      - 行业级：搜行业关键词（"基础化工 行业景气度"），拿行业整体研报
      - 个股级（本函数）：搜个股名（"万华化学"），拿个股研报，
        从 paragraph summary 提取细分业务条线（聚氨酯/石化/新材料等）、
        产品价格变动、产能投产等题材级信号。

    Args:
        code: 股票代码（如 "600309.SH"）
        stock_name: 股票名称（如 "万华化学"）
        max_reports: 最多取几篇研报

    Returns:
        dict，可能含字段：
          - themes: 细分题材动态 markdown 段落
          - source: 来源标注
        无数据时返回空 dict。
    """
    if not stock_name or stock_name == code:
        return {}

    # Step 1: 搜个股名取最新研报
    search_result = _run_fxbaogao_cli(
        "search", stock_name, "--time", "last3mon", "--json",
    )
    if not search_result or search_result.get("code") != 0:
        return {}
    reports = search_result.get("data", []) or []
    if not reports:
        return {}

    # 按时间降序，候选池扩大（部分 summary 可能不含细分题材，需跳过）
    reports = sorted(reports, key=lambda r: r.get("pubTime", 0), reverse=True)
    candidates = reports[: max(6, max_reports * 3)]

    # Step 2: 对每篇调 paragraph，提取细分题材段
    themes_parts: list[str] = []
    used_orgs: list[str] = []
    for rpt in candidates:
        if len(used_orgs) >= max_reports:
            break
        rid = rpt.get("reportId")
        org = rpt.get("orgName", "")
        if rid is None:
            continue
        para_result = _run_fxbaogao_cli(
            "paragraph", str(rid),
            "--keyword", stock_name, "--json",
        )
        if not para_result or para_result.get("code") != 0:
            continue
        data = para_result.get("data", {}) or {}
        summary = data.get("summary", "")
        if not summary or len(summary) < 80:
            continue
        summary = _strip_em_tags(summary).strip()
        # 去除代码块包裹
        summary = re.sub(r"^```(?:markdown)?\s*\n", "", summary)
        summary = re.sub(r"\n```\s*$", "", summary)

        # 提取细分题材段落：优先匹配含"业务/产品/收入/条线/系列/景气/涨价/
        # 产能/投产/新材料/新能源"等题材信号的段落
        theme_segments = _extract_theme_segments(summary)
        if not theme_segments:
            continue

        # 标题降级（与行业研报一致）
        theme_segments = re.sub(r"^#{2,3}\s+", "#### ", theme_segments, flags=re.MULTILINE)
        # 标注来源机构
        if org:
            theme_segments = f"*（{org}）*\n{theme_segments}"
        themes_parts.append(theme_segments)
        if org:
            used_orgs.append(org)

    if not themes_parts:
        return {}

    # 合并：多篇用 --- 分隔，控制总长度
    merged = "\n\n---\n\n".join(themes_parts)
    if len(merged) > 1800:
        merged = merged[:1800].rstrip() + "…"

    orgs = "、".join(dict.fromkeys(used_orgs))
    source = f"发现报告个股研报（{orgs}）" if orgs else "发现报告个股研报"

    return {"themes": merged, "source": source}


def _extract_theme_segments(summary: str) -> str:
    """从 paragraph summary 中提取含细分题材信号的段落。

    信号词（任一命中即保留该段）：
      - 业务条线：业务、条线、系列、板块、收入结构、收入占比
      - 产品/价格：产品价格、涨价、降价、均价、毛利率、价差
      - 产能/投产：产能、投产、放量、扩产、项目
      - 题材概念：新材料、新能源、电池、POE、半导体、AI、高端、国产替代
    """
    if not summary:
        return ""

    theme_signals = [
        # 业务条线
        "业务", "条线", "系列", "收入结构", "收入占比", "营收结构",
        "主营业务", "产品结构", "业务结构",
        # 产品/价格
        "产品价格", "涨价", "降价", "均价", "毛利率", "价差", "提价",
        # 产能/投产
        "产能", "投产", "放量", "扩产", "项目", "在建",
        # 题材概念
        "新材料", "新能源", "电池", "POE", "半导体", "芯片",
        "AI", "高端", "国产替代", "技术创新", "技术突破", "研发",
    ]

    # 按 markdown 段落/小节切分（#### / - bullet / 空行分隔的段落）
    lines = summary.splitlines()
    kept: list[str] = []
    current_block: list[str] = []

    def _flush_block():
        if not current_block:
            return
        block_text = "\n".join(current_block).strip()
        if not block_text:
            current_block.clear()
            return
        # 检查信号词
        if any(sig in block_text for sig in theme_signals):
            kept.append(block_text)
        current_block.clear()

    for line in lines:
        # heading 开始新 block
        if re.match(r"^#{1,4}\s+", line):
            _flush_block()
            current_block.append(line)
        elif line.strip() == "":
            _flush_block()
        else:
            current_block.append(line)
    _flush_block()

    if not kept:
        # fallback：summary 较短时整体保留
        if len(summary) < 600 and any(sig in summary for sig in theme_signals):
            return summary.strip()
        return ""

    # 合并去重相邻重复段，控制长度
    result = "\n\n".join(kept)
    if len(result) > 1200:
        result = result[:1200].rstrip() + "…"
    return result


# ════════════════════════════════════════════════════════════════════════
# 网络搜索补充（百度，最后的兜底数据源）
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

    # ── 2.5) 尝试从 taxonomy 覆盖 industry_name ────────────────────
    compiled_dir = _find_compiled_dir()
    if compiled_dir and code:
        try:
            taxonomy = _extract_stock_taxonomy(code, stock_name, compiled_dir)
            if taxonomy:
                # 用第一个 taxonomy 标签作为 industry_name（如"光伏设备"）
                # 替代 fetcher 的不准确分类（如"化学制品"）
                industry_name = taxonomy[0]
        except Exception:
            pass

    if not industry_name:
        industry_name = "综合"

    # ── 3) 扫描 wiki 行业页面 ────────────────────────────────────────
    compiled_dir = _find_compiled_dir()
    industry_pages_scored: List[Tuple[Path, int]] = []
    industry_pages: List[Path] = []
    if compiled_dir and industry_name:
        try:
            industry_pages_scored = _scan_industry_pages(
                industry_name, compiled_dir, stock_name=stock_name, code=code,
            )
            industry_pages = [p for p, _ in industry_pages_scored]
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

    # ── 5) 数据源补充：fxbaogao 研报优先，百度搜索兜底 ──────────────
    fxbaogao_data: dict[str, str] = {}
    web_data: dict[str, str] = {}
    need_supplement = not wiki_trend or not wiki_sentiment
    if need_supplement and industry_name:
        # 5a) fxbaogao 行业研报（高信噪比，优先）
        try:
            fxbaogao_data = _fxbaogao_industry_research(industry_name)
        except Exception as e:
            logger.warning(f"_fxbaogao_industry_research failed: {e}")
        # 5b) fxbaogao 也无数据时，百度兜底
        if not fxbaogao_data:
            try:
                web_data = _web_search_industry(industry_name)
            except Exception as e:
                logger.warning(f"_web_search_industry failed: {e}")

    # ── 5c) 个股细分题材（tushare 概念反查 + fxbaogao 个股研报） ────
    # 5c-1: tushare 概念板块归属（官方分类，精确）
    stock_concepts: dict[str, list[str]] = {}
    try:
        stock_concepts = _tushare_stock_concepts(code)
    except Exception as e:
        logger.warning(f"_tushare_stock_concepts failed: {e}")

    # 5c-2: fxbaogao 个股研报（业务条线/产品价格/产能投产等动态信号）
    # 无论行业级数据是否齐全，个股细分题材都值得展示（选股核心信号）
    stock_themes: dict[str, str] = {}
    if stock_name and stock_name != code:
        try:
            stock_themes = _fxbaogao_stock_themes(code, stock_name)
        except Exception as e:
            logger.warning(f"_fxbaogao_stock_themes failed: {e}")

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
        fxbaogao_data=fxbaogao_data,
        stock_concepts=stock_concepts,
        stock_themes=stock_themes,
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
            "has_fxbaogao": bool(fxbaogao_data.get("viewpoint")),
            "has_stock_concepts": bool(stock_concepts.get("themes")),
            "has_stock_themes": bool(stock_themes.get("themes")),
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
    fxbaogao_data: dict[str, str],
    stock_concepts: dict[str, list[str]],
    stock_themes: dict[str, str],
    web_data: dict[str, str],
    has_wiki: bool,
) -> str:
    lines: List[str] = []

    # ── 所属行业 ──
    name_part = f"（{stock_name}）" if stock_name and stock_name != code else ""
    lines.append(f"**所属行业：** {industry_name}{name_part}")
    lines.append("")

    # ── 行业景气度（wiki 优先，fxbaogao 次之，百度最后） ──
    if wiki_sentiment:
        lines.append(f"**行业景气度：** {_trim(wiki_sentiment, 400)}")
        lines.append("")
    elif web_data.get("sentiment"):
        lines.append(f"**行业景气度：** {web_data['sentiment']}")
        lines.append("")
    else:
        lines.append("**行业景气度：** 暂无明确判断（可参考下方行业研报/基本面信息）")
        lines.append("")

    # ── 行业走势（wiki 优先，百度兜底） ──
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

    # ── 行业研报观点（fxbaogao，高信噪比结构化摘要） ──
    if fxbaogao_data.get("viewpoint"):
        lines.append(f"**行业研报观点（{fxbaogao_data.get('source', '发现报告')}）：**")
        lines.append("")
        lines.append(fxbaogao_data["viewpoint"])
        lines.append("")

    # ── 所属概念题材（tushare ths_member 官方分类） ──
    if stock_concepts.get("themes"):
        themes_list = stock_concepts["themes"]
        # 题材概念用顿号分隔，超过 20 个只展示前 20 个
        if len(themes_list) > 20:
            shown = "、".join(themes_list[:20])
            shown += f" 等 {len(themes_list)} 个"
        else:
            shown = "、".join(themes_list)
        lines.append(f"**所属概念题材（tushare，{len(themes_list)} 个）：** {shown}")
        lines.append("")

    # ── 细分题材动态（个股级，fxbaogao 个股研报） ──
    if stock_themes.get("themes"):
        lines.append(f"**细分题材动态（{stock_themes.get('source', '发现报告个股研报')}）：**")
        lines.append("")
        lines.append(stock_themes["themes"])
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
            for p, score in pages_shown:
                # 跳过低分和 placeholder 页面
                if score < 60:
                    continue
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
    if stock_concepts.get("themes"):
        data_sources.append("tushare 概念分类")
    if fxbaogao_data.get("viewpoint"):
        data_sources.append(fxbaogao_data.get("source", "发现报告"))
    if stock_themes.get("themes"):
        data_sources.append(stock_themes.get("source", "发现报告个股研报"))
    if web_data.get("trend"):
        data_sources.append("网络搜索补")
    if data_sources:
        lines.append(f"> 数据来源：{' / '.join(data_sources)}")
        lines.append("")
    else:
        lines.append("> 数据来源：Tushare 行业归属")
        lines.append("")

    return "\n".join(lines)
