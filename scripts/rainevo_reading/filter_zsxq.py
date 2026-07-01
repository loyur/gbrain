#!/usr/bin/env python3
"""Phase: NLP filter for 知识星球 raw files.

Scans macraw/finance/知识星球/ (or any specified directory) for .md files,
applies keyword + heuristic filtering to separate "valuable" content
(research reports, meeting minutes, earnings estimates, ratings, etc.)
from "low-value" content (jokes, short emotional posts, pure reposts).

Outputs two lists: 待编译 (to compile) and 已跳过 (skipped).

Usage:
    python3 filter_zsxq.py                              # process 知识星球 dir
    python3 filter_zsxq.py --dir ../雪球                 # process another dir
    python3 filter_zsxq.py --dir ../知识星球 --summary   # just statistics
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

# ---------------------------------------------------------------------------
# Path resolution
# ---------------------------------------------------------------------------

def _find_workspace_root(start: Path) -> Path:
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")


WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
MACRAW_FINANCE = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macraw" / "finance"
DEFAULT_ZHSQ_DIR = MACRAW_FINANCE / "知识星球"
STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo_reading"

# ---------------------------------------------------------------------------
# Keyword lists
# ---------------------------------------------------------------------------

# 保留关键词（按优先级降序）
KEEP_KEYWORDS = [
    "调研", "纪要", "业绩", "目标价", "评级", "机构",
    "深度研究", "研究报告", "公司研究", "行业研究",
    "推荐", "增持", "买入", "持有", "跑赢",
    "景气度", "产业链", "供应链", "上下游",
    "估值", "市盈率", "净资产", "ROE", "EPS",
    "分析师", "策略会", "路演", "电话会",
    "业绩会", "季报", "年报", "财报",
    "国产替代", "国产化", "自主可控",
    "政策解读", "政策利好", "补贴",
    "订单", "中标", "合同",
    "扩产", "投产", "量产",
    "出货量", "市占率", "市场份额",
    "催化剂", "拐点", "边际改善",
]

# 跳过关键词
SKIP_KEYWORDS = [
    "纯段子", "瞎聊", "吹水", "哈哈哈",
    "笑死", "无语", "醉了", "666",
    "牛逼", "厉害", "佩服",
]

# 短内容阈值（字符数）
MIN_CONTENT_LENGTH = 50

# ---------------------------------------------------------------------------
# Heuristics
# ---------------------------------------------------------------------------

def _extract_text_from_md(content: str) -> str:
    """Extract meaningful text from .md content, stripping frontmatter."""
    # Strip YAML frontmatter
    text = content
    if text.startswith("---"):
        end = text.find("---", 3)
        if end != -1:
            text = text[end + 3:]

    # Strip markdown formatting for length check
    text = re.sub(r'!\[.*?\]\(.*?\)', '', text)  # images
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)  # links
    text = re.sub(r'#{1,6}\s+', '', text)  # headings
    text = re.sub(r'\*\*', '', text)  # bold
    text = re.sub(r'__', '', text)

    return text.strip()


def _count_chinese_chars(text: str) -> int:
    """Count Chinese characters in text."""
    return len(re.findall(r'[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]', text))


def classify_file(filepath: Path, verbose: bool = False) -> Tuple[str, str]:
    """Classify a single file as 'keep' or 'skip' with a reason.

    Returns (verdict, reason).
    """
    try:
        content = filepath.read_text(encoding="utf-8", errors="replace")
    except (OSError, UnicodeDecodeError) as e:
        return ("skip", f"读取出错: {e}")

    text = _extract_text_from_md(content)

    # Check minimum length
    chinese_chars = _count_chinese_chars(text)
    total_len = len(text)

    if chinese_chars < 10 and total_len < 50:
        return ("skip", f"内容过短 (中文字符={chinese_chars}, 总长={total_len})")

    if total_len < MIN_CONTENT_LENGTH:
        return ("skip", f"正文不足 {MIN_CONTENT_LENGTH} 字 (实际 {total_len})")

    # Check skip keywords first
    text_lower = text.lower()
    for kw in SKIP_KEYWORDS:
        if kw in text_lower:
            return ("skip", f"匹配跳过关键词: {kw}")

    # Check keep keywords
    matched_keep = [kw for kw in KEEP_KEYWORDS if kw in text]
    if matched_keep:
        return ("keep", f"匹配保留关键词: {', '.join(matched_keep[:5])}")

    # Check for stock codes (A-share format: 6 digits + .SH/SZ/BJ)
    has_stock_code = bool(re.search(r'\d{6}\.(SH|SZ|BJ)', text))
    if has_stock_code and total_len > 200:
        return ("keep", f"含个股代码 + 正文>200字")

    # Check for numeric indicators (target price, percentage)
    has_number_indicators = bool(
        re.search(r'目标[价位]?\s*[：:]\s*[\d.]+', text) or
        re.search(r'[涨跌][幅停]\s*[：:]\s*[\d.]+%', text) or
        re.search(r'评级[：:]\s*\S+', text)
    )
    if has_number_indicators:
        return ("keep", "含指标数据")

    # Default: skip for knowledge planet (too much noise)
    return ("skip", "未匹配保留条件，视为低价值内容")


def scan_directory(
    directory: Path,
    summary_only: bool = False,
    verbose: bool = False,
):
    """Scan a directory of .md files and classify each one.

    Returns: {
        'keep': [(str(path), reason), ...],
        'skip': [(str(path), reason), ...],
        'total': int,
        'keep_count': int,
        'skip_count': int,
    }
    """
    md_files = sorted(directory.rglob("*.md"))
    result: Dict = {"keep": [], "skip": [], "total": len(md_files)}

    for fpath in md_files:
        # Skip index/README/log files
        if fpath.name in ("index.md", "README.md", "log.md", "hot.md"):
            result["skip"].append((str(fpath.relative_to(directory)), "元文件"))
            continue

        verdict, reason = classify_file(fpath, verbose=verbose)
        rel = str(fpath.relative_to(directory))

        if verdict == "keep":
            result["keep"].append((rel, reason))
        else:
            result["skip"].append((rel, reason))

        if verbose:
            print(f"  [{verdict}] {rel[:80]:80s}  # {reason}")

    result["keep_count"] = len(result["keep"])
    result["skip_count"] = len(result["skip"])
    return result


def write_lists(result: Dict, output_dir: Path, prefix: str = "知识星球"):
    """Write keep/skip lists to files."""
    output_dir.mkdir(parents=True, exist_ok=True)

    keep_path = output_dir / f"筛选_待编译_{prefix}.txt"
    skip_path = output_dir / f"筛选_已跳过_{prefix}.txt"

    with open(keep_path, "w", encoding="utf-8") as f:
        for rel_path, reason in result["keep"]:
            f.write(f"{rel_path}  # {reason}\n")

    with open(skip_path, "w", encoding="utf-8") as f:
        for rel_path, reason in result["skip"]:
            f.write(f"{rel_path}  # {reason}\n")

    return keep_path, skip_path


def main() -> int:
    parser = argparse.ArgumentParser(description="知识星球 NLP 筛选工具")
    parser.add_argument(
        "--dir", type=str, default=str(DEFAULT_ZHSQ_DIR),
        help=f"待扫描目录（默认: {DEFAULT_ZHSQ_DIR}）"
    )
    parser.add_argument(
        "--summary", action="store_true",
        help="仅输出统计，不写文件"
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="逐文件输出分类结果"
    )
    parser.add_argument(
        "--output-dir", type=str,
        default=str(STATE_DIR / "zsxq_filter"),
        help="清单输出目录（默认: state/rainevo_reading/zsxq_filter/）"
    )
    parser.add_argument(
        "--prefix", type=str, default="知识星球",
        help="输出文件前缀名"
    )

    args = parser.parse_args()
    target_dir = Path(args.dir).expanduser().resolve()

    if not target_dir.exists():
        print(f"ERROR: 目录不存在: {target_dir}", file=sys.stderr)
        return 1

    print(f"🔍 扫描目录: {target_dir}")
    print(f"   保留关键词: {len(KEEP_KEYWORDS)} 个")
    print(f"   跳过关键词: {len(SKIP_KEYWORDS)} 个")
    print(f"   最短正文: {MIN_CONTENT_LENGTH} 字")
    print()

    result = scan_directory(target_dir, summary_only=args.summary, verbose=args.verbose)

    print(f"\n📊 统计:")
    print(f"   总文件数:   {result['total']}")
    print(f"   待编译:     {result['keep_count']} ({result['keep_count'] / max(result['total'], 1) * 100:.1f}%)")
    print(f"   已跳过:     {result['skip_count']} ({result['skip_count'] / max(result['total'], 1) * 100:.1f}%)")

    if result["keep"]:
        print(f"\n📋 保留 Top 20:")
        for rel, reason in result["keep"][:20]:
            print(f"  ✅ {rel[:70]:70s} {reason}")
        if result["keep_count"] > 20:
            print(f"  ... 及 {result['keep_count'] - 20} 个文件")

    if result["skip"]:
        print(f"\n⏭️ 跳过 Top 10:")
        for rel, reason in result["skip"][:10]:
            print(f"  ⏭️ {rel[:70]:70s} {reason}")
        if result["skip_count"] > 10:
            print(f"  ... 及 {result['skip_count'] - 10} 个文件")

    if not args.summary:
        output_dir = Path(args.output_dir).expanduser().resolve()
        keep_path, skip_path = write_lists(result, output_dir, prefix=args.prefix)
        print(f"\n📝 清单已写入:")
        print(f"   待编译: {keep_path}")
        print(f"   已跳过: {skip_path}")

        # Also write a YAML-ready summary for cron integration
        summary_path = output_dir / f"筛选_汇总_{args.prefix}.json"
        import json
        summary = {
            "scanned_dir": str(target_dir),
            "total": result["total"],
            "keep_count": result["keep_count"],
            "skip_count": result["skip_count"],
            "keep_pct": round(result["keep_count"] / max(result["total"], 1) * 100, 1),
        }
        with open(summary_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(f"   汇总:   {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
