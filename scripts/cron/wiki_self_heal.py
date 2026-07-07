#!/usr/bin/env python3
"""
wiki_self_heal.py — macwiki 自愈脚本（极简版 v3）
================================================

09:00 / 21:00 由 cron 触发，no_agent 直跑，检查+就地修复 macwiki 问题。

4 条铁律贯穿全程：
  ① macraw=源文档，macwiki=人机共读  → 只修 macwiki，不动 macraw
  ② 先读再编译，不机械添加            → 每类修复前 read_text() 读原文
  ③ 不覆盖，必须编译融合              → 每文件一次读→改→写
  ④ 最终编译必须经 LLM 分析           → 自愈脚本只做确定性修复合规检查，
                                         内容级编译融合不在此做（由编译管线 LLM 负责）

使用:
  python3 wiki_self_heal.py --mode=full          # 全量扫描所有文件
  python3 wiki_self_heal.py --mode=incremental    # 仅检查当天有改动的文件

注：incremental 模式下，目录合规检查（step 1）总是全量（因为要确保目录结构正确），
    文件级检查（step 2-4）只处理当天 mtime 变动的文件。
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

HERMES_HOME = Path.home() / ".hermes"
MACWIKI = HERMES_HOME / "skills" / "rainevo" / "memory" / "macwiki"
MACRAW = HERMES_HOME / "skills" / "rainevo" / "memory" / "macraw"
REPORT_DIR = HERMES_HOME / "logs" / "wiki_health"

DOMAINS = ["finance", "ai", "reading"]

# 已知历史遗留目录（不告警、不删除）
KNOWN_LEGACY_DIRS: set[str] = {"DRG"}

# ── 增量模式时间戳 ─────────────────────────────────────────────────────────────────
def _mode_file_filter(mode: str):
    """Return filter function: full → accept all files; incremental → only today's."""
    if mode == "full":
        return lambda _: True
    import datetime
    today = datetime.date.today()
    def _is_today(path: Path) -> bool:
        if not path.exists():
            return False
        mtime = datetime.date.fromtimestamp(path.stat().st_mtime)
        return mtime >= today
    return _is_today

# ── 文件名规则配置 ──────────────────────────────────────────────────────────────
# 严格格式检查目录（正则匹配）
FILENAME_RULES: dict[str, dict] = {
    # === finance 域 ===
    "每日信息汇总": {
        "regex": r"^\d{4}-\d{2}-\d{2}(_[A-Z])?\.md$",
        "desc": "YYYY-MM-DD[_X].md",
    },
    "每日简报": {
        "regex": r"^\d{4}-\d{2}-\d{2}\.md$",
        "desc": "YYYY-MM-DD.md",
    },
    "散户情绪": {
        "regex": r"^\d{4}-\d{2}-\d{2}(\.md|-.+\.md)$|^wechat-inbound-.+\.md$",
        "desc": "YYYY-MM-DD.md or wechat-inbound-*.md",
    },
    "自动进化": {
        "regex": r"^\d{4}-\d{2}-\d{2}\.md$",
        "desc": "YYYY-MM-DD.md（每日进化日志）",
    },
    # reading 域（统一格式）
    "个人成长": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+\-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    "人文历史": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+\-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    "商业管理": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+\-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    "投资理财": {
        "regex": r"^(?:reading-(douban|perplexity|websearch)-.+\-\d{4}-\d{2}-\d{2}|"
                 r"中金-.+\-\d{4}-\d{2}-\d{2})\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md or 中金研报格式",
    },
    "科技前沿": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+\-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    "跨分类随机": {
        "regex": r"^reading-(douban|perplexity|websearch)-.+\-\d{4}-\d{2}-\d{2}\.md$",
        "desc": "reading-{来源}-{书名}-YYYY-MM-DD.md",
    },
    # 个股子目录
    "港股": {
        "regex": r"^\d{5}\.HK-.+\.md$",
        "desc": "{5位代码}.HK-{名称}.md",
    },
    "北交所": {
        "regex": r"^\d{6}\.BJ-.+\.md$",
        "desc": "{6位代码}.BJ-{名称}.md",
    },
    "美股和其他": {
        "regex": r"^[A-Z0-9.]+\.US-.+\.md$",
        "desc": "{代码}.US-{名称}.md",
    },
    "台湾股": {
        "regex": r"^[A-Z0-9.]+\.TW-.+\.md$",
        "desc": "{代码}.TW-{名称}.md",
    },
}

# 宽松检查目录（只检查非法字符和隐藏文件，不检查格式）
LAX_DIRS: set[str] = {
    "AI算力", "交易规则", "周期行业", "宏观研究", "政策",
    "新能源", "方法论", "消费医药", "金融地产", "高端制造",
    "AI技术与模型", "Agent与自动化系统", "AI工程与工具链",
    "记忆系统", "AI产品与应用", "AI基础设施", "治理安全与评测",
    "Agent运行经验", "AI热点与信息", "工作流程", "archive",
}

# 保留文件名（不检查）
RESERVED_FILENAMES: set[str] = {"index", "log", "hot", "README"}

# 跳过检查的父目录（其子目录在 FILENAME_RULES 中有各自规则）
SKIP_PARENTS: set[str] = {"个股分析"}

# ── 辅助函数 ──────────────────────────────────────────────────────────────────

def parse_frontmatter(path: Path) -> dict:
    """Return frontmatter dict (空 dict 解析失败时)."""
    try:
        text = path.read_text(encoding="utf-8")
        parts = text.split("---", 2)
        if len(parts) < 3:
            return {}
        import yaml
        return yaml.safe_load(parts[1]) or {}
    except Exception:
        return {}

def extract_categories_from_index(domain: str) -> set[str]:
    """从 index.md 的 wikilink 列表提取板块声明."""
    index_path = MACWIKI / domain / "index.md"
    if not index_path.exists():
        return set()
    text = index_path.read_text(encoding="utf-8")
    cats: set[str] = set()
    # 匹配 [[目录名/|目录名]]（N篇） 格式
    for m in re.finditer(r"\[\[([^/|]+)/\|", text):
        cats.add(m.group(1))
    return cats


def get_legal_compiled_dirs(domain: str) -> set[str]:
    """从文件系统获取实际 compiled 目录."""
    d = MACWIKI / domain
    if not d.exists():
        return set()
    return {p.name for p in d.iterdir() if p.is_dir() and not p.name.startswith(".")}


# ── 修复步骤 ──────────────────────────────────────────────────────────────────

@dataclass
class HealReport:
    steps: dict[str, list[str]] = field(default_factory=lambda: {
        "directory": [], "classification": [], "filename": [], "daily_info": []
    })
    errors: list[str] = field(default_factory=list)
    total_fixed: int = 0

    def add(self, step: str, msg: str):
        self.steps.setdefault(step, []).append(msg)
        self.total_fixed += 1

    def error(self, msg: str):
        self.errors.append(msg)

    def summary(self) -> dict:
        return {
            "total_fixed": self.total_fixed,
            "errors": self.errors,
            "steps": {k: len(v) for k, v in self.steps.items()},
            "details": self.steps,
        }


def step_directory_heal(domain: str, report: HealReport, mode: str):
    """Step 1: 目录合规（体现铁律 3：不覆盖，编译融合）"""
    from_index = extract_categories_from_index(domain)
    from_fs = get_legal_compiled_dirs(domain)
    extra = from_fs - from_index - KNOWN_LEGACY_DIRS
    missing = from_index - from_fs

    # P0 非法嵌套检测：macwiki/macraw/ 或 macwiki/macwiki/（put_page slug 陷阱）
    nesting_dir = MACWIKI / "macraw"
    if nesting_dir.exists():
        report.add("directory", f"[P0] 非法嵌套目录: {nesting_dir} — put_page(slug='macraw/...') 陷阱，请立即删除并迁移到 {MACWIKI.parent / 'macraw'}")
    nesting_dir2 = MACWIKI / "macwiki"
    if nesting_dir2.exists():
        report.add("directory", f"[P0] 非法嵌套目录: {nesting_dir2} — slug 重复前缀，请立即删除")

    # 多余目录 → 仅告警不删除（安全）
    for d in sorted(extra):
        report.add("directory", f"[{domain}] 多余目录(仅告警): {d}")

    # 缺少目录 → 创建
    for d in sorted(missing):
        target = MACWIKI / domain / d
        target.mkdir(parents=True, exist_ok=True)
        report.add("directory", f"[{domain}] 创建缺少目录: {d}")


def step_classification_heal(domain: str, report: HealReport, mode: str, file_filter):
    """Step 2: 分类对齐（体现铁律 ②：先读再编译；③：不覆盖）"""
    root = MACWIKI / domain
    if not root.exists():
        return
    for md_file in root.rglob("*.md"):
        if not file_filter(md_file):
            continue
        if md_file.name in ("index.md", "log.md", "hot.md", "README.md"):
            continue
        parent_dir = md_file.parent.name
        if parent_dir in ("个股分析", "AI算力", "新能源", "宏观研究", "政策",
                          "散户情绪", "方法论", "每日信息汇总", "每日简报",
                          "消费医药", "金融地产", "高端制造", "周期行业",
                          "交易规则"):
            # 只检查这些分类目录下的文件
            fm = parse_frontmatter(md_file)
            actual = fm.get("category", "")
            if actual and actual != parent_dir:
                # 铁律 ②：先读原文
                content = md_file.read_text(encoding="utf-8")
                # 铁律 ③：只改 category 字段，其他不动
                content = re.sub(
                    rf'^category:\s*"{re.escape(actual)}"\s*$',
                    f'category: "{parent_dir}"',
                    content,
                    count=1,
                    flags=re.MULTILINE,
                )
                content = re.sub(
                    rf"^category:\s*{re.escape(actual)}\s*$",
                    f"category: {parent_dir}",
                    content,
                    count=1,
                    flags=re.MULTILINE,
                )
                md_file.write_text(content, encoding="utf-8")
                report.add("classification",
                           f"[{domain}] {md_file.relative_to(MACWIKI)}: "
                           f"category '{actual}' → '{parent_dir}'")


def step_filename_heal(domain: str, report: HealReport, mode: str, file_filter) -> None:
    """Step 3: 文件名合规检查（只告警不改名，体现铁律②：先读再编译）

    三个维度：
      维度 0 — 全局非法字符检查（所有文件）
      维度 1 — 严格格式检查（FILENAME_RULES 目录）
      维度 2 — 宽松跳过（LAX_DIRS / SKIP_PARENTS / 未知目录告警）
    """
    root = MACWIKI / domain
    if not root.exists():
        return

    for md_file in root.rglob("*.md"):
        if not file_filter(md_file):
            continue
        stem = md_file.stem
        parent_dir = md_file.parent.name

        # 保留文件名跳过
        if stem in RESERVED_FILENAMES:
            continue

        # 历史遗留目录跳过
        if parent_dir in KNOWN_LEGACY_DIRS:
            continue

        # === 维度 0: 全局非法字符检查 ===
        rel_path = md_file.relative_to(MACWIKI)
        errors: list[str] = []

        # 禁止以 . 开头（隐藏文件）
        if stem.startswith("."):
            errors.append("隐藏文件(.开头)")

        # 禁止包含非法字符 (<>:"/\|?*)
        if re.search(r'[<>:"/\\\\|?*\x00-\x1f]', md_file.name):
            illegal_chars = re.findall(r'[<>:"/\\\\|?*\x00-\x1f]', md_file.name)
            errors.append(f"包含非法字符: {set(illegal_chars)}")

        # 禁止首尾空格
        if md_file.name != md_file.name.strip():
            errors.append("文件名含首尾空格")

        # 输出全局错误
        for err in errors:
            report.add("filename", f"[{domain}] {rel_path}: ❌ {err}")

        # 如果已有全局错误，跳过格式检查
        if errors:
            continue

        # === 维度 1: 严格格式检查（对已知格式规范的目录） ===
        if parent_dir in FILENAME_RULES:
            rule = FILENAME_RULES[parent_dir]
            if not re.match(rule["regex"], md_file.name):
                report.add("filename",
                           f"[{domain}] {rel_path}: "
                           f"不合规(期望{rule['desc']})")
            continue

        # === 维度 2: 宽松检查（已通过全局非法字符检查，无需额外检查） ===
        if parent_dir in LAX_DIRS:
            continue

        # === 维度 3: 跳过检查的父目录 ===
        if parent_dir in SKIP_PARENTS:
            continue

        # === 未知目录告警 ===
        report.add("filename",
                   f"[{domain}] {rel_path}: "
                   f"未知目录'{parent_dir}'，按宽松规则仅检查非法字符✅")


def step_daily_info_heal(report: HealReport, mode: str, file_filter):
    """Step 4: 每日信息汇总污染修复（体现铁律 ②+③）"""
    daily_dir = MACWIKI / "finance" / "每日信息汇总"
    if not daily_dir.exists():
        return
    try:
        import sys
        _hermes_home = str(HERMES_HOME)
        if _hermes_home not in sys.path:
            sys.path.insert(0, _hermes_home)
        from skills.rainevo.wiki_manager.daily_info_compile import (
            _filter_forbidden_sections,
            split_large_page,
        )
    except ImportError:
        report.error("无法导入 _filter_forbidden_sections / split_large_page")
        return

    for md_file in sorted(daily_dir.glob("*.md")):
        if not file_filter(md_file):
            continue
        if md_file.name in ("index.md", "log.md", "README.md"):
            continue
        try:
            content = md_file.read_text(encoding="utf-8")
        except Exception:
            continue

        original = content

        # 4a: forbidden section 清理（铁律 ②：先读→识别模板 vs 数据）
        cleaned = _filter_forbidden_sections(content)
        if cleaned and cleaned != content:
            content = cleaned

        # 4b: 体积门禁 — 用 split_large_page 按章节拆分（铁律 ③）
        # 先拆分到新文件，校验成功后再删原文件（避免拆分失败导致数据丢失）
        if len(content.encode("utf-8")) > 60 * 1024:
            split_result = split_large_page(
                md_file, content, max_size=60 * 1024,
            )
            if not split_result:
                report.error(f"{md_file.name}: split_large_page 返回空，未删除原文件")
                continue
            report.add("daily_info",
                       f"{md_file.name}: 分片为 {[p.name for p in split_result]}")
            # split_large_page 成功写入分片后才删原文件（原文件已被覆盖为首个分片时跳过）
            if md_file.exists() and md_file not in split_result:
                md_file.unlink()
        elif cleaned != original:
            # 只做了 forbidden filter 清理，没分片
            md_file.write_text(content, encoding="utf-8")
            report.add("daily_info",
                       f"{md_file.name}: 清理 forbidden sections ✅")
        else:
            # 无变化
            pass


# ── 主流程 ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="macwiki 自愈脚本")
    parser.add_argument("--mode", choices=["full", "incremental"], default="full",
                        help="full=全量扫描; incremental=仅检查当天有改动的文件")
    args = parser.parse_args()

    report = HealReport()
    mode = args.mode
    file_filter = _mode_file_filter(mode)

    for domain in DOMAINS:
        step_directory_heal(domain, report, mode)
        step_classification_heal(domain, report, mode, file_filter)
        step_filename_heal(domain, report, mode, file_filter)

    step_daily_info_heal(report, mode, file_filter)

    # ── 输出报告 ──────────────────────────────────────────────────────────
    summary = report.summary()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    import datetime
    today = datetime.date.today().isoformat()
    report_file = REPORT_DIR / f"self_heal_{today}_{mode}.json"
    report_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2))

    # stdout 输出（cron 自动投递）
    if report.total_fixed > 0:
        print(f"[wiki_self_heal] 自愈完成: 修复 {report.total_fixed} 项")
        for step_name, items in report.steps.items():
            if items:
                print(f"  {step_name}: {len(items)} 项")
        if report.errors:
            print(f"  ❌ 错误: {len(report.errors)} 项")
            for e in report.errors:
                print(f"    - {e}")
    else:
        print("[wiki_self_heal] 全合规 ✅")

    # ── exit code ─────────────────────────────────────────────────────────
    if report.errors:
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
