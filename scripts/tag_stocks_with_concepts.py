#!/usr/bin/env python3
"""
批量给 finance compiled 个股 wiki 打概念题材 tags + 反向链接。

数据流：
  1. tushare ths_member(con_code=<股票>) 反查个股所属概念
  2. 过滤宽基/风格指数，只留真题材
  3. tags 写入全部概念；cross_references.same_theme 写入能链到 wiki 页的概念 stem
  4. tushare 结果缓存到本地 JSON，支持断点续跑

用法：
  # 小批验证（dry-run，不写文件）
  python scripts/tag_stocks_with_concepts.py --dry-run --max 20

  # 单只测试
  python scripts/tag_stocks_with_concepts.py --single 600309.SH

  # 全量（后台运行）
  nohup python scripts/tag_stocks_with_concepts.py --max 0 > /tmp/tag_stocks.log 2>&1 &

  # 断点续跑
  python scripts/tag_stocks_with_concepts.py --resume

  # 强制刷新 tushare 缓存
  python scripts/tag_stocks_with_concepts.py --refresh --single 600309.SH
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ── 路径设置 ────────────────────────────────────────────────────────────
HERMES_ROOT = Path("/Users/loyuruan/.hermes")
COMPILED_DIR = HERMES_ROOT / "skills/rainevo/memory/MacClaw/finance/compiled"
STOCK_DIR = COMPILED_DIR / "个股分析"
CACHE_FILE = HERMES_ROOT / "state/stock_concepts_cache.json"
PROGRESS_FILE = HERMES_ROOT / "state/tag_stocks_progress.json"

# 让 skills.* 可 import
for _p in (str(HERMES_ROOT),):
    if _p not in sys.path:
        sys.path.insert(0, _p)


# ════════════════════════════════════════════════════════════════════════
# 1. 宽基/风格过滤词表（从 industry_concept.py 复制，避免循环依赖）
# ════════════════════════════════════════════════════════════════════════

_BROAD_INDEX_KEYWORDS: tuple[str, ...] = (
    "全A", "主板", "科创板", "创业板", "沪股通", "深股通", "陆股通", "港股通",
    "大盘", "小盘", "中盘", "等权", "加权", "除金融", "除科创", "沪深", "沪京深",
    "茅指数", "宁组合", "金仓", "低动量", "高动量", "高盈利", "均衡", "全收益",
    "高股息", "低估值", "高估值", "低市盈率", "高市盈率", "低市净率", "高市净率",
    "红利", "风格", "市值", "低价股", "高价股", "破净股",
    "上证指数", "深证成指", "沪深300", "中证500", "中证1000",
    "QFII", "社保", "机构重仓", "证金持股", "融资融券", "漂亮100", "出海50",
    "同花顺", "样本股", "成份股", "行业龙头",
    "减持新规", "ST板块", "转板",
    "(A股)",
)


def _is_broad_index(name: str) -> bool:
    """判断概念名是否为宽基/风格/全市场指数。"""
    return any(kw in name for kw in _BROAD_INDEX_KEYWORDS)


# ════════════════════════════════════════════════════════════════════════
# 2. 概念→wiki 映射表（三层匹配）
# ════════════════════════════════════════════════════════════════════════

# 第一层：手工别名表（覆盖 tushare 概念名 ≠ wiki 文件名的缺口）
# value 为 None 表示该概念无 wiki 页，不链（但仍作为 tag）
_CONCEPT_TO_WIKI_ALIAS: dict[str, str | None] = {
    # 化工细分 → 化工
    "聚氨酯": "化工",
    "煤化工概念": "化工",
    "煤化工": "化工",
    "丙烯酸": "化工",
    "可降解塑料": "化工",
    "环氧丙烷": "化工",
    "化学制品": "化工",
    "钛白粉": "化工",
    "维生素": "化工",
    "氟化工": "化工",
    "磷化工": "化工",
    # 新能源细分
    "锂电池概念": "锂电",
    "固态电池": "锂电",
    "钠电池": "锂电",
    "储能": "储能",
    "POE胶膜": "光伏",
    "钙钛矿": "光伏",
    "HJT电池": "光伏",
    "TOPCON电池": "光伏",
    "光伏概念": "光伏",
    "光伏设备": "光伏",
    # 半导体/AI
    "AIGC概念": "AI产业",
    "AI概念": "AI产业",
    "算力": "AI产业",
    "液冷": "液冷",
    "PCB": "PCB",
    "覆铜板": "覆铜板",
    "光模块": "光模块",
    "光通信": "光通信",
    "数据中心": "数据中心",
    "服务器": "服务器",
    "存储芯片": "存储芯片",
    "铜缆高速连接": "铜缆高速连接",
    "先进封装": "先进封装I",
    "边缘推理": "边缘推理",
    # 机器人
    "人形机器人": "机器人",
    "机器人": "机器人",
    "机器人零部件": "机器人零部件",
    "具身智能": "具身智能",
    # 金融
    "银行": "银行",
    "证券": "证券",
    "券商": "券商",
    "保险": "保险",
    "期货": "期货",
    "信托": "信托",
    "基金": "基金",
    "债券": "债券",
    "房地产": "房地产",
    "地产": "房地产",
    "REITs": "房地产",
    # 周期
    "有色金属": "有色",
    "黄金": "有色黄金",
    "钢铁": "钢铁",
    "军工": "军工",
    "船舶": "船舶",
    "航空航天": "航空航天",
    "商业航天": "商业航天",
    # 消费医药
    "白酒": "白酒",
    "医药": "医药",
    "医药生物": "医药",
    "创新药": "创新药",
    "零售": "零售",
    "消费": "消费",
    "食品饮料": "消费",
    # 高端制造
    "汽车": "汽车",
    "新能源汽车": "汽车",
    "芯片": "半导体",
    "第三代半导体": "半导体",
    # 无 wiki 页的常见概念（显式标记不链）
    "碳纤维": None,
    "低空经济": None,
    "绿色电力": None,
    "国企改革": None,
    "物联网": None,
    "智慧城市": None,
    "网络安全": None,
    "区块链": None,
    "元宇宙": None,
    "Web3.0": None,
    "边缘计算": None,
    "工业互联网": None,
    "数字货币": None,
    "智能家居": None,
    "智能穿戴": None,
    "养老产业": None,
    "宠物经济": None,
    "直播带货": None,
    "免税": None,
}

# 行业/概念 wiki 目录（排除 个股分析/每日信息汇总/每日简报/散户情绪/交易规则）
_WIKI_DIRS: tuple[str, ...] = (
    "行业基本面研究", "消费医药", "AI算力", "新能源", "周期行业",
    "金融地产", "高端制造", "宏观研究", "政策", "方法论",
)


def build_wiki_index(compiled_dir: Path) -> dict[str, Path]:
    """扫描所有行业/概念目录的 .md，建 {stem: path} 索引。

    多义同名（如 3 个 半导体.md）取 type:concept 优先，否则取第一个。
    """
    from skills.rainevo.wiki_manager._shared import load_markdown

    index: dict[str, Path] = {}
    # 先扫非 concept 页
    for dir_name in _WIKI_DIRS:
        parent = compiled_dir / dir_name
        if not parent.exists():
            continue
        for p in sorted(parent.rglob("*.md")):
            if p.name in ("index.md", "log.md", "hot.md") or p.stem == "市场沉淀":
                continue
            stem = p.stem
            # concept 页优先，放最后覆盖
            try:
                fm, _ = load_markdown(p)
            except Exception:
                fm = {}
            if str(fm.get("type", "")) == "concept" or fm.get("concept"):
                index[stem] = p  # concept 页直接覆盖
            elif stem not in index:
                index[stem] = p
    return index


def build_concept_field_index(compiled_dir: Path) -> dict[str, Path]:
    """扫描 frontmatter 含 concept: 字段的页面，建 {concept_value: path}。

    这是最可靠的映射（18 个真题材页），优先级最高。
    """
    from skills.rainevo.wiki_manager._shared import load_markdown

    index: dict[str, Path] = {}
    for dir_name in _WIKI_DIRS:
        parent = compiled_dir / dir_name
        if not parent.exists():
            continue
        for p in sorted(parent.rglob("*.md")):
            try:
                fm, _ = load_markdown(p)
            except Exception:
                continue
            concept_val = fm.get("concept")
            if concept_val and isinstance(concept_val, str):
                concept_clean = concept_val.strip()
                if concept_clean and concept_clean not in index:
                    index[concept_clean] = p
    return index


def resolve_concept_to_wiki(
    concept: str,
    wiki_index: dict[str, Path],
    concept_field_index: dict[str, Path],
) -> str | None:
    """三层匹配概念→wiki 页 stem。

    优先级：
      1. 手工别名表 _CONCEPT_TO_WIKI_ALIAS（显式 None = 不链）
      2. concept: 字段白名单（真题材页）
      3. stem 精确匹配 wiki 文件名

    返回 wiki 页 stem 或 None（无 wiki 页/不链）。
    """
    # Layer 1: 手工别名表（显式决策，最高优先级）
    if concept in _CONCEPT_TO_WIKI_ALIAS:
        target = _CONCEPT_TO_WIKI_ALIAS[concept]
        if target is None:
            return None  # 显式标记不链
        # 验证目标 wiki 页存在
        if target in wiki_index or target in concept_field_index:
            return target
        return None  # 别名指向的 wiki 页不存在

    # Layer 2: concept: 字段白名单
    if concept in concept_field_index:
        return concept_field_index[concept].stem

    # Layer 3: stem 精确匹配
    if concept in wiki_index:
        return concept

    # 无匹配
    return None


# ════════════════════════════════════════════════════════════════════════
# 3. tushare 概念缓存层
# ════════════════════════════════════════════════════════════════════════


def _load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_cache(cache: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CACHE_FILE)


# 进程内 ths_index 缓存（启动时加载一次）
_ths_name_map: dict[str, str] | None = None


def _load_ths_name_map() -> dict[str, str]:
    """加载 ths_index 板块代码→名称翻译表（进程内缓存）。"""
    global _ths_name_map
    if _ths_name_map is not None:
        return _ths_name_map
    try:
        from skills.SupremeFormless.core.settings import ensure_project_paths
        ensure_project_paths()
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
        all_boards = call_tushare("ths_index")
        if all_boards:
            _ths_name_map = {b["ts_code"]: b.get("name", "") for b in all_boards}
            print(f"  [ths_index] 加载 {len(_ths_name_map)} 个板块名称", flush=True)
            return _ths_name_map
    except Exception as e:
        print(f"  [ths_index] 加载失败: {e}", flush=True)
    _ths_name_map = {}
    return _ths_name_map


def fetch_stock_concepts(code: str, refresh: bool = False) -> list[str]:
    """带本地缓存的 tushare 概念反查。

    返回过滤宽基后的题材概念名列表。
    """
    cache = _load_cache()

    # 查缓存
    if not refresh and code in cache:
        return cache[code].get("concepts", [])

    # 拉取
    try:
        from skills.SupremeFormless.core.settings import ensure_project_paths
        ensure_project_paths()
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
    except Exception as e:
        print(f"  [{code}] tushare import 失败: {e}", flush=True)
        return []

    name_map = _load_ths_name_map()

    try:
        boards = call_tushare("ths_member", con_code=code)
    except Exception as e:
        print(f"  [{code}] ths_member 失败: {e}", flush=True)
        return []

    if not boards:
        # 空结果也缓存（避免重复调）
        cache[code] = {"concepts": [], "fetched_at": datetime.now(timezone.utc).isoformat()}
        _save_cache(cache)
        return []

    # 翻译 + 过滤宽基
    themes: list[str] = []
    seen: set = set()
    for b in boards:
        bcode = b.get("ts_code", "")
        name = name_map.get(bcode, "")
        if not name or _is_broad_index(name):
            continue
        if name not in seen:
            seen.add(name)
            themes.append(name)

    # 写缓存
    cache[code] = {"concepts": themes, "fetched_at": datetime.now(timezone.utc).isoformat()}
    _save_cache(cache)

    # 限流
    time.sleep(0.5)
    return themes


# ════════════════════════════════════════════════════════════════════════
# 4. frontmatter 写入
# ════════════════════════════════════════════════════════════════════════


_STOCK_CODE_RE = re.compile(r"^([A-Z0-9]{4,6}\.[A-Z]{2})")


def extract_code_from_filename(filename: str) -> str | None:
    """从文件名提取 ts_code，如 '600309.SH-万华化学.md' → '600309.SH'。"""
    m = _STOCK_CODE_RE.match(filename)
    return m.group(1) if m else None


def update_stock_page(
    path: Path,
    concepts: list[str],
    wiki_index: dict[str, Path],
    concept_field_index: dict[str, Path],
    dry_run: bool = False,
) -> dict:
    """更新个股页 frontmatter。

    返回 {"path", "status", "changes": [...], "tags_added", "themes_linked"}。
    """
    from skills.rainevo.wiki_manager._shared import load_markdown, dump_markdown, today_str

    if not concepts:
        return {"path": str(path), "status": "skipped", "reason": "no concepts",
                "changes": [], "tags_added": 0, "themes_linked": 0}

    try:
        fm, body = load_markdown(path)
    except Exception as e:
        return {"path": str(path), "status": "error", "reason": str(e),
                "changes": [], "tags_added": 0, "themes_linked": 0}

    if not fm:
        return {"path": str(path), "status": "skipped", "reason": "no frontmatter",
                "changes": [], "tags_added": 0, "themes_linked": 0}

    changes: list[str] = []

    # ── 1. tags 写入全部概念 ──
    existing_tags = fm.get("tags", [])
    if isinstance(existing_tags, str):
        existing_tags = [existing_tags] if existing_tags.strip() else []
    elif not isinstance(existing_tags, list):
        existing_tags = []

    existing_set = {str(t).strip() for t in existing_tags if str(t).strip()}
    tags_added: list[str] = []
    new_tags = list(existing_tags)
    for c in concepts:
        if c not in existing_set:
            new_tags.append(c)
            existing_set.add(c)
            tags_added.append(c)

    if tags_added:
        fm["tags"] = new_tags
        changes.append(f"tags +{len(tags_added)}")

    # ── 2. cross_references.same_theme 写 wiki 链接 ──
    wiki_stems: list[str] = []
    wiki_seen: set = set()
    for c in concepts:
        stem = resolve_concept_to_wiki(c, wiki_index, concept_field_index)
        if stem and stem not in wiki_seen:
            wiki_seen.add(stem)
            wiki_stems.append(stem)

    cross_refs = fm.get("cross_references")
    if not isinstance(cross_refs, dict):
        cross_refs = {"same_sector": [], "same_theme": [], "related_topics": []}

    existing_theme = cross_refs.get("same_theme", [])
    if not isinstance(existing_theme, list):
        existing_theme = []
    existing_theme_set = {str(t).strip() for t in existing_theme if str(t).strip()}

    themes_added: list[str] = []
    new_theme = list(existing_theme)
    for ws in wiki_stems:
        if ws not in existing_theme_set:
            new_theme.append(ws)
            existing_theme_set.add(ws)
            themes_added.append(ws)

    # 截断 24 个（与 indexer 一致）
    new_theme = new_theme[:24]

    if themes_added or len(new_theme) != len(existing_theme):
        cross_refs["same_theme"] = new_theme
        fm["cross_references"] = cross_refs
        changes.append(f"same_theme +{len(themes_added)}")

    # ── 3. 更新 updated ──
    if changes:
        fm["updated"] = today_str()

    # ── 4. 写回 ──
    if not changes:
        return {"path": str(path), "status": "no_change",
                "changes": [], "tags_added": 0, "themes_linked": 0}

    if not dry_run:
        new_text = dump_markdown(fm, body)
        path.write_text(new_text, encoding="utf-8")

    return {
        "path": str(path),
        "status": "updated" if not dry_run else "would_update",
        "changes": changes,
        "tags_added": len(tags_added),
        "themes_linked": len(themes_added),
        "tags_sample": tags_added[:5],
        "themes_sample": themes_added[:5],
    }


# ════════════════════════════════════════════════════════════════════════
# 5. 断点续跑 + 批量编排
# ════════════════════════════════════════════════════════════════════════


def load_progress() -> dict:
    if PROGRESS_FILE.exists():
        try:
            return json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"completed": [], "failed": [], "skipped": [], "last_run": None}


def save_progress(progress: dict) -> None:
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROGRESS_FILE.with_suffix(".tmp")
    progress["last_run"] = datetime.now(timezone.utc).isoformat()
    tmp.write_text(json.dumps(progress, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PROGRESS_FILE)


def main():
    parser = argparse.ArgumentParser(
        description="批量给个股 wiki 打概念题材 tags + 反向链接"
    )
    parser.add_argument("--dry-run", action="store_true", help="不写文件，仅预览")
    parser.add_argument("--refresh", action="store_true", help="强制刷新 tushare 缓存")
    parser.add_argument("--max", type=int, default=0, help="最大处理数（0=无限制）")
    parser.add_argument("--single", type=str, default="", help="只处理单只（ts_code）")
    parser.add_argument("--resume", action="store_true", help="断点续跑，跳过 completed")
    args = parser.parse_args()

    print(f"{'='*60}", flush=True)
    print(f"概念题材打标签脚本", flush=True)
    print(f"  dry_run={args.dry_run}, refresh={args.refresh}", flush=True)
    print(f"  max={args.max}, single={args.single or 'N/A'}, resume={args.resume}", flush=True)
    print(f"{'='*60}", flush=True)

    # ── 加载 wiki 索引 ──
    print("\n[1/4] 构建 wiki 索引...", flush=True)
    wiki_index = build_wiki_index(COMPILED_DIR)
    print(f"  wiki stem 索引: {len(wiki_index)} 页", flush=True)
    concept_field_index = build_concept_field_index(COMPILED_DIR)
    print(f"  concept: 字段索引: {len(concept_field_index)} 页", flush=True)

    # ── 收集目标股票 ──
    print("\n[2/4] 收集目标股票...", flush=True)
    if args.single:
        # 单只模式：按代码匹配文件
        stock_files: list[tuple[str, Path]] = []
        for p in sorted(STOCK_DIR.glob(f"{args.single}-*.md")):
            stock_files.append((args.single, p))
        if not stock_files:
            # 尝试模糊匹配
            for p in sorted(STOCK_DIR.glob("*.md")):
                if args.single in p.name:
                    code = extract_code_from_filename(p.name) or args.single
                    stock_files.append((code, p))
                    break
    else:
        stock_files = []
        for p in sorted(STOCK_DIR.glob("*.md")):
            code = extract_code_from_filename(p.name)
            if code:
                stock_files.append((code, p))

    print(f"  目标股票: {len(stock_files)} 只", flush=True)

    # ── 断点续跑过滤 ──
    progress = load_progress() if args.resume and not args.dry_run else {
        "completed": [], "failed": [], "skipped": [], "last_run": None}
    completed_set = set(progress.get("completed", []))

    if args.max > 0:
        stock_files = stock_files[:args.max]

    # ── 批量处理 ──
    print(f"\n[3/4] 开始处理...", flush=True)
    stats = {"updated": 0, "no_change": 0, "skipped": 0, "error": 0}
    total = len(stock_files)
    cache_hits = 0
    tushare_calls = 0

    for i, (code, path) in enumerate(stock_files, 1):
        # resume 跳过
        if code in completed_set:
            continue

        # 进度日志
        if i % 20 == 0 or i == total:
            print(f"  [{i}/{total}] {code} "
                  f"(updated={stats['updated']}, skipped={stats['skipped']}, "
                  f"err={stats['error']})", flush=True)

        # 拉取概念（带缓存）
        cache = _load_cache()
        cached = code in cache and not args.refresh
        if cached:
            cache_hits += 1
        else:
            tushare_calls += 1

        concepts = fetch_stock_concepts(code, refresh=args.refresh)

        if not concepts:
            stats["skipped"] += 1
            progress.setdefault("skipped", []).append(
                {"code": code, "reason": "no concepts"})
            continue

        # 更新页面
        result = update_stock_page(
            path, concepts, wiki_index, concept_field_index, dry_run=args.dry_run,
        )
        status = result["status"]
        if status in ("updated", "would_update"):
            stats["updated"] += 1
            if not args.dry_run:
                progress.setdefault("completed", []).append(code)
                # 打印首只的详细样本
                if stats["updated"] <= 3 or i <= 3:
                    sample_tags = result.get("tags_sample", [])
                    sample_themes = result.get("themes_sample", [])
                    print(f"    ✓ {code} {path.name}: "
                          f"tags+{result['tags_added']} {sample_tags[:3]}, "
                          f"themes+{result['themes_linked']} {sample_themes[:3]}",
                          flush=True)
        elif status == "no_change":
            stats["no_change"] += 1
            if not args.dry_run:
                progress.setdefault("completed", []).append(code)
        elif status == "skipped":
            stats["skipped"] += 1
        else:
            stats["error"] += 1
            progress.setdefault("failed", []).append(
                {"code": code, "reason": result.get("reason", "unknown")})

        # 定期保存 progress
        if not args.dry_run and i % 10 == 0:
            save_progress(progress)

    if not args.dry_run:
        save_progress(progress)

    # ── 汇总 ──
    print(f"\n[4/4] 完成", flush=True)
    print(f"{'='*60}", flush=True)
    print(f"  总处理: {total}", flush=True)
    print(f"  更新: {stats['updated']}", flush=True)
    print(f"  无变化: {stats['no_change']}", flush=True)
    print(f"  跳过(无概念): {stats['skipped']}", flush=True)
    print(f"  错误: {stats['error']}", flush=True)
    print(f"  tushare 调用: {tushare_calls} (缓存命中: {cache_hits})", flush=True)
    if not args.dry_run:
        print(f"  progress: {PROGRESS_FILE}", flush=True)
    print(f"{'='*60}", flush=True)

    return 0 if stats["error"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
