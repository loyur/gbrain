#!/usr/bin/env python3
"""
全量新闻数据库知识提取脚本
- 按ID倒序处理，从最新到最旧
- 每批100条，使用LLM判断分类
- 支持断点续传
"""

import sys
import os
import argparse
import json
import hashlib
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Sequence

def find_workspace_root(start: Path) -> Path:
    """Find the Hermes root from script or symlink paths."""
    for parent in (start, *start.parents):
        if (parent / "skills" / "SupremeFormless").exists() and (parent / "skills" / "rainevo").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")


WORKSPACE_ROOT = find_workspace_root(Path(__file__).resolve())
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.settings import get_db_url, load_project_env
from skills.SupremeFormless.core.stock_identity import align_stock_codes_and_names
import psycopg

# 导入统一 LLM caller
from skills.rainevo.core.llm_config import call_llm

# ============ 配置 ============
DB_BATCH_SIZE = 100
LLM_BATCH_SIZE = 50
CHECKPOINT_FILE = "/Users/loyuruan/.hermes/execution_receipt/news_knowledge_checkpoint.json"
PENDING_LINKS_FILE = "/Users/loyuruan/.hermes/state/rainevo/pending_links.jsonl"
WIKI_STOCK_DIR = "/Users/loyuruan/.hermes/skills/rainevo/memory/macraw/finance/raw/个股分析"
WIKI_METHOD_DIR = "/Users/loyuruan/.hermes/skills/rainevo/memory/macraw/finance/raw/宏观分析"
os.makedirs(os.path.dirname(CHECKPOINT_FILE), exist_ok=True)
os.makedirs(WIKI_STOCK_DIR, exist_ok=True)
os.makedirs(WIKI_METHOD_DIR, exist_ok=True)
os.makedirs(os.path.dirname(PENDING_LINKS_FILE), exist_ok=True)

# ============ LLM配置 ============
# Model unified — uses skills.rainevo.core.llm_config default

# ============ 预过滤规则（减少LLM调用） ============
# 明显应该跳过的category
SKIP_CATEGORIES = {
    "同花顺-业绩预告", "同花顺-业绩快报", 
    "同花顺-异动股", "东方财富-综合快讯",
    "市场快讯", "盘中异动", "微博", "超话",
    "快讯", "行情", "涨跌", "异动"
}

# 明显应该保留的category  
KEEP_CATEGORIES = {
    "研报", "券商", "行业深度",
    "投资交流", "调研纪要", "调研",
    "东方财富研报", "公司深度", "个股深度",
    "投资策略", "策略报告"
}

# 券商名称关键词 - 标题中出现这些关键词的是券商研报
BROKER_KEYWORDS = [
    "申万", "中信", "华泰", "招商", "国泰", "海通", 
    "建投", "方正", "国信", "兴业", "银河", "中金",
    "广发", "光大", "长江", "天风", "华西", "国元",
    "东吴", "浙商", "财通", "民生", "国君", "安信",
    "东北", "西部", "华创", "华安", "南京", "中泰"
]

# 明显应该跳过的source关键词
SKIP_SOURCE_KEYWORDS = ["微博", "超话", "同花顺-业绩", "快讯", "东方财富-综合"]

# 标题/正文中出现这些词，通常是短期噪声或公告摘录，优先跳过
SKIP_TITLE_KEYWORDS = [
    "涨停", "跌停", "冲高", "跳水", "拉升", "走低", "异动", "盘中", "快讯",
    "龙虎榜", "大宗交易", "融资融券", "公告速递", "股价", "收盘", "开盘",
]

# P0-2 新增：标题含这些词时，说明内容可能具备分析框架，不直接按公告/行情跳过
ANALYSIS_INDICATORS = [
    "分析", "研报", "深度", "纪要", "调研", "策略", "框架", "逻辑",
    "估值", "模型", "产业链", "竞争格局", "展望", "复盘", "归因"
]

# P0-2 新增：纯公告/资金行情类标题，若无分析指示词则在 Layer 2 预过滤跳过
STRICT_SKIP_TITLE = [
    "主力资金", "北向资金", "资金流向", "机构席位", "游资",
    "盘后公告", "晚间公告", "早间公告", "重要公告",
    "分红", "送转", "增持", "减持", "回购", "质押",
]

# P0-2 新增：批量 LLM prompt 质量控制补充，收紧低信息密度内容保留标准
STRICT_PROMPT_ADDITION = """
⚠️ 特别注意：
- 标题含券商名但正文仅为"某券商看好XX板块"等简短观点 → skip
- 正文少于 300 字且无数据表格/图表描述 → skip
- 仅有结论无推理过程 → skip
- 同一券商对同一标的的重复评级更新（以"维持"、"重申"开头） → skip
"""

MIN_CONTENT_LENGTH_FOR_LLM = 180

# P2-1：个股分析文件合并时，核心条目不参与普通新闻精简。
CORE_ENTRY_KEYWORDS = ["研报", "深度", "纪要", "调研", "分析", "策略", "估值", "模型"]
MAX_STOCK_TIMELINE_ENTRIES = 30
RECENT_NON_CORE_ENTRIES_TO_KEEP = 10

def classify_with_llm(title, content, source, category, stock_names, news_id):
    """
    使用LLM判断新闻是否应该写入wiki
    """
    prompt = f"""你是一个投资知识提取专家。判断以下新闻是否包含值得沉淀的投资知识。

新闻标题: {title[:200] if title else '(无标题)'}
来源: {source}
分类: {category}
关联股票: {stock_names}
news_id: {news_id}
内容摘要: {content[:800] if content else '(无内容)'}...

判断标准（符合任一即可保留）:
✅ 保留条件:
- 券商研报（申万、中信、方正、国信等）— 核心观点、分析框架、逻辑链条
- 投资者交流/调研纪要 — 公司战略方向、竞争格局、管理层判断
- 行业深度分析 — 产业链结构、行业周期、竞争格局等结构性信息
- 宏观策略分析 — 经济趋势、政策解读、资产配置观点

❌ 跳过条件:
- 业绩快报/预告（如同花顺来源的全部跳过）
- 市场快讯/盘中异动/个股传闻
- 微博/社交媒体内容（超话、热门话题、个人观点）
- 纯数据公告（"同比增X%"、"营收Y亿"等无分析框架的内容）
- 短期行情评论、无深度分析的市场随笔

判断标准：这条内容3个月后是否仍有参考价值？

请用以下JSON格式回复（只返回JSON，不要其他内容）:
{{"keep": true或false, "type": "stock_research"或"methodology"或"skip", "reasoning": "不超过50字的判断理由"}}
"""
    
    max_retries = 3
    base_delay = 3  # seconds
    
    for attempt in range(max_retries):
        try:
            time.sleep(random.uniform(0.5, 1.5))
            result = call_llm(
                prompt=prompt,
                
                max_tokens=200,
                temperature=0.1,
                timeout=60,
            )
            
            if not result.get("ok"):
                error_str = result.get("error", "")
                # 检查是否是速率限制错误 (429)
                if '429' in error_str and attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt)  # 指数退避: 3, 6, 12秒
                    print(f"  [警告] LLM速率限制，{delay}秒后重试 (尝试 {attempt+1}/{max_retries})")
                    time.sleep(delay)
                    continue
                print(f"  [错误] LLM调用失败: {error_str}")
                return {"keep": False, "type": "skip", "reasoning": f"LLM错误: {error_str[:50]}"}
            
            result_text = result.get("content", "").strip()
            
            # 提取JSON
            json_match = re.search(r'\{[^}]+\}', result_text)
            if json_match:
                return json.loads(json_match.group())
            else:
                return {"keep": False, "type": "skip", "reasoning": f"JSON解析失败: {result_text[:50]}"}
        except Exception as e:
            error_str = str(e)
            # 检查是否是速率限制错误 (429)
            if '429' in error_str and attempt < max_retries - 1:
                delay = base_delay * (2 ** attempt)  # 指数退避: 3, 6, 12秒
                print(f"  [警告] LLM速率限制，{delay}秒后重试 (尝试 {attempt+1}/{max_retries})")
                time.sleep(delay)
                continue
            print(f"  [错误] LLM调用失败: {error_str}")
            return {"keep": False, "type": "skip", "reasoning": f"LLM错误: {error_str[:50]}"}
    
    return {"keep": False, "type": "skip", "reasoning": "LLM重试耗尽"}

def clean_llm_json_text(raw: str) -> str:
    """清理 DeepSeek 思考标签、代码围栏和 emoji 标签，便于 JSON 解析。"""
    text = str(raw or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.I | re.S)
    text = re.sub(r"💭.*?(?=\{|\[|$)", "", text, flags=re.S)
    fenced = re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.I | re.S)
    if fenced:
        text = "\n".join(part.strip() for part in fenced if part.strip())
    return text.strip()

def extract_json_array(raw: str) -> List[Dict[str, Any]]:
    """从 LLM 回复中提取 JSON 数组；允许回复外层有标签/围栏/说明。"""
    text = clean_llm_json_text(raw)
    candidates = [text]
    match = re.search(r"\[.*\]", text, flags=re.S)
    if match:
        candidates.append(match.group(0).strip())
    for candidate in candidates:
        try:
            data = json.loads(candidate)
            if isinstance(data, list):
                return [item for item in data if isinstance(item, dict)]
            if isinstance(data, dict):
                # 兼容模型偶尔返回 {"results": [...]} 的情况
                for key in ("results", "items", "data"):
                    value = data.get(key)
                    if isinstance(value, list):
                        return [item for item in value if isinstance(item, dict)]
        except Exception:
            continue
    raise ValueError(f"JSON数组解析失败: {text[:200]}")

def build_batch_prompt(items: Sequence[Dict[str, Any]]) -> str:
    payload = []
    for item in items:
        payload.append({
            "news_id": item["id"],
            "title": (item.get("title") or "")[:200],
            "source": item.get("source") or "",
            "category": item.get("category") or "",
            "stock_names": item.get("stock_names") or [],
            "content_snippet": (item.get("content") or "")[:800],
        })
    return f"""你是一个投资知识提取专家。请批量判断以下新闻是否包含值得沉淀的投资知识。

判断标准（符合任一即可保留）:
✅ 保留条件:
- 券商研报（申万、中信、方正、国信等）— 核心观点、分析框架、逻辑链条
- 投资者交流/调研纪要 — 公司战略方向、竞争格局、管理层判断
- 行业深度分析 — 产业链结构、行业周期、竞争格局等结构性信息
- 宏观策略分析 — 经济趋势、政策解读、资产配置观点

❌ 跳过条件:
- 业绩快报/预告（如同花顺来源的全部跳过）
- 市场快讯/盘中异动/个股传闻
- 微博/社交媒体内容（超话、热门话题、个人观点）
- 纯数据公告（"同比增X%"、"营收Y亿"等无分析框架的内容）
- 短期行情评论、无深度分析的市场随笔

判断标准：这条内容3个月后是否仍有参考价值？

请只返回严格 JSON 数组，每条输入必须返回一项，格式如下：
[
  {{"news_id": 123, "keep": true, "type": "stock_research", "reasoning": "不超过50字的判断理由"}},
  {{"news_id": 124, "keep": false, "type": "skip", "reasoning": "不超过50字的判断理由"}}
]

type 只能是 stock_research、methodology、skip。不要输出 Markdown、思考过程或其他解释。
{STRICT_PROMPT_ADDITION}
新闻列表:
{json.dumps(payload, ensure_ascii=False)}
"""

def classify_batch_with_llm(items: Sequence[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """50条/批调用 LLM；整批失败重试1次，单条缺失不影响其他条目。"""
    if not items:
        return {}
    prompt = build_batch_prompt(items)
    max_retries = 2
    fallback = {
        int(item["id"]): {"keep": False, "type": "skip", "reasoning": "批量LLM未返回该条结果"}
        for item in items
    }
    for attempt in range(max_retries):
        try:
            time.sleep(random.uniform(0.5, 1.5))
            result = call_llm(
                prompt=prompt,
                
                max_tokens=4000,
                temperature=0.1,
                timeout=120,
            )
            if not result.get("ok"):
                error_str = result.get("error", "")
                if attempt < max_retries - 1:
                    delay = 3 * (2 ** attempt)
                    print(f"  [警告] 批量LLM失败，{delay}秒后重试: {error_str[:80]}")
                    time.sleep(delay)
                    continue
                print(f"  [错误] 批量LLM调用失败: {error_str}")
                return {
                    news_id: {"keep": False, "type": "skip", "reasoning": f"LLM错误: {error_str[:50]}"}
                    for news_id in fallback
                }

            parsed = extract_json_array(result.get("content", ""))
            results = dict(fallback)
            for item in parsed:
                try:
                    news_id = int(item.get("news_id"))
                except Exception:
                    print(f"  [警告] 批量LLM单条缺少有效news_id，已忽略: {str(item)[:120]}")
                    continue
                if news_id not in results:
                    continue
                keep_type = item.get("type") or "skip"
                if keep_type not in {"stock_research", "methodology", "skip"}:
                    keep_type = "skip"
                results[news_id] = {
                    "keep": bool(item.get("keep", False)),
                    "type": keep_type,
                    "reasoning": str(item.get("reasoning") or "")[:120],
                }
            return results
        except Exception as e:
            error_str = str(e)
            if attempt < max_retries - 1:
                delay = 3 * (2 ** attempt)
                print(f"  [警告] 批量LLM解析/调用失败，{delay}秒后重试: {error_str[:80]}")
                time.sleep(delay)
                continue
            print(f"  [错误] 批量LLM重试耗尽: {error_str[:120]}")
            return fallback
    return fallback

def is_dirty_data(title, content, source):
    """判断是否是脏数据（重复、广告、乱码、无正文）"""
    if not content or len(content.strip()) < 100:
        return True, "内容太短或为空"
    if not title or len(title.strip()) < 3:
        return True, "标题为空或太短"
    # 广告检测
    ad_patterns = ["点击此处", "立即开通", "开户", "广告", "推广", "扫码", "长按"]
    for p in ad_patterns:
        if p in (title + content[:200]):
            return True, f"疑似广告: {p}"
    # 乱码检测
    valid_chars = sum(1 for c in content[:200] if c.isprintable() or ord(c) > 127)
    if valid_chars / 200 < 0.5:
        return True, "疑似乱码"
    return False, None

def normalize_list(value: Any) -> List[str]:
    """兼容 PostgreSQL 数组、tuple/list、{a,b} 字符串。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("{") and text.endswith("}"):
            text = text[1:-1]
        return [part.strip().strip('"') for part in text.split(",") if part.strip().strip('"')]
    return [str(value).strip()] if str(value).strip() else []

def collect_existing_news_ids() -> set[int]:
    """扫描目标 wiki 目录，避免已写入 news_id 再次进入 LLM。"""
    existing: set[int] = set()
    for root_dir in (WIKI_STOCK_DIR, WIKI_METHOD_DIR):
        path = Path(root_dir)
        if not path.exists():
            continue
        for md_file in path.glob("*.md"):
            try:
                text = md_file.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            for match in re.findall(r"news_id:(\d+)", text):
                existing.add(int(match))
    return existing

def prefilter(title, source, category, content="", news_id=None, existing_news_ids=None):
    """
    预过滤：快速判断是否需要LLM判断
    返回: ("skip"|"keep"|"llm", reason)
    """
    # 脏数据已经在调用前检测
    title = title or ""
    source = source or ""
    category = category or ""
    content = content or ""
    existing_news_ids = existing_news_ids or set()

    if news_id is not None and int(news_id) in existing_news_ids:
        return "skip", "news_id已写入wiki"

    content_len = len(content.strip())
    if content_len < MIN_CONTENT_LENGTH_FOR_LLM and not any(kw in category for kw in KEEP_CATEGORIES):
        return "skip", f"正文过短({content_len})"
    
    # 检查source
    for kw in SKIP_SOURCE_KEYWORDS:
        if kw in source:
            return "skip", f"source命中跳过规则:{kw}"
    
    # 检查category
    for kw in SKIP_CATEGORIES:
        if kw in category:
            return "skip", f"category命中跳过规则:{kw}"
    
    for kw in KEEP_CATEGORIES:
        if kw in category:
            return "keep", f"category命中保留规则:{kw}"

    # P0-2 新增：标题无分析指示词且命中严格跳过词时，直接过滤纯公告/行情内容
    if title and not any(kw in title for kw in ANALYSIS_INDICATORS):
        for kw in STRICT_SKIP_TITLE:
            if kw in title:
                return "skip", "标题为纯公告/行情类内容，无分析框架"

    combined_head = f"{title} {content[:200]}"
    if not any(broker in title for broker in BROKER_KEYWORDS):
        for kw in SKIP_TITLE_KEYWORDS:
            if kw in combined_head:
                return "skip", f"标题/摘要命中短期噪声:{kw}"
    
    # 检查标题中的券商关键词 - 如果标题中有券商名称，认为是券商研报
    if title:
        title_upper = title.upper()
        for broker in BROKER_KEYWORDS:
            if broker in title:
                return "keep", f"标题命中券商关键词:{broker}"
    
    # 其他情况需要LLM判断
    return "llm", "需LLM判断"

def is_core_stock_timeline_entry(entry: str) -> bool:
    """P2-1：判断时间线条目是否为研报/深度/纪要等核心条目。"""
    return any(keyword in entry for keyword in CORE_ENTRY_KEYWORDS)


def split_stock_timeline_entries(timeline_body: str) -> tuple[List[str], str]:
    """P2-1：拆分时间线条目，保留非条目尾部内容以避免误删其他段落。"""
    lines = timeline_body.splitlines(keepends=True)
    entries: List[str] = []
    tail_start = len(lines)

    for index, line in enumerate(lines):
        if re.match(r"^\d{4}-\d{2}-\d{2}\s*\|", line):
            entries.append(line)
        elif entries and line.strip() == "":
            continue
        elif entries or line.strip():
            tail_start = index
            break

    tail = "".join(lines[tail_start:]) if tail_start < len(lines) else ""
    return entries, tail


def compact_stock_timeline(content: str) -> str:
    """P2-1：时间线超过上限时，保留核心条目和最近非核心条目，精简早期纯新闻条目。"""
    content = re.sub(
        r"\n*<!-- 已自动精简：原 \d+ 条条目精简至 \d+ 条 -->\s*",
        "\n",
        content,
    )
    marker = "## 时间线"
    marker_pos = content.find(marker)
    if marker_pos == -1:
        return content

    body_start = marker_pos + len(marker)
    timeline_body = content[body_start:]
    entries, tail = split_stock_timeline_entries(timeline_body)
    original_count = len(entries)
    if original_count <= MAX_STOCK_TIMELINE_ENTRIES:
        return content

    non_core_kept = 0
    kept_entries = []
    for entry in entries:
        if is_core_stock_timeline_entry(entry):
            kept_entries.append(entry)
        elif non_core_kept < RECENT_NON_CORE_ENTRIES_TO_KEEP:
            kept_entries.append(entry)
            non_core_kept += 1
    kept_count = len(kept_entries)

    compact_note = f"<!-- 已自动精简：原 {original_count} 条条目精简至 {kept_count} 条 -->"
    new_timeline = marker + "\n" + "".join(kept_entries)
    if tail:
        new_timeline += tail if tail.startswith("\n") else "\n" + tail

    return f"{content[:marker_pos]}{new_timeline}\n\n{compact_note}\n"


def append_pending_gbrain_link(stock_slug: str, source_ref: str) -> None:
    """P2-5：脚本不能直接调用 MCP rainevo__add_link，改写入待处理 JSONL 队列。"""
    record = {
        "from": stock_slug,
        "to": source_ref,
        "link_type": "referenced_by",
    }
    with open(PENDING_LINKS_FILE, 'a', encoding='utf-8') as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_link_to_rainevo(stock_slug, report_text):
    """P2-5：将研报文件链接到对应标的页面。

    rainevo__add_link 是 MCP 工具，独立脚本不能直接调用；这里把链接关系写入
    state/rainevo/pending_links.jsonl，后续由主会话/执行任务批量消费建立 gbrain 链接。
    """
    append_pending_gbrain_link(stock_slug, report_text)


def write_stock_research(news_id, title, source, content, stock_codes, stock_names, pub_date, reasoning):
    """写入个股研报到wiki

    P0c: Auto-extracts related stocks/sectors.
    P1c: Writes domain + category in frontmatter.
    """
    codes, names = align_stock_codes_and_names(stock_codes, stock_names)
    if not codes or not names:
        return None

    # P0c: extract additional stocks and sectors from content
    content_codes = set(codes)
    # A-share: 6-digit numbers
    for m in re.finditer(r'\b(\d{6})\b', content or ''):
        c = m.group(1)
        if c[:2] in ('00', '30', '60', '68'):
            content_codes.add(c)
    # US/HK tickers
    for m in re.finditer(r'\b([A-Z]{2,5})(?:\.[A-Z]{1,2})?\b', content or ''):
        t = m.group(1)
        if t not in {'THE','AND','FOR','ARE','BUT','NOT','ALL','CAN','HAS','WAS','NEW','ONE'}:
            content_codes.add(t)
    related_stocks = sorted(content_codes)
    
    # P0c: extract sectors
    sector_kw = {
        'AI': ['AI', '人工智能', '算力', '大模型', 'GPU', 'AI芯片'],
        '光模块': ['光模块', 'CPO', 'NPO', 'AOC', '光互联'],
        '半导体': ['半导体', '晶圆', '封测', 'EDA', '芯片设计'],
        '新能源': ['新能源', '光伏', '储能', '锂电', '风电', '氢能'],
        '消费': ['消费', '白酒', '食品', '零售', '乳制品'],
        '医药': ['医药', '创新药', 'CXO', '医疗器械'],
        '汽车': ['汽车', '智能驾驶', '自动驾驶'],
        '军工': ['军工', '国防', '航天', '大飞机'],
        '金融': ['银行', '保险', '券商', '债市'],
        '有色': ['有色', '黄金', '铜矿', '稀土'],
        '机器人': ['机器人', '人形机器人', '减速器'],
    }
    related_sectors = sorted({s for s, kws in sector_kw.items() if any(k in (content or '') for k in kws)})

    # 取第一个股票作为文件名
    code, primary_stock = codes[0], names[0]
    stock_slug = f"{code}-{primary_stock}"
    source_ref = f"news_id:{news_id}"
    
    # 文件路径
    filename = f"{stock_slug}.md"
    filepath = os.path.join(WIKI_STOCK_DIR, filename)
    
    # 生成时间线条目
    date_str = pub_date.strftime("%Y-%m-%d") if pub_date else datetime.now().strftime("%Y-%m-%d")
    entry = f"{date_str} | [研报] {source}-{title[:50]}（{source}，{source_ref}）\n"
    
    # 读取现有内容
    existing_content = ""
    if os.path.exists(filepath):
        with open(filepath, 'r', encoding='utf-8') as f:
            existing_content = f.read()
    
    # 检查是否已存在该条目（防止重复）
    if source_ref in existing_content:
        return None
    
    # 追加内容
    new_content = existing_content
    if existing_content:
        # 找到时间线部分（== 时间线 == 或类似标记）
        if "## 时间线" in existing_content:
            new_content = existing_content.replace(
                "## 时间线",
                f"## 时间线\n{entry}",
                1,
            )
        else:
            new_content = existing_content + f"\n\n## 时间线\n{entry}"
        new_content = compact_stock_timeline(new_content)
    else:
        # 创建新文件
        frontmatter = f"""---
title: {primary_stock} ({code})
domain: finance
category: 个股分析
tags: [个股分析, {source}]
created: {datetime.now().isoformat()}
source: {source_ref}
related_stocks: {json.dumps(related_stocks, ensure_ascii=False)}
related_sectors: {json.dumps(related_sectors, ensure_ascii=False)}
---

# {primary_stock} ({code})

## 基本信息
- 代码: {code}
- 名称: {primary_stock}
- 首次收录: {datetime.now().strftime('%Y-%m-%d')}

## 时间线
{entry}

## 核心内容
{content[:2000] if content else '(无内容)'}

"""
        new_content = frontmatter
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(new_content)

    # P2-5：记录 stock_slug -> source_ref 的待建链关系，供后续 gbrain 链接消费者处理。
    write_link_to_rainevo(stock_slug, source_ref)
    
    return filepath

def write_methodology(news_id, title, source, content, reasoning):
    """写入方法论文档到wiki

    P0c: Auto-extracts related stocks/sectors.
    P1c: Writes domain + category in frontmatter.
    """
    # 从标题和内容中提取主题关键词
    topic = "未分类"
    if title:
        # 尝试提取行业或主题
        industry_kw = ["半导体", "新能源", "汽车", "医药", "消费", "互联网", "金融", "地产", "周期", "科技"]
        for kw in industry_kw:
            if kw in title or kw in content[:500]:
                topic = f"行业-{kw}"
                break
    
    if topic == "未分类":
        if "策略" in title or "配置" in title:
            topic = "策略配置"
        elif "宏观" in title or "经济" in title:
            topic = "宏观经济"

    # P0c: extract stocks and sectors from content
    content_codes = set()
    for m in re.finditer(r'\b(\d{6})\b', content or ''):
        c = m.group(1)
        if c[:2] in ('00', '30', '60', '68'):
            content_codes.add(c)
    for m in re.finditer(r'\b([A-Z]{2,5})(?:\.[A-Z]{1,2})?\b', content or ''):
        t = m.group(1)
        if t not in {'THE','AND','FOR','ARE','BUT','NOT','ALL','CAN','HAS','WAS','NEW','ONE'}:
            content_codes.add(t)
    related_stocks = sorted(content_codes)
    
    sector_kw = {
        'AI': ['AI', '算力', '大模型', 'GPU', 'AI芯片'],
        '光模块': ['光模块', 'CPO', '光互联'],
        '半导体': ['半导体', '晶圆', '封测', 'EDA'],
        '新能源': ['新能源', '光伏', '储能', '锂电'],
        '消费': ['消费', '白酒', '食品'],
        '医药': ['医药', '创新药', 'CXO'],
        '汽车': ['汽车', '智能驾驶'],
        '军工': ['军工', '国防'],
        '金融': ['银行', '保险', '券商'],
        '有色': ['有色', '黄金'],
        '机器人': ['机器人', '人形机器人'],
    }
    related_sectors = sorted({s for s, kws in sector_kw.items() if any(k in (content or '') for k in kws)})
    
    filename = f"券商研报-{topic}.md"
    filepath = os.path.join(WIKI_METHOD_DIR, filename)
    
    # 生成条目
    date_str = datetime.now().strftime("%Y-%m-%d")
    entry = f"{date_str} | [方法论] {source}-{title[:50]}（news_id:{news_id}）\n原因: {reasoning}\n"
    content_excerpt = content[:1000] if content else '(无内容)'
    
    existing_content = ""
    if os.path.exists(filepath):
        with open(filepath, 'r', encoding='utf-8') as f:
            existing_content = f.read()
    
    # 检查重复
    if f"news_id:{news_id}" in existing_content:
        return None
    
    new_content = existing_content
    if existing_content:
        if "## 时间线" in existing_content:
            new_content = existing_content.replace("## 时间线", f"## 时间线\n{entry}")
        else:
            new_content = existing_content + f"\n\n## 时间线\n{entry}"
    else:
        frontmatter = f"""---
title: 券商研报-{topic}
domain: finance
category: 宏观分析
tags: [方法论, 券商研报, {topic}]
created: {datetime.now().isoformat()}
related_stocks: {json.dumps(related_stocks, ensure_ascii=False)}
related_sectors: {json.dumps(related_sectors, ensure_ascii=False)}
---

# 券商研报-{topic}

## 时间线
{entry}

## 内容摘要
{content_excerpt}

"""
        new_content = frontmatter
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(new_content)
    
    return filepath

def mark_for_deletion(conn, news_id):
    """标记删除脏数据"""
    cur = conn.cursor()
    try:
        # 直接删除
        cur.execute("DELETE FROM news_data WHERE id = %s", (news_id,))
        conn.commit()
        return True
    except Exception as e:
        conn.rollback()
        return False
    finally:
        cur.close()

def load_checkpoint():
    """加载checkpoint"""
    try:
        with open(CHECKPOINT_FILE, 'r') as f:
            return json.load(f)
    except:
        return {"last_processed_id": None, "stats": {}, "files_written": []}

def save_checkpoint(checkpoint):
    """保存checkpoint"""
    with open(CHECKPOINT_FILE, 'w') as f:
        json.dump(checkpoint, f, indent=2, ensure_ascii=False)

def determine_current_id(checkpoint, max_id):
    """根据checkpoint和当前最大ID决定本次扫描起点。"""
    last_max_id = checkpoint.get("last_max_id")
    if last_max_id is not None and max_id is not None and max_id > last_max_id:
        return max_id, f"检测到新高位ID: {last_max_id} -> {max_id}，从最大ID重新扫描"
    if checkpoint["last_processed_id"] is None:
        return max_id, f"首次运行，从最大ID {max_id} 开始"
    current_id = checkpoint["last_processed_id"]
    return current_id, None

def parse_args():
    parser = argparse.ArgumentParser(description="全量新闻数据库知识提取")
    parser.add_argument("--dry-run", action="store_true", help="只执行读取、过滤和LLM判断，不删除数据、不写wiki、不保存checkpoint")
    parser.add_argument("--limit", type=int, default=None, help="最多处理新闻条数，用于验证/小批量运行")
    parser.add_argument("--since-date", dest="since_date", default=None,
                        help="只处理 pub_date::date >= 此日期(YYYY-MM-DD)的记录，用于回填指定日期窗口；"
                             "传入时禁用 checkpoint resume（offset 语义不兼容日期过滤）")
    parser.add_argument("--until-date", dest="until_date", default=None,
                        help="只处理 pub_date::date <= 此日期(YYYY-MM-DD)的记录，配合 --since-date 收窄窗口")
    return parser.parse_args()

def row_to_item(row) -> Dict[str, Any]:
    id, title, source, content, category, stock_codes, stock_names, pub_date, created_at = row
    aligned_codes, aligned_names = align_stock_codes_and_names(stock_codes, stock_names)
    return {
        "id": int(id),
        "title": title or "",
        "source": source or "",
        "content": content or "",
        "category": category or "",
        "stock_codes": aligned_codes,
        "stock_names": aligned_names,
        "pub_date": pub_date,
        "created_at": created_at,
    }

def write_kept_item(item: Dict[str, Any], keep_type: str, reasoning: str, dry_run: bool):
    if dry_run:
        print(f"  [{item['id']}] dry-run保留({keep_type}): {reasoning[:50]}")
        return None
    if keep_type == "stock_research":
        return write_stock_research(
            item["id"], item["title"], item["source"], item["content"],
            item["stock_codes"], item["stock_names"], item["pub_date"], reasoning
        )
    if keep_type == "methodology":
        return write_methodology(item["id"], item["title"], item["source"], item["content"], reasoning)
    return None

def main():
    args = parse_args()
    
    print(f"=" * 60)
    print(f"全量新闻数据库知识提取")
    print(f"开始时间: {datetime.now()}")
    if args.dry_run:
        print("运行模式: dry-run（不删除、不写wiki、不保存checkpoint）")
    print(f"=" * 60)
    
    # 连接数据库
    conn = psycopg.connect(get_db_url())
    
    # 加载checkpoint
    checkpoint = load_checkpoint()
    
    # 日期窗口：--since-date / --until-date 收窄扫描范围（用于回填指定日期缺口）。
    # 传了日期窗口时，分页和计数 SQL 都追加 pub_date::date 条件。
    since_date = args.since_date
    until_date = args.until_date
    date_clause = ""
    date_params: list[Any] = []
    if since_date:
        date_clause += " AND pub_date::date >= %s"
        date_params.append(since_date)
    if until_date:
        date_clause += " AND pub_date::date <= %s"
        date_params.append(until_date)
    date_window_active = bool(since_date or until_date)

    # 获取最大ID和分页总数；分页固定在本轮 run_max_id 以内，避免新增数据干扰 resume
    cur = conn.cursor()
    cur.execute("SELECT MAX(id) FROM news_data")
    max_id = cur.fetchone()[0]
    cur.execute(
        "SELECT COUNT(*) FROM news_data WHERE id <= %s" + date_clause,
        [max_id, *date_params],
    )
    total_rows = cur.fetchone()[0]
    cur.close()
    if date_window_active:
        print(f"日期窗口生效: since={since_date or '不限'} until={until_date or '不限'} → 窗口内 {total_rows} 行")
    
    # 累计统计
    total_stats = {
        "processed": 0, "kept": 0, "skipped": 0, "deleted": 0,
        "stock_research": 0, "methodology": 0, "llm_calls": 0
    }
    # 合并checkpoint中的统计
    saved_stats = checkpoint.get("stats", {})
    for k in total_stats:
        total_stats[k] = saved_stats.get(k, 0)

    last_max_id = checkpoint.get("last_max_id")
    # 日期窗口生效时强制从 OFFSET 0 全量扫描窗口内数据：
    # checkpoint 的 offset 是全表语义，与日期过滤后的行序不兼容，混用会错位/漏扫。
    if date_window_active:
        offset = 0
        run_max_id = max_id
        print("日期窗口模式：忽略 checkpoint，从 OFFSET 0 扫描窗口内全量数据")
    elif last_max_id is not None and max_id is not None and max_id > last_max_id:
        offset = 0
        run_max_id = max_id
        print(f"检测到新高位ID: {last_max_id} -> {max_id}，从OFFSET 0重新扫描")
    elif checkpoint.get("processed_offset") is not None:
        offset = int(checkpoint.get("processed_offset", 0))
        run_max_id = checkpoint.get("run_max_id") or max_id
        print(f"继续从OFFSET {offset} 开始 (已累计处理{total_stats['processed']}条)")
    else:
        # 兼容旧checkpoint：旧版只记录 last_processed_id，迁移时换算为已处理的实际行数offset，
        # 不能直接用累计processed统计，因为旧版可能跨多轮运行/删除导致统计大于现存行数。
        run_max_id = max_id
        legacy_last_id = checkpoint.get("last_processed_id")
        if legacy_last_id is not None:
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*) FROM news_data WHERE id <= %s AND id > %s",
                (run_max_id, int(legacy_last_id)),
            )
            offset = int(cur.fetchone()[0])
            cur.close()
            print(f"旧checkpoint迁移: last_processed_id={legacy_last_id} -> OFFSET {offset}")
        else:
            offset = 0
            print("首次运行，从OFFSET 0 开始")
    checkpoint["last_max_id"] = max_id
    checkpoint["run_max_id"] = run_max_id
    files_written = checkpoint.get("files_written", [])
    existing_news_ids = collect_existing_news_ids()
    if existing_news_ids:
        print(f"已加载wiki中存在的news_id: {len(existing_news_ids)}个")
    
    batch_num = 0
    total_batches = (total_rows // DB_BATCH_SIZE) + (1 if total_rows % DB_BATCH_SIZE else 0)
    processed_this_run = 0
    
    while True:
        if args.limit is not None and processed_this_run >= args.limit:
            print(f"已达到--limit {args.limit}，停止")
            break
        batch_num += 1
        
        print(f"\n{'='*40}")
        print(f"批次 {batch_num}/{total_batches}: OFFSET {offset} LIMIT {DB_BATCH_SIZE} (run_max_id={run_max_id})")
        
        # 获取这批数据：用 OFFSET/LIMIT 分页，避免稀疏ID区间空扫
        page_limit = DB_BATCH_SIZE
        if args.limit is not None:
            page_limit = min(page_limit, args.limit - processed_this_run)
        cur = conn.cursor()
        cur.execute(
            "SELECT id, title, source, content, category, stock_codes, stock_names, pub_date, created_at"
            " FROM news_data"
            " WHERE id <= %s" + date_clause
            + " ORDER BY id DESC"
              " OFFSET %s LIMIT %s",
            (run_max_id, *date_params, offset, page_limit),
        )
        
        rows = cur.fetchall()
        cur.close()

        if not rows:
            print("没有更多数据，结束扫描")
            break
        
        batch_results = {
            "processed": 0, "kept": 0, "skipped": 0, "deleted": 0,
            "stock_research": 0, "methodology": 0, "llm_calls": 0
        }
        files_this_batch = []
        llm_items: List[Dict[str, Any]] = []
        pending_decisions: Dict[int, tuple[Dict[str, Any], str, str]] = {}
        successful_deletes = 0
        
        for row in rows:
            item = row_to_item(row)
            id = item["id"]
            batch_results["processed"] += 1
            total_stats["processed"] += 1
            processed_this_run += 1
            
            try:
                # 1. 脏数据检测
                is_dirty, dirty_reason = is_dirty_data(item["title"], item["content"], item["source"])
                if is_dirty:
                    deleted = False if args.dry_run else mark_for_deletion(conn, id)
                    if deleted:
                        successful_deletes += 1
                    batch_results["deleted"] += 1
                    total_stats["deleted"] += 1
                    action = "dry-run标记脏数据" if args.dry_run else "删除脏数据"
                    print(f"  [{id}] {action}: {dirty_reason}")
                    continue
                
                # 2. 预过滤
                filter_result, filter_reason = prefilter(
                    item["title"], item["source"], item["category"], item["content"],
                    news_id=id, existing_news_ids=existing_news_ids,
                )
                
                if filter_result == "skip":
                    batch_results["skipped"] += 1
                    total_stats["skipped"] += 1
                    print(f"  [{id}] 预过滤跳过: {filter_reason[:50]}")
                    continue
                
                elif filter_result == "keep":
                    # 直接保留，分类为个股研报
                    pending_decisions[id] = (item, "stock_research", filter_reason)
                
                else:  # filter_result == "llm"
                    llm_items.append(item)
                    
            except Exception as e:
                print(f"  [{id}] 错误: {str(e)[:100]}")

        # 3. 批量LLM判断：每50条合并一次调用
        for i in range(0, len(llm_items), LLM_BATCH_SIZE):
            chunk = llm_items[i:i + LLM_BATCH_SIZE]
            total_stats["llm_calls"] += 1
            batch_results["llm_calls"] += 1
            llm_results = classify_batch_with_llm(chunk)
            for item in chunk:
                id = item["id"]
                llm_result = llm_results.get(id, {"keep": False, "type": "skip", "reasoning": "LLM缺失结果"})
                should_keep = llm_result.get("keep", False)
                keep_type = llm_result.get("type", "skip")
                reasoning = llm_result.get("reasoning", "")
                if should_keep:
                    pending_decisions[id] = (item, keep_type, reasoning)
                else:
                    batch_results["skipped"] += 1
                    total_stats["skipped"] += 1
                    print(f"  [{id}] 跳过: {reasoning[:50]}")

        # 4. 写入保留项；单条写入失败不影响整体
        for id, (item, keep_type, reasoning) in pending_decisions.items():
            try:
                batch_results["kept"] += 1
                total_stats["kept"] += 1
                if keep_type == "methodology":
                    batch_results["methodology"] += 1
                    total_stats["methodology"] += 1
                else:
                    keep_type = "stock_research"
                    batch_results["stock_research"] += 1
                    total_stats["stock_research"] += 1
                filepath = write_kept_item(item, keep_type, reasoning, args.dry_run)
                if filepath:
                    files_this_batch.append(filepath)
                    files_written.append(filepath)
                    existing_news_ids.add(id)
                    label = "个股研报" if keep_type == "stock_research" else "方法论"
                    print(f"  [{id}] 写入{label}: {os.path.basename(filepath)}")
            except Exception as e:
                print(f"  [{id}] 写入错误: {str(e)[:100]}")
        
        # 保存checkpoint
        # OFFSET分页时若本批删除了已处理行，下一页offset需扣除成功删除数，避免跳过删除行之后的数据。
        offset += len(rows) - successful_deletes
        if not args.dry_run and not date_window_active:
            # 日期窗口模式下不写 checkpoint：其 offset 是全表语义，
            # 写入会污染后续正常全量 resume。窗口模式靠 news_id 去重保证幂等，无需 checkpoint。
            checkpoint["processed_offset"] = offset
            checkpoint["last_processed_id"] = rows[-1][0]
            checkpoint["stats"] = total_stats
            checkpoint["files_written"] = files_written[-100:]  # 只保留最近100个
            checkpoint["last_update"] = datetime.now().isoformat()
            save_checkpoint(checkpoint)
        
        print(f"\n本批统计: 处理{batch_results['processed']}, 保留{batch_results['kept']}, 跳过{batch_results['skipped']}, 删除{batch_results['deleted']}")
        print(f"  写入个股研报: {batch_results['stock_research']}, 方法论: {batch_results['methodology']}, LLM调用: {batch_results['llm_calls']}")
        print(f"累计统计: 处理{total_stats['processed']}, 保留{total_stats['kept']}, 跳过{total_stats['skipped']}, 删除{total_stats['deleted']}")

        if len(rows) < page_limit:
            print("本批不足一页，结束扫描")
            break

        time.sleep(0.2)
        
        # 每5批暂停一下
        if batch_num % 5 == 0:
            print(f"\n已处理 {batch_num} 批，暂停1秒...")
            time.sleep(1)
    
    conn.close()
    
    print(f"\n{'='*60}")
    print(f"处理完成!")
    print(f"结束时间: {datetime.now()}")
    print(f"总统计: {json.dumps(total_stats, indent=2, ensure_ascii=False)}")
    print(f"新建/更新文件数: {len(set(files_written))}")
    print(f"{'='*60}")

if __name__ == "__main__":
    main()
