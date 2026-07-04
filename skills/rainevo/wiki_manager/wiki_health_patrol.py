#!/usr/bin/env python3
"""Wiki 健康度巡检 — macraw/macwiki 规则合规只读巡检。

设计目标：把散落在 wiki_manager 各模块里的检查能力，统一成一条只读巡检流水线，
可手跑也可被 cron（scripts/cron/no_agent/wiki-health-patrol.sh）调用。

覆盖 7 条规则：
  R1 macwiki 根目录只有法定域 (ai/finance/reading)
  R2 compiled 板块清单 == yaml domain_categories (classification-alignment)
  R3 compiled 文件 category 字段 == 所在目录名 (复用 linter.lint_domain)
  R4 raw 源完整性 (复用 wiki_consistency_check, canonical_stock 范围)
  R5 macraw raw 野目录 (合法集 = domain_categories ∪ source_category_map.keys)
  R6 canonical_stock 必备 section (复用 wiki_compiled_quality_audit)
  R7 compiled 板块 == prompts 一一对应 (复用 prompt_template_audit)

只读：不 mv/rm/写任何 vault 文件，只写 logs/wiki_health/ 报告。

健壮性：core.py 会拉起重量级 compiler.py 依赖链。规则 1/2/3/5 只依赖轻量
_shared + classification + linter；规则 4/6/7 用防御性 try-import，单模块挂掉
→ 该规则标 status="skipped"，不影响整体巡检和 exit code。

exit code: 0=全合规 / 1=有 high 或 warning 异常（巡检成功完成）/ 2=巡检自身致命故障
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# 让 `python -m skills.rainevo.wiki_manager.wiki_health_patrol` 与直接运行都能解析包路径
_WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(_WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(_WORKSPACE_ROOT))

# 轻量依赖（规则 1/2/3/5）——core.py 会触发 compiler.py 重链，这里绕开它
from skills.rainevo.wiki_manager._shared import (  # noqa: E402
    WIKI_ROOT,
    RAW_ROOT,
    WORKSPACE_ROOT,
    get_domain_config,
)
from skills.rainevo.wiki_manager.classification import (  # noqa: E402
    get_classification_rules,
)
from skills.rainevo.wiki_manager.linter import lint_domain  # noqa: E402

# 防御性 import（规则 4/6/7）——任一失败只降级该规则
try:
    from skills.rainevo.wiki_manager.wiki_consistency_check import (
        DomainContext as _ConsistencyCtx,
    )
    from skills.rainevo.wiki_manager.wiki_consistency_check import (
        collect_raw_refs,
        raw_ref_exists,
    )
    _HAS_CONSISTENCY = True
except Exception:  # pragma: no cover - 依赖降级
    _HAS_CONSISTENCY = False

try:
    from skills.rainevo.wiki_manager.wiki_compiled_quality_audit import (
        audit_compiled_paths,
    )
    _HAS_COMPILED_AUDIT = True
except Exception:  # pragma: no cover - 依赖降级
    _HAS_COMPILED_AUDIT = False

try:
    from skills.rainevo.wiki_manager.prompt_template_audit import (
        audit_prompt_templates,
    )
    _HAS_PROMPT_AUDIT = True
except Exception:  # pragma: no cover - 依赖降级
    _HAS_PROMPT_AUDIT = False


# ── 法定枚举 ──────────────────────────────────────────────────────────────
# 代码现状（core.py / cleanup_orphans.py / wiki_compile_router.py）只认三元组，
# 没有 note。SKILL.md 把 note 列为法定是文档债务，巡检以代码为准。
LEGAL_DOMAINS: tuple[str, ...] = ("ai", "finance", "reading")
# 根目录合法条目：法定域 + 系统/同步产物（git/obsidian/坚果云/meta）
# meta 文件（hot/index/log）由 update_hot_index.py 系统维护，SKILL 明确保留，不算非法
META_FILES_AT_ROOT = {"hot.md", "index.md", "log.md"}
ALLOWED_ROOT_DIRS = (
    set(LEGAL_DOMAINS)
    | {".git", ".obsidian", ".DS_Store", ".gitignore", "gbrain.yml"}
    | META_FILES_AT_ROOT
)

# 每规则 issues 截断上限（报告里只保留样本，避免 JSON 膨胀；完整统计在 counts）
ISSUES_SAMPLE_LIMIT = 20

# 个股分析下的市场子目录（commit 0b7d656 设计，与 state_index.py 第 208 行同源）
# 这些是 个股分析/ 的合法二级结构，其文件 category=<市场名> 是正确的 prompt 分流标记
FINANCE_STOCK_MARKET_SUBDIRS = frozenset({"港股", "北交所", "美股和其他", "台湾股"})

# 历史废弃 raw 分类目录（已物理删除/合并）→ canonical_stock 的 raw 实际都在 个股分析/
# frontmatter 里残留的这些路径是假缺失，下次重编会自动修复。
# 巡检层做别名解析避免假阳性刷屏，但会单独统计 legacy_alias_resolved 提示债务。
LEGACY_RAW_DIR_ALIAS = {
    "投资复盘": "个股分析",
    "archive": "个股分析",
    "archive/个股分析_empty": "个股分析",
    "研报政策": "个股分析",
    "行业研究": "个股分析",
}


# ── 数据结构 ──────────────────────────────────────────────────────────────
@dataclass
class RuleResult:
    rule: str
    severity: str  # high | warning | info
    passed: bool
    status: str = "ok"  # ok | skipped | error
    issues: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── 工具 ──────────────────────────────────────────────────────────────────
def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _today_str() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _iter_compiled_md(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(p for p in root.rglob("*.md") if p.is_file())


def _parse_index_categories(index_path: Path) -> list[str]:
    """解析 index.md `## 编译板块（compiled）` 下的 wiki 链接列表。

    照搬 classification-alignment-gate.md 已验证的正则：
    `- [[<板块>/|<板块>]]（N篇）` → 取 path 段的板块名。
    """
    if not index_path.exists():
        return []
    content = index_path.read_text(encoding="utf-8", errors="replace")
    in_compiled = False
    cats: list[str] = []
    for line in content.split("\n"):
        if line.strip().startswith("## 编译板块"):
            in_compiled = True
            continue
        if in_compiled:
            m = re.match(r"- \[\[.*?([^/]+)/\|", line)
            if m:
                cats.append(m.group(1).strip())
            elif line.strip().startswith("## ") and "编译板块" not in line:
                break
    return cats


def _list_root_all(root: Path) -> list[str]:
    """包括隐藏条目（用于发现 .git 之外的野隐藏目录）。"""
    if not root.exists():
        return []
    return sorted(entry.name for entry in root.iterdir())


def _scan_raw_subdirs(domain: str) -> list[str]:
    raw_domain = RAW_ROOT / domain / "raw"
    if not raw_domain.exists():
        return []
    return sorted(
        entry.name for entry in raw_domain.iterdir() if entry.is_dir()
    )


# ── 规则实现 ──────────────────────────────────────────────────────────────
def rule_r1_root_legal_domains(domains: list[str]) -> RuleResult:
    """R1: macwiki 根目录只允许 ai/finance/reading（代码三元组）+ 系统/同步产物。"""
    issues: list[dict[str, Any]] = []
    actual = _list_root_all(WIKI_ROOT)
    illegal = [name for name in actual if name not in ALLOWED_ROOT_DIRS]
    for name in illegal:
        kind = "file" if (WIKI_ROOT / name).is_file() else "dir"
        issues.append({"name": name, "kind": kind})

    # note 域债务：SKILL 写 note 法定，但代码/磁盘无
    detail_parts: list[str] = []
    if "note" not in actual:
        detail_parts.append(
            "SKILL.md 列 note 为法定域但代码(_shared/core/cleanup_orphans)与磁盘均无 note 目录 —— 文档债务，巡检以代码三元组为准"
        )

    passed = not illegal
    illegal_files = [n for n in illegal if (WIKI_ROOT / n).is_file()]
    illegal_dirs = [n for n in illegal if (WIKI_ROOT / n).is_dir()]
    counts = {
        "actual_entries": len(actual),
        "illegal_entries": len(illegal),
        "illegal_files": illegal_files,
        "illegal_dirs": illegal_dirs,
        "legal_domains_present": [d for d in LEGAL_DOMAINS if (WIKI_ROOT / d).exists()],
    }
    return RuleResult(
        rule="R1_root_legal_domains",
        severity="high",
        passed=passed,
        issues=issues[:ISSUES_SAMPLE_LIMIT],
        counts=counts,
        detail="; ".join(detail_parts) if detail_parts else "",
    )


def rule_r2_classification_alignment(domains: list[str]) -> RuleResult:
    """R2: index.md 编译板块 == yaml domain_categories，逐域校验。"""
    rules = get_classification_rules()
    issues: list[dict[str, Any]] = []
    per_domain: dict[str, dict[str, Any]] = {}
    for domain in domains:
        config = get_domain_config(domain)
        index_cats = sorted(_parse_index_categories(config.root_index))
        yaml_cats = sorted(rules.domain_categories(domain))
        only_index = sorted(set(index_cats) - set(yaml_cats))
        only_yaml = sorted(set(yaml_cats) - set(index_cats))
        aligned = index_cats == yaml_cats
        per_domain[domain] = {
            "index_count": len(index_cats),
            "yaml_count": len(yaml_cats),
            "aligned": aligned,
            "only_in_index": only_index,
            "only_in_yaml": only_yaml,
        }
        if not aligned:
            issues.append({
                "domain": domain,
                "only_in_index": only_index,
                "only_in_yaml": only_yaml,
                "index_cats": index_cats,
                "yaml_cats": yaml_cats,
            })
    passed = not issues
    return RuleResult(
        rule="R2_classification_alignment",
        severity="high",
        passed=passed,
        issues=issues,
        counts={"per_domain": per_domain},
    )


def _is_market_subdir_exception(issue: dict[str, Any]) -> bool:
    """判断一个 linter category mismatch 是否属于市场子目录合法例外。

    linter issue 形如 {"path": "个股分析/北交所/x.md", "issue": "category mismatch: fm=北交所 dir=个股分析"}。
    合法例外：path 在 个股分析/<市场>/ 下，且 fm 值（frontmatter category）== 该市场名。
    """
    path = str(issue.get("path", ""))
    issue_text = str(issue.get("issue", ""))
    # 仅 个股分析/<市场>/ 路径
    parts = path.split("/")
    if len(parts) < 2 or parts[0] != "个股分析":
        return False
    market = parts[1]
    if market not in FINANCE_STOCK_MARKET_SUBDIRS:
        return False
    # 解析 fm 值：issue 文本 "category mismatch: fm=<val> dir=<dir>"
    m = re.search(r"fm=(\S+)", issue_text)
    if not m:
        return False
    return m.group(1) == market


def rule_r3_category_matches_dir(domains: list[str]) -> RuleResult:
    """R3: compiled 文件 category 字段 == 所在目录名。复用 linter.lint_domain。

    linter.lint_all() 只跑 ai/finance，这里显式补 reading。
    """
    issues: list[dict[str, Any]] = []
    per_domain: dict[str, Any] = {}
    grand_mismatch_count = 0
    for domain in domains:
        config = get_domain_config(domain)
        result = lint_domain(config)
        cat_issues = [
            i for i in result.get("issues", [])
            if "category mismatch" in str(i.get("issue", ""))
        ]
        # 排除 market subdir 例外：个股分析/<市场>/x.md 的 category=<市场> 是
        # 合法的二级结构（commit 0b7d656 设计，state_index.py 第 208 行同源定义）。
        # linter 用 rel_parts[0]=个股分析 比对，会把 category=北交所 误判为 mismatch。
        cat_issues = [i for i in cat_issues if not _is_market_subdir_exception(i)]
        market_excluded = (
            len([i for i in result.get("issues", [])
                 if "category mismatch" in str(i.get("issue", ""))
                 and _is_market_subdir_exception(i)])
        )
        # 按不匹配模式聚合计数（如 fm=概念题材 dir=AI算力 的文件数）
        from collections import Counter
        pattern_counts = Counter(
            str(i.get("issue", "")) for i in cat_issues
        )
        per_domain[domain] = {
            "ok": result.get("ok", False),
            "total_issues": len(result.get("issues", [])),
            "category_mismatch_count": len(cat_issues),
            "market_subdir_exempt": market_excluded,
            "mismatch_patterns": dict(pattern_counts.most_common(10)),
        }
        grand_mismatch_count += len(cat_issues)
        # 只保留样本进 issues（每域最多 ISSUES_SAMPLE_LIMIT 条）
        for i in cat_issues:
            if len(issues) < ISSUES_SAMPLE_LIMIT:
                issues.append({"domain": domain, **i})
    passed = grand_mismatch_count == 0
    return RuleResult(
        rule="R3_category_matches_dir",
        severity="warning",
        passed=passed,
        issues=issues,
        counts={"per_domain": per_domain},
    )


def _strip_raw_segment(path: Path) -> Path:
    """Dual Vault 布局漂移修复：去掉路径里的 `raw/` 段。

    旧架构 raw 在 `<domain>/raw/<板块>/x.md`，新 Dual Vault 架构 raw 在
    `macraw/<domain>/<板块>/x.md`（`raw/` 段被板块名替代）。compiled frontmatter
    里残留的 raw_ref 仍带 `raw/` 段，导致 macraw 候选全 miss（假阳性）。
    去掉 `raw/` 段后才能命中 macraw 实际布局。无 `raw/` 段则原样返回。
    """
    parts = path.parts
    if "raw" in parts:
        idx = parts.index("raw")
        return Path(*parts[:idx], *parts[idx + 1:])
    return path


def _resolve_raw_ref(raw_ref: str, ctx: "_ConsistencyCtx") -> tuple[bool, str]:
    """解析 raw_ref 是否存在，返回 (exists, how)。

    how ∈ {"direct", "macraw", "legacy_alias", "missing"}：
      direct       — 共享函数原候选命中
      macraw       — 补 macraw 实际布局后命中
      legacy_alias — 废弃目录别名解析后命中（投资复盘/archive→个股分析，债务）
      missing      — 真缺失
    """
    if raw_ref_exists(raw_ref, ctx):
        return True, "direct"
    path = Path(raw_ref).expanduser()
    if path.is_absolute():
        return False, "missing"
    ref_str = str(path)
    stripped = _strip_raw_segment(path)
    # macraw 实际布局候选：原路径 + 去 raw/ 段 + basename
    candidates = [
        RAW_ROOT / path,
        RAW_ROOT / stripped,
        RAW_ROOT / path.name,
        RAW_ROOT.parent / "macraw" / path,
        RAW_ROOT.parent / "macraw" / stripped,
    ]
    if any(c.exists() for c in candidates):
        return True, "macraw"
    # 废弃目录别名（仅 canonical_stock 场景，raw 实际在 个股分析/）
    for legacy, real in LEGACY_RAW_DIR_ALIAS.items():
        seg = f"raw/{legacy}/"
        if seg in ref_str:
            aliased = ref_str.replace(seg, f"raw/{real}/")
            aliased_path = Path(aliased)
            aliased_stripped = _strip_raw_segment(aliased_path)
            alias_candidates = [
                RAW_ROOT / aliased_path,
                RAW_ROOT / aliased_stripped,
                RAW_ROOT / aliased_path.name,
            ]
            if any(c.exists() for c in alias_candidates):
                return True, "legacy_alias"
    return False, "missing"


def _raw_ref_exists_with_macraw(raw_ref: str, ctx: "_ConsistencyCtx") -> bool:
    """raw_ref_exists 的本地包装：兼容 macraw 布局 + 废弃目录别名。

    原函数只试 macwiki 路径；这里补 macraw 候选 + 历史废弃目录别名解析，
    避免 canonical_stock 的假阳性刷屏（废弃路径下次重编自动修复）。
    """
    exists, _ = _resolve_raw_ref(raw_ref, ctx)
    return exists


def rule_r4_raw_integrity(domains: list[str]) -> RuleResult:
    """R4: compiled 引用的 raw 源文件存在（canonical_stock 范围，复用 consistency_check）。"""
    if not _HAS_CONSISTENCY:
        return RuleResult(
            rule="R4_raw_integrity",
            severity="warning",
            passed=False,
            status="skipped",
            detail="wiki_consistency_check 模块不可用，降级跳过",
        )
    from skills.rainevo.wiki_manager._shared import load_markdown

    issues: list[dict[str, Any]] = []
    per_domain: dict[str, Any] = {}
    grand_missing_total = 0
    for domain in domains:
        config = get_domain_config(domain)
        compiled_files = _iter_compiled_md(config.compiled_dir)
        ctx = _ConsistencyCtx(
            config=config,
            raw_files=_iter_compiled_md(config.raw_dir),
            compiled_files=compiled_files,
            state=None,
        )
        domain_missing_total = 0
        domain_legacy_alias = 0
        scanned = 0
        files_with_missing = 0
        for path in compiled_files:
            fm, body = load_markdown(path)
            if fm.get("page_kind") != "canonical_stock":
                continue
            scanned += 1
            refs = collect_raw_refs(fm, body)
            # 用 _resolve_raw_ref 区分真缺失 vs 废弃路径别名
            truly_missing = []
            for r in refs:
                exists, how = _resolve_raw_ref(r, ctx)
                if not exists:
                    truly_missing.append(r)
                elif how == "legacy_alias":
                    domain_legacy_alias += 1
            if truly_missing:
                domain_missing_total += len(truly_missing)
                files_with_missing += 1
                if len(issues) < ISSUES_SAMPLE_LIMIT:
                    issues.append({
                        "domain": domain,
                        "compiled": str(path.relative_to(WORKSPACE_ROOT)) if WORKSPACE_ROOT in path.parents else str(path),
                        "missing_count": len(truly_missing),
                        "sample_missing": truly_missing[:3],
                    })
        grand_missing_total += domain_missing_total
        per_domain[domain] = {
            "canonical_stock_scanned": scanned,
            "files_with_missing_refs": files_with_missing,
            "missing_ref_files_total": domain_missing_total,
            "legacy_alias_resolved": domain_legacy_alias,
        }
    passed = grand_missing_total == 0
    total_legacy = sum(d.get("legacy_alias_resolved", 0) for d in per_domain.values())
    detail = ""
    if total_legacy > 0:
        detail = (
            f"{total_legacy} 个 raw 引用指向历史废弃目录(投资复盘/archive等)，"
            f"raw 实际在 个股分析/ —— 假缺失，下次重编自动修复，已从 missing 排除"
        )
    return RuleResult(
        rule="R4_raw_integrity",
        severity="warning",
        passed=passed,
        issues=issues,
        counts={"per_domain": per_domain},
        detail=detail,
    )


def rule_r5_macraw_wild_dirs(domains: list[str]) -> RuleResult:
    """R5: macraw/<domain>/raw 下不应有未映射的野目录。

    合法集 = domain_categories(domain) ∪ source_category_map(domain).keys()
    注意：source_category_map 里的活跃映射目录（知识星球/其他新闻等）算合法，不误报。
    """
    rules = get_classification_rules()
    issues: list[dict[str, Any]] = []
    per_domain: dict[str, Any] = {}
    for domain in domains:
        actual = _scan_raw_subdirs(domain)
        if not actual:
            per_domain[domain] = {"raw_subdirs": [], "wild": []}
            continue
        legal = set(rules.domain_categories(domain))
        legal |= set(rules.domain_source_category_map(domain).keys())
        wild = [d for d in actual if d not in legal]
        per_domain[domain] = {
            "raw_subdir_count": len(actual),
            "legal_set_size": len(legal),
            "wild_count": len(wild),
            "wild": wild,
            "legal_mapped": sorted(legal),
        }
        for d in wild:
            issues.append({"domain": domain, "wild_dir": d})
    passed = not issues
    return RuleResult(
        rule="R5_macraw_wild_dirs",
        severity="high",
        passed=passed,
        issues=issues,
        counts={"per_domain": per_domain},
    )


def rule_r6_canonical_stock_sections(domains: list[str]) -> RuleResult:
    """R6: canonical_stock 必备 section (## 摘要 + ## 来源/资料来源)。复用 compiled_quality_audit。"""
    if not _HAS_COMPILED_AUDIT:
        return RuleResult(
            rule="R6_canonical_stock_sections",
            severity="warning",
            passed=False,
            status="skipped",
            detail="wiki_compiled_quality_audit 模块不可用，降级跳过",
        )
    paths_by_domain: dict[str, list[Path]] = {}
    for domain in domains:
        config = get_domain_config(domain)
        paths_by_domain[domain] = _iter_compiled_md(config.compiled_dir)
    report = audit_compiled_paths(paths_by_domain)
    all_issues = report.get("issues", [])
    # 按问题类型聚合计数，issues 只保留样本
    from collections import Counter
    type_counts = Counter(i.get("type", "unknown") for i in all_issues)
    return RuleResult(
        rule="R6_canonical_stock_sections",
        severity="warning",
        passed=report.get("ok", True),
        issues=all_issues[:ISSUES_SAMPLE_LIMIT],
        counts={
            "summary": report.get("summary", {}),
            "issues_total": len(all_issues),
            "by_type": dict(type_counts),
        },
    )


def rule_r7_prompt_coverage() -> RuleResult:
    """R7: compiled 板块与 prompts 一一对应。复用 prompt_template_audit。"""
    if not _HAS_PROMPT_AUDIT:
        return RuleResult(
            rule="R7_prompt_coverage",
            severity="warning",
            passed=False,
            status="skipped",
            detail="prompt_template_audit 模块不可用，降级跳过",
        )
    report = audit_prompt_templates()
    return RuleResult(
        rule="R7_prompt_coverage",
        severity="warning",
        passed=report.get("ok", True),
        issues=report.get("issues", []),
        counts={"summary": report.get("summary", {})},
    )


def rule_r8_manifest_freshness() -> RuleResult:
    """R8 (info): finance_compiled_manifest.json 新鲜度（非门禁，仅信息）。"""
    manifest = WORKSPACE_ROOT / "state" / "rainevo_reading" / "finance_compiled_manifest.json"
    if not manifest.exists():
        return RuleResult(
            rule="R8_manifest_freshness",
            severity="info",
            passed=True,
            status="ok",
            detail=f"manifest 不存在: {manifest}",
        )
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        generated_at = str(data.get("generated_at") or "")
        count = data.get("count")
        # 解析日期判断天数
        age_days: int | None = None
        if generated_at:
            # 规整为秒级精度的 iso 时间戳（去掉可能的微秒后缀），再统一按 ISO 解析
            normalized = generated_at.replace(" ", "T").split(".")[0]
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
                try:
                    gen_dt = datetime.strptime(normalized, fmt).replace(tzinfo=timezone.utc)
                    age_days = (datetime.now(timezone.utc) - gen_dt).days
                    break
                except ValueError:
                    continue
        stale = age_days is not None and age_days > 7
        return RuleResult(
            rule="R8_manifest_freshness",
            severity="info",
            passed=not stale,
            status="ok",
            counts={
                "generated_at": generated_at,
                "age_days": age_days,
                "count": count,
                "stale_threshold_days": 7,
            },
            detail=f"manifest age={age_days}d (>7d 视为过期)" if stale else f"manifest age={age_days}d",
        )
    except Exception as exc:
        return RuleResult(
            rule="R8_manifest_freshness",
            severity="info",
            passed=True,
            status="error",
            detail=f"manifest 解析失败: {exc}",
        )


# ── 编排 ──────────────────────────────────────────────────────────────────
def _estimate_total_issues(rules_payload: list[dict[str, Any]]) -> int:
    """从各规则 counts 提取真实问题总数（未截断）。

    R3: 各域 category_mismatch_count 之和
    R4: 各域 missing_ref_files_total 之和
    R6: counts.issues_total
    R5/R1/R7: len(issues)（这些规则本就不爆量，无需截断）
    """
    total = 0
    for r in rules_payload:
        name = r.get("rule", "")
        counts = r.get("counts", {}) or {}
        per_domain = counts.get("per_domain", {}) or {}
        if name == "R3_category_matches_dir":
            total += sum(d.get("category_mismatch_count", 0) for d in per_domain.values())
        elif name == "R4_raw_integrity":
            total += sum(d.get("missing_ref_files_total", 0) for d in per_domain.values())
        elif name == "R6_canonical_stock_sections":
            total += int(counts.get("issues_total", 0))
        else:
            total += len(r.get("issues", []))
    return total


def run_patrol(domain: str = "all") -> dict[str, Any]:
    domains = list(LEGAL_DOMAINS) if domain == "all" else [domain]
    # 未知 domain → 视为致命故障
    for d in domains:
        if d not in LEGAL_DOMAINS:
            raise ValueError(f"unsupported domain: {d} (legal={LEGAL_DOMAINS})")

    results: list[RuleResult] = [
        rule_r1_root_legal_domains(domains),
        rule_r2_classification_alignment(domains),
        rule_r3_category_matches_dir(domains),
        rule_r4_raw_integrity(domains),
        rule_r5_macraw_wild_dirs(domains),
        rule_r6_canonical_stock_sections(domains),
        rule_r7_prompt_coverage(),
    ]
    if domain == "all":
        results.append(rule_r8_manifest_freshness())

    rules_payload = [r.to_dict() for r in results]

    # issues_reported = 截断后实际进报告的样本条数（有限，便于人工翻阅）
    issues_reported = sum(len(r.issues) for r in results)
    summary = {
        "total_rules": len(results),
        "passed": sum(1 for r in results if r.passed and r.status != "skipped"),
        "skipped": sum(1 for r in results if r.status == "skipped"),
        "high": sum(1 for r in results if not r.passed and r.severity == "high"),
        "warning": sum(1 for r in results if not r.passed and r.severity == "warning"),
        "info": sum(1 for r in results if not r.passed and r.severity == "info"),
        # issues_reported: 报告内 issues 数组总条数（已截断为样本）
        # issues_total_estimate: 真实问题总数估算（从各规则 counts 提取，未截断）
        "issues_reported": issues_reported,
        "issues_total_estimate": _estimate_total_issues(rules_payload),
    }
    # 整体合规 = 无 high 也无 warning（info 不算违规，仅信息/债务）
    summary["healthy"] = summary["high"] == 0 and summary["warning"] == 0

    return {
        "generated_at": _now_iso(),
        "domain": domain,
        "wiki_root": str(WIKI_ROOT),
        "raw_root": str(RAW_ROOT),
        "summary": summary,
        "rules": rules_payload,
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        f"# Wiki 健康度巡检报告",
        f"",
        f"- 生成时间: {report['generated_at']}",
        f"- 域: `{report['domain']}`",
        f"- 整体健康: {'✅' if s['healthy'] else '⚠️'} (high={s['high']} warning={s['warning']} info={s['info']})",
        f"- 规则总数: {s['total_rules']}（passed={s['passed']} skipped={s['skipped']}）",
        f"- 问题总数(估算): {s['issues_total_estimate']}（报告内样本 {s['issues_reported']} 条）",
        f"",
        f"## 规则明细",
        f"",
    ]
    for r in report["rules"]:
        sev = r["severity"]
        icon = {"high": "🔴", "warning": "🟡", "info": "🔵"}.get(sev, "•")
        status_tag = ""
        if r["status"] == "skipped":
            status_tag = " [SKIPPED]"
            icon = "⏭️"
        elif r["status"] == "error":
            status_tag = " [ERROR]"
            icon = "❗"
        flag = "✅" if r["passed"] else icon
        lines.append(f"### {flag} {r['rule']} — {sev}{status_tag}")
        if r.get("detail"):
            lines.append(f"\n> {r['detail']}\n")
        if r.get("counts"):
            lines.append("\n**counts:**")
            for k, v in r["counts"].items():
                if isinstance(v, (dict, list)):
                    lines.append(f"- `{k}`: {json.dumps(v, ensure_ascii=False)}")
                else:
                    lines.append(f"- `{k}`: {v}")
        if r["issues"]:
            shown = r["issues"][:20]
            lines.append(f"\n**issues ({len(r['issues'])}, shown {len(shown)}):**")
            for i in shown:
                lines.append(f"- {json.dumps(i, ensure_ascii=False)}")
            if len(r["issues"]) > len(shown):
                lines.append(f"- ... (省略 {len(r['issues']) - len(shown)} 条)")
        lines.append("")
    lines.append("---")
    lines.append("本报告由 wiki_health_patrol 只读巡检生成，不修改任何 vault 文件。")
    return "\n".join(lines)


def write_reports(report: dict[str, Any], report_dir: Path) -> tuple[Path, Path]:
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = _today_str()
    json_path = report_dir / f"wiki_health_{stamp}.json"
    md_path = report_dir / f"wiki_health_{stamp}.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Wiki 健康度巡检 (macraw/macwiki 规则合规, 只读)"
    )
    parser.add_argument(
        "--domain", choices=["ai", "finance", "reading", "all"], default="all"
    )
    parser.add_argument("--json", action="store_true", help="stdout 输出 JSON")
    parser.add_argument(
        "--report-dir",
        default=str(WORKSPACE_ROOT / "logs" / "wiki_health"),
        help="报告落盘目录（默认 logs/wiki_health/）",
    )
    parser.add_argument(
        "--no-write", action="store_true", help="不落盘报告（仅 stdout）"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = run_patrol(args.domain)
    except Exception as exc:
        # 致命故障：路径不存在、import 链彻底断等
        print(
            json.dumps(
                {"ok": False, "fatal_error": str(exc), "generated_at": _now_iso()},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2

    if not args.no_write:
        try:
            json_path, md_path = write_reports(report, Path(args.report_dir))
            report["report_paths"] = {
                "json": str(json_path),
                "markdown": str(md_path),
            }
        except Exception as exc:
            report["report_write_error"] = str(exc)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report))

    s = report["summary"]
    # exit 1 = 巡检成功完成但有 high/warning 异常（数据状态，非 cron 故障）
    if s["high"] > 0 or s["warning"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
