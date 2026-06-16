#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


WORKSPACE = Path("/Users/loyuruan/.hermes/workspace")
DEFAULT_ROOT = WORKSPACE / "skills/rainevo/memory/MacClaw/finance/compiled"
DEFAULT_REPORT_DIR = WORKSPACE / "reports/agent_artifacts/finance-compiled-naming-audit"

ROOT_ALLOWLIST = {"index.md", "log.md"}
DOT_DIR_ALLOWLIST = {".git"}
MISSPELLED_DOT_DIRS = {".qurantine"}

STOCK_CATEGORY = "个股分析"
STOCK_MARKET_SUBDIRS = {"港股", "美股", "台湾股"}
STOCK_SUBDIR_BY_MARKET = {
    "canonical_a_stock": "",
    "bare_a_stock": "",
    "hk_stock": "港股",
    "us_stock": "美股",
    "tw_stock": "台湾股",
}
SPECIAL_SERIES_CATEGORIES = {
    "每日信息汇总",
    "小作文",
    "宏观分析",
    "市场热点",
    "投资复盘",
}

VALID_TOP_CATEGORIES = {
    "AI算力",
    "QMT实盘",
    "个股分析",
    "台湾股",
    "交易规则",
    "周期行业",
    "宏观分析",
    "宏观研究",
    "港股",
    "小作文",
    "市场热点",
    "投资复盘",
    "美股",
    "新能源",
    "方法论",
    "每日信息汇总",
    "消费医药",
    "系统运维",
    "行业基本面研究",
    "金融地产",
    "高端制造",
}

TOP_CATEGORY_REDIRECTS = {
    "archive": "方法论/<对应wiki>.md",
    "概念": "<按内容归入现有大类>/<对应wiki>.md",
    "复盘": "投资复盘/<日期或主题>.md",
    "政策": "宏观研究/政策研判.md",
}

GENERATED_PREFIX_RE = re.compile(
    r"^(?:ima-|news_data-|wechat-stock-group-|sectors-|zsxq_|market_|knowledge-)",
    re.IGNORECASE,
)
A_STOCK_RE = re.compile(r"^(?P<code>\d{6}\.(?:SH|SZ|BJ))-(?P<name>.+)\.md$")
BARE_A_STOCK_RE = re.compile(r"^(?P<code>\d{6})-(?P<name>.+)\.md$")
US_STOCK_RE = re.compile(r"^(?P<code>[A-Z]{1,5}\.US)-(?P<name>.+)\.md$")
HK_STOCK_RE = re.compile(r"^(?P<code>\d{5}\.HK)-(?P<name>.+)\.md$")
TW_STOCK_RE = re.compile(r"^(?P<code>\d{4}\.TW)-(?P<name>.+)\.md$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-.+")
DAILY_NEWS_RE = re.compile(r"^(?:knowledge-)?\d{4}-\d{2}-\d{2}-daily-news$")
WEEK_RE = re.compile(r"^\d{4}-W\d{2}$")
MARKET_SERIES_RE = re.compile(
    r"^(?:"
    r"\d{4}-\d{2}-\d{2}[-_](?:市场热点|题材轮动|每日复盘|资金流向|炒股群.+|.+围观记录.*|TMT.+)"
    r"|market_\d{4}-\d{2}-\d{2}"
    r"|zsxq_market_\d{4}-\d{2}-\d{2}"
    r"|zsxq_market_\d{4}-W\d{2}"
    r"|sectors-(?:daily-trending|linkage-latest)"
    r")$",
    re.IGNORECASE,
)
DAILY_INFO_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:-(?:am|pm|morning|evening|盘前|午盘|盘后|part\d+|分片\d+))?$",
    re.IGNORECASE,
)
ESSAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-小作文$")
MACRO_ANALYSIS_RE = re.compile(
    r"^(?:"
    r"(?:knowledge-)?\d{4}-\d{2}-\d{2}-daily-news"
    r"|macro_analysis"
    r"|policy_insights"
    r"|宏观分析-\d{4}-\d{2}-\d{2}"
    r")$",
    re.IGNORECASE,
)
REVIEW_SERIES_RE = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}-(?:复盘|清仓复盘|月度复盘)|清仓复盘|月度复盘|investment_learning.*|debate-system-performance)$",
    re.IGNORECASE,
)
CONCEPT_NOISE_RE = re.compile(
    r"(?:__from-|\.pdf$|\.pd$|_copy$|副本|未命名|^index(?:[_-]\d+)?$)",
    re.IGNORECASE,
)
SECTOR_SUFFIX_RE = re.compile(r"-(?:AI半导体|新能源|周期|金融地产|消费|医药|军工|机器人|汽车|港股|北交所)$")


@dataclass
class Issue:
    severity: str
    code: str
    path: str
    message: str
    suggestion: str = ""
    target: str = ""
    evidence: dict[str, Any] | None = None


@dataclass
class CleanupCandidate:
    action: str
    confidence: str
    source_paths: list[str]
    target_path: str = ""
    reason: str = ""
    requires_merge: bool = True
    issue_codes: list[str] | None = None


def rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_frontmatter(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end < 0:
        return {}
    fm: dict[str, Any] = {}
    for line in text[4:end].splitlines():
        if ":" not in line or line.startswith((" ", "\t", "-")):
            continue
        key, value = line.split(":", 1)
        fm[key.strip()] = value.strip().strip('"').strip("'")
    return fm


def should_skip(path: Path, root: Path, include_quarantine: bool) -> bool:
    parts = path.relative_to(root).parts
    for part in parts:
        if part in DOT_DIR_ALLOWLIST:
            return True
        if part == ".quarantine":
            continue
        if part.startswith(".") and not include_quarantine:
            return True
    return False


def classify_stock_name(name: str) -> tuple[str | None, str]:
    for pattern in (A_STOCK_RE, US_STOCK_RE, HK_STOCK_RE, TW_STOCK_RE, BARE_A_STOCK_RE):
        match = pattern.match(name)
        if match:
            code = match.group("code")
            if pattern is BARE_A_STOCK_RE:
                return code, "bare_a_stock"
            if pattern is US_STOCK_RE:
                return code, "us_stock"
            if pattern is HK_STOCK_RE:
                return code, "hk_stock"
            if pattern is TW_STOCK_RE:
                return code, "tw_stock"
            return code, "canonical_a_stock"
    return None, "not_stock"


def audit_stock(path: Path, root: Path) -> list[Issue]:
    rel = rel_posix(path, root)
    issues: list[Issue] = []
    parts = path.relative_to(root).parts
    code, kind = classify_stock_name(path.name)
    subdir = parts[1] if len(parts) == 3 else ""
    if len(parts) not in {2, 3} or (len(parts) == 3 and subdir not in STOCK_MARKET_SUBDIRS):
        issues.append(
            Issue(
                "error",
                "stock_nested_path",
                rel,
                "个股页必须放在 compiled/个股分析/ 或其港股/美股/台湾股市场子目录下。",
                "A 股平铺；港股/美股/台湾股分别放 compiled/个股分析/港股|美股|台湾股/。",
            )
        )
    if path.name in ROOT_ALLOWLIST or path.name.upper() == "README.MD":
        issues.append(
            Issue(
                "warning",
                "stock_index_or_readme",
                rel,
                "股票目录下的索引/说明页不属于个股实体页。",
                "保留总索引到根目录，或移出股票目录。",
            )
        )
        return issues
    if kind == "not_stock":
        issues.append(
            Issue(
                "error",
                "stock_bad_name",
                rel,
                "个股页文件名不符合 <CODE>.<EX>-<名称>.md。",
                "若是概念/研报/市场材料，合并到对应大类；若是股票，规范化命名。",
            )
        )
    elif kind == "bare_a_stock":
        issues.append(
            Issue(
                "warning",
                "stock_missing_exchange",
                rel,
                "A 股代码缺少交易所后缀。",
                "补齐为 <CODE>.SH/SZ/BJ-<名称>.md。",
                evidence={"stock_code": code},
            )
        )
    expected_subdir = STOCK_SUBDIR_BY_MARKET.get(kind)
    if expected_subdir is not None and subdir != expected_subdir:
        target = f"{STOCK_CATEGORY}/{expected_subdir}/{path.name}" if expected_subdir else f"{STOCK_CATEGORY}/{path.name}"
        issues.append(
            Issue(
                "warning",
                "stock_market_subdir_mismatch",
                rel,
                "个股页所在市场子目录与代码后缀不一致。",
                f"移动到 compiled/{target}。",
                target=target,
                evidence={"stock_code": code, "expected_subdir": expected_subdir or "<root>", "path_subdir": subdir or "<root>"},
            )
        )
    if SECTOR_SUFFIX_RE.search(path.stem):
        issues.append(
            Issue(
                "warning",
                "stock_sector_suffix",
                rel,
                "个股页文件名带行业后缀，容易形成同代码冗余副本。",
                "合并到不带行业后缀的 canonical 个股页。",
                evidence={"stock_code": code},
            )
        )
    if GENERATED_PREFIX_RE.match(path.stem):
        issues.append(
            Issue(
                "error",
                "stock_generated_slug",
                rel,
                "生成器/source slug 不应作为长期个股 compiled 文件名。",
                "抽取后合并到 canonical 个股页或对应板块页。",
            )
        )
    return issues


def audit_special_series(path: Path, root: Path, category: str) -> list[Issue]:
    rel = rel_posix(path, root)
    parts = path.relative_to(root).parts
    stem = path.stem
    issues: list[Issue] = []
    if len(parts) != 2:
        issues.append(
            Issue(
                "warning",
                "series_nested_path",
                rel,
                f"{category} 是独立序列目录，建议直接存放序列页。",
                f"移动到 compiled/{category}/<规范文件名>.md。",
            )
        )
    patterns = {
        "每日信息汇总": DAILY_INFO_RE,
        "小作文": ESSAY_RE,
        "宏观分析": MACRO_ANALYSIS_RE,
        "市场热点": MARKET_SERIES_RE,
        "投资复盘": REVIEW_SERIES_RE,
    }
    pattern = patterns[category]
    if not pattern.match(stem):
        issues.append(
            Issue(
                "warning",
                "series_bad_name",
                rel,
                f"{category} 文件名不符合该序列的独立命名规则。",
                "保留日期/事件序列语义，避免 source slug 或普通概念名混入。",
            )
        )
    if GENERATED_PREFIX_RE.match(stem) and category not in {"市场热点"}:
        issues.append(
            Issue(
                "warning",
                "series_generated_slug",
                rel,
                "序列页仍带生成器/source slug。",
                "改为日期/事件命名，原 source id 写入 frontmatter 或来源锚点。",
            )
        )
    return issues


def audit_concept(path: Path, root: Path, category: str) -> list[Issue]:
    rel = rel_posix(path, root)
    parts = path.relative_to(root).parts
    stem = path.stem
    issues: list[Issue] = []
    if len(parts) != 2:
        issues.append(
            Issue(
                "error",
                "concept_nested_path",
                rel,
                "Finance 非个股 compiled 应为 compiled/<大类>/<概念>.md，不应继续使用子目录。",
                f"合并或移动到 compiled/{category}/<概念>.md。",
            )
        )
    if path.name in {"README.md", "index.md", "log.md"}:
        issues.append(
            Issue(
                "warning",
                "concept_index_or_readme",
                rel,
                "大类目录内索引/说明页会污染概念页集合。",
                "重建根索引后移除或归档该文件。",
            )
        )
    if GENERATED_PREFIX_RE.match(stem):
        issues.append(
            Issue(
                "warning",
                "concept_generated_slug",
                rel,
                "生成器/source slug 不应作为长期概念页文件名。",
                f"抽取并合并到 compiled/{category}/<概念>.md。",
            )
        )
    if DATE_RE.match(stem) or WEEK_RE.match(stem) or DATE_PREFIX_RE.match(stem):
        issues.append(
            Issue(
                "info",
                "concept_date_series",
                rel,
                "普通概念目录里存在日期/周度序列页。",
                "若是每日汇总、复盘、市场热点或小作文，应迁到对应独立序列目录；否则合并进概念页时间线。",
            )
        )
    if CONCEPT_NOISE_RE.search(stem):
        issues.append(
            Issue(
                "warning",
                "concept_noisy_name",
                rel,
                "文件名包含来源/导入/临时噪声。",
                "重命名为稳定概念名，或合并成功后移除源页。",
            )
        )
    return issues


def audit_file(path: Path, root: Path) -> list[Issue]:
    rel = rel_posix(path, root)
    parts = path.relative_to(root).parts
    issues: list[Issue] = []
    if len(parts) == 1:
        if path.name not in ROOT_ALLOWLIST:
            issues.append(
                Issue(
                    "warning",
                    "root_unexpected_file",
                    rel,
                    "compiled 根目录只应保留 index.md/log.md 这类总入口。",
                    "移动到具体大类或归档。",
                )
            )
        return issues
    category = parts[0]
    if category in MISSPELLED_DOT_DIRS:
        issues.append(
            Issue(
                "warning",
                "misspelled_quarantine",
                rel,
                "发现拼写错误的隔离目录 .qurantine。",
                "统一为 .quarantine，空目录可删除。",
            )
        )
        return issues
    if category == ".quarantine":
        target = ""
        if len(parts) >= 4 and parts[2] in VALID_TOP_CATEGORIES:
            target = f"{parts[2]}/{path.name}"
        issues.append(
            Issue(
                "error",
                "deprecated_quarantine_path",
                rel,
                "compiled 不再使用 quarantine 目录；其中内容需重新提取并二次编译到允许大类目录。",
                "重新提取内容，合并到 canonical wiki；确认成功后删除 quarantine 源页。",
                target=target,
                evidence={"category": category},
            )
        )
        return issues
    if category.startswith("."):
        return issues
    if category not in VALID_TOP_CATEGORIES:
        issues.append(
            Issue(
                "error",
                "disallowed_top_category",
                rel,
                "顶层大类不在 finance compiled 严格允许列表中。",
                "重新提取内容并二次编译/归类到允许的大类目录。",
                target=TOP_CATEGORY_REDIRECTS.get(category, ""),
                evidence={"category": category},
            )
        )
    if category == STOCK_CATEGORY:
        issues.extend(audit_stock(path, root))
    elif category in SPECIAL_SERIES_CATEGORIES:
        issues.extend(audit_special_series(path, root, category))
    else:
        issues.extend(audit_concept(path, root, category))
    fm = read_frontmatter(path)
    fm_category = str(fm.get("category") or "").strip()
    if fm_category and category not in {fm_category, "宏观研究"}:
        # 宏观分析 is currently an alias routed under 宏观研究 in older pipelines.
        if not (category == "宏观研究" and fm_category == "宏观分析"):
            issues.append(
                Issue(
                    "info",
                    "frontmatter_category_mismatch",
                    rel,
                    "frontmatter category 与路径分类不一致。",
                    "确认是路径漂移还是 frontmatter 未刷新。",
                    evidence={"path_category": category, "frontmatter_category": fm_category},
                )
            )
    return issues


def build_duplicate_issues(paths: list[Path], root: Path) -> list[Issue]:
    by_code: dict[str, list[Path]] = defaultdict(list)
    by_hash: dict[str, list[Path]] = defaultdict(list)
    for path in paths:
        parts = path.relative_to(root).parts
        if not parts or parts[0] != STOCK_CATEGORY:
            continue
        code, kind = classify_stock_name(path.name)
        if code and kind in STOCK_SUBDIR_BY_MARKET:
            by_code[code].append(path)
        try:
            by_hash[sha256(path)].append(path)
        except OSError:
            continue
    issues: list[Issue] = []
    for code, group in sorted(by_code.items()):
        if len(group) <= 1:
            continue
        paths_rel = [rel_posix(path, root) for path in sorted(group)]
        canonical = choose_stock_canonical(group)
        issues.append(
            Issue(
                "error",
                "duplicate_stock_code",
                paths_rel[0],
                f"同一股票代码存在 {len(group)} 个 compiled 个股页。",
                "合并到 canonical 个股页，确认成功后移除其余源页。",
                target=rel_posix(canonical, root) if canonical else "",
                evidence={"stock_code": code, "paths": paths_rel},
            )
        )
    for digest, group in sorted(by_hash.items()):
        if len(group) <= 1:
            continue
        paths_rel = [rel_posix(path, root) for path in sorted(group)]
        issues.append(
            Issue(
                "warning",
                "duplicate_content_hash",
                paths_rel[0],
                f"完全相同内容出现 {len(group)} 份。",
                "保留最稳定路径，其余在 hash 校验后可直接移除。",
                target=paths_rel[0],
                evidence={"sha256": digest, "paths": paths_rel},
            )
        )
    return issues


def build_cleanup_candidates(issues: list[Issue]) -> list[CleanupCandidate]:
    candidates: list[CleanupCandidate] = []
    seen: set[tuple[str, tuple[str, ...], str]] = set()
    for issue in issues:
        evidence = issue.evidence or {}
        if issue.code == "duplicate_stock_code":
            paths = [str(path) for path in evidence.get("paths") or []]
            target = issue.target
            sources = [path for path in paths if path != target]
            if not sources or not target:
                continue
            action = "merge_stock_duplicates"
            key = (action, tuple(sorted(sources)), target)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                CleanupCandidate(
                    action=action,
                    confidence="medium",
                    source_paths=sources,
                    target_path=target,
                    reason=f"同一股票代码 {evidence.get('stock_code')} 存在多篇 compiled。",
                    requires_merge=True,
                    issue_codes=["duplicate_stock_code", "stock_sector_suffix"],
                )
            )
        elif issue.code == "duplicate_content_hash":
            paths = [str(path) for path in evidence.get("paths") or []]
            if len(paths) <= 1:
                continue
            target = issue.target or paths[0]
            sources = [path for path in paths if path != target]
            action = "exact_duplicate_covered"
            key = (action, tuple(sorted(sources)), target)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                CleanupCandidate(
                    action=action,
                    confidence="high",
                    source_paths=sources,
                    target_path=target,
                    reason="文件内容 hash 完全一致，目标页已覆盖源页内容。",
                    requires_merge=False,
                    issue_codes=["duplicate_content_hash"],
                )
            )
        elif issue.code in {"concept_generated_slug", "stock_generated_slug"}:
            action = "merge_generated_slug"
            key = (action, (issue.path,), issue.target)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                CleanupCandidate(
                    action=action,
                    confidence="low",
                    source_paths=[issue.path],
                    target_path=issue.target,
                    reason="compiled 文件名仍是生成器/source slug。",
                    requires_merge=True,
                    issue_codes=[issue.code],
                )
            )
        elif issue.code == "disallowed_top_category":
            target = issue.target
            action = "reextract_disallowed_top_category"
            key = (action, (issue.path,), target)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                CleanupCandidate(
                    action=action,
                    confidence="medium",
                    source_paths=[issue.path],
                    target_path=target,
                    reason="顶层大类目录不符合严格目录规则。",
                    requires_merge=True,
                    issue_codes=[issue.code],
                )
            )
        elif issue.code == "deprecated_quarantine_path":
            target = issue.target
            action = "reextract_deprecated_quarantine_path"
            key = (action, (issue.path,), target)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                CleanupCandidate(
                    action=action,
                    confidence="medium" if target else "low",
                    source_paths=[issue.path],
                    target_path=target,
                    reason="历史 quarantine 内容需重新提取归类，不再保留 quarantine 目录。",
                    requires_merge=True,
                    issue_codes=[issue.code],
                )
            )
        elif issue.code in {"concept_nested_path", "series_nested_path", "stock_nested_path"}:
            action = "flatten_or_merge_nested_path"
            key = (action, (issue.path,), issue.target)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                CleanupCandidate(
                    action=action,
                    confidence="low",
                    source_paths=[issue.path],
                    target_path=issue.target,
                    reason="compiled 目录存在二级及以下页面。",
                    requires_merge=True,
                    issue_codes=[issue.code],
                )
            )
        elif issue.code in {"concept_index_or_readme", "stock_index_or_readme"}:
            action = "review_index_or_readme"
            key = (action, (issue.path,), "")
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                CleanupCandidate(
                    action=action,
                    confidence="medium",
                    source_paths=[issue.path],
                    reason="目录内索引/说明页不属于稳定知识页。",
                    requires_merge=False,
                    issue_codes=[issue.code],
                )
            )
    return candidates


def choose_stock_canonical(group: list[Path]) -> Path | None:
    def score(path: Path) -> tuple[int, int, str]:
        stem = path.stem
        code, kind = classify_stock_name(path.name)
        penalty = 0
        expected_subdir = STOCK_SUBDIR_BY_MARKET.get(kind)
        try:
            rel_parts = path.relative_to(DEFAULT_ROOT).parts
            path_subdir = rel_parts[1] if len(rel_parts) == 3 and rel_parts[0] == STOCK_CATEGORY else ""
        except ValueError:
            path_subdir = path.parent.name if path.parent.name in STOCK_MARKET_SUBDIRS else ""
        if expected_subdir is None:
            penalty += 10
        elif path_subdir != expected_subdir:
            penalty += 10
        if SECTOR_SUFFIX_RE.search(stem):
            penalty += 5
        if GENERATED_PREFIX_RE.match(stem):
            penalty += 20
        if re.search(r"-\d{4}", stem):
            penalty += 3
        return (penalty, len(path.name), path.as_posix())

    return sorted(group, key=score)[0] if group else None


def collect_directory_issues(root: Path, include_quarantine: bool) -> list[Issue]:
    issues: list[Issue] = []
    for path in sorted(root.rglob("*")):
        if not path.is_dir():
            continue
        rel = rel_posix(path, root)
        if rel == ".":
            continue
        parts = path.relative_to(root).parts
        if any(part in DOT_DIR_ALLOWLIST for part in parts):
            continue
        if not include_quarantine and any(part.startswith(".") and part != ".quarantine" for part in parts):
            continue
        if parts[0] in MISSPELLED_DOT_DIRS:
            issues.append(
                Issue(
                    "warning",
                    "misspelled_quarantine_dir",
                    rel,
                    "发现拼写错误的隔离目录 .qurantine。",
                    "统一为 .quarantine；若为空可删除。",
                )
            )
        if parts[0] == ".quarantine":
            continue
        if parts[0].startswith("."):
            continue
        allowed_market_stock_dir = len(parts) == 2 and parts[0] == STOCK_CATEGORY and parts[1] in STOCK_MARKET_SUBDIRS
        if len(parts) > 1 and not allowed_market_stock_dir:
            issues.append(
                Issue(
                    "warning",
                    "nested_directory",
                    rel,
                    "compiled 目录存在二级及以下子目录。",
                    "按规则收敛到 compiled/<大类>/<页面>.md；个股分析市场子目录除外。",
                )
            )
    return issues


def write_outputs(
    issues: list[Issue],
    files: list[Path],
    candidates: list[CleanupCandidate],
    root: Path,
    report_dir: Path,
) -> dict[str, Path]:
    report_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = report_dir / "finance-compiled-naming-issues.jsonl"
    candidates_path = report_dir / "finance-compiled-cleanup-candidates.jsonl"
    summary_path = report_dir / "finance-compiled-naming-summary.md"
    with manifest_path.open("w", encoding="utf-8") as fp:
        for issue in issues:
            fp.write(json.dumps(asdict(issue), ensure_ascii=False, sort_keys=True) + "\n")
    with candidates_path.open("w", encoding="utf-8") as fp:
        for candidate in candidates:
            fp.write(json.dumps(asdict(candidate), ensure_ascii=False, sort_keys=True) + "\n")

    severity_counts = Counter(issue.severity for issue in issues)
    code_counts = Counter(issue.code for issue in issues)
    candidate_counts = Counter(candidate.action for candidate in candidates)
    top_category_counts = Counter(path.relative_to(root).parts[0] if len(path.relative_to(root).parts) > 1 else "." for path in files)
    now = datetime.now().isoformat(timespec="seconds")
    lines = [
        "# Finance compiled naming audit",
        "",
        f"- generated_at: {now}",
        f"- root: `{root}`",
        f"- files_scanned: {len(files)}",
        f"- issues_total: {len(issues)}",
        f"- cleanup_candidates: {len(candidates)}",
        "",
        "## Severity",
    ]
    for key, count in sorted(severity_counts.items()):
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## Issue Codes"])
    for key, count in code_counts.most_common():
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## Cleanup Candidates"])
    for key, count in candidate_counts.most_common():
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## Files By Top Category"])
    for key, count in top_category_counts.most_common():
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## Top Examples"])
    for issue in issues[:80]:
        lines.append(f"- [{issue.severity}] `{issue.code}` `{issue.path}` — {issue.message}")
    summary_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return {"manifest": manifest_path, "candidates": candidates_path, "summary": summary_path}


def run(root: Path, report_dir: Path, include_quarantine: bool) -> tuple[list[Issue], list[Path], dict[str, Path]]:
    files = [
        path
        for path in sorted(root.rglob("*.md"))
        if path.is_file() and not should_skip(path, root, include_quarantine)
    ]
    issues: list[Issue] = []
    issues.extend(collect_directory_issues(root, include_quarantine))
    for path in files:
        issues.extend(audit_file(path, root))
    issues.extend(build_duplicate_issues(files, root))
    issues.sort(key=lambda item: (item.severity, item.code, item.path))
    candidates = build_cleanup_candidates(issues)
    outputs = write_outputs(issues, files, candidates, root, report_dir)
    return issues, files, outputs


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit finance compiled wiki naming rules.")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--include-quarantine", action="store_true")
    parser.add_argument("--json", action="store_true", help="Print machine-readable summary.")
    args = parser.parse_args()

    root = args.root.resolve()
    if not root.exists():
        raise SystemExit(f"missing compiled root: {root}")
    issues, files, outputs = run(root, args.report_dir.resolve(), args.include_quarantine)
    summary = {
        "root": str(root),
        "files_scanned": len(files),
        "issues_total": len(issues),
        "severity_counts": dict(Counter(issue.severity for issue in issues)),
        "issue_counts": dict(Counter(issue.code for issue in issues)),
        "manifest": str(outputs["manifest"]),
        "cleanup_candidates": str(outputs["candidates"]),
        "summary": str(outputs["summary"]),
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"files_scanned={summary['files_scanned']}")
        print(f"issues_total={summary['issues_total']}")
        print(f"manifest={summary['manifest']}")
        print(f"summary={summary['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
