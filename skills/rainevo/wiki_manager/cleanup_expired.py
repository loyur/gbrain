"""Stage expired finance wiki time-series signals for later LLM compilation.

The raw wiki tree is the backup. This script can extract deterministic
candidates from transient compiled pages, but it never appends to canonical
compiled pages and never deletes transient compiled pages.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any


from skills.rainevo.wiki_manager._shared import WORKSPACE_ROOT
DEFAULT_COMPILED_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/finance"
DEFAULT_REPORT_ROOT = WORKSPACE_ROOT / "reports/agent_artifacts"
TRANSIENT_DIRS = ("每日信息汇总", "市场热点")
STRUCTURAL_NAMES = {
    "README.md",
    "index.md",
    "log.md",
    "市场热点索引.md",
    "sectors-daily-trending.md",
    "sectors-linkage-latest.md",
}
NON_TARGET_CATEGORIES = set(TRANSIENT_DIRS) | {"个股分析"}
DEFAULT_TARGET_CATEGORY = "宏观研究"
DURABLE_TARGET_CATEGORIES = {
    "宏观研究",
    "宏观分析",
    "AI算力",
    "新能源",
    "消费医药",
    "高端制造",
    "周期行业",
    "金融地产",
    "行业基本面研究",
    "交易规则",
    "投资复盘",
}
APPEND_HEADING = "## 定期清理沉淀"
MARKER_PREFIX = "<!-- cleanup_expired_wiki:"

DATE_RE = re.compile(r"(?P<year>20\d{2})[-_/年.]?(?P<month>\d{1,2})[-_/月.]?(?P<day>\d{1,2})")
ISO_WEEK_RE = re.compile(r"(?P<year>20\d{2})[-_]?W(?P<week>\d{1,2})", re.IGNORECASE)
STOCK_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?P<code>\d{6})\.(?P<exchange>SZ|SH|BJ)|(?P<prefix>SZ|SH|BJ)(?P<code2>\d{6}))(?![A-Za-z0-9])",
    re.IGNORECASE,
)
US_HK_RE = re.compile(r"(?<![A-Za-z0-9])(?:(?P<hk>\d{5})\.HK|(?P<us>[A-Z]{1,5})\.US)(?![A-Za-z0-9])")

SZ_PREFIXES = ("000", "001", "002", "003", "200", "300", "301")
SH_PREFIXES = ("600", "601", "603", "605", "688", "689")
BJ_PREFIXES = (
    "400",
    "830",
    "831",
    "832",
    "833",
    "834",
    "835",
    "836",
    "837",
    "838",
    "839",
    "840",
    "841",
    "842",
    "843",
    "844",
    "845",
    "846",
    "847",
    "848",
    "849",
    "850",
    "851",
    "852",
    "853",
    "854",
    "855",
    "856",
    "857",
    "858",
    "859",
    "860",
    "861",
    "862",
    "863",
    "864",
    "865",
    "866",
    "867",
    "868",
    "869",
    "870",
    "920",
)
INVESTMENT_KEYWORDS = (
    "投资",
    "估值",
    "业绩",
    "订单",
    "供需",
    "涨停",
    "催化",
    "风险",
    "景气",
    "板块",
    "行业",
    "概念",
    "公司",
    "利润",
    "收入",
    "市场",
    "政策",
    "利率",
    "汇率",
    "通胀",
    "降息",
    "资金",
    "买入",
    "卖出",
    "持仓",
)
SOURCE_LINE_MARKERS = (
    "来源",
    "编译来源",
    "原始文件",
    "finance/raw/",
    "[S",
    "AUTO-GENERATED",
    "Manual Notes",
    "领域索引",
    "分类索引",
)


@dataclass(frozen=True)
class ExpiredFile:
    path: Path
    rel_path: str
    category: str
    file_date: date


@dataclass(frozen=True)
class Target:
    path: Path
    rel_path: str
    reason: str
    keywords: tuple[str, ...] = ()


@dataclass
class FilePlan:
    source: ExpiredFile
    targets: list[Target] = field(default_factory=list)
    action: str = "delete"
    note: str = ""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Merge and delete expired transient finance wiki pages.")
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_ROOT)
    parser.add_argument("--compiled-root", type=Path, default=DEFAULT_COMPILED_ROOT)
    parser.add_argument("--as-of", default=date.today().isoformat(), help="Reference date, YYYY-MM-DD.")
    parser.add_argument("--retention-days", type=int, default=60)
    parser.add_argument("--cutoff-date", default="", help="Override cutoff date. Files with date before this are expired.")
    parser.add_argument("--apply", action="store_true", help="Actually append and delete. Omit for dry-run.")
    parser.add_argument("--report-dir", type=Path, default=None)
    parser.add_argument("--max-files", type=int, default=0)
    parser.add_argument(
        "--categories",
        nargs="+",
        choices=TRANSIENT_DIRS,
        default=list(TRANSIENT_DIRS),
        help="Transient compiled categories to scan. Raw files are never deleted.",
    )
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def load_yaml_config(workspace: Path) -> dict[str, Any]:
    cfg_path = workspace / "config/wiki_classification.yaml"
    if not cfg_path.exists():
        return {}
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def infer_exchange(digits: str) -> str | None:
    if digits.startswith(SZ_PREFIXES):
        return "SZ"
    if digits.startswith(SH_PREFIXES):
        return "SH"
    if digits.startswith(BJ_PREFIXES):
        return "BJ"
    return None


def normalize_stock_code(raw: str) -> str | None:
    text = raw.upper().strip()
    m = re.fullmatch(r"(\d{6})\.(SZ|SH|BJ)", text)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    m = re.fullmatch(r"(SZ|SH|BJ)(\d{6})", text)
    if m:
        return f"{m.group(2)}.{m.group(1)}"
    m = re.fullmatch(r"(\d{6})", text)
    if m:
        exchange = infer_exchange(m.group(1))
        return f"{m.group(1)}.{exchange}" if exchange else None
    m = re.fullmatch(r"(\d{5})\.HK", text)
    if m:
        return text
    m = re.fullmatch(r"([A-Z]{1,5})\.US", text)
    if m:
        return text
    return None


def file_date_from_name(path: Path) -> date | None:
    text = path.name
    week = ISO_WEEK_RE.search(text)
    if week:
        try:
            return date.fromisocalendar(int(week.group("year")), int(week.group("week")), 1)
        except ValueError:
            pass
    match = DATE_RE.search(text)
    if match:
        try:
            return date(int(match.group("year")), int(match.group("month")), int(match.group("day")))
        except ValueError:
            return None
    return None


def file_date_from_content(text: str) -> date | None:
    for pattern in (
        r"^created:\s*[\"']?(20\d{2}-\d{1,2}-\d{1,2})",
        r"^date:\s*[\"']?(20\d{2}-\d{1,2}-\d{1,2})",
        r"^title:.*?(20\d{2}-\d{1,2}-\d{1,2})",
    ):
        match = re.search(pattern, text, re.MULTILINE)
        if match:
            try:
                return parse_date(match.group(1))
            except ValueError:
                continue
    return None


def discover_expired_files(
    compiled_root: Path,
    cutoff: date,
    max_files: int = 0,
    categories: tuple[str, ...] = TRANSIENT_DIRS,
) -> list[ExpiredFile]:
    expired: list[ExpiredFile] = []
    for category in categories:
        root = compiled_root / category
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.md")):
            if path.name in STRUCTURAL_NAMES:
                continue
            rel = path.relative_to(compiled_root).as_posix()
            file_date = file_date_from_name(path)
            if file_date is None:
                try:
                    file_date = file_date_from_content(path.read_text(encoding="utf-8", errors="replace")[:4000])
                except OSError:
                    file_date = None
            if file_date is None or file_date >= cutoff:
                continue
            expired.append(ExpiredFile(path=path, rel_path=rel, category=category, file_date=file_date))
            if max_files and len(expired) >= max_files:
                return expired
    return expired


def strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].lstrip()
    return text


def clean_line(line: str) -> str:
    line = re.sub(r"\[\[([^|\]]+)\|([^\]]+)\]\]", r"\2", line)
    line = re.sub(r"\[\[([^\]]+)\]\]", r"\1", line)
    line = re.sub(r"`([^`]+)`", r"\1", line)
    return line.rstrip()


def line_is_source_noise(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    return any(marker in stripped for marker in SOURCE_LINE_MARKERS)


def extract_section_lines(text: str, headings: tuple[str, ...]) -> list[str]:
    body = strip_frontmatter(text)
    lines = body.splitlines()
    selected: list[str] = []
    active = False
    for line in lines:
        if line.startswith("## "):
            active = any(h in line for h in headings)
            if active:
                selected.append(line)
            continue
        if active:
            if line.startswith("## "):
                active = False
                continue
            selected.append(line)
    return selected


def extract_relevant_excerpt(text: str, keywords: tuple[str, ...], *, xiaozuowen: bool) -> str:
    keyword_set = tuple(k for k in keywords if k)
    lowered_keywords = tuple(k.lower() for k in keyword_set)
    body = strip_frontmatter(text)
    candidate_lines: list[str] = []
    keep_window = 0
    base_keywords = INVESTMENT_KEYWORDS if xiaozuowen else ()

    for raw in body.splitlines():
        if line_is_source_noise(raw):
            continue
        line = clean_line(raw)
        stripped = line.strip()
        if not stripped:
            if candidate_lines and candidate_lines[-1] != "":
                candidate_lines.append("")
            continue
        lowered = stripped.lower()
        direct_match = any(k.lower() in lowered for k in base_keywords) or any(k in lowered for k in lowered_keywords)
        if STOCK_CODE_RE.search(stripped) or US_HK_RE.search(stripped):
            direct_match = True
        if stripped.startswith(("#", "-", ">")) and keep_window > 0:
            direct_match = True
        if direct_match:
            candidate_lines.append(line)
            keep_window = 2
        elif keep_window > 0 and (stripped.startswith("-") or len(stripped) <= 120):
            candidate_lines.append(line)
            keep_window -= 1

    if not candidate_lines and not xiaozuowen:
        candidate_lines = extract_section_lines(text, ("摘要", "关键信息", "板块归类"))
        candidate_lines = [clean_line(line) for line in candidate_lines if not line_is_source_noise(line)]

    compact: list[str] = []
    previous_blank = False
    for line in candidate_lines:
        stripped = line.strip()
        if not stripped:
            if compact and not previous_blank:
                compact.append("")
            previous_blank = True
            continue
        compact.append(line)
        previous_blank = False
        if len(compact) >= 90:
            break
    return "\n".join(compact).strip()


def build_stock_target_index(compiled_root: Path) -> dict[str, Path]:
    stock_root = compiled_root / "个股分析"
    targets: dict[str, Path] = {}
    if not stock_root.exists():
        return targets
    for path in sorted(stock_root.rglob("*.md")):
        rel_parts = path.relative_to(stock_root).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        match = re.search(r"(\d{6}\.(?:SZ|SH|BJ)|\d{5}\.HK|[A-Za-z]{1,5}\.US)", path.name)
        if not match:
            match = re.search(r"(?<!\d)(\d{6})(?!\d)", path.name)
        if not match:
            continue
        code = normalize_stock_code(match.group(1))
        if not code:
            continue
        old = targets.get(code)
        if old is None or len(path.relative_to(stock_root).parts) < len(old.relative_to(stock_root).parts):
            targets[code] = path
    return targets


def extract_stock_codes(text: str, known_codes: set[str]) -> list[str]:
    found: set[str] = set()
    for match in STOCK_CODE_RE.finditer(text):
        raw = f"{match.group('code')}.{match.group('exchange')}" if match.group("code") else f"{match.group('prefix')}{match.group('code2')}"
        code = normalize_stock_code(raw)
        if code:
            found.add(code)
    for match in US_HK_RE.finditer(text):
        code = normalize_stock_code(match.group(0))
        if code:
            found.add(code)
    for match in re.finditer(r"(?<!\d)(\d{6})(?!\d)", text):
        code = normalize_stock_code(match.group(1))
        if code and code in known_codes:
            found.add(code)
    return sorted(found)


def slug_name(text: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|]+", "-", text).strip(" .-_")
    return cleaned or "未命名"


def normalize_category(category: str, aliases: dict[str, str]) -> str:
    category = str(category).strip()
    return str(aliases.get(category, category)).strip()


def add_candidate(candidates: list[tuple[str, str, Path]], keyword: str, category: str, target: Path) -> None:
    keyword = str(keyword).strip()
    if not keyword or len(keyword) < 2:
        return
    if category in NON_TARGET_CATEGORIES or category not in DURABLE_TARGET_CATEGORIES:
        return
    candidates.append((keyword, category, target))


def build_concept_candidates(compiled_root: Path, config: dict[str, Any]) -> list[tuple[str, str, Path]]:
    candidates: list[tuple[str, str, Path]] = []
    finance_cfg = config.get("finance", {}) if isinstance(config.get("finance"), dict) else {}
    aliases = finance_cfg.get("category_aliases", {}) if isinstance(finance_cfg.get("category_aliases"), dict) else {}
    concept_wikis = finance_cfg.get("concept_wikis", {}) if isinstance(finance_cfg.get("concept_wikis"), dict) else {}
    for category, concepts in concept_wikis.items():
        category = normalize_category(str(category), aliases)
        if not isinstance(concepts, list):
            continue
        for concept in concepts:
            target = compiled_root / category / f"{slug_name(str(concept))}.md"
            add_candidate(candidates, str(concept), category, target)

    # tushare 概念来源：从 tushare_concept_sector_map.yaml 读取概念→板块映射，
    # 若对应编译文件已存在则加入候选（供 cleanup 路由使用）
    _tushare_sector_map_path = WORKSPACE_ROOT.parent / "config" / "tushare_concept_sector_map.yaml"
    if _tushare_sector_map_path.exists():
        try:
            import yaml
            with open(_tushare_sector_map_path, encoding="utf-8") as _f:
                _ts_data = yaml.safe_load(_f)
            _ts_classifications = _ts_data.get("classifications", {}) if isinstance(_ts_data, dict) else {}
            for _sector, _concepts in _ts_classifications.items():
                if _sector == "排除":
                    continue
                _sector_norm = normalize_category(str(_sector), aliases)
                if _sector_norm in NON_TARGET_CATEGORIES or _sector_norm not in DURABLE_TARGET_CATEGORIES:
                    continue
                if not isinstance(_concepts, list):
                    continue
                for _concept in _concepts:
                    _target = compiled_root / _sector_norm / f"{slug_name(str(_concept))}.md"
                    if _target.exists():
                        add_candidate(candidates, str(_concept), _sector_norm, _target)
        except Exception:
            pass  # tushare 映射缺失时不阻塞现有逻辑

    category_rules = config.get("category_rules", {}).get("finance", {})
    if isinstance(category_rules, dict):
        for category, keywords in category_rules.items():
            category = normalize_category(str(category), aliases)
            if not isinstance(keywords, list):
                continue
            target = compiled_root / category / "市场沉淀.md"
            for keyword in keywords:
                add_candidate(candidates, str(keyword), category, target)

    for category_dir in sorted(p for p in compiled_root.iterdir() if p.is_dir() and p.name not in NON_TARGET_CATEGORIES):
        for path in sorted(category_dir.glob("*.md")):
            if path.name in STRUCTURAL_NAMES or path.name.startswith("20"):
                continue
            stem = path.stem
            if len(stem) < 2 or len(stem) > 28:
                continue
            add_candidate(candidates, stem, category_dir.name, path)

    seen: set[tuple[str, str]] = set()
    unique: list[tuple[str, str, Path]] = []
    for keyword, category, target in sorted(candidates, key=lambda item: len(item[0]), reverse=True):
        key = (keyword.lower(), target.as_posix())
        if key in seen:
            continue
        seen.add(key)
        unique.append((keyword, category, target))
    return unique


def match_concepts(text: str, candidates: list[tuple[str, str, Path]]) -> list[Target]:
    lowered = text.lower()
    targets: dict[Path, Target] = {}
    for keyword, category, path in candidates:
        if keyword.lower() not in lowered:
            continue
        rel = path.relative_to(DEFAULT_COMPILED_ROOT).as_posix() if path.is_relative_to(DEFAULT_COMPILED_ROOT) else path.as_posix()
        old = targets.get(path)
        keywords = (keyword,) if old is None else tuple(dict.fromkeys((*old.keywords, keyword)))
        targets[path] = Target(path=path, rel_path=rel, reason=f"{category}:{keyword}", keywords=keywords)
        if len(targets) >= 8:
            break
    return list(targets.values())


def target_rel(compiled_root: Path, path: Path) -> str:
    try:
        return path.relative_to(compiled_root).as_posix()
    except ValueError:
        return path.as_posix()


def build_plan(expired: list[ExpiredFile], compiled_root: Path, config: dict[str, Any]) -> list[FilePlan]:
    stock_targets = build_stock_target_index(compiled_root)
    concept_candidates = build_concept_candidates(compiled_root, config)
    plans: list[FilePlan] = []

    for source in expired:
        text = source.path.read_text(encoding="utf-8", errors="replace")
        targets: list[Target] = []
        stock_codes = extract_stock_codes(text, set(stock_targets))
        for code in stock_codes:
            target_path = stock_targets.get(code)
            if target_path:
                targets.append(
                    Target(
                        path=target_path,
                        rel_path=target_rel(compiled_root, target_path),
                        reason=f"stock:{code}",
                        keywords=(code, target_path.stem.split("-", 1)[-1]),
                    )
                )
        targets.extend(match_concepts(text, concept_candidates))

        deduped: dict[Path, Target] = {}
        for target in targets:
            deduped.setdefault(target.path, target)
        plan = FilePlan(source=source, targets=list(deduped.values()))
        if not plan.targets:
            plan.note = "no mergeable stock/industry/concept signal"
        plans.append(plan)
    return plans


def stage_candidate(
    target: Target,
    source: ExpiredFile,
    source_text: str,
    compiled_root: Path,
    candidate_root: Path,
) -> Path | None:
    digest = hashlib.sha256(f"{source.rel_path}\n{target.rel_path}".encode("utf-8")).hexdigest()[:16]
    excerpt = extract_relevant_excerpt(
        source_text,
        target.keywords,
        xiaozuowen=False,
    )
    if not excerpt:
        return None

    candidate_path = candidate_root / f"{digest}.md"
    candidate_path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(
        [
            "---",
            f"target_compiled: {target.rel_path}",
            f"source_transient: {source.rel_path}",
            "extract_method: deterministic_preprocess",
            "requires_final_llm_compile: true",
            f"source_date: {source.file_date.isoformat()}",
            f"target_reason: {target.reason}",
            "---",
            "",
            f"# Retention cleanup candidate {digest}",
            "",
            f"- target_compiled: `{target.rel_path}`",
            f"- source_transient: `{source.rel_path}`",
            "- requires_final_llm_compile: true",
            "",
            excerpt,
            "",
        ]
    )
    candidate_path.write_text(content, encoding="utf-8")
    return candidate_path


def apply_plan(
    plans: list[FilePlan],
    compiled_root: Path,
    *,
    apply: bool,
    candidate_date: str | None = None,
) -> dict[str, Any]:
    raw_candidate_root = compiled_root.parent / "raw" / "retention_cleanup" / (candidate_date or date.today().isoformat())
    result: dict[str, Any] = {
        "mode": "apply" if apply else "dry-run",
        "files": [],
        "deletedCount": 0,
        "mergedFileCount": 0,
        "appendCount": 0,
        "stagedCandidateCount": 0,
        "candidateRoot": raw_candidate_root.as_posix(),
    }
    for plan in plans:
        source_text = plan.source.path.read_text(encoding="utf-8", errors="replace")
        file_result = {
            "source": plan.source.rel_path,
            "date": plan.source.file_date.isoformat(),
            "targets": [target.rel_path for target in plan.targets],
            "note": plan.note,
            "deleted": False,
            "appended": [],
            "staged_candidates": [],
        }
        if apply:
            for target in plan.targets:
                candidate_path = stage_candidate(target, plan.source, source_text, compiled_root, raw_candidate_root)
                if candidate_path is not None:
                    file_result["staged_candidates"].append(candidate_path.as_posix())
                    result["stagedCandidateCount"] += 1
            if file_result["staged_candidates"]:
                result["mergedFileCount"] += 1
        result["files"].append(file_result)
    return result


def grouped_expired(plans: list[FilePlan], categories: tuple[str, ...] = TRANSIENT_DIRS) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {category: [] for category in categories}
    for plan in plans:
        grouped.setdefault(plan.source.category, []).append(plan.source.rel_path)
    return {category: items for category, items in grouped.items() if items}


def write_reports(
    report_dir: Path,
    *,
    as_of: date,
    cutoff: date,
    plans: list[FilePlan],
    result: dict[str, Any],
    categories: tuple[str, ...] = TRANSIENT_DIRS,
) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "cleanup_plan.json").write_text(
        json.dumps(
            {
                "asOf": as_of.isoformat(),
                "cutoff": cutoff.isoformat(),
                "mode": result["mode"],
                "categories": list(categories),
                "expiredCount": len(plans),
                "plans": [
                    {
                        "source": plan.source.rel_path,
                        "date": plan.source.file_date.isoformat(),
                        "targets": [target.rel_path for target in plan.targets],
                        "note": plan.note,
                    }
                    for plan in plans
                ],
                "result": result,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    grouped = grouped_expired(plans, categories)
    lines = [
        "# Wiki 时效性内容定期清理方案（简化版）",
        "",
        f"- 生成日期：{as_of.isoformat()}",
        f"- 清理阈值：文件日期早于 `{cutoff.isoformat()}`",
        f"- 执行模式：`{result['mode']}`",
        f"- 当前命中文件数：{len(plans)}",
        "",
        "## 需要定期清理的类型",
        "",
        *(["- `每日信息汇总/*.md`：每日资讯、跨主题快照，超过阈值后只保留已沉淀信息。"] if "每日信息汇总" in categories else []),
        *(["- `市场热点/*.md`：题材轮动、热点追踪、炒股群围观记录，超过阈值后沉淀再删除。"] if "市场热点" in categories else []),
        "- 不清理：raw 文件、`README.md`、`index.md`、`log.md`、索引页、无日期聚合页、个股/行业/概念 canonical Wiki。",
        "",
        "## 当前超过阈值的文件",
        "",
    ]
    for category in categories:
        items = grouped.get(category, [])
        lines.append(f"### {category}（{len(items)}）")
        if items:
            lines.extend(f"- `{item}`" for item in items)
        else:
            lines.append("- 无")
        lines.append("")

    lines.extend(
        [
            "## 合并规则",
            "",
            "- 个股内容：识别股票代码并生成 raw candidate，目标为 `个股分析/<CODE>.<EX>-xxx.md`。",
            "- 行业/概念内容：按 `config/wiki_classification.yaml` 和现有分类页文件名匹配，生成对应 raw candidate。",
            "- 小作文：只保留包含投资、估值、业绩、订单、供需、催化、风险、板块、资金等关键词的候选段落。",
            "- 无可合并内容：仅记录报告；不删除 compiled 页，不修改 canonical compiled。",
            "",
            "## Cron 设计",
            "",
            "- 调度：`0 9 * * 6`，Asia/Shanghai，每周六 09:00。",
            "- 命令：`python3 scripts/cleanup_expired_wiki.py --apply --retention-days 60 --categories 每日信息汇总 小作文`。",
            "- 报告：默认写入 `reports/agent_artifacts/<运行日期>/wiki-retention-cleanup/`；本次方案报告固定落盘在当前目录。",
            "- 流程：扫描指定 compiled 目录；解析文件日期；逐篇读内容；合并股票/行业/概念信息；删除过期 compiled 页；写入本次报告。",
            "",
            "## 本次计划摘要",
            "",
            f"- 删除文件数：{result['deletedCount']}（本脚本不删除 transient compiled）",
            f"- 需要生成候选的文件数：{sum(1 for plan in plans if plan.targets)}",
            f"- 已生成候选数：{result.get('stagedCandidateCount', 0)}",
            f"- 无可合并内容：{sum(1 for plan in plans if not plan.targets)}",
            "",
            "### 合并去向",
        ]
    )
    for plan in plans:
        if not plan.targets:
            continue
        lines.append(f"- `{plan.source.rel_path}` -> " + ", ".join(f"`{target.rel_path}`" for target in plan.targets))
    if not any(plan.targets for plan in plans):
        lines.append("- 无")
    lines.append("")

    (report_dir / "wiki-retention-cleanup-plan.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    as_of = parse_date(args.as_of)
    cutoff = parse_date(args.cutoff_date) if args.cutoff_date else as_of - timedelta(days=args.retention_days)
    compiled_root = args.compiled_root.resolve()
    workspace = args.workspace.resolve()
    if not compiled_root.exists():
        raise SystemExit(f"compiled root not found: {compiled_root}")

    config = load_yaml_config(workspace)
    categories = tuple(args.categories or TRANSIENT_DIRS)
    expired = discover_expired_files(compiled_root, cutoff, args.max_files, categories)
    plans = build_plan(expired, compiled_root, config)
    result = apply_plan(plans, compiled_root, apply=args.apply, candidate_date=as_of.isoformat())
    result.update({"asOf": as_of.isoformat(), "cutoff": cutoff.isoformat(), "expiredCount": len(plans)})

    report_dir = args.report_dir
    if report_dir is None:
        report_dir = DEFAULT_REPORT_ROOT / as_of.isoformat() / "wiki-retention-cleanup"
    if not report_dir.is_absolute():
        report_dir = workspace / report_dir
    write_reports(report_dir, as_of=as_of, cutoff=cutoff, plans=plans, result=result, categories=categories)
    result["reportDir"] = report_dir.as_posix()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"mode={result['mode']}")
        print(f"as_of={result['asOf']}")
        print(f"cutoff={result['cutoff']}")
        print(f"expired_count={result['expiredCount']}")
        print(f"deleted_count={result['deletedCount']}")
        print(f"merged_file_count={result['mergedFileCount']}")
        print(f"append_count={result['appendCount']}")
        print(f"staged_candidate_count={result['stagedCandidateCount']}")
        print(f"report_dir={result['reportDir']}")
    return 0
