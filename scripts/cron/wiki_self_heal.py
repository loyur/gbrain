#!/usr/bin/env python3
"""
wiki_self_heal.py — macwiki 自愈脚本（v3.1）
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
    文件级检查（step 2-4）只处理当天变动（git diff 或 mtime）的文件。

v3.1 变更：
  #1  增量模式：优先 git diff --name-only，fallback 到 st_mtime
  #3  硬编码目录列表改为从 wiki_classification.yaml 动态加载
  #4  exit code 三级语义（0=无发现 1=有修复 2=有 error）
  #5  frontmatter domain/category 合法性校验
  #6  macwiki 根目录白名单检查
  #7  报告按 domain 细分
  #8  LAX_DIRS 自动推导（#3 附属）
  #9  清理 KNOWN_LEGACY_DIRS 死条目（DRG），保留 ai-computing
  #10 每日信息汇总 provenance 约束检测
  #12 个股子目录存在性检查
  #13 frontmatter category 修改改为 YAML 解析 + regex fallback
  #15 split_large_page 竞态防护（rename 再 unlink）
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

HERMES_HOME = Path.home() / ".hermes"
MACWIKI = HERMES_HOME / "skills" / "rainevo" / "memory" / "macwiki"
MACRAW = HERMES_HOME / "skills" / "rainevo" / "memory" / "macraw"
REPORT_DIR = HERMES_HOME / "logs" / "wiki_health"
CLASSIFICATION_YAML = HERMES_HOME / "config" / "wiki_classification.yaml"

DOMAINS = ["finance", "ai", "reading"]

# macwiki 根目录白名单（文件或目录名）
# #6: 根目录白名单检查
MACWIKI_ROOT_WHITELIST: set[str] = {
    "finance", "ai", "reading", ".git", ".obsidian",
    "hot.md", "index.md", "gbrain.yml", ".DS_Store", ".gitignore",
}

# FILENAME_RULES 中定义的个股分析子目录（#12: 检查这些子目录是否存在）
STOCK_SUBDIRS = {"港股", "北交所", "美股和其他", "台湾股"}

# #9: 已知历史遗留目录（不告警、不删除）
# DRG 已不存在，移除；ai-computing 是真实遗留目录，保留
KNOWN_LEGACY_DIRS: set[str] = {"ai-computing"}

# #8: LAX_DIRS 自动推导的后备硬编码值（yaml 加载失败时使用）
_LAX_DIRS_FALLBACK: set[str] = {
    "AI算力", "交易规则", "周期行业", "宏观研究", "政策",
    "新能源", "方法论", "消费医药", "金融地产", "高端制造",
    "AI技术与模型", "Agent与自动化系统", "AI工程与工具链",
    "记忆系统", "AI产品与应用", "AI基础设施", "治理安全与评测",
    "Agent运行经验", "AI热点与信息", "工作流程", "archive",
}

# ── 分类 YAML 动态加载（#3, #5） ────────────────────────────────────────────

def _load_classification_yaml() -> Optional[dict]:
    """加载 wiki_classification.yaml，失败返回 None."""
    try:
        with open(CLASSIFICATION_YAML, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return None

def _get_yaml_classification_dirs() -> dict[str, set[str]]:
    """从 yaml 的 domain_categories 获取 {domain: {category1, ...}}.

    Returns:
        {finance: {AI算力, 个股分析, ...}, ai: {...}, reading: {...}}
    """
    data = _load_classification_yaml()
    if not data:
        return {}
    dc = data.get("domain_categories", {})
    return {k: set(v) for k, v in dc.items() if isinstance(v, list)}

def _get_yaml_finance_categories() -> set[str]:
    """获取 finance 域的分类列表（step_classification_heal 用的白名单）."""
    dirs_map = _get_yaml_classification_dirs()
    return dirs_map.get("finance", set())


# ── LAX_DIRS 自动推导（#8） ─────────────────────────────────────────────────

def _derive_lax_dirs() -> set[str]:
    """遍历文件系统，推导不在 FILENAME_RULES / SKIP_PARENTS / KNOWN_LEGACY_DIRS 中的目录.
    yaml 加载失败时使用 _LAX_DIRS_FALLBACK.
    """
    try:
        all_dirs: set[str] = set()
        for domain in DOMAINS:
            domain_path = MACWIKI / domain
            if not domain_path.exists():
                continue
            for child in domain_path.iterdir():
                if child.is_dir() and not child.name.startswith("."):
                    all_dirs.add(child.name)
        # 减去有严格规则 / 跳过 / 遗留的
        lax = all_dirs - set(FILENAME_RULES.keys()) - SKIP_PARENTS - KNOWN_LEGACY_DIRS
        if lax:
            return lax
    except Exception:
        pass
    return _LAX_DIRS_FALLBACK

# ── 增量模式文件过滤（#1） ────────────────────────────────────────────────────

def _get_git_changed_today() -> Optional[set[str]]:
    """尝试用 git diff --name-only 获取当天变动文件集合.
    Returns: 相对路径集合，或 None（git 不可用时）.
    """
    try:
        # 先尝试 staged changes
        result = subprocess.run(
            ["git", "diff", "--name-only", "--cached", "HEAD"],
            capture_output=True, text=True, timeout=10,
            cwd=str(MACWIKI),
        )
        if result.returncode == 0 and result.stdout.strip():
            return set(result.stdout.strip().splitlines())
        # 再尝试 unstaged changes
        result = subprocess.run(
            ["git", "diff", "--name-only", "HEAD"],
            capture_output=True, text=True, timeout=10,
            cwd=str(MACWIKI),
        )
        if result.returncode == 0 and result.stdout.strip():
            return set(result.stdout.strip().splitlines())
    except Exception:
        pass
    return None


def _mode_file_filter(mode: str):
    """Return filter function: full → accept all files; incremental → only today's.

    #1 改进：优先 git diff 获取变动文件，fallback 到 st_mtime（粗略当天语义）.
    """
    if mode == "full":
        return lambda _: True
    import datetime
    today = datetime.date.today()

    # #1: 先尝试 git
    git_changed = _get_git_changed_today() if mode == "incremental" else None

    if git_changed is not None:
        def _is_git_changed(path: Path) -> bool:
            if not path.exists():
                return False
            try:
                return str(path.relative_to(MACWIKI)) in git_changed
            except ValueError:
                return False
        return _is_git_changed

    # fallback: mtime（粗略当天语义）
    def _is_today(path: Path) -> bool:
        if not path.exists():
            return False
        mtime = datetime.date.fromtimestamp(path.stat().st_mtime)
        return mtime >= today
    return _is_today


# ── 文件名规则配置 ────────────────────────────────────────────────────────────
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

# #8: LAX_DIRS 运行时自动推导，模块加载时计算
LAX_DIRS: set[str] = set()

# 保留文件名（不检查）
RESERVED_FILENAMES: set[str] = {"index", "log", "hot", "README"}

# 跳过检查的父目录（其子目录在 FILENAME_RULES 中有各自规则）
SKIP_PARENTS: set[str] = {"个股分析"}


# ── 辅助函数 ─────────────────────────────────────────────────────────────────

def parse_frontmatter(path: Path) -> dict:
    """Return frontmatter dict (空 dict 解析失败时)."""
    try:
        text = path.read_text(encoding="utf-8")
        parts = text.split("---", 2)
        if len(parts) < 3:
            return {}
        return yaml.safe_load(parts[1]) or {}
    except Exception:
        return {}


def rewrite_frontmatter_field(content: str, field: str, new_value: str) -> Optional[str]:
    """#13: 用 YAML 解析 frontmatter，修改指定字段后序列化回原文.

    Returns: 修改后的全文，或 None（解析失败时）.
    """
    try:
        parts = content.split("---", 2)
        if len(parts) < 3:
            return None
        fm = yaml.safe_load(parts[1]) or {}
        fm[field] = new_value
        new_fm = yaml.dump(fm, allow_unicode=True, default_flow_style=False)
        # 去掉 yaml.dump 尾部多余的换行，保持格式紧凑
        new_fm = new_fm.rstrip("\n") + "\n"
        return f"---\n{new_fm}---{parts[2]}"
    except Exception:
        return None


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


# ── 修复步骤 ────────────────────────────────────────────────────────────────

@dataclass
class HealReport:
    """#7: steps 改为嵌套结构 steps[step_name][domain] = list."""
    steps: dict[str, dict[str, list[str]]] = field(default_factory=lambda: {
        "directory": defaultdict(list),
        "classification": defaultdict(list),
        "filename": defaultdict(list),
        "daily_info": defaultdict(list),
    })
    errors: list[str] = field(default_factory=list)
    total_fixed: int = 0

    def add(self, step: str, msg: str, domain: str = ""):
        self.steps.setdefault(step, defaultdict(list))
        self.steps[step][domain].append(msg)
        self.total_fixed += 1

    def error(self, msg: str):
        self.errors.append(msg)

    def summary(self) -> dict:
        """#7: 输出按 domain 细分的 summary."""
        step_summary = {}
        for step_name, domain_map in self.steps.items():
            step_summary[step_name] = {}
            for domain, items in domain_map.items():
                step_summary[step_name][domain] = len(items)
        return {
            "total_fixed": self.total_fixed,
            "errors": self.errors,
            "steps": step_summary,
            "details": {k: dict(v) for k, v in self.steps.items()},
        }


def step_directory_heal(domain: str, report: HealReport, mode: str):
    """Step 1: 目录合规（体现铁律 3：不覆盖，编译融合）

    #6: 新增 macwiki 根目录白名单检查（仅在 domain="finance" 时执行一次，避免重复）
    #12: 个股分析子目录存在性检查
    """
    from_index = extract_categories_from_index(domain)
    from_fs = get_legal_compiled_dirs(domain)
    extra = from_fs - from_index - KNOWN_LEGACY_DIRS
    missing = from_index - from_fs

    # P0 非法嵌套检测：macwiki/macraw/ 或 macwiki/macwiki/（put_page slug 陷阱）
    nesting_dir = MACWIKI / "macraw"
    if nesting_dir.exists():
        report.add("directory",
            f"[P0] 非法嵌套目录: {nesting_dir} — put_page(slug='macraw/...') 陷阱，"
            f"请立即删除并迁移到 {MACWIKI.parent / 'macraw'}",
            domain=domain)
    nesting_dir2 = MACWIKI / "macwiki"
    if nesting_dir2.exists():
        report.add("directory",
            f"[P0] 非法嵌套目录: {nesting_dir2} — slug 重复前缀，请立即删除",
            domain=domain)

    # #6: macwiki 根目录白名单检查（仅在首次调用时检查，避免重复告警）
    if domain == DOMAINS[0] and MACWIKI.exists():
        for child in sorted(MACWIKI.iterdir()):
            name = child.name
            if name in MACWIKI_ROOT_WHITELIST:
                continue
            if child.is_dir() and name in DOMAINS:
                continue
            report.add("directory",
                f"[根目录] 非法条目: {name}（不在白名单中）",
                domain="root")

    # #12: 个股分析子目录存在性检查
    if domain == "finance":
        stock_parent = MACWIKI / "finance" / "个股分析"
        if stock_parent.exists():
            existing_subdirs = {p.name for p in stock_parent.iterdir() if p.is_dir()}
            for subdir in STOCK_SUBDIRS:
                if subdir not in existing_subdirs:
                    report.add("directory",
                        f"[信息] 个股分析/ 子目录 '{subdir}' 不存在（规则中已定义）",
                        domain=domain)

    # 多余目录 → 仅告警不删除（安全）
    for d in sorted(extra):
        report.add("directory", f"[{domain}] 多余目录(仅告警): {d}", domain=domain)

    # 缺少目录 → 创建
    for d in sorted(missing):
        target = MACWIKI / domain / d
        target.mkdir(parents=True, exist_ok=True)
        report.add("directory", f"[{domain}] 创建缺少目录: {d}", domain=domain)


def step_classification_heal(domain: str, report: HealReport, mode: str, file_filter):
    """Step 2: 分类对齐（体现铁律 ②：先读再编译；③：不覆盖）

    #3: 从 wiki_classification.yaml 动态加载分类白名单
    #5: domain/category 合法性校验
    #13: YAML 解析修改 frontmatter + regex fallback
    """
    root = MACWIKI / domain
    if not root.exists():
        return

    # #3: 动态获取 finance 域分类白名单
    if domain == "finance":
        finance_cats = _get_yaml_finance_categories()
        if not finance_cats:
            # fallback: 硬编码（yaml 加载失败时）
            finance_cats = {
                "AI算力", "交易规则", "周期行业", "宏观研究", "政策",
                "散户情绪", "方法论", "每日信息汇总", "每日简报",
                "消费医药", "金融地产", "高端制造", "个股分析",
            }
    else:
        finance_cats = set()

    for md_file in root.rglob("*.md"):
        if not file_filter(md_file):
            continue
        if md_file.name in ("index.md", "log.md", "hot.md", "README.md"):
            continue
        parent_dir = md_file.parent.name

        # #3: 只检查 finance 域白名单目录下的文件（或所有域的非特殊目录）
        should_check = (
            (domain == "finance" and parent_dir in finance_cats)
            or domain != "finance"
        )
        if not should_check:
            continue

        fm = parse_frontmatter(md_file)
        actual = fm.get("category", "")

        # #5: domain 字段校验
        if actual != parent_dir:
            # #5: 检查 frontmatter 的 domain 字段是否在白名单
            fm_domain = fm.get("domain", "")
            if fm_domain and fm_domain not in DOMAINS:
                report.add("classification",
                    f"[{domain}] {md_file.relative_to(MACWIKI)}: "
                    f"domain 字段 '{fm_domain}' 不在白名单 {DOMAINS}",
                    domain=domain)

            # #5: 检查 category 是否在对应 domain 的 yaml 白名单内
            if domain == "finance" and actual:
                if actual not in finance_cats:
                    report.add("classification",
                        f"[{domain}] {md_file.relative_to(MACWIKI)}: "
                        f"category '{actual}' 不在 finance 域白名单中（告警不修复）",
                        domain=domain)
                    continue  # 不修复不合法的 category

            # 铁律 ②：先读原文
            content = md_file.read_text(encoding="utf-8")

            # #13: 先尝试 YAML 解析修改，fallback 到 regex
            new_content = rewrite_frontmatter_field(content, "category", parent_dir)

            if new_content is None:
                # fallback: regex 替换
                new_content = re.sub(
                    rf'^category:\s*"{re.escape(actual)}"\s*$',
                    f'category: "{parent_dir}"',
                    content,
                    count=1,
                    flags=re.MULTILINE,
                )
                new_content = re.sub(
                    rf"^category:\s*{re.escape(actual)}\s*$",
                    f"category: {parent_dir}",
                    new_content,
                    count=1,
                    flags=re.MULTILINE,
                )

            if new_content != content:
                # 铁律 ③：只改 category 字段，其他不动
                md_file.write_text(new_content, encoding="utf-8")
                report.add("classification",
                    f"[{domain}] {md_file.relative_to(MACWIKI)}: "
                    f"category '{actual}' → '{parent_dir}'",
                    domain=domain)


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
        if re.search(r'[<>:"/\\|?*\x00-\x1f]', md_file.name):
            illegal_chars = re.findall(r'[<>:"/\\|?*\x00-\x1f]', md_file.name)
            errors.append(f"包含非法字符: {set(illegal_chars)}")

        # 禁止首尾空格
        if md_file.name != md_file.name.strip():
            errors.append("文件名含首尾空格")

        # 输出全局错误
        for err in errors:
            report.add("filename", f"[{domain}] {rel_path}: ❌ {err}", domain=domain)

        # 如果已有全局错误，跳过格式检查
        if errors:
            continue

        # === 维度 1: 严格格式检查（对已知格式规范的目录） ===
        if parent_dir in FILENAME_RULES:
            rule = FILENAME_RULES[parent_dir]
            if not re.match(rule["regex"], md_file.name):
                report.add("filename",
                    f"[{domain}] {rel_path}: "
                    f"不合规(期望{rule['desc']})",
                    domain=domain)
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
            f"未知目录'{parent_dir}'，按宽松规则仅检查非法字符✅",
            domain=domain)


def step_daily_info_heal(report: HealReport, mode: str, file_filter):
    """Step 4: 每日信息汇总污染修复（体现铁律 ②+③）

    #10: provenance 约束检测（非 daily_info_compile 告警）
    #15: split_large_page 竞态防护（rename 再 unlink）
    """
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

        # #10: provenance 约束检测
        fm = parse_frontmatter(md_file)
        provenance = fm.get("provenance", "")
        if provenance and provenance != "daily_info_compile":
            report.add("daily_info",
                f"{md_file.name}: provenance='{provenance}'（非 daily_info_compile，告警不修复）",
                domain="finance")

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
                f"{md_file.name}: 分片为 {[p.name for p in split_result]}",
                domain="finance")
            # #15: 竞态防护 — 先 rename 到临时目录再 unlink
            if md_file.exists() and md_file not in split_result:
                try:
                    tmp_dir = Path(tempfile.gettempdir()) / "wiki_heal_temp"
                    tmp_dir.mkdir(parents=True, exist_ok=True)
                    safe_target = tmp_dir / md_file.name
                    md_file.rename(safe_target)
                    safe_target.unlink()
                except Exception as e:
                    # rename 失败 fallback 到直接 unlink
                    report.error(f"{md_file.name}: 竞态防护 rename 失败 ({e})，fallback 直接 unlink")
                    try:
                        md_file.unlink()
                    except Exception:
                        pass
        elif cleaned != original:
            # 只做了 forbidden filter 清理，没分片
            md_file.write_text(content, encoding="utf-8")
            report.add("daily_info",
                f"{md_file.name}: 清理 forbidden sections ✅",
                domain="finance")
        else:
            # 无变化
            pass


# ── 主流程 ───────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="macwiki 自愈脚本 v3.1")
    parser.add_argument("--mode", choices=["full", "incremental"], default="full",
                        help="full=全量扫描; incremental=仅检查当天有改动的文件")
    args = parser.parse_args()

    global LAX_DIRS  # noqa: PLW0603
    LAX_DIRS = _derive_lax_dirs()  # #8: 运行时自动推导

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

    # #4: stdout 输出（cron 自动投递）
    # #7: 按 domain 细分显示
    if report.total_fixed > 0:
        print(f"[wiki_self_heal v3.1] 自愈完成: 修复 {report.total_fixed} 项")
        for step_name, domain_map in report.steps.items():
            for d, items in domain_map.items():
                if items:
                    print(f"  {step_name} [{d}]: {len(items)} 项")
        if report.errors:
            print(f"  ❌ 错误: {len(report.errors)} 项")
            for e in report.errors:
                print(f"    - {e}")
    else:
        print("[wiki_self_heal v3.1] 全合规 ✅")

    # ── #4: exit code 三级语义 ────────────────────────────────────────────
    # exit 0: 无发现无修复（静默）
    # exit 1: 有修复项但无 error（轻度通知）
    # exit 2: 有 error（重度告警）
    if report.errors:
        sys.exit(2)
    elif report.total_fixed > 0:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
