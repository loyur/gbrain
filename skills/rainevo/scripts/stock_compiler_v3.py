#!/usr/bin/env python3
"""
个股分析 V3 模板批量编译脚本
按新模板 skills/rainevo/wiki_manager/templates/stock_analysis.md 重新编译个股 Wiki。
支持断点续编（跳过已编译的或 raw 内容不足的），支持 dry-run，支持批次控制。
"""

import os
import re
import sys
import json
import time
import hashlib
import argparse
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
RAW_DIR = Path("/Users/loyuruan/.hermes/skills/rainevo/memory/macraw/finance/个股分析")
COMPILED_DIR = Path("/Users/loyuruan/.hermes/skills/rainevo/memory/macwiki/finance/个股分析")
PROGRESS_FILE = Path("/Users/loyuruan/.hermes/reports/agent_artifacts/stock_compiler_v3_progress.json")

# Model config
DEEPSEEK_API_KEY = os.environ.get("OPENAI_API_KEY", "")
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
DEEPSEEK_MODEL = "deepseek-chat"  # deepseek-v4-flash

# Thresholds
MIN_RAW_CHARS = 200  # 低于此字节数的 raw 文件直接跳过
COMPLEX_THRESHOLD = 5000  # raw > 5KB 视为复杂

# Rate limits
BATCH_SIZE = 5  # 并发批大小
DELAY_BETWEEN_BATCHES = 1.0  # 批次间延时（秒）
MAX_RETRIES = 3

# ---------------------------------------------------------------------------
# AUTO region write helper (mirrors wiki_manager/normalizers.py pattern)
# ---------------------------------------------------------------------------
_AUTO_START = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"
_AUTO_END = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"


def _write_auto_region(out_path, new_content: str) -> None:
    """Write compiled content preserving non-AUTO sections (frontmatter, manual notes).

    1. File doesn't exist → write wrapped in AUTO markers.
    2. File has AUTO markers → replace only the content between them.
    3. File has no AUTO markers → keep existing content, append AUTO-wrapped new content.
    """
    wrapped = f"{_AUTO_START}\n{new_content.strip()}\n{_AUTO_END}\n"

    if not out_path.exists():
        out_path.write_text(wrapped, encoding="utf-8")
        return

    existing = out_path.read_text(encoding="utf-8")

    if _AUTO_START in existing and _AUTO_END in existing:
        start = existing.index(_AUTO_START)
        end = existing.rfind(_AUTO_END) + len(_AUTO_END)
        merged = existing[:start] + wrapped + existing[end:]
        out_path.write_text(merged, encoding="utf-8")
    else:
        # No AUTO markers — preserve existing, append new
        out_path.write_text(existing.rstrip("\n") + "\n\n" + wrapped, encoding="utf-8")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def extract_stock_code(name: str) -> str:
    """从文件名提取股票代码。如 '000001.SZ-平安银行.md' -> '000001.SZ'"""
    # Full stock code at start: 000001.SZ-xxx, 02588.HK-xxx
    m = re.match(r'^([A-Z0-9]{4,6}\.[A-Z]{2})', name)
    if m:
        return m.group(1)
    # sz000001-xxx.md or sh688515-xxx.md or bjxxx
    m = re.match(r'^(sz|sh|bj)(\d{6})', name)
    if m:
        return f"{m.group(2)}.{m.group(1).upper()}"
    # 002241-xxx.md
    m = re.match(r'^(\d{6})', name)
    if m:
        return f"{m.group(1)}.SZ"
    # HK code like 02588.HK
    m = re.match(r'^(\d{5}\.HK)', name)
    if m:
        return m.group(1)
    return name.replace('.md', '')

def extract_stock_name(filepath: Path) -> str:
    """从文件内容或路径提取股票中文名"""
    # Try frontmatter: title: "平安银行 (000001.SZ)" -> 平安银行
    content = filepath.read_text(encoding='utf-8', errors='replace')[:2000]
    m = re.search(r'title:\s*"([^"]+)"', content)
    if m:
        title = m.group(1)
        # Remove code suffix like (000001.SZ)
        title = re.sub(r'\s*\([A-Za-z0-9\.\s]+\)$', '', title).strip()
        if title:
            return title
    # Try filename patterns:
    fname = filepath.stem
    # Remove prefix: sz000026-飞亚达 -> 飞亚达
    fname = re.sub(r'^(?:sz|sh|bj)\d{6}-', '', fname)
    # Remove stock code prefix: 000026.SZ-飞亚达-wx-xxx -> 飞亚达-wx-xxx
    fname = re.sub(r'^[A-Z0-9]{4,6}\.[A-Z]{2}-', '', fname)
    # Remove stock code at start: 000026-xxx -> xxx
    fname = re.sub(r'^\d{6}-', '', fname)
    # Handle cases like: 平安银行-wx-xxx or 平安银行-2026-05-10 or 平安银行-25个
    # Take first segment as name
    parts = fname.split('-')
    if len(parts) > 0 and len(parts[0]) >= 2:
        name = parts[0]
        # Check if it's a valid Chinese name (contains Chinese chars or is recognizable)
        if re.search(r'[\u4e00-\u9fff]', name):
            return name
    return fname

def get_compiled_path(code: str, stock_name: str) -> Path:
    """生成 compiled 输出路径"""
    safe_name = stock_name.replace('/', '_').replace(' ', '')
    return COMPILED_DIR / f"{code}-{safe_name}.md"

def is_already_compiled_v3(code: str, stock_name: str, raw_chars: int) -> bool:
    """检查是否已按 V3 模板编译"""
    cpath = get_compiled_path(code, stock_name)
    if not cpath.exists():
        return False
    try:
        content = cpath.read_text(encoding='utf-8', errors='replace')
        # Check for V3 template signature
        if '这家公司靠什么赚钱' in content and '增长点' in content:
            # Recompile if raw has grown significantly
            if len(content) < 500 and raw_chars > 1000:
                return False
            return True
        return False
    except Exception:
        return False

# A-share ticker pattern for explicit detection in titles/filenames
_EXPLICIT_STOCK_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<code>\d{6})\.(?P<ex>SZ|SH|BJ|HK|TW)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# Bare 6-digit tokens that should NOT trigger a stock match unless surrounded
# by filename separators (e.g. "002600-foo.md" yes, "123002600" no).
_BARE_TICKER_TOKEN_RE = re.compile(r"(?:^|[-_/])(\d{6})(?:[-_./]|$)")

# Frontmatter/title signatures that identify a raw file as belonging to a specific
# other stock. If the file is exclusively about that stock (title/tags/
# related_stocks all point there), exclude it from our target compilation.
_STOCK_NAME_HINT_RE = re.compile(r"[一-龥]")


def _looks_like_trade_flow_line(line: str) -> bool:
    """Heuristic: lines that look like personal securities trading ledger rows.

    Matches any of:
    - trade action keyword + '|' (证券卖出 / 证券买入 / 买入担保品 / 卖出担保品 / 融资开仓)
    - settlement fields: 委托编号 / 账户余额 / 深市A股
    - tabular trade header row: 成交日期 | 成交时间 | 证券代码 ...
    """
    stripped = (line or "").strip()
    if not stripped:
        return False
    # Tabular header
    if stripped.startswith("成交日期 |") or stripped.startswith("成交日期|"):
        return True
    if "|" in stripped and any(
        kw in stripped
        for kw in (
            "证券卖出", "证券买入", "买入担保品", "卖出担保品",
            "融资开仓", "融资平仓", "融券卖出", "融券偿还",
        )
    ):
        return True
    if any(kw in stripped for kw in ("委托编号", "账户余额", "深市A股", "资金余额")):
        return True
    return False


def strip_trade_flow_lines(raw_text: str) -> tuple[str, int]:
    """Remove personal securities trading ledger lines from raw text.

    Returns (cleaned_text, removed_line_count).
    """
    if not raw_text:
        return raw_text, 0
    cleaned: list[str] = []
    removed = 0
    for line in raw_text.splitlines():
        if _looks_like_trade_flow_line(line):
            removed += 1
            continue
        cleaned.append(line)
    text = "\n".join(cleaned)
    # Collapse 3+ consecutive blank lines left behind by removed rows
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text, removed


def _explicit_other_stock_codes(raw_path: Path) -> set[str]:
    """Scan a raw file's frontmatter/title for *other* explicit stock codes.

    Returns a set of normalized stock codes (e.g. "002686.SZ") that the raw
    file is exclusively tied to. Empty set means no foreign-owner signals
    (or the file mentions the target stock alongside others).
    """
    try:
        text = raw_path.read_text(encoding='utf-8', errors='replace')[:4000]
    except Exception:
        return set()
    # Frontmatter block
    fm_block = ""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            fm_block = text[3:end]
    title = ""
    m = re.search(r'(?im)^title\s*:\s*"?([^"\n]+)"?', fm_block or text)
    if m:
        title = m.group(1).strip()
    related_match = re.findall(r"\b(\d{6})\.(?:SZ|SH|BJ|HK|TW)\b", fm_block, flags=re.IGNORECASE)
    title_codes = re.findall(r"\b(\d{6})\.(?:SZ|SH|BJ|HK|TW)\b", title, flags=re.IGNORECASE)
    tags_match = re.findall(r"#?\b(\d{6})\.(?:SZ|SH|BJ|HK|TW)\b", fm_block, flags=re.IGNORECASE)
    found = {f"{c.upper().replace('.SZ','').replace('.SH','').replace('.BJ','').replace('.HK','').replace('.TW','')}.{ex.upper()}"
             for c, ex in ((m.group(1), m.group(2)) for m in _EXPLICIT_STOCK_CODE_RE.finditer(fm_block + "\n" + title))
             for ex in [ex]}
    # Simpler: rebuild from re.findall
    found = set()
    for src in (fm_block, title):
        for m in _EXPLICIT_STOCK_CODE_RE.finditer(src or ""):
            code = m.group("code")
            ex = m.group("ex").upper()
            if code.isdigit() and len(code) == 6 and ex in {"SZ", "SH", "BJ", "HK", "TW"}:
                found.add(f"{code}.{ex}")
    return found


def _filename_targets_other_stock(stem: str, target_code: str, target_code_clean: str) -> bool:
    """Return True if filename appears to be primarily about a *different* stock.

    Heuristics:
    - Filename stem starts with another 6-digit code (e.g. "002686-002686" → 002686.SZ)
    - Filename stem contains another 6-digit.XK token before the target one
    """
    # Check explicit "NNNNNN.XX-..." tokens
    for m in _EXPLICIT_STOCK_CODE_RE.finditer(stem):
        code = m.group("code")
        ex = m.group("ex").upper()
        candidate = f"{code}.{ex}"
        if candidate != target_code:
            return True
    # Check bare ticker segments at start: "002686-xxx.md" → code 002686
    m = re.match(r"^(\d{6})(?:[-_/.])", stem)
    if m:
        bare = m.group(1)
        if bare != target_code_clean:
            # Treat bare 6-digit at start as a stock code (A-share default .SZ)
            return True
    return False


def get_raw_files_for_stock(code: str) -> list[Path]:
    """找到目标股票的所有相关 raw 文件。

    严格匹配规则（2026-06-11 起）：
    - 文件名含目标 code（如 ``002600.SZ`` / ``sz002600``）→ 接受
    - 文件名含裸 ``002600`` 且作为独立 token（被 ``-`` ``_`` ``/`` ``.`` 包围）→ 接受
    - 文件名含其他显式股票代码（如 ``002686-...``）→ 拒绝
    - 文件 frontmatter/title 中显式指向另一只股票 → 拒绝
    - 保留 related_stocks 检查逻辑（如果该 raw 的 related_stocks 是另一只独占股票，
      也排除）
    """
    candidates: list[Path] = []
    # Search root
    for f in RAW_DIR.glob("*.md"):
        candidates.append(f)
    # Search subdirs (skip archive + 笔记 to avoid noise)
    for subdir in RAW_DIR.iterdir():
        if subdir.is_dir() and subdir.name not in ("archive", "笔记"):
            for f in subdir.glob("*.md"):
                candidates.append(f)

    code_clean = re.sub(r"\.(SZ|SH|BJ|HK|TW)$", "", code)
    target_explicit_codes = {code, code_clean}
    files: list[Path] = []

    for f in candidates:
        stem = f.stem
        name = f.name
        # 1. 排除文件名主指向另一只股票
        if _filename_targets_other_stock(stem, code, code_clean):
            # 还要确认文件没有同时提到目标股票（极少数情况）
            target_token_present = (
                code in name
                or f"sz{code_clean}" in name.lower()
                or f"sh{code_clean}" in name.lower()
                or f"bj{code_clean}" in name.lower()
                or bool(re.search(rf"(?:^|[-_/.]){code_clean}(?:[-_./]|$)", name))
            )
            if not target_token_present:
                continue
        # 2. 文件名必须与目标股票直接相关
        match = False
        if code in name:
            match = True
        elif code_clean.lower() in name.lower():
            # 接受 sz002600 / sh600000 等前缀
            match = True
        elif re.search(rf"(?:^|[-_/.]){code_clean}(?:[-_./]|$)", name):
            # 接受裸 002600 作为独立 token（如 002600-foo.md / foo-002600.md）
            match = True
        if not match:
            continue
        # 3. 排除 frontmatter/title 显式指向另一只独占股票
        other_codes = _explicit_other_stock_codes(f)
        # 如果文件 frontmatter/title 里有且只有另一只股票（没有目标），排除
        if other_codes and not (other_codes & target_explicit_codes):
            # No target code in fm/title → check filename already covered it above
            # If filename matched but fm/title points only to other stocks → exclude
            if target_code not in name and code_clean not in name:
                continue
            # If filename has target AND fm mentions other, allow (filename wins)
        # 4. 检查 related_stocks：如果是独占另一只且不在 related_stocks 中包含目标 → 排除
        try:
            fm_text = f.read_text(encoding="utf-8", errors="replace")[:4000]
        except Exception:
            fm_text = ""
        if fm_text.startswith("---"):
            end = fm_text.find("\n---", 3)
            fm_block = fm_text[3:end] if end != -1 else ""
        else:
            fm_block = ""
        related_match = re.search(r"related_stocks\s*:\s*\n((?:\s*-\s*[\"']?[^\"'\n]+[\"']?\s*\n)+)", fm_block)
        if related_match:
            related_items = re.findall(r"-\s*[\"']?([^\"'\n]+?)[\"']?\s*(?:#.*)?$", related_match.group(1), flags=re.MULTILINE)
            related_items = [r.strip() for r in related_items if r.strip()]
            if related_items:
                # related_stocks 必须是目标股票相关才保留
                related_set = set()
                for r in related_items:
                    for m in _EXPLICIT_STOCK_CODE_RE.finditer(r):
                        related_set.add(f"{m.group('code')}.{m.group('ex').upper()}")
                    if r.isdigit() and len(r) == 6:
                        related_set.add(f"{r}.SZ")
                # 如果 related_stocks 完全没有提到目标（且不含裸 code_clean），
                # 且 filename 也没明确指明 → 排除
                if related_set and not (related_set & target_explicit_codes):
                    target_in_name = (code in name) or (code_clean in name) or bool(
                        re.search(rf"(?:^|[-_/.]){code_clean}(?:[-_./]|$)", name)
                    )
                    if not target_in_name:
                        continue

        files.append(f)

    # De-duplicate and sort by size (largest first)
    seen: set[Path] = set()
    unique: list[Path] = []
    for f in sorted(files, key=lambda x: -x.stat().st_size):
        if f not in seen:
            seen.add(f)
            unique.append(f)
    return unique


# ---------------------------------------------------------------------------
# LLM compilation
# ---------------------------------------------------------------------------
def compile_with_llm(raw_texts: list[tuple[Path, str]], stock_code: str, stock_name: str) -> str:
    """使用 DeepSeek API 进行编译"""
    import httpx

    # Pre-flight: strip personal securities trading ledger rows from each raw.
    # This catches tables of 证券买卖/委托编号/资金余额 lines that bleed in
    # from inbound files like 002600-20260530.md.
    cleaned_texts: list[tuple[Path, str]] = []
    total_trade_lines = 0
    for fpath, text in raw_texts:
        cleaned, removed = strip_trade_flow_lines(text)
        total_trade_lines += removed
        cleaned_texts.append((fpath, cleaned))
    raw_texts = cleaned_texts

    # Build context: show file names and char counts, then the actual content
    total_chars = sum(len(t) for _, t in raw_texts)
    is_complex = total_chars > COMPLEX_THRESHOLD

    context_parts = []
    for fpath, text in raw_texts:
        relpath = fpath.relative_to(RAW_DIR.parent.parent.parent) if RAW_DIR.parent.parent.parent in fpath.parents else fpath
        context_parts.append(f"=== Source: {relpath} ({len(text)} chars) ===")
        # Truncate per-file to 12000 chars to manage token cost
        max_chars = 12000 if is_complex else 5000
        truncated = text[:max_chars]
        if len(text) > max_chars:
            truncated += f"\n... [truncated, original {len(text)} chars]"
        context_parts.append(truncated)

    context = "\n\n".join(context_parts)

    # Read template
    template_path = Path("/Users/loyuruan/.hermes/skills/rainevo/wiki_manager/templates/stock_analysis.md")
    template = template_path.read_text(encoding='utf-8')
    template_excerpt = template[:500]

    system_prompt = f"""你是个股分析 Wiki 编译专家。严格遵循以下模板将 raw 素材编译为结构化个股分析。

## 模板结构
{template_excerpt}...（完整模板见下文说明）

## 编译铁律（严格执行）
1. **精准摘取**：只从 raw 里摘取与目标股票直接相关的段落/数据/观点，不要整篇 raw 照搬
2. **去冗余**：同一数据点只出现一次；预测数据与已确认事实严格分开标注
3. **综合性 raw 处理**：覆盖多只股票的研报、板块周观点等，只提取与目标股票直接关联的部分
4. **无关内容过滤**：行业/板块/宏观分析、其他公司内容全部过滤
5. **体积控制在 15KB 以内**
6. **预测 vs 事实**：已确认事件用 ✅ 前缀，预测数据放在「弹性预测（仅供参考，未验证）」表格中
7. **数据不足时**：如果 raw 源不足以支撑 5 个章节，只编译有数据的章节，空章节不占位
8. **数据冲突**：同一指标口径不一致时，用 `> ⚠️ 口径差异：...` 标注
9. **禁止跨股票污染**：如果 raw 文件的 frontmatter 中 title/tags/related_stocks 包含与目标股票不一致的显式股票代码，整份忽略该 raw。综合性 raw（覆盖多只股票的研报）只提取明确点名目标股票的句子。
10. **禁止交易记录入 Wiki**：个人证券买卖记录、持仓流水、融资记录、委托编号、佣金费率、账户余额等交易数据，不准出现在 Wiki 的任何章节（包括时间线、来源说明、数据冲突标注）。即使 raw 里出现，也必须丢弃。
11. **信息来源精简化**：信息来源列表只写 `- [Sx] {{来源类型}} — {{简述}}`，不列文件路径。

## 输出格式
纯 Markdown 格式，严格按模板章节结构：
- 标题：`# {{股票名称}}（{{股票代码}}）Wiki`
- 章节一：这家公司靠什么赚钱？
- 章节二：现在赚得怎么样？
- 章节三：未来增长点在哪？确定性如何？
- 章节四：有什么风险？严重程度？
- 章节五：现在值得关注吗？为什么？
- 附录：关键验证点

不要包含 yaml frontmatter 或额外的 metadata。"""

    model = DEEPSEEK_MODEL
    if is_complex:
        model = "deepseek-chat"  # stronger model for complex stocks
        system_prompt += f"\n\n注意：这是一只复杂个股（raw 总量 {total_chars} 字符），请仔细提取关键信息，确保内容精炼且有深度。"
    if total_trade_lines > 0:
        system_prompt += (
            f"\n\n特别注意：已预处理掉 {total_trade_lines} 行个人证券交易流水记录"
            "（委托编号/账户余额/资金余额/证券买卖等）。即使 raw 里出现类似行，也要丢弃，"
            "不得写入 Wiki 的任何章节。"
        )

    user_prompt = f"""股票代码：{stock_code}
股票名称：{stock_name}

以下是为该股票找到的 raw 素材（共 {len(raw_texts)} 份，{total_chars} 字符）：

{context}

请按模板编译。如果素材不足，只编译有数据支撑的章节。"""

    # API call
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "temperature": 0.3,
        "max_tokens": 8192,
    }

    for attempt in range(MAX_RETRIES):
        try:
            with httpx.Client(timeout=180.0) as client:
                resp = client.post(
                    f"{DEEPSEEK_BASE_URL}/chat/completions",
                    headers=headers,
                    json=payload
                )
            if resp.status_code == 200:
                result = resp.json()
                content = result["choices"][0]["message"]["content"]
                return content.strip()
            elif resp.status_code == 429:
                wait = 5 * (attempt + 1)
                print(f"  [Rate limited, waiting {wait}s...]")
                time.sleep(wait)
            else:
                print(f"  [API error: {resp.status_code}] {resp.text[:200]}")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(3)
        except Exception as e:
            print(f"  [Exception: {e}]")
            if attempt < MAX_RETRIES - 1:
                time.sleep(5)

    return f"# {stock_name}（{stock_code}）Wiki\n\n> ⚠️ 编译失败：API 调用出错，请重试。"

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def load_progress():
    if PROGRESS_FILE.exists():
        try:
            return json.loads(PROGRESS_FILE.read_text())
        except Exception:
            pass
    return {"completed": [], "failed": [], "skipped": [], "last_run": None}

def save_progress(progress):
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(json.dumps(progress, ensure_ascii=False, indent=2))

def main():
    parser = argparse.ArgumentParser(description="个股分析 V3 模板批量编译")
    parser.add_argument("--dry-run", action="store_true", help="仅统计，不实际编译")
    parser.add_argument("--max", type=int, default=0, help="最大编译数量（0=无限制）")
    parser.add_argument("--batch", type=int, default=BATCH_SIZE, help="并发批大小")
    parser.add_argument("--force", action="store_true", help="强制重新编译已完成的")
    parser.add_argument("--start-from", type=str, default="", help="从指定股票代码开始")
    parser.add_argument("--single", type=str, default="", help="只编译单个股票（代码）")
    args = parser.parse_args()

    today = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # Load progress for resume
    progress = load_progress() if not args.force else {"completed": [], "failed": [], "skipped": [], "last_run": None}

    # Collect all raw files from root
    raw_files = sorted(list(RAW_DIR.glob('*.md')))
    print(f"📁 Raw 文件数（根目录）：{len(raw_files)}")

    # Group by stock code
    stock_groups = {}
    for f in raw_files:
        code = extract_stock_code(f.name)
        if code not in stock_groups:
            stock_groups[code] = []
        stock_groups[code].append(f)

    # Also scan subdirs
    for subdir in RAW_DIR.iterdir():
        if subdir.is_dir() and subdir.name not in ('archive',):
            for f in subdir.glob('*.md'):
                code = extract_stock_code(f.name)
                if code not in stock_groups:
                    stock_groups[code] = []
                if f not in stock_groups[code]:
                    stock_groups[code].append(f)

    print(f"📊 去重后股票代码数：{len(stock_groups)}")

    # Sort by code
    sorted_codes = sorted(stock_groups.keys())
    if args.start_from:
        sorted_codes = [c for c in sorted_codes if c >= args.start_from]
    if args.single:
        sorted_codes = [c for c in sorted_codes if args.single in c]

    # Filter: skip already compiled
    to_process = []
    skipped_no_content = 0
    skipped_already = 0
    skipped_total_chars = 0

    for code in sorted_codes:
        files = stock_groups[code]
        total_chars = sum(f.stat().st_size for f in files)
        
        # Pick the best stock name: prefer the largest file that yields a clean
        # Chinese stock name (>=2 chars). Fall back to the absolute largest.
        def _name_quality(f: Path) -> tuple[int, int]:
            name = extract_stock_name(f)
            # Prefer Chinese names without numbers/dashes; skip 'Unknown'
            if not name or name == "Unknown":
                return (-1, 0)
            has_chinese = bool(re.search(r"[\u4e00-\u9fff]", name))
            no_digits_or_dashes = not re.search(r"[0-9-]", name)
            if has_chinese and no_digits_or_dashes and len(name) >= 2:
                return (2, f.stat().st_size)
            if has_chinese:
                return (1, f.stat().st_size)
            return (0, f.stat().st_size)

        best = max(files, key=_name_quality)
        stock_name = extract_stock_name(best) or best.stem.split("-")[0]
        # Final fallback: strip common prefixes/suffixes to get clean name
        if not stock_name or stock_name == "Unknown" or re.search(r"[0-9]", stock_name):
            for f in files:
                cand = extract_stock_name(f)
                if cand and cand != "Unknown" and not re.search(r"[0-9]", cand):
                    stock_name = cand
                    break

        if total_chars < MIN_RAW_CHARS:
            skipped_no_content += 1
            continue

        if not args.force and code in progress["completed"]:
            skipped_already += 1
            continue

        if not args.force and is_already_compiled_v3(code, stock_name, total_chars):
            skipped_already += 1
            continue

        to_process.append((code, stock_name, files, total_chars))
        skipped_total_chars += total_chars

    total = len(to_process)
    avg_chars = skipped_total_chars // total if total > 0 else 0

    print(f"\n{'='*60}")
    print(f"📋 统计摘要")
    print(f"{'='*60}")
    print(f"  总股票数（去重）：{len(stock_groups)}")
    print(f"  需编译：{total}")
    print(f"  跳过（raw 不足 {MIN_RAW_CHARS} 字符）：{skipped_no_content}")
    print(f"  跳过（已编译）：{skipped_already}")
    print(f"  平均 raw 字符数：{avg_chars}")
    print(f"  日期：{today}")

    if args.dry_run:
        print(f"\n📋 Dry-run 完成。如需真正编译，去掉 --dry-run 参数。")
        print(f"  第一批建议 --max 100")
        
        # Print first 20 stocks
        print(f"\n首批示例（前 20 只）：")
        for code, name, files, chars in to_process[:20]:
            fnames = [f.name for f in files]
            print(f"  {code} {name} ({chars} chars, {len(files)} files)")

        # Stats for model selection
        simple = sum(1 for _, _, _, c in to_process if c < COMPLEX_THRESHOLD)
        complex_stocks = [(c, n, ch) for c, n, _, ch in to_process if ch >= COMPLEX_THRESHOLD]
        print(f"\n  简单个股（raw < {COMPLEX_THRESHOLD}字符）：{simple}")
        print(f"  复杂个股（raw >= {COMPLEX_THRESHOLD}字符）：{len(complex_stocks)}")
        if complex_stocks:
            print(f"  复杂个股列表（前 10）：")
            for c, n, ch in complex_stocks[:10]:
                print(f"    {c} {n} ({ch} chars)")
        return

    # Apply batch limit
    if args.max > 0 and len(to_process) > args.max:
        to_process = to_process[:args.max]
        print(f"\n🔒 限制为前 {args.max} 只股票")

    print(f"\n{'='*60}")
    print(f"🚀 开始编译（共 {len(to_process)} 只股票）")
    print(f"{'='*60}")

    # Create artifact dir
    artifact_root = os.popen("scripts/agent_artifact_dir.sh xuanwu stock_compiler_v3 2>/dev/null").read().strip()
    if not artifact_root or not os.path.isdir(artifact_root):
        ts = datetime.now().strftime("%H%M%S")
        artifact_root = f"/Users/loyuruan/.hermes/reports/agent_artifacts/{today[:10]}/xuanwu-stock_compiler_v3-{ts}"
        os.makedirs(artifact_root, exist_ok=True)

    log_path = os.path.join(artifact_root, "compile.log")
    log_file = open(log_path, 'w', encoding='utf-8')

    def log(msg):
        print(msg)
        log_file.write(msg + "\n")
        log_file.flush()

    stats = {"success": 0, "failed": 0, "skipped_batch": 0}

    batch_size = min(args.batch, len(to_process))
    for i in range(0, len(to_process), batch_size):
        batch = to_process[i:i+batch_size]

        for idx, (code, stock_name, files, total_chars) in enumerate(batch):
            global_idx = i + idx + 1
            log(f"\n[{global_idx}/{len(to_process)}] {code} {stock_name} ({total_chars} chars, {len(files)} files)")

            try:
                # Read raw content
                raw_texts = []
                for f in files:
                    try:
                        text = f.read_text(encoding='utf-8', errors='replace')
                        raw_texts.append((f, text))
                    except Exception as e:
                        log(f"  ⚠️  读取失败 {f.name}: {e}")

                if not raw_texts:
                    log(f"  ⚠️  无有效内容，跳过")
                    stats["skipped_batch"] += 1
                    continue

                # Compile
                log(f"  🔄 调用 API 编译...")
                result = compile_with_llm(raw_texts, code, stock_name)

                if "编译失败" in result[:50] or len(result) < 100:
                    log(f"  ❌ 编译结果异常（{len(result)} chars），标记失败")
                    stats["failed"] += 1
                    progress["failed"].append({
                        "code": code, "name": stock_name,
                        "reason": f"compile result too short ({len(result)} chars)"
                    })
                    save_progress(progress)
                    continue

                # Write output — AUTO region replace (never overwrite existing content)
                out_path = get_compiled_path(code, stock_name)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                _write_auto_region(out_path, result)

                log(f"  ✅ 写入 {out_path.name} ({len(result)} chars)")
                stats["success"] += 1
                progress["completed"].append(code)
                save_progress(progress)

            except Exception as e:
                log(f"  ❌ 异常: {e}")
                stats["failed"] += 1
                progress["failed"].append({
                    "code": code, "name": stock_name, "reason": str(e)
                })
                save_progress(progress)

        # Delay between batches
        if i + batch_size < len(to_process):
            time.sleep(DELAY_BETWEEN_BATCHES)

    log_file.close()

    # Summary
    print(f"\n{'='*60}")
    print(f"📊 编译完成")
    print(f"{'='*60}")
    print(f"  成功：{stats['success']}")
    print(f"  失败：{stats['failed']}")
    print(f"  跳过：{stats['skipped_batch']}")
    print(f"  日志：{log_path}")

    # Write summary
    summary = {
        "task": "stock_compiler_v3",
        "run_at": today,
        "total_raw_files": len(raw_files),
        "total_stock_codes": len(stock_groups),
        "to_compile": len(to_process),
        "processed": len(to_process) if not args.dry_run else 0,
        "success": stats["success"],
        "failed": stats["failed"],
        "skipped": {
            "insufficient_raw": skipped_no_content,
            "already_compiled": skipped_already
        },
        "progress_file": str(PROGRESS_FILE),
        "log_file": log_path
    }

    summary_path = os.path.join(artifact_root, "summary.json")
    Path(summary_path).write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"  摘要：{summary_path}")

    return stats


if __name__ == "__main__":
    main()
