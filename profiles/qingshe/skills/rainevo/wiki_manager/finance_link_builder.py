#!/usr/bin/env python3
"""
wiki_finance_link_builder.py — 板块-个股链接构建脚本

扫描 skills/rainevo/memory/MacClaw/finance/raw/ 下所有目录，识别板块页面和个股页面的关联关系，
更新 frontmatter 添加双向链接。

用法:
  python3 skills/rainevo/scripts/wiki_finance_link_builder.py --dry-run    # 只输出映射关系，不修改文件
  python3 skills/rainevo/scripts/wiki_finance_link_builder.py --apply      # 实际写入 frontmatter
  python3 skills/rainevo/scripts/wiki_finance_link_builder.py --help       # 查看帮助
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ── 路径 ──────────────────────────────────────────────────────────────
WORKSPACE = Path(os.environ.get("OPENCLAW_WORKSPACE", Path(__file__).resolve().parents[3]))
RAW_DIR = WORKSPACE / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "raw"
STOCKS_DIR = RAW_DIR / "个股分析"

# ── 板块-关键词映射（硬编码初步）─────────────────────────────────────────
SECTOR_KEYWORDS: dict[str, list[str]] = {
    "AI板块": ["AI算力", "人工智能", "大模型", "AI芯片", "光模块", "CPO", "算力", "数据中心", "智能计算"],
    "半导体板块": ["半导体", "芯片", "集成电路", "晶圆", "封测", "EDA", "IP核", "硅片", "光刻", "刻蚀"],
    "新能源板块": ["新能源", "光伏", "锂电", "储能", "电池", "风电", "太阳能", "正极", "负极", "电解液", "隔膜"],
    "消费医药": ["消费", "医药", "医疗", "食品饮料", "白酒", "生物", "疫苗", "创新药", "中药", "乳制品", "百货", "零售"],
    "材料": ["材料", "化工", "有色", "稀土", "铜", "铝", "钢铁", "钛", "碳纤维", "复合材料"],
}

# 板块目录 → sector page 文件名（优先匹配的文件）
SECTOR_PAGE_FILES: dict[str, list[str]] = {
    "AI板块": ["sectors-ai-compute.md", "sectors-ai_compute.md"],
    "半导体板块": ["sectors-semiconductor.md"],
    "新能源板块": ["sectors-new-energy.md", "sectors-new_energy.md", "BK0574.md"],
    "消费医药": ["sectors-biotech.md", "BK0477.md"],
    "材料": ["BK0512.md", "BK0538.md"],
}

# 行业 tag → 板块映射（从个股 frontmatter 的 tags 字段反推）
TAG_TO_SECTOR: dict[str, str] = {
    "半导体": "半导体板块",
    "芯片": "半导体板块",
    "集成电路": "半导体板块",
    "封测": "半导体板块",
    "光伏": "新能源板块",
    "锂电": "新能源板块",
    "储能": "新能源板块",
    "电池": "新能源板块",
    "新能源": "新能源板块",
    "风电": "新能源板块",
    "医药": "消费医药",
    "医疗": "消费医药",
    "生物": "消费医药",
    "食品饮料": "消费医药",
    "白酒": "消费医药",
    "乳制品": "消费医药",
    "百货": "消费医药",
    "零售": "消费医药",
    "化工": "材料",
    "有色": "材料",
    "钢铁": "材料",
    "稀土": "材料",
    "软件服务": "AI板块",
    "人工智能": "AI板块",
    "通信设备": "AI板块",
    "环境保护": "材料",
    "全国地产": None,  # 无对应板块
    "房地产开发": None,
}


# ── 数据结构 ───────────────────────────────────────────────────────────
@dataclass
class StockFile:
    filename: str
    filepath: str
    code: str
    name: str
    tags: list[str]
    content_text: str  # frontmatter 之后的正文（用于关键词匹配）
    matched_sectors: list[str] = field(default_factory=list)


@dataclass
class SectorPage:
    dirname: str
    filename: str
    filepath: str
    title: str
    existing_related_stocks: list[str] = field(default_factory=list)
    matched_stocks: list[str] = field(default_factory=list)


@dataclass
class LinkReport:
    stock_to_sector: dict[str, list[str]] = field(default_factory=dict)  # stock_file → [sectors]
    sector_to_stock: dict[str, list[str]] = field(default_factory=dict)  # sector_file → [stocks]
    unmatched_stocks: list[str] = field(default_factory=list)
    details: list[dict] = field(default_factory=list)


# ── 解析函数 ───────────────────────────────────────────────────────────
def parse_frontmatter(content: str) -> tuple[dict, str]:
    """解析 YAML frontmatter，返回 (metadata_dict, body_text)。"""
    metadata = {}
    body = content
    if content.startswith("---"):
        end = content.find("---", 3)
        if end != -1:
            fm_text = content[3:end].strip()
            body = content[end + 3:].strip()
            # 简易 YAML 解析（不依赖 pyyaml）
            for line in fm_text.split("\n"):
                line = line.strip()
                if ":" in line and not line.startswith("-"):
                    key, _, val = line.partition(":")
                    key = key.strip()
                    val = val.strip()
                    if val.startswith("[") and val.endswith("]"):
                        # 解析列表 [a, b, c]
                        items = [x.strip().strip("'\"") for x in val[1:-1].split(",") if x.strip()]
                        metadata[key] = items
                    else:
                        metadata[key] = val.strip("'\"")
                elif line.startswith("- ") and metadata:
                    # 连续列表项追加到最后一个 key
                    last_key = list(metadata.keys())[-1]
                    if isinstance(metadata[last_key], list):
                        metadata[last_key].append(line[2:].strip().strip("'\""))
    return metadata, body


def extract_stock_code_from_filename(filename: str) -> tuple[str, str]:
    """从文件名提取股票代码和名称。格式: 000001.SZ-平安银行.md"""
    stem = Path(filename).stem
    match = re.match(r'^([\d]{6}\.[A-Z]{2})-(.+)$', stem)
    if match:
        return match.group(1), match.group(2)
    return "", stem


def match_sectors_by_tags(tags: list[str]) -> list[str]:
    """根据 tags 匹配板块。"""
    sectors = set()
    for tag in tags:
        if tag in TAG_TO_SECTOR:
            sector = TAG_TO_SECTOR[tag]
            if sector:
                sectors.add(sector)
    return sorted(sectors)


def score_sectors_by_content(body: str) -> dict[str, dict[str, int]]:
    """统计正文内容中各板块关键词的命中详情。"""
    scores = {}
    for sector_name, keywords in SECTOR_KEYWORDS.items():
        distinct_hits = 0
        total_hits = 0
        for kw in keywords:
            hit_count = body.count(kw)
            if hit_count:
                distinct_hits += 1
                total_hits += hit_count
        if distinct_hits or total_hits:
            scores[sector_name] = {
                "distinct_keywords": distinct_hits,
                "total_hits": total_hits,
            }
    return scores


def match_sectors_by_content(body: str, filename: str = "") -> list[str]:
    """根据正文内容关键词匹配板块；需同时满足不同关键词数与总次数阈值。"""
    scores = score_sectors_by_content(body)
    matched = [
        sector_name
        for sector_name, score in scores.items()
        if score["distinct_keywords"] >= 3 and score["total_hits"] >= 5
    ]
    return sorted(
        matched,
        key=lambda name: (
            scores[name]["total_hits"],
            scores[name]["distinct_keywords"],
            name,
        ),
        reverse=True,
    )


def content_score_key(sector_name: str, content_scores: dict[str, dict[str, int]]) -> tuple[int, int, str]:
    """正文评分排序键：总命中次数优先，其次不同关键词数。"""
    score = content_scores.get(sector_name, {})
    return (
        score.get("total_hits", 0),
        score.get("distinct_keywords", 0),
        sector_name,
    )


def select_final_sectors(tag_sectors: list[str], content_scores: dict[str, dict[str, int]]) -> list[str]:
    """按 tags 优先、内容补充的规则选出最终板块，最多 2 个。"""
    accepted_content = [
        sector_name
        for sector_name, score in content_scores.items()
        if score["distinct_keywords"] >= 3 and score["total_hits"] >= 5
    ]
    accepted_content = sorted(
        accepted_content,
        key=lambda name: content_score_key(name, content_scores),
        reverse=True,
    )

    if tag_sectors:
        final = sorted(
            tag_sectors,
            key=lambda name: content_score_key(name, content_scores),
            reverse=True,
        )[:2]
        for sector_name in accepted_content:
            if len(final) >= 2:
                break
            if sector_name not in final:
                final.append(sector_name)
        return final

    return accepted_content[:2]


def get_sector_page_files(sector_dirname: str) -> list[Path]:
    """获取板块目录下的 sector page 文件。"""
    sector_dir = RAW_DIR / sector_dirname
    if not sector_dir.exists():
        return []
    candidates = SECTOR_PAGE_FILES.get(sector_dirname, [])
    result = []
    for fname in candidates:
        fpath = sector_dir / fname
        if fpath.exists():
            result.append(fpath)
    # 如果没有预定义文件，查找所有 .md 文件
    if not result:
        result = sorted(sector_dir.glob("*.md"))
    return result


# ── Frontmatter 更新 ──────────────────────────────────────────────────
def update_frontmatter_field(content: str, field_name: str, field_value: list[str]) -> str:
    """
    在 frontmatter 中添加或更新一个列表字段。
    如果字段已存在，合并去重；如果不存在，在 frontmatter 末尾添加。
    """
    if not content.startswith("---"):
        # 没有 frontmatter，创建一个
        lines = [f"---"]
        lines.append(f"{field_name}: [{', '.join(field_value)}]")
        lines.append("---")
        lines.append(content)
        return "\n".join(lines)

    end = content.find("---", 3)
    if end == -1:
        return content

    fm_block = content[3:end].strip()
    body = content[end + 3:]

    # 检查字段是否已存在
    field_pattern = re.compile(rf'^{re.escape(field_name)}:\s*\[([^\]]*)\]\s*$', re.MULTILINE)
    match = field_pattern.search(fm_block)

    if match:
        # 字段已存在，合并
        existing_str = match.group(1)
        existing_items = [x.strip().strip("'\"") for x in existing_str.split(",") if x.strip()]
        merged = sorted(set(existing_items + field_value))
        new_line = f"{field_name}: [{', '.join(merged)}]"
        fm_block = field_pattern.sub(new_line, fm_block)
    else:
        # 字段不存在，追加到末尾
        fm_block = fm_block.rstrip() + f"\n{field_name}: [{', '.join(field_value)}]"

    return f"---\n{fm_block}\n---" + body


def remove_frontmatter_field(content: str, field_name: str) -> str:
    """从 frontmatter 中移除一个字段（用于清理）。"""
    if not content.startswith("---"):
        return content
    end = content.find("---", 3)
    if end == -1:
        return content

    fm_block = content[3:end].strip()
    body = content[end + 3:]

    # 移除整行
    pattern = re.compile(rf'^{re.escape(field_name)}:\s*\[.*?\]\s*$', re.MULTILINE)
    fm_block = pattern.sub("", fm_block).strip()

    return f"---\n{fm_block}\n---" + body


# ── 扫描逻辑 ──────────────────────────────────────────────────────────
def scan_stocks() -> list[StockFile]:
    """扫描个股分析目录下的所有 .md 文件。"""
    stocks = []
    if not STOCKS_DIR.exists():
        return stocks

    for fpath in sorted(STOCKS_DIR.glob("*.md")):
        try:
            content = fpath.read_text(encoding="utf-8")
        except Exception:
            continue

        metadata, body = parse_frontmatter(content)
        code, name = extract_stock_code_from_filename(fpath.name)
        tags = metadata.get("tags", [])
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",")]

        stocks.append(StockFile(
            filename=fpath.name,
            filepath=str(fpath),
            code=code,
            name=name,
            tags=tags,
            content_text=body,
        ))

    return stocks


def scan_sectors() -> list[SectorPage]:
    """扫描板块目录下的 sector page 文件。"""
    sectors = []
    sector_dirs = ["AI板块", "半导体板块", "新能源板块", "消费医药", "材料"]

    for dirname in sector_dirs:
        sector_dir = RAW_DIR / dirname
        if not sector_dir.exists():
            continue

        page_files = get_sector_page_files(dirname)
        for fpath in page_files:
            try:
                content = fpath.read_text(encoding="utf-8")
            except Exception:
                continue

            metadata, _ = parse_frontmatter(content)
            existing_stocks = metadata.get("related_stocks", [])
            if isinstance(existing_stocks, str):
                existing_stocks = [s.strip() for s in existing_stocks.split(",")]

            sectors.append(SectorPage(
                dirname=dirname,
                filename=fpath.name,
                filepath=str(fpath),
                title=metadata.get("title", fpath.stem),
                existing_related_stocks=existing_stocks,
            ))

    return sectors


# ── 匹配逻辑 ──────────────────────────────────────────────────────────
def build_links(stocks: list[StockFile], sectors: list[SectorPage]) -> LinkReport:
    """构建板块-个股双向链接。"""
    report = LinkReport()

    # 建立 sector dirname → SectorPage 的映射
    sector_by_dirname: dict[str, list[SectorPage]] = {}
    for s in sectors:
        sector_by_dirname.setdefault(s.dirname, []).append(s)

    for stock in stocks:
        # 优先用 tags 匹配，内容关键词仅在满足阈值后作为补充；最终最多保留 2 个板块。
        tag_sectors = match_sectors_by_tags(stock.tags)
        content_scores = score_sectors_by_content(stock.content_text)
        content_sectors = match_sectors_by_content(stock.content_text, stock.filename)
        matched = select_final_sectors(tag_sectors, content_scores)

        detail = {
            "stock": stock.filename,
            "code": stock.code,
            "name": stock.name,
            "tags": stock.tags,
            "tag_match_count": len(tag_sectors),
            "matched_by_tags": tag_sectors,
            "content_scores": content_scores,
            "matched_by_content": content_sectors,
            "final_sectors": matched,
        }
        report.details.append(detail)

        if not matched:
            report.unmatched_stocks.append(stock.filename)
            continue

        stock.matched_sectors = matched

        # 记录 stock → sectors
        report.stock_to_sector[stock.filename] = matched

        # 记录 sector → stocks
        for sector_name in matched:
            if sector_name in sector_by_dirname:
                for sp in sector_by_dirname[sector_name]:
                    stock_label = f"{stock.code}-{stock.name}" if stock.code else stock.name
                    sp.matched_stocks.append(stock_label)
                    report.sector_to_stock.setdefault(sp.filename, []).append(stock_label)

    return report


# ── 写入逻辑 ──────────────────────────────────────────────────────────
def apply_links(stocks: list[StockFile], sectors: list[SectorPage], dry_run: bool = True) -> dict:
    """实际写入 frontmatter 字段。返回操作统计。"""
    stats = {"stocks_updated": 0, "sectors_updated": 0, "errors": 0}

    # 更新个股文件：添加 sectors 字段
    for stock in stocks:
        if not stock.matched_sectors:
            continue
        try:
            content = Path(stock.filepath).read_text(encoding="utf-8")
            updated = update_frontmatter_field(content, "sectors", stock.matched_sectors)
            if not dry_run:
                Path(stock.filepath).write_text(updated, encoding="utf-8")
            stats["stocks_updated"] += 1
        except Exception as e:
            print(f"  ❌ 更新失败 {stock.filename}: {e}", file=sys.stderr)
            stats["errors"] += 1

    # 更新板块文件：添加 related_stocks 字段
    for sector in sectors:
        if not sector.matched_stocks:
            continue
        all_stocks = sorted(set(sector.existing_related_stocks + sector.matched_stocks))
        try:
            content = Path(sector.filepath).read_text(encoding="utf-8")
            updated = update_frontmatter_field(content, "related_stocks", all_stocks)
            if not dry_run:
                Path(sector.filepath).write_text(updated, encoding="utf-8")
            stats["sectors_updated"] += 1
        except Exception as e:
            print(f"  ❌ 更新失败 {sector.filename}: {e}", file=sys.stderr)
            stats["errors"] += 1

    return stats


# ── 报告输出 ──────────────────────────────────────────────────────────
def print_link_report(report: LinkReport, sectors: list[SectorPage], output_json: bool = False):
    """输出链接映射报告。"""
    if output_json:
        data = {
            "stock_to_sector": report.stock_to_sector,
            "sector_to_stock": report.sector_to_stock,
            "unmatched_stocks": report.unmatched_stocks,
            "details": report.details,
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    print("=" * 80)
    print("📊 板块-个股链接映射报告")
    print("=" * 80)

    # 板块维度
    print(f"\n📁 板块 → 关联个股:")
    print("-" * 80)
    for sector in sectors:
        if sector.matched_stocks:
            print(f"\n  {sector.dirname}/{sector.filename} ({len(sector.matched_stocks)} 只)")
            # 每行显示 5 个
            for i in range(0, len(sector.matched_stocks), 5):
                batch = sector.matched_stocks[i:i+5]
                print(f"    {'  |  '.join(batch)}")

    # 未匹配个股
    if report.unmatched_stocks:
        print(f"\n⚠️  未匹配板块的个股 ({len(report.unmatched_stocks)} 个):")
        print("-" * 80)
        for i in range(0, min(len(report.unmatched_stocks), 30), 5):
            batch = report.unmatched_stocks[i:i+5]
            print(f"  {'  |  '.join(batch)}")
        if len(report.unmatched_stocks) > 30:
            print(f"  ... 等共 {len(report.unmatched_stocks)} 个")

    # 匹配详情日志
    print(f"\n🔎 个股匹配详情:")
    print("-" * 80)
    for detail in report.details:
        scores = detail["content_scores"]
        score_text = ", ".join(
            f"{sector}:关键词{score['distinct_keywords']}/总{score['total_hits']}"
            for sector, score in sorted(
                scores.items(),
                key=lambda item: (item[1]["total_hits"], item[1]["distinct_keywords"], item[0]),
                reverse=True,
            )
        ) or "无"
        print(
            f"  {detail['stock']} | tags={detail['tag_match_count']} "
            f"{detail['matched_by_tags']} | content=({score_text}) "
            f"| final={detail['final_sectors']}"
        )

    # 统计
    print(f"\n📈 统计:")
    print(f"  个股文件总数: {len(report.stock_to_sector) + len(report.unmatched_stocks)}")
    print(f"  已匹配: {len(report.stock_to_sector)}")
    print(f"  未匹配: {len(report.unmatched_stocks)}")
    sector_total = sum(len(sp.matched_stocks) for sp in sectors)
    print(f"  板块关联记录: {sector_total}")
    print()


# ── 主逻辑 ─────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="板块-个股链接构建：建立板块页面与个股页面的双向关联。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s --dry-run          只输出映射关系，不修改文件
  %(prog)s --apply            实际写入 frontmatter
  %(prog)s --dry-run --json   以 JSON 格式输出映射关系
        """,
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="只输出映射关系，不修改文件")
    group.add_argument("--apply", action="store_true", help="实际写入 frontmatter（sectors / related_stocks 字段）")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出")

    args = parser.parse_args(argv)
    quiet = args.json
    log = lambda *a, **kw: print(*a, **kw) if not quiet else None

    # 1. 扫描
    log("📂 扫描个股文件...")
    stocks = scan_stocks()
    log(f"  找到 {len(stocks)} 个个股文件")

    log("📂 扫描板块文件...")
    sectors = scan_sectors()
    log(f"  找到 {len(sectors)} 个板块页面")

    # 2. 匹配
    log("\n🔗 构建链接关系...")
    report = build_links(stocks, sectors)
    matched_count = len(report.stock_to_sector)
    log(f"  匹配成功: {matched_count} / {len(stocks)}")

    # 3. 输出报告
    print_link_report(report, sectors, output_json=args.json)

    # 4. 写入
    if args.apply:
        log("✏️  写入 frontmatter...")
        stats = apply_links(stocks, sectors, dry_run=False)
        if not quiet:
            print(f"\n✅ 完成:")
            print(f"  个股文件更新: {stats['stocks_updated']}")
            print(f"  板块文件更新: {stats['sectors_updated']}")
            print(f"  错误: {stats['errors']}")
    elif not quiet:
        # dry-run 模式也展示写入预览
        print("📝 [dry-run] 写入预览:")
        preview_stocks = [(s.filename, s.matched_sectors) for s in stocks if s.matched_sectors]
        for fname, sects in preview_stocks[:10]:
            print(f"  {fname} → sectors: [{', '.join(sects)}]")
        if len(preview_stocks) > 10:
            print(f"  ... 共 {len(preview_stocks)} 个文件将被更新")
        preview_sectors = [(s.filename, s.matched_stocks) for s in sectors if s.matched_stocks]
        for fname, stks in preview_sectors:
            print(f"  {fname} → related_stocks: [{', '.join(stks[:5])}{'...' if len(stks) > 5 else ''}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
