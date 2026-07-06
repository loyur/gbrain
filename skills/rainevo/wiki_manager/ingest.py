"""ingest.py — 文档提取/分类/触发编译工具函数库

历史上有 ingest_inbound_file 入口 (微信文档入库), 但其 _build_target_path 用错
WIKI_ROOT (会污染 macwiki), 2026-06-29 已删除。微信 intake 通道由 weixin_intake.py
完整接管 (走正确的 RAW_ROOT)。

本模块现仅保留被 weixin_intake 等复用的工具函数:
    - _classify_content / _classify_content_llm: 智能分类 (LLM 主 + 关键词兜底)
    - _extract_docx / _extract_pdf / _extract_xlsx / _extract_txt: 文档提取
    - _extract_content: 文件类型分发提取
    - _extract_stock_info: 个股代码/名称提取
    - _trigger_compile: 触发 wiki compile

需要入库请用: python -m skills.rainevo.wiki_manager.weixin_intake <url>
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._shared import (
    AI_CATEGORIES,
    FINANCE_CATEGORIES,
    READING_CATEGORIES,
    WORKSPACE_ROOT,
    dump_markdown,
    ensure_dir,
    get_domain_config,
    infer_category,
    now_iso,
    slugify,
    today_str,
)

LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

# A 股代码正则: 6 位数字，首位为 0/3/6/8
_STOCK_CODE_RE = re.compile(r"(?<![0-9])([0368]\d{5})(?![0-9])")

# 文件扩展名 -> 处理函数 映射在 _EXTRACTORS 中定义

_IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff", ".svg"})
_DOCX_EXTS = frozenset({".docx", ".doc"})
_PDF_EXTS = frozenset({".pdf"})
_XLSX_EXTS = frozenset({".xlsx", ".xls", ".csv"})
_TXT_EXTS = frozenset({".txt", ".md", ".markdown", ".text"})

# domain 推断关键词映射
_DOMAIN_KEYWORDS: dict[str, list[str]] = {
    "finance": [
        "股票", "A股", "沪深", "港股", "中报", "年报", "季报", "营收", "净利润",
        "毛利率", "市盈率", "PE", "PB", "ROE", "估值", "市值", "研报", "个股",
        "涨幅", "跌幅", "涨停", "跌停", "量比", "换手率", "北向", "南向",
        "K线", "均线", "MACD", "成交量", "持仓", "仓位", "分红", "股息",
        "大盘", "指数", "上证", "深证", "创业板", "科创板", "主板",
        "行业", "板块", "概念", "题材", "龙头", "涨停板", "打板",
        "利好", "利空", "公告", "业绩", "增长", "亏损", "扭亏",
        "基金", "债券", "利率", "汇率", "CPI", "GDP", "PMI",
        "期货", "期权", "融资", "质押", "回购", "增发",
        "买入", "卖出", "止损", "止盈", "建仓", "减仓",
    ],
    "ai": [
        "人工智能", "大模型", "LLM", "GPT", "Transformer", "深度学习",
        "神经网络", "机器学习", "NLP", "CV", "AIGC", "RAG", "Agent",
        "推理", "训练", "微调", "Fine-tune", "Prompt", "Embedding",
        "GPU", "TPU", "H100", "A100", "CUDA", "算力", "推理卡",
        # 架构与机制（覆盖 MoE/注意力/Diffusion 等纯技术文章，曾因此误判到 finance）
        "注意力", "attention", "self-attention", "MoE", "混合专家", "mixture of experts",
        "扩散模型", "Diffusion", "去噪", "U-Net", "VAE", "潜空间",
        "Scaling Law", "缩放定律", "涌现", "emergent",
        "思维链", "chain-of-thought", "CoT", "强化学习", "RLHF", "对齐",
        "token", "上下文", "context window", "向量", "语义检索",
        "多模态", "vision encoder", "CLIP",
        # 主流模型/厂商名（用户常分享的 AI 资讯）
        "OpenAI", "Claude", "Gemini", "Mixtral", "Blackwell", "Llama",
        "Stable Diffusion", "Midjourney", "Sora",
        # AI 硬件与基础设施
        "光模块", "液冷", "数据中心", "HBM", "NVLink", "推理框架",
        "vLLM", "TensorRT", "quantization", "量化", "蒸馏", "distill",
    ],
    "reading": [
        "读书笔记", "读后感", "书评", "推荐书", "摘要", "摘录",
        "人文", "历史", "哲学", "文学", "传记", "随笔",
    ],
}


# ---------------------------------------------------------------------------
# Step 1: 内容提取
# ---------------------------------------------------------------------------

def _extract_docx(filepath: Path) -> str:
    """用 python-docx 提取 docx 正文"""
    from docx import Document  # type: ignore

    doc = Document(str(filepath))
    parts: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            parts.append(text)
    # 也提取表格内容
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _extract_pdf(filepath: Path) -> str:
    """用 pymupdf (fitz) 提取 PDF 文本"""
    import fitz  # type: ignore

    doc = fitz.open(str(filepath))
    parts: list[str] = []
    for page in doc:
        text = page.get_text().strip()
        if text:
            parts.append(text)
    doc.close()
    return "\n".join(parts)


def _extract_txt(filepath: Path) -> str:
    """直接读取文本文件"""
    try:
        return filepath.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return filepath.read_text(encoding="gbk", errors="replace")


def _extract_xlsx(filepath: Path) -> str:
    """用 openpyxl 读取 xlsx cell 文本聚合"""
    from openpyxl import load_workbook  # type: ignore

    wb = load_workbook(str(filepath), read_only=True, data_only=True)
    parts: list[str] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if cells:
                parts.append(" | ".join(cells))
    wb.close()
    return "\n".join(parts)


def _extract_content(filepath: Path) -> tuple[str | None, str]:
    """根据文件类型提取文本内容。

    Returns:
        (status, content_or_reason)
        - status=None: 提取成功，content 为文本
        - status="skip": 应跳过，content 为原因
        - status="error": 提取失败，content 为错误信息
    """
    ext = filepath.suffix.lower()

    if ext in _IMAGE_EXTS:
        stat = filepath.stat()
        return None, "\n".join(
            [
                "微信入库图片素材。",
                f"- 文件名: {filepath.name}",
                f"- 本地路径: {filepath}",
                f"- 文件类型: {ext.lstrip('.') or 'image'}",
                f"- 文件大小: {stat.st_size} bytes",
                "说明: 当前仅记录图片元信息和本地路径，图片内容待 OCR 或人工补充。",
            ]
        )

    if ext in _DOCX_EXTS:
        try:
            return None, _extract_docx(filepath)
        except Exception as e:
            return "error", f"docx 提取失败: {e}"

    if ext in _PDF_EXTS:
        try:
            return None, _extract_pdf(filepath)
        except Exception as e:
            return "error", f"pdf 提取失败: {e}"

    if ext in _XLSX_EXTS:
        try:
            return None, _extract_xlsx(filepath)
        except Exception as e:
            return "error", f"xlsx 提取失败: {e}"

    if ext in _TXT_EXTS:
        try:
            return None, _extract_txt(filepath)
        except Exception as e:
            return "error", f"文本文件读取失败: {e}"

    # 未知类型
    LOGGER.warning("未知文件类型: %s (ext=%s)", filepath.name, ext)
    return "skip", f"未知文件类型: {ext}"


# ---------------------------------------------------------------------------
# Step 2: Stock 信息提取
# ---------------------------------------------------------------------------

def _extract_stock_info(filename: str, content: str) -> dict[str, str]:
    """从文件名和正文中提取股票代码和名称。

    Returns:
        {"stock_code": "...", "stock_name": "..."}  缺失时对应值为空字符串
    """
    info: dict[str, str] = {"stock_code": "", "stock_name": ""}

    # 从文件名匹配 6 位 A 股代码
    filename_codes = _STOCK_CODE_RE.findall(filename)
    # 从正文前 3000 字符匹配
    content_head = content[:3000]
    content_codes = _STOCK_CODE_RE.findall(content_head)

    # 优先取文件名中的代码
    all_codes = list(dict.fromkeys(filename_codes + content_codes))
    if all_codes:
        info["stock_code"] = all_codes[0]
        # 如果有多个，记录全部
        if len(all_codes) > 1:
            info["extra_codes"] = ",".join(all_codes[1:])

    # 从文件名中尝试提取股票名称（常见模式：股票名称在代码前后）
    # 如 "002600-领益智造" 或 "领益智造(002600)" 或 "002600领益智造"
    name_match = re.search(
        r"(?:[\(（]?\d{6}[\)）]?\s*[-_]\s*|[\(（])([\u4e00-\u9fff]{2,6})"
        r"|([\u4e00-\u9fff]{2,6})[\(（]\d{6}[\)）]",
        filename,
    )
    if name_match:
        info["stock_name"] = (name_match.group(1) or name_match.group(2) or "").strip()

    # 尝试从正文前 1000 字符中找 "XX(000XXX)" 或 "XX（000XXX）" 格式
    if not info["stock_name"] and info["stock_code"]:
        name_from_content = re.search(
            r"([\u4e00-\u9fff]{2,6})[\(（]" + re.escape(info["stock_code"]) + r"[\.SZ]*[\)）]",
            content_head,
        )
        if name_from_content:
            info["stock_name"] = name_from_content.group(1).strip()

    return info


# ---------------------------------------------------------------------------
# Step 3: 自动分类（domain / category）
# ---------------------------------------------------------------------------

def _weixin_llm_classify_enabled() -> bool:
    """是否启用 LLM 分类（LLM 主，关键词兜底）。

    仿 _shared.get_llm_route_enabled 模式：环境变量 WEIXIN_LLM_CLASSIFY=1/true/yes
    开启，默认关闭。关闭时 _classify_content 完全走现有关键词逻辑（行为不变）。
    """
    val = os.environ.get("WEIXIN_LLM_CLASSIFY", "").strip().lower()
    return val in ("1", "true", "yes")


def _classify_content_llm(content: str, filename: str = "") -> tuple[str, str] | None:
    """用 LLM 对内容做 domain/category 分类。

    仿 llm_stages.llm_route_raw 骨架：加载 prompt 模板 → call_text 调 LLM →
    _parse_json_response 解析 → allow-list 校验防幻觉。

    Returns:
        (domain, category) 成功且 category 合法；None 表示 LLM 失败/超时/返回非法
        category，调用方应 fallback 到关键词分类。
    """
    # lazy import：避免模块加载时拖入 LLM 链（llm_adapter → llm_config → urllib/网络）
    from .llm_adapter import call_text
    from .llm_stages import _parse_json_response

    # 各 domain 的合法 category allow-list（从 wiki_classification.yaml 热加载）
    finance_cats = FINANCE_CATEGORIES
    ai_cats = AI_CATEGORIES
    reading_cats = READING_CATEGORIES

    prompt_path = Path(__file__).parent / "prompts" / "stages" / "classify_weixin.md"
    try:
        template = prompt_path.read_text(encoding="utf-8")
    except OSError:
        LOGGER.warning("classify_weixin.md prompt 模板缺失，LLM 分类降级到关键词")
        return None

    # 占位符替换（仿 llm_stages._render_stage_prompt：不走 str.format，避免 JSON 花括号冲突）
    def _fmt(cats: list[str]) -> str:
        return ", ".join(cats) if cats else "（无）"

    prompt_text = (
        template
        .replace("{source_ref}", filename or "（未知）")
        .replace("{content_excerpt}", content[:2000])
        .replace("{finance_categories}", _fmt(finance_cats))
        .replace("{ai_categories}", _fmt(ai_cats))
        .replace("{reading_categories}", _fmt(reading_cats))
    )

    try:
        generated = call_text(
            prompt_text,
            max_tokens=300,
            temperature=0.1,
            route="basic_compile",
        )
    except Exception as e:  # noqa: BLE001 — fail-open，任何异常都 fallback 关键词
        LOGGER.warning("LLM 分类调用失败，fallback 关键词: %s", e)
        return None

    if not generated.strip():
        LOGGER.warning("LLM 分类返回空内容，fallback 关键词")
        return None

    try:
        parsed = _parse_json_response(generated)
    except Exception:  # noqa: BLE001
        LOGGER.warning("LLM 分类返回无法解析，fallback 关键词: %s", generated[:200])
        return None

    if not isinstance(parsed, dict):
        return None

    domain = str(parsed.get("domain", "")).strip()
    category = str(parsed.get("category", "")).strip()

    # allow-list 校验（照抄 batch.py:648-667 防幻觉：LLM 可能返回非法 category）
    valid_domains = {"finance", "ai", "reading", "other"}
    if domain not in valid_domains or not category:
        LOGGER.warning(
            "LLM 分类返回非法 domain=%r 或空 category，fallback 关键词", domain
        )
        return None

    # other 域无固定 category（归 finance 兜底，与关键词逻辑一致）
    if domain == "other":
        LOGGER.info("LLM 分类判定 other，fallback 关键词（保持 finance/每日信息汇总 兜底）")
        return None

    allow_list = {"finance": finance_cats, "ai": ai_cats, "reading": reading_cats}[domain]
    if category not in allow_list:
        LOGGER.warning(
            "LLM 分类返回 category=%r 不在 %s 域 allow-list，fallback 关键词",
            category, domain,
        )
        return None

    confidence = str(parsed.get("confidence", "")).strip().lower()
    LOGGER.info(
        "LLM 分类: domain=%s category=%s confidence=%s reason=%s",
        domain, category, confidence, str(parsed.get("reason", ""))[:100],
    )
    return domain, category


def _infer_domain(content: str, filename: str) -> str:
    """根据内容关键词推断 domain。

    Returns:
        "finance" | "ai" | "reading" | "general"
    """
    haystack = f"{filename} {content[:2000]}".lower()
    scores: dict[str, int] = {}
    for domain, keywords in _DOMAIN_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw.lower() in haystack)
        if score > 0:
            scores[domain] = score

    if not scores:
        return "general"

    # 返回得分最高的 domain
    return max(scores, key=lambda d: scores[d])


def _classify_content(
    content: str,
    filename: str = "",
    stock_info: dict[str, str] | None = None,
) -> tuple[str, str]:
    """根据内容智能推断 domain 和 category（ingest_file 与 weixin_intake 共用）。

    分类策略（两级，LLM 主、关键词兜底）：
    1. 若开启 WEIXIN_LLM_CLASSIFY，先调 LLM 分类（见 _classify_content_llm）；
       LLM 失败/超时/返回非法 category → 自动 fallback 到关键词逻辑。
    2. 关键词兜底：_DOMAIN_KEYWORDS 快速匹配 domain；
       domain=finance 且能提取到 stock_code → category=个股分析；
       否则按内容关键词在稳定大类里挑一个，兜底为该 domain 默认 category。

    Returns:
        (domain, category)
    """
    stock_info = stock_info or {}
    domain = _infer_domain(content, filename)

    # 财经信号覆盖: 含明确财务/经营指标的算力链新闻应归 finance
    # (避免 ai 硬件词 GPU/光模块/液冷/数据中心 把财经分析劫持到 ai 域)
    if domain == "ai" and re.search(
        r"营收|净利润|市盈率|毛利率|业绩|估值|市值|同比|环比|财报|季报|年报",
        content,
    ):
        domain = "finance"

    # 有明确个股 → 个股分析（事实判断，优先于 LLM，不进入 LLM 分支）
    if stock_info.get("stock_code") and domain == "finance":
        return domain, "个股分析"

    # LLM 分类（开启时）：LLM 主，失败则 fallback 到下方关键词逻辑
    if _weixin_llm_classify_enabled():
        llm_result = _classify_content_llm(content, filename)
        if llm_result is not None:
            return llm_result
        LOGGER.info("LLM 分类未命中，fallback 关键词分类")

    # 各 domain 的兜底 category（必须是 macwiki 合法分类 allow-list 内的值）
    fallback_category = {
        "finance": "每日信息汇总",
        "ai": "AI技术与模型",
        "reading": "科技前沿",
        "general": "每日信息汇总",
    }
    if domain == "general":
        # 关键词匹配不到时，统一落到 finance/每日信息汇总（与历史行为一致）
        return "finance", fallback_category["finance"]

    # finance 进一步细分（category 必须在 finance 合法 allow-list 内）
    if domain == "finance":
        head = f"{filename} {content[:1500]}"
        if any(kw in head for kw in ("宏观", "GDP", "CPI", "PMI", "利率", "汇率", "央行", "货币政策", "财政")):
            return domain, "宏观研究"
        # 市场面/情绪判断优先于行业判断（财经新闻常带技术词，但不能盖过市场属性）
        if any(kw in head for kw in ("盘面", "涨停", "情绪", "热点", "复盘", "市场观察")):
            return domain, "散户情绪"
        if any(kw in head for kw in ("AI算力", "算力", "光模块", "GPU", "液冷", "数据中心", "半导体", "芯片")):
            return domain, "AI算力"
        if any(kw in head for kw in ("新能源", "锂电", "光伏", "风电", "储能", "电动车", "充电桩")):
            return domain, "新能源"

    return domain, fallback_category.get(domain, "每日信息汇总")


# ---------------------------------------------------------------------------
# Step 4: 生成 slug 和目标路径 (已删除: _classify_file / _build_target_path /
# _write_raw / ingest_inbound_file / main 死代码)
#
# 这组函数 (2026-06-29 删除) 历史上是微信文档入库入口, 但存在致命 bug:
# _build_target_path 用 WIKI_ROOT (macwiki compiled vault) 而非 RAW_ROOT (macraw),
# 会把 raw 文件写到 macwiki/<domain>/raw/ — 在 compiled vault 里建 raw/ 野目录。
# 微信 intake 通道已由 weixin_intake.py 完整接管 (走正确的 RAW_ROOT + 带 allow-list
# 校验), 本组死代码无外部调用方 (仅 ingest.py 自身 docstring/CLI 引用), 删除以绝后患。
# 保留下方 _trigger_compile (被 weixin_intake 复用) 及上方 _classify_content (同被复用)。
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Step 6: 触发 compile
# ---------------------------------------------------------------------------

def _trigger_compile(domain: str, category: str, raw_path: Path) -> dict[str, Any]:
    """触发 wiki compile（仅编译目标 category）。

    Returns:
        compile 结果 dict
    """
    try:
        from .core import WikiManager

        manager = WikiManager(domain)
        result = manager.compile(
            category=category,
            dry_run=False,
            limit=5,  # 只编译最近几个相关文件
        )
        LOGGER.info("compile 完成: domain=%s category=%s, result=%s", domain, category, result.get("status", "unknown"))
        return result
    except Exception as e:
        LOGGER.error("compile 失败: %s", e)
        return {"status": "error", "message": str(e)}


# ---------------------------------------------------------------------------
# 已删除 (2026-06-29): _cleanup_source / ingest_inbound_file / main / CLI 入口
# 这组入口是微信文档入库的旧实现, _build_target_path 用错 WIKI_ROOT 会污染 macwiki。
# 微信 intake 已由 weixin_intake.py 接管 (正确走 RAW_ROOT)。本文件仅保留被复用的
# 提取/分类/触发编译工具函数: _classify_content, _classify_content_llm, _extract_*,
# _extract_content, _extract_stock_info, _trigger_compile。需要 CLI 入库请用:
#   python -m skills.rainevo.wiki_manager.weixin_intake <url>
# ---------------------------------------------------------------------------
