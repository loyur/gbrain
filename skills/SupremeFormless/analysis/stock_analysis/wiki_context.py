# -*- coding: utf-8 -*-
"""wiki_context — Finance Wiki 上下文加载器(完整版,对接 MacClaw 知识库)。

设计原则(由朱雀方案 2026-06-17 锁定):
  1. 始终返回 ``FinanceWikiContext``,绝不抛异常 — 缺数据时 ``has_content=False``。
  2. 覆盖 4 类市场(A 股 / 港股 / 美股 / 台湾股),按 ts_code 后缀分目录查找。
  3. frontmatter 解析三级 fallback:rainevo ``load_markdown`` → 内置 ``_simple_yaml_load`` → 空 dict。
  4. 不新增 PyYAML 依赖;PyYAML 缺失时自动回退到内置解析器。
  5. 复用 ``skills.rainevo.wiki_manager._shared`` 的现有接口,跨模块导入失败时仍能自给自足。
  6. 字段定义与 reporter.py 既有调用完全兼容(见 integration_plan.md §3.3)。

下游消费者:
  - reporter.py:707  ``load_finance_wiki_context(code, stock_name)``
  - reporter.py:842  ``_render_finance_wiki_context(context)`` (用 page.* / context.related_pages)
  - reporter.py:1425 ``_render_footer(..., wiki_context)`` (用 has_content)
"""
from __future__ import annotations

import json as _json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ── rainevo 复用层(带 try/except 兜底) ─────────────────────────────────────
try:  # pragma: no cover - import path
    from skills.rainevo.wiki_manager._shared import (  # type: ignore
        load_markdown as _rm_load_markdown,
        WIKI_ROOT as _RM_WIKI_ROOT,
    )
    _HAVE_RM = True
except Exception as _e:  # pragma: no cover
    logger.debug("rainevo import unavailable: %s", _e)
    _HAVE_RM = False
    _rm_load_markdown = None  # type: ignore
    _RM_WIKI_ROOT = None  # type: ignore

# ── 硬编码兜底(rainevo 不可用时用) ───────────────────────────────────────
_FALLBACK_COMPILED_DIRS: Tuple[Path, ...] = (
    Path("/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled"),
)

# 交易所 → 个股子目录
EXCHANGE_SUBDIRS = {
    "SH": "个股分析",
    "SZ": "个股分析",
    "BJ": "个股分析",
    "HK": "港股",
    "US": "美股",
    "TW": "台湾股",
}

# 概念性/行业性目录(用于相关页扫描)
CONCEPT_DIRS: Tuple[str, ...] = (
    "AI算力", "新能源", "周期行业", "金融地产", "消费医药",
    "高端制造", "宏观研究", "行业基本面研究", "方法论", "政策",
)
# 历史事件目录(按日期命名)
HISTORICAL_DIRS: Tuple[str, ...] = ("每日信息汇总", "散户情绪")


def _compiled_dir() -> Path:
    """解析 MacClaw finance/compiled 目录;rainevo 失败则用硬编码。"""
    if _HAVE_RM and _RM_WIKI_ROOT is not None:
        cand = _RM_WIKI_ROOT / "finance" / "compiled"
        if cand.exists():
            return cand
    for c in _FALLBACK_COMPILED_DIRS:
        if c.exists():
            return c
    return _FALLBACK_COMPILED_DIRS[0]


# ════════════════════════════════════════════════════════════════════════════
# 公共数据结构(与 stub 完全兼容)
# ════════════════════════════════════════════════════════════════════════════

@dataclass
class WikiPage:
    title: str = ""
    path: str = ""
    updated: str = ""
    summary: str = ""
    key_info: str = ""
    source_anchors: List[str] = field(default_factory=list)


@dataclass
class FinanceWikiContext:
    has_content: bool = False
    stock_name: Optional[str] = None
    stock_page: Optional[WikiPage] = None
    related_pages: List[WikiPage] = field(default_factory=list)
    concept_summaries: List[str] = field(default_factory=list)
    historical_events: List[str] = field(default_factory=list)
    source_paths: List[str] = field(default_factory=list)


# ════════════════════════════════════════════════════════════════════════════
# 阶段 1:路径解析
# ════════════════════════════════════════════════════════════════════════════

def _guess_a_share_exchange(code6: str) -> str:
    """简化版 A 股 6 位代码 → 交易所(朱雀方案 §4.2)。

    - 60/68/90 开头 → SH(沪主板/科创板/B 股)
    - 00/30/20 开头 → SZ(深主板/创业板/B 股)
    - 43/83/87/92 开头 → BJ(北交所,2026 起活跃)
    - 其它 → 默认 SH
    """
    pfx = (code6 or "")[:2]
    if pfx in {"60", "68", "90"}:
        return "SH"
    if pfx in {"00", "30", "20"}:
        return "SZ"
    if pfx in {"43", "83", "87", "92"}:
        return "BJ"
    return "SH"


def _subdirs_for_exchange(exchange: str) -> List[str]:
    """根据交易所后缀返回候选子目录(顶层 + 港/美/台 嵌套)。"""
    ex = (exchange or "").upper()
    if ex in {"SH", "SZ", "BJ"}:
        return ["个股分析"]
    nested = EXCHANGE_SUBDIRS.get(ex)
    if not nested:
        return []
    return [f"个股分析/{nested}"]


def _resolve_wiki_path(code: str) -> Optional[Path]:
    """根据 ts_code 解析唯一匹配的 .md 路径;无匹配返回 None。

    算法(朱雀方案 §4.1):
      1. 形如 ``600519.SH`` / ``00100.HK`` 的带后缀形式 → 在对应子目录 glob ``{code}-*.md``。
      2. 6 位纯数字(无后缀)→ 推断交易所,正向 + 对调交易所重试。
      3. 其它形式(港股/美股/台股不带后缀)→ 不识别,返回 None。
    """
    if not code:
        return None
    code = code.strip().upper()
    if not code:
        return None
    base = _compiled_dir()
    if not base.exists():
        return None

    # 1) 带交易所后缀
    if "." in code:
        exchange = code.split(".")[-1].upper()
        for sub in _subdirs_for_exchange(exchange):
            parent = base / sub
            if not parent.exists():
                continue
            for p in sorted(parent.glob(f"{code}-*.md")):
                return p
        return None

    # 2) 6 位纯数字 A 股
    if code.isdigit() and len(code) == 6:
        primary = _guess_a_share_exchange(code)
        for exch in (primary, "SZ" if primary == "SH" else "SH"):
            parent = base / "个股分析"
            if not parent.exists():
                continue
            for p in sorted(parent.glob(f"{code}.{exch}-*.md")):
                return p

    return None


# ════════════════════════════════════════════════════════════════════════════
# 阶段 2:frontmatter 解析与段落提取
# ════════════════════════════════════════════════════════════════════════════

_HEADING_RE = re.compile(r"^#{1,3}\s+(.+?)\s*$", re.MULTILINE)
_NEXT_HEADING_RE = re.compile(r"^#{1,3}\s+\S", re.MULTILINE)
_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.+?)\s*$")

_SECTION_HEADINGS = {
    "summary": ("摘要", "一句话定位", "定位"),
    "key_info": (
        "关键信息", "关键信息摘录", "关键点",
        "基本面与核心业务", "核心业务", "核心信息", "关键跟踪指标",
    ),
    "sources": ("来源锚点", "来源", "参考资料"),
}
_KEY_INFO_HEADING_KEYWORDS = ("基本面", "核心", "关键")


def _simple_yaml_load(text: str) -> dict:
    """极简 YAML 解析(PyYAML 不可用时的 fallback)。

    复刻 ``skills.rainevo.wiki_manager._shared._simple_yaml_load`` 的核心行为。
    支持: ``key: value`` / ``key: [a, b]`` / ``key: {json}`` / 多行 list 形式。
    """
    data: dict = {}
    current_key: Optional[str] = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") and current_key:
            data.setdefault(current_key, [])
            if isinstance(data[current_key], list):
                data[current_key].append(line[4:].strip().strip('"').strip("'"))
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        current_key = key
        if not value:
            data[key] = []
            continue
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            data[key] = [p.strip().strip('"').strip("'") for p in inner.split(",") if p.strip()]
            continue
        if value.startswith("{") and value.endswith("}"):
            try:
                data[key] = _json.loads(value)
            except _json.JSONDecodeError:
                data[key] = value.strip('"').strip("'")
            continue
        data[key] = value.strip('"').strip("'")
    return data


def _load_markdown_local(path: Path) -> Tuple[dict, str]:
    """三级 fallback:rainevo load_markdown → 内置 _simple_yaml_load → 空 frontmatter。

    任何异常都降级为 ``({}, body_text)``,绝不抛到调用方。
    """
    if _HAVE_RM and _rm_load_markdown is not None:
        try:
            return _rm_load_markdown(path)
        except Exception as e:
            logger.debug("rainevo load_markdown failed for %s: %s; local fallback", path, e)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        logger.warning("Failed to read %s: %s", path, e)
        return {}, ""
    if not text.startswith("---\n"):
        return {}, text
    rest = text[4:]
    marker = "\n---\n"
    idx = rest.find(marker)
    if idx < 0:
        return {}, text
    fm_text = rest[:idx]
    body = rest[idx + len(marker):]
    try:
        return _simple_yaml_load(fm_text), body
    except Exception as e:
        logger.debug("Frontmatter parse failed for %s: %s", path, e)
        return {}, body


def _first_h1(body: str) -> str:
    """返回 body 中第一个 H1 标题;没有则返回空串。"""
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()
    return ""


def _next_heading_at_or_above(rest: str, level: int) -> int:
    """返回 rest 中下一个 level 或更高级 heading 的 start 位置;无则返回 len(rest)。"""
    pattern = re.compile(rf"^#{{1,{level}}}\s+\S", re.MULTILINE)
    m = pattern.search(rest)
    return m.start() if m else len(rest)


def _extract_section(body: str, headings: Tuple[str, ...], limit: int = 500) -> str:
    """提取匹配任一 heading 的段落到下一个同级或更高级 heading 之前;截断到 ``limit`` 字符。"""
    pattern = "|".join(re.escape(h) for h in headings)
    m = re.search(rf"^#{{1,3}}\s*(?:{pattern})[^\n]*$", body, re.MULTILINE)
    if not m:
        return ""
    # 推断 section heading 的级别
    level_match = re.match(r"^(#{1,3})", m.group(0))
    level = len(level_match.group(1)) if level_match else 2
    rest = body[m.end():]
    end = _next_heading_at_or_above(rest, level)
    text = re.sub(r"\s+", " ", rest[:end]).strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def _extract_inline_locator(body: str) -> str:
    """fallback: 抓 "**一句话定位**：..." 或 "**业务定位**：..." 这种内联字段(实际数据常见)。

    兼容全角冒号 (：,U+FF1A) 和半角冒号 (:)。
    实际数据形态: ``**一句话定位**：高端白酒龙头...``(冒号在第二对 ** 之后)。
    """
    pattern = r"\*\*(?:一句话定位|业务定位|核心定位)\*\*\s*[：:]\s*(.+?)(?:\n|$)"
    m = re.search(pattern, body)
    if m:
        return m.group(1).strip()
    return ""


def _fallback_summary(body: str, limit: int = 500) -> str:
    """最终 fallback:H1 之后第一个有意义的段落(plan 严格匹配失败时用)。"""
    text = body
    # 跳过 H1
    lines = text.splitlines()
    started = False
    buf: List[str] = []
    for line in lines:
        s = line.strip()
        if not started:
            if s.startswith("# "):
                started = True
            continue
        if not s:
            if buf:
                buf.append("")
            continue
        # 跳过水平分隔线 / 块引用
        if s in {"---", "***"} or s.startswith("<!--"):
            continue
        if s.startswith(">"):
            continue
        # 遇到下一个 H2 结束
        if s.startswith("## "):
            break
        buf.append(s)
        if sum(len(x) for x in buf) > limit:
            break
    out = re.sub(r"\s+", " ", " ".join(buf)).strip()
    if len(out) > limit:
        out = out[:limit].rstrip() + "…"
    return out


def _extract_bullets(body: str, headings: Tuple[str, ...], limit: int = 8) -> List[str]:
    """提取段落的 bullet list 项(去重,保序,截断到 ``limit``)。"""
    pattern = "|".join(re.escape(h) for h in headings)
    m = re.search(rf"^#{1,3}\s*(?:{pattern})[^\n]*$", body, re.MULTILINE)
    if not m:
        return []
    level_match = re.match(r"^(#{1,3})", m.group(0))
    level = len(level_match.group(1)) if level_match else 2
    rest = body[m.end():]
    end = _next_heading_at_or_above(rest, level)
    section = rest[:end]
    out: List[str] = []
    for line in section.splitlines():
        bm = _BULLET_RE.match(line)
        if not bm:
            continue
        text = bm.group(1).strip()
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return out


_NUMBERED_SECTION_RE = re.compile(
    r"^#{1,4}\s*\d+[\.\、]\s*(.+?)\s*$", re.MULTILINE
)


def _extract_numbered_sections(
    body: str,
    headings_map: dict[str, Tuple[str, ...]],
    limit: int = 500,
) -> dict[str, str]:
    """匹配 ``### 1. xxx`` / ``### 2. xxx`` 格式的编号段落，根据关键词归类。

    Args:
        body: 页面正文
        headings_map: {"key_info": ("基本面", "核心"), "summary": ("定位", "赚钱")}
        limit: 每类最大字符数

    Returns:
        {category_key: text}
    """
    results: dict[str, str] = {}
    for m in _NUMBERED_SECTION_RE.finditer(body):
        heading_text = m.group(1).strip()
        # 判断归属
        assigned = None
        for cat, keywords in headings_map.items():
            if any(kw in heading_text for kw in keywords):
                assigned = cat
                break
        if assigned is None:
            continue
        # 提取内容到下一个同级/更高级 heading
        level_match = re.match(r"^(#{1,4})", m.group(0))
        level = len(level_match.group(1)) if level_match else 3
        rest = body[m.end():]
        end = _next_heading_at_or_above(rest, level)
        text = re.sub(r"\s+", " ", rest[:end]).strip()
        if not text:
            continue
        if assigned in results:
            results[assigned] += " " + text
        else:
            results[assigned] = text
    # 截断
    for k in results:
        if len(results[k]) > limit:
            results[k] = results[k][:limit].rstrip() + "…"
    return results


_A_SHARE_CODE_RE = re.compile(r"\b\d{6}\.(SH|SZ|BJ)\b")


def _denoise_key_info(text: str, code: str) -> str:
    """剔除 key_info 中非目标股票的 A 股代码句子。"""
    if not text or not code:
        return text
    sentences = re.split(r"(?<=[。！？\n])", text)
    cleaned = []
    for s in sentences:
        s = s.strip()
        if not s:
            continue
        for m in _A_SHARE_CODE_RE.finditer(s):
            if m.group(0) != code:
                break  # 句子含非目标代码，跳过
        else:
            cleaned.append(s)
    return " ".join(cleaned) if cleaned else text

def _extract_code_from_path(path: Path) -> str:
    """从文件名提取股票代码，如 '688556.SH-高测股份.md' → '688556.SH'。"""
    stem = path.stem
    m = re.match(r"^(\d{6}\.(?:SH|SZ|BJ))", stem)
    if m:
        return m.group(1)
    # 也尝试 A股代码.SH-名称 格式
    m = re.match(r"^(\d{6}\.(?:SH|SZ|BJ))", stem)
    return m.group(0) if m else ""


def _parse_page(path: Path) -> WikiPage:
    """读 + 解析单个 .md → WikiPage。任何异常都降级为最小可用 WikiPage。"""
    try:
        frontmatter, body = _load_markdown_local(path)
    except Exception as e:
        logger.warning("_load_markdown failed for %s: %s", path, e)
        frontmatter, body = {}, ""
    # title: frontmatter → body H1 → 文件名
    title = (
        str(frontmatter.get("title") or "").strip()
        or _first_h1(body)
        or path.stem
    )
    # updated: frontmatter.updated → compiled_at → created(各取日期前 10 字符)
    updated = (
        str(frontmatter.get("updated") or "").strip()[:10]
        or str(frontmatter.get("compiled_at") or "").strip()[:10]
        or str(frontmatter.get("created") or "").strip()[:10]
    )
    summary = _extract_section(body, _SECTION_HEADINGS["summary"], limit=500)
    if not summary:
        # 实际数据常用 "**一句话定位**：..." 内联 — plan 未覆盖,作 fallback
        summary = _extract_inline_locator(body)
    if not summary:
        # 终极 fallback:H1 之后首段(兼容无 frontmatter 的页面如万科Ａ)
        summary = _fallback_summary(body, limit=500)

    key_info = _extract_section(body, _SECTION_HEADINGS["key_info"], limit=500)
    if not key_info:
        # 更宽泛匹配：任何 H2/H3 标题含 基本面/核心/关键
        kw_pattern = "|".join(re.escape(kw) for kw in _KEY_INFO_HEADING_KEYWORDS)
        m = re.search(
            rf"^#{{1,3}}\s*(?:.*?{kw_pattern}.*?)\s*$", body, re.MULTILINE
        )
        if m:
            level_match = re.match(r"^(#{1,3})", m.group(0))
            level = len(level_match.group(1)) if level_match else 2
            rest = body[m.end():]
            end = _next_heading_at_or_above(rest, level)
            text = re.sub(r"\s+", " ", rest[:end]).strip()
            if len(text) > 500:
                text = text[:500].rstrip() + "…"
            key_info = text
    if not key_info:
        # fallback 2: 数字编号段落匹配 (### 1. 基本面与核心业务)
        numbered = _extract_numbered_sections(body, {
            "key_info": _KEY_INFO_HEADING_KEYWORDS,
            "summary": ("定位", "赚钱", "业务", "公司"),
        }, limit=500)
        if numbered.get("key_info"):
            key_info = numbered["key_info"]
        if not summary and numbered.get("summary"):
            summary = numbered["summary"]
    if not key_info:
        # fallback 3: "## 三、未来增长点..." 段(实际数据常见)
        m = re.search(r"^#{1,3}\s*三、.*$", body, re.MULTILINE)
        if m:
            level_match = re.match(r"^(#{1,3})", m.group(0))
            level = len(level_match.group(1)) if level_match else 2
            rest = body[m.end():]
            end = _next_heading_at_or_above(rest, level)
            text = re.sub(r"\s+", " ", rest[:end]).strip()
            if len(text) > 500:
                text = text[:500].rstrip() + "…"
            key_info = text
    # 去噪：剔除非目标股票的 A 股代码句子
    key_info = _denoise_key_info(key_info, _extract_code_from_path(path))

    source_anchors = _extract_bullets(body, _SECTION_HEADINGS["sources"], limit=8)
    if not source_anchors:
        # fallback 到 frontmatter.sources
        raw_sources = frontmatter.get("sources")
        if isinstance(raw_sources, list):
            source_anchors = [str(s).strip() for s in raw_sources if str(s).strip()][:6]
        elif isinstance(raw_sources, str) and raw_sources.strip():
            source_anchors = [raw_sources.strip()]
    return WikiPage(
        title=title,
        path=str(path),
        updated=updated,
        summary=summary,
        key_info=key_info,
        source_anchors=source_anchors,
    )


def _to_relative(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


def _is_placeholder_fn(text: str) -> bool:
    """判断文本是否为 placeholder/占位内容。"""
    if not text:
        return False
    placeholder_words = [
        "此页承接原细分目录", "素材不足", "无法形成有效摘要",
        "未提供可提炼的具体事实", "已从原细分目录迁移",
    ]
    return any(w in text for w in placeholder_words)


# ════════════════════════════════════════════════════════════════════════════
# 阶段 3:相关页 + 概念摘要
# ════════════════════════════════════════════════════════════════════════════

def _file_mentions(path: Path, code: str, stock_name: Optional[str]) -> bool:
    """轻量级:读文件前 8KB 检查是否提到 ``code`` 或 ``stock_name``。"""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            head = f.read(8192)
    except Exception:
        return False
    if not head:
        return False
    if code and code in head:
        return True
    if code and "." in code:
        bare = code.split(".")[0]
        if bare and bare in head:
            return True
    if stock_name and stock_name in head:
        return True
    return False


def _iter_concept_files(base: Path) -> List[Path]:
    """收集概念目录里所有 .md(去重,按路径排序)。"""
    out: List[Path] = []
    seen: set = set()
    for d in CONCEPT_DIRS:
        parent = base / d
        if not parent.exists():
            continue
        for p in parent.rglob("*.md"):
            if p in seen:
                continue
            seen.add(p)
            out.append(p)
    return out


def _score_related_page(
    path: Path,
    code: str,
    stock_name: Optional[str],
    base: Path,
) -> int:
    """为 related page 评分，分数越高越相关。

    评分规则：
      加分：正文含 stock_name +30；正文含 code（非仅 related_stocks） +20；
            文件名含 stock_name +60；所在目录是 CONCEPT_DIRS +10
      扣分：placeholder/素材不足 -120；只在 related_stocks 行出现 code -100；
            index/readme/hot/log -50；内容过短（<200 字符）-40
    """
    score = 0
    stem_lower = path.stem.lower()
    name_lower = (stock_name or "").lower()

    # 扣分：排除性文件名
    if stem_lower in ("readme", "hot", "log", "index", "市场沉淀"):
        score -= 50

    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:8192]
    except Exception:
        return score

    # 判断 placeholder
    placeholder_words = [
        "此页承接原细分目录", "素材不足", "无法形成有效摘要",
        "未提供可提炼的具体事实", "已从原细分目录迁移",
    ]
    if any(w in head for w in placeholder_words):
        score -= 120

    # 内容过短
    try:
        full = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        full = head
    if len(full) < 200:
        score -= 40

    # 判断 code 在哪里出现
    bare_code = code.split(".")[0] if "." in code else code
    code_in_related_stocks_only = False
    code_in_body = False
    if code and code in full:
        code_in_body = True
    if bare_code and bare_code in full:
        code_in_body = True

    # 检查是否只在 related_stocks 行出现
    if code_in_body:
        lines_with_code = [
            l for l in full.splitlines()
            if (code in l or bare_code in l)
        ]
        if lines_with_code:
            non_related = [
                l for l in lines_with_code
                if "related_stocks" not in l.lower()
                and "关联个股" not in l
                and "same_sector" not in l
                and "cross_references" not in l
                and not l.strip().startswith("- [")
            ]
            if not non_related:
                code_in_related_stocks_only = True

    if code_in_related_stocks_only:
        score -= 100
    if code_in_body and not code_in_related_stocks_only:
        score += 20

    # 正文含 stock_name
    if stock_name and stock_name in full:
        score += 30

    # 文件名含 stock_name
    if name_lower and name_lower in stem_lower:
        score += 60

    # 目录加分
    for part in path.parts:
        if part in CONCEPT_DIRS:
            score += 10
            break

    return score


def _find_related_pages(
    stock_page: Optional[WikiPage],
    code: str,
    stock_name: Optional[str],
    limit: int = 6,
) -> List[WikiPage]:
    """扫 ``CONCEPT_DIRS`` 下提到该股票代码/名称的页面;排除自身。

    使用评分制排序，跳过低分和 placeholder 页面。
    """
    base = _compiled_dir()
    if not base.exists() or not code:
        return []
    own_path = Path(stock_page.path).resolve() if stock_page else None

    # 收集所有候选并评分
    candidates: List[Tuple[Path, int]] = []
    for p in _iter_concept_files(base):
        if own_path is not None and p.resolve() == own_path:
            continue
        if not _file_mentions(p, code, stock_name):
            continue
        score = _score_related_page(p, code, stock_name, base)
        # 入选条件：score >= 40 且正文明确含 stock_name/code
        # 或 score >= 60
        bare_code = code.split(".")[0] if "." in code else code
        try:
            head = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            head = ""
        body_has_target = (stock_name and stock_name in head) or (bare_code and bare_code in head)
        if score >= 60 or (score >= 40 and body_has_target):
            candidates.append((p, score))

    # 按分数降序排列
    candidates.sort(key=lambda x: x[1], reverse=True)

    found: List[WikiPage] = []
    for p, score in candidates[:limit * 2]:  # 多取一些，parse 后可能丢
        try:
            page = _parse_page(p)
            page.path = _to_relative(p, base)
            # 跳过 placeholder
            if page.summary and _is_placeholder_fn(page.summary):
                continue
            found.append(page)
        except Exception as e:
            logger.debug("parse related page %s failed: %s", p, e)
        if len(found) >= limit:
            break
    return found


def _find_concept_pages(
    stock_page: Optional[WikiPage],
    code: str,
    stock_name: Optional[str],
    limit: int = 5,
) -> List[str]:
    """从相关页里挑概念页摘要(去重,截断)。"""
    related = _find_related_pages(stock_page, code, stock_name, limit=max(limit, 8))
    out: List[str] = []
    seen: set = set()
    for p in related:
        excerpt = p.summary or p.key_info or p.title
        line = f"- `{p.path}`：{p.title}"
        if excerpt:
            line += f" — {excerpt[:200]}"
        if line in seen:
            continue
        seen.add(line)
        out.append(line)
        if len(out) >= limit:
            break
    return out


# ════════════════════════════════════════════════════════════════════════════
# 阶段 4:历史事件 + 错误兜底
# ════════════════════════════════════════════════════════════════════════════

def _find_historical_events(
    code: str,
    stock_name: Optional[str],
    limit: int = 3,
) -> List[str]:
    """扫 ``每日信息汇总`` / ``散户情绪`` 目录,找提到该股票的事件摘要。"""
    base = _compiled_dir()
    if not base.exists() or not code:
        return []
    out: List[str] = []
    for d in HISTORICAL_DIRS:
        parent = base / d
        if not parent.exists():
            continue
        # 按文件名倒序(日期文件通常 YYYY-MM-DD.md);限制最多 60 个避免过度扫描
        date_files = sorted(
            (p for p in parent.glob("*.md") if p.is_file()),
            reverse=True,
        )[:60]
        for p in date_files:
            if not _file_mentions(p, code, stock_name):
                continue
            try:
                page = _parse_page(p)
                excerpt = page.summary or page.key_info
                if not excerpt:
                    continue
                if len(excerpt) > 240:
                    excerpt = excerpt[:240].rstrip() + "…"
                line = f"- `{_to_relative(p, base)}`（{page.updated or '历史'}）：{excerpt}"
                out.append(line)
            except Exception as e:
                logger.debug("parse historical %s failed: %s", p, e)
            if len(out) >= limit:
                return out
    return out


# ════════════════════════════════════════════════════════════════════════════
# 阶段 5:主入口
# ════════════════════════════════════════════════════════════════════════════

def load_finance_wiki_context(code: str, stock_name: Optional[str] = None) -> FinanceWikiContext:
    """加载指定股票的 Finance Wiki 上下文。**永不抛异常**。

    Returns:
        ``FinanceWikiContext`` — 缺数据时 ``has_content=False``,所有列表字段为空。
    """
    ctx = FinanceWikiContext(stock_name=stock_name)
    try:
        path = _resolve_wiki_path(code)
        if path is None:
            logger.info("No wiki page for code=%s", code)
            return ctx
        try:
            page = _parse_page(path)
        except Exception as e:
            logger.warning("parse stock page %s failed: %s", path, e)
            return ctx
        base = _compiled_dir()
        page.path = _to_relative(path, base)
        ctx.stock_page = page
        ctx.has_content = True

        # 相关页
        try:
            ctx.related_pages = _find_related_pages(page, code, stock_name, limit=6)
        except Exception as e:
            logger.warning("_find_related_pages failed: %s", e)
        # 概念摘要
        try:
            ctx.concept_summaries = _find_concept_pages(page, code, stock_name, limit=5)
        except Exception as e:
            logger.warning("_find_concept_pages failed: %s", e)
        # 历史事件
        try:
            ctx.historical_events = _find_historical_events(code, stock_name, limit=3)
        except Exception as e:
            logger.warning("_find_historical_events failed: %s", e)

        # source_paths 汇总
        seen: set = set()
        paths: List[str] = []
        if page.path:
            seen.add(page.path)
            paths.append(page.path)
        for rp in ctx.related_pages:
            if rp.path and rp.path not in seen:
                seen.add(rp.path)
                paths.append(rp.path)
        ctx.source_paths = paths
    except Exception as e:
        logger.warning("load_finance_wiki_context failed for %s: %s", code, e)
        return FinanceWikiContext(stock_name=stock_name)
    return ctx
