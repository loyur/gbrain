#!/usr/bin/env python3
"""
wiki_finance_quality_gate.py — Wiki Finance 质量门禁脚本

扫描 skills/rainevo/memory/MacClaw/finance/raw/个股分析/ 下所有 .md 文件，识别低质量文件并输出报告。
低质量判定标准：
  1. 总字数 < 300 且无分析类关键词（研报/深度/分析/策略/框架）
  2. 所有时间线条目均为新闻类（无研报/深度/纪要/调研关键词）

用法:
  python3 skills/rainevo/scripts/wiki_finance_quality_gate.py --dry-run    # 只输出问题清单
  python3 skills/rainevo/scripts/wiki_finance_quality_gate.py --archive    # 将问题文件移动到 raw/archive/
  python3 skills/rainevo/scripts/wiki_finance_quality_gate.py --help       # 查看帮助
"""

import argparse
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

# ── 路径 ──────────────────────────────────────────────────────────────
WORKSPACE = Path(os.environ.get("OPENCLAW_WORKSPACE", Path(__file__).resolve().parents[3]))
RAW_DIR = WORKSPACE / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "raw" / "个股分析"
ARCHIVE_DIR = RAW_DIR.parent / "archive"

# ── 关键词 ─────────────────────────────────────────────────────────────
# 分析类关键词（出现在正文内容中，说明有实质分析）
ANALYSIS_KEYWORDS = {"研报", "深度", "分析", "策略", "框架", "估值", "盈利预测", "投资逻辑", "核心竞争力"}

# 时间线条目中的高质量信号
TIMELINE_QUALITY_KEYWORDS = {"研报", "深度", "纪要", "调研", "策略", "机构评级"}

# 新闻类时间线条目标志（单独出现时归为纯新闻）
TIMELINE_NEWS_KEYWORDS = {"交易异动", "业绩", "公告", "其他", "中性"}

# 最低字数阈值
MIN_CHAR_COUNT = 300


# ── 数据结构 ───────────────────────────────────────────────────────────
@dataclass
class QualityIssue:
    filename: str
    filepath: str
    char_count: int
    timeline_count: int
    has_analysis_keywords: bool
    has_ai_analysis_section: bool
    all_news_only: bool
    issue_types: list = field(default_factory=list)
    recommendation: str = "keep"  # archive / flag / keep


# ── 解析函数 ───────────────────────────────────────────────────────────
def strip_frontmatter(content: str) -> str:
    """移除 YAML frontmatter，返回正文部分。"""
    if content.startswith("---"):
        end = content.find("---", 3)
        if end != -1:
            return content[end + 3:].strip()
    return content.strip()


def count_chars(text: str) -> int:
    """统计有效字符数（去除空白和 markdown 标记符号后）。"""
    # 去除 markdown 语法符号
    clean = re.sub(r'[#*`\[\]|>\-\n\r\t]', '', text)
    # 去除多余空白
    clean = re.sub(r'\s+', '', clean)
    return len(clean)


def extract_timeline_entries(body: str) -> list[str]:
    """提取时间线条目文本。格式: YYYY-MM-DD | [类型] 描述"""
    entries = []
    for match in re.finditer(r'^\d{4}-\d{2}-\d{2}\s*\|(.+)$', body, re.MULTILINE):
        entries.append(match.group(1).strip())
    return entries


def has_analysis_content(body: str) -> bool:
    """检查正文是否包含分析类关键词。"""
    for kw in ANALYSIS_KEYWORDS:
        if kw in body:
            return True
    return False


def has_ai_analysis_section(body: str) -> bool:
    """检查正文是否包含 AI 分析章节。"""
    return re.search(r"(?m)^## AI分析\s*$", body) is not None


def is_all_news_only(timeline_entries: list[str]) -> bool:
    """判断所有时间线条目是否均为新闻类。"""
    if not timeline_entries:
        return False
    for entry in timeline_entries:
        # 如果有任何一条包含高质量关键词，则不是纯新闻
        for kw in TIMELINE_QUALITY_KEYWORDS:
            if kw in entry:
                return False
    # 所有条目都不含高质量关键词
    return True


# ── 质量评估 ───────────────────────────────────────────────────────────
def evaluate_file(filepath: Path) -> Optional[QualityIssue]:
    """
    评估单个文件的质量。
    返回 QualityIssue 如果有问题，返回 None 如果质量合格。
    """
    try:
        content = filepath.read_text(encoding="utf-8")
    except Exception as e:
        print(f"  ⚠ 读取失败 {filepath.name}: {e}", file=sys.stderr)
        return None

    body = strip_frontmatter(content)
    char_count = count_chars(body)
    timeline_entries = extract_timeline_entries(body)
    timeline_count = len(timeline_entries)
    has_analysis = has_analysis_content(body)
    has_ai_analysis = has_ai_analysis_section(body)
    all_news = is_all_news_only(timeline_entries)

    issue_types = []

    # 规则 1: 内容过于单薄
    if char_count < MIN_CHAR_COUNT and not has_analysis:
        issue_types.append("thin_content")

    # 规则 2: 纯新闻无深度
    if timeline_count > 0 and all_news and not has_ai_analysis:
        issue_types.append("news_only")

    if not issue_types:
        return None

    # 确定建议操作
    if "thin_content" in issue_types and char_count < 100:
        recommendation = "archive"
    elif "thin_content" in issue_types and "news_only" in issue_types:
        recommendation = "archive"
    elif "news_only" in issue_types:
        recommendation = "flag"
    else:
        recommendation = "flag"

    return QualityIssue(
        filename=filepath.name,
        filepath=str(filepath.relative_to(WORKSPACE)),
        char_count=char_count,
        timeline_count=timeline_count,
        has_analysis_keywords=has_analysis,
        has_ai_analysis_section=has_ai_analysis,
        all_news_only=all_news,
        issue_types=issue_types,
        recommendation=recommendation,
    )


# ── 归档操作 ───────────────────────────────────────────────────────────
def archive_file(filepath: Path) -> bool:
    """将文件移动到 archive 目录。"""
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    dest = ARCHIVE_DIR / filepath.name
    # 处理同名文件
    if dest.exists():
        stem = filepath.stem
        suffix = filepath.suffix
        counter = 1
        while dest.exists():
            dest = ARCHIVE_DIR / f"{stem}_{counter}{suffix}"
            counter += 1
    shutil.move(str(filepath), str(dest))
    return True


# ── 主逻辑 ─────────────────────────────────────────────────────────────
def scan_and_report(dry_run: bool = True, do_archive: bool = False, quiet: bool = False) -> list[QualityIssue]:
    """扫描所有文件，返回问题列表。"""
    log = lambda *a, **kw: print(*a, **kw) if not quiet else None
    if not RAW_DIR.exists():
        print(f"❌ 目录不存在: {RAW_DIR}", file=sys.stderr)
        sys.exit(1)

    md_files = sorted(RAW_DIR.glob("*.md"))
    if not md_files:
        log(f"ℹ️  目录为空: {RAW_DIR}")
        return []

    log(f"📂 扫描目录: {RAW_DIR}")
    log(f"📄 文件总数: {len(md_files)}")
    log()

    issues = []
    archived_count = 0

    for f in md_files:
        issue = evaluate_file(f)
        if issue:
            issues.append(issue)
            if do_archive and issue.recommendation == "archive":
                if not dry_run:
                    success = archive_file(f)
                    if success:
                        archived_count += 1
                        print(f"  📦 已归档: {issue.filename}")
                else:
                    print(f"  📦 [dry-run] 将归档: {issue.filename} ({', '.join(issue.issue_types)})")

    return issues


def print_report(issues: list[QualityIssue], output_json: bool = False):
    """输出报告。"""
    if output_json:
        print(json.dumps([asdict(i) for i in issues], ensure_ascii=False, indent=2))
        return

    if not issues:
        print("✅ 所有文件质量合格，无需处理。")
        return

    # 按推荐操作分组
    archive_items = [i for i in issues if i.recommendation == "archive"]
    flag_items = [i for i in issues if i.recommendation == "flag"]

    print("=" * 80)
    print(f"📊 质量门禁报告  |  问题文件: {len(issues)} / 建议归档: {len(archive_items)} / 建议标记: {len(flag_items)}")
    print("=" * 80)

    if archive_items:
        print(f"\n🗑️  建议归档 ({len(archive_items)} 个):")
        print("-" * 80)
        print(f"{'文件名':<45} {'字数':>6} {'时间线':>6} {'问题类型':<30}")
        print("-" * 80)
        for item in archive_items:
            print(f"{item.filename:<45} {item.char_count:>6} {item.timeline_count:>6} {', '.join(item.issue_types):<30}")

    if flag_items:
        print(f"\n⚠️  建议标记 ({len(flag_items)} 个):")
        print("-" * 80)
        print(f"{'文件名':<45} {'字数':>6} {'时间线':>6} {'问题类型':<30}")
        print("-" * 80)
        for item in flag_items:
            print(f"{item.filename:<45} {item.char_count:>6} {item.timeline_count:>6} {', '.join(item.issue_types):<30}")

    print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Wiki Finance 质量门禁：扫描个股分析文件，识别低质量内容。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s --dry-run          只输出问题清单，不操作
  %(prog)s --archive          将问题文件移动到 raw/archive/
  %(prog)s --dry-run --json   以 JSON 格式输出问题清单
        """,
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="只输出问题清单，不执行任何操作")
    group.add_argument("--archive", action="store_true", help="将低质量文件（recommendation=archive）移动到 raw/archive/")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出报告")

    args = parser.parse_args(argv)

    issues = scan_and_report(dry_run=True, do_archive=False, quiet=args.json)

    if args.archive:
        # 先输出报告
        print_report(issues, output_json=args.json)
        # 执行归档
        archive_items = [i for i in issues if i.recommendation == "archive"]
        if archive_items:
            if not args.json:
                print(f"\n📦 开始归档 {len(archive_items)} 个文件...")
            archived = 0
            for item in archive_items:
                filepath = WORKSPACE / item.filepath
                if filepath.exists():
                    success = archive_file(filepath)
                    if success:
                        archived += 1
                        if not args.json:
                            print(f"  ✅ {item.filename}")
            if not args.json:
                print(f"\n归档完成: {archived}/{len(archive_items)}")
        elif not args.json:
            print("\n无需归档的文件。")
    else:
        print_report(issues, output_json=args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
