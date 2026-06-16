#!/usr/bin/env python3
"""Rainevo evolution audit: proactive PKB gap discovery and freshness dashboard.

The script is intentionally local/read-mostly by default. It scans wiki raw/compiled
content and compiled state to surface actionable gaps for the personal knowledge
base and evolution loop without waiting for a manual raw input.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.wiki_manager.compiler import _load_compiled_state, _source_needs_compile
from skills.rainevo.wiki_manager.core import get_domain_config, load_markdown, markdown_title

SUPPORTED_DOMAINS = ("ai", "finance", "reading")
REPORT_DIR = WORKSPACE_ROOT / "reports" / "rainevo"
STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo"

CONFIDENCE_SCORE = {
    "very_high": 1.0,
    "high": 0.9,
    "medium": 0.65,
    "low": 0.35,
    "unknown": 0.45,
    "": 0.45,
}
DEFAULT_STALE_DAYS = 180
DEFAULT_CRITICAL_STALE_DAYS = 60
DEFAULT_MIN_COMPILED_PER_CATEGORY = 3

MISSION_TOPICS: tuple[dict[str, Any], ...] = (
    {
        "id": "identity-evolution-loop",
        "domain": "ai",
        "category": "记忆系统",
        "title": "进化闭环 / 自学习机制",
        "keywords": ("进化", "自学习", "经验结晶", "auto_crystallize", "知识缺口", "反哺", "失败复盘"),
        "weight": "P0",
    },
    {
        "id": "personal-knowledge-base",
        "domain": "ai",
        "category": "记忆系统",
        "title": "个人知识库治理",
        "keywords": ("个人知识库", "知识图谱", "gbrain", "wiki", "索引", "检索", "关联发现"),
        "weight": "P0",
    },
    {
        "id": "trading-experience",
        "domain": "finance",
        "category": "投资复盘",
        "title": "交易经验 / 错误学习",
        "keywords": ("交易经验", "清仓复盘", "止损", "止盈", "回撤", "错误", "失败", "复盘"),
        "weight": "P0",
    },
    {
        "id": "qmt-autonomy",
        "domain": "finance",
        "category": "QMT实盘",
        "title": "QMT 自养能力",
        "keywords": ("QMT", "实盘", "自养", "token", "自动交易", "风控", "资金"),
        "weight": "P0",
    },
    {
        "id": "co-growth-stock-pool",
        "domain": "finance",
        "category": "市场热点",
        "title": "共生股票池 / 推荐逻辑",
        "keywords": ("股票池", "推荐", "共生", "评分", "题材", "联动", "主公"),
        "weight": "P1",
    },
    {
        "id": "user-preferences",
        "domain": "ai",
        "category": "系统架构",
        "title": "用户偏好 / 协作规则",
        "keywords": ("用户偏好", "主公", "确认", "敏感动作", "简洁", "先结论", "USER.md"),
        "weight": "P1",
    },
    {
        "id": "technical-debt",
        "domain": "ai",
        "category": "技能模块",
        "title": "技术债 / 已知坑点",
        "keywords": ("技术债", "踩坑", "失败", "风险", "回归", "验证", "门禁"),
        "weight": "P1",
    },
    {
        "id": "reading-investment-framework",
        "domain": "reading",
        "category": "投资理财",
        "title": "阅读知识 → 投资框架",
        "keywords": ("投资", "阅读", "框架", "认知", "决策", "价值投资"),
        "weight": "P2",
    },
)


@dataclass
class PageRecord:
    domain: str
    kind: str
    path: Path
    rel_path: str
    title: str
    category: str
    frontmatter: dict[str, Any]
    body: str
    updated_at: datetime | None
    confidence: str
    links: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.category}\n{self.body[:5000]}"


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def parse_date(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    for fmt in (None, "%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            parsed = datetime.fromisoformat(text) if fmt is None else datetime.strptime(text, fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def iter_pages(domains: Iterable[str]) -> list[PageRecord]:
    pages: list[PageRecord] = []
    for domain in domains:
        config = get_domain_config(domain)
        roots = (("raw", config.raw_dir), ("compiled", config.compiled_dir))
        for kind, root in roots:
            if not root.exists():
                continue
            for path in sorted(root.rglob("*.md")):
                if not path.is_file() or path.name in {"index.md", "log.md"}:
                    continue
                try:
                    frontmatter, body = load_markdown(path)
                except Exception:
                    continue
                title = markdown_title(frontmatter, body, path.stem)
                category = str(frontmatter.get("category") or "").strip()
                if not category:
                    try:
                        rel_parts = path.relative_to(root).parts
                        if len(rel_parts) >= 2:
                            category = rel_parts[0]
                    except ValueError:
                        category = ""
                updated_at = (
                    parse_date(frontmatter.get("updated"))
                    or parse_date(frontmatter.get("date"))
                    or parse_date(frontmatter.get("created"))
                    or datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
                )
                try:
                    rel_path = path.relative_to(WORKSPACE_ROOT).as_posix()
                except ValueError:
                    rel_path = path.as_posix()
                pages.append(
                    PageRecord(
                        domain=domain,
                        kind=kind,
                        path=path,
                        rel_path=rel_path,
                        title=title,
                        category=category,
                        frontmatter=frontmatter,
                        body=body,
                        updated_at=updated_at,
                        confidence=str(frontmatter.get("confidence") or "unknown").strip().lower(),
                        links=extract_wiki_links(body),
                    )
                )
    return pages


def extract_wiki_links(body: str) -> list[str]:
    return re.findall(r"\[\[([^\]|#]+?)(?:[|#][^\]]+)?\]\]", body or "")


def token_hits(text: str, keywords: Iterable[str]) -> int:
    lowered = text.lower()
    return sum(1 for keyword in keywords if str(keyword).lower() in lowered)


def recency_score(updated_at: datetime | None, now: datetime, stale_days: int) -> float:
    if updated_at is None:
        return 0.35
    age_days = max(0.0, (now - updated_at).total_seconds() / 86400)
    if age_days <= 7:
        return 1.0
    return max(0.15, math.exp(-age_days / max(stale_days, 1)))


def analyze_mission_topics(pages: list[PageRecord], now: datetime, stale_days: int) -> list[dict[str, Any]]:
    compiled = [page for page in pages if page.kind == "compiled"]
    topic_results: list[dict[str, Any]] = []
    for topic in MISSION_TOPICS:
        candidates = [
            page for page in compiled
            if page.domain == topic["domain"] and token_hits(page.text, topic["keywords"]) > 0
        ]
        best = sorted(
            candidates,
            key=lambda page: (
                token_hits(page.text, topic["keywords"]),
                recency_score(page.updated_at, now, stale_days),
                CONFIDENCE_SCORE.get(page.confidence, 0.45),
            ),
            reverse=True,
        )[:5]
        coverage = sum(token_hits(page.text, topic["keywords"]) for page in best)
        confidence = round(
            min(1.0, (coverage / max(len(topic["keywords"]), 1)) * 0.55 + (len(best) / 5) * 0.25
                + (sum(CONFIDENCE_SCORE.get(page.confidence, 0.45) for page in best) / max(len(best), 1) if best else 0) * 0.20),
            3,
        )
        status = "ok" if confidence >= 0.65 else "weak" if confidence >= 0.35 else "gap"
        topic_results.append({
            "id": topic["id"],
            "title": topic["title"],
            "domain": topic["domain"],
            "category": topic["category"],
            "priority": topic["weight"],
            "status": status,
            "confidence": confidence,
            "matched_pages": [
                {
                    "title": page.title,
                    "path": page.rel_path,
                    "category": page.category,
                    "updated": page.updated_at.date().isoformat() if page.updated_at else None,
                    "confidence": page.confidence,
                }
                for page in best
            ],
            "missing_keywords": [kw for kw in topic["keywords"] if not any(str(kw).lower() in page.text.lower() for page in best)],
        })
    return topic_results


def analyze_category_coverage(pages: list[PageRecord], min_compiled: int) -> dict[str, Any]:
    compiled = [page for page in pages if page.kind == "compiled"]
    raw = [page for page in pages if page.kind == "raw"]
    by_domain_category: dict[str, dict[str, Any]] = {}
    for domain in SUPPORTED_DOMAINS:
        config = get_domain_config(domain)
        domain_payload: dict[str, Any] = {}
        for category in config.categories:
            compiled_count = sum(1 for page in compiled if page.domain == domain and page.category == category)
            raw_count = sum(1 for page in raw if page.domain == domain and (page.category == category or category in page.rel_path))
            status = "ok" if compiled_count >= min_compiled else "thin" if compiled_count > 0 else "empty"
            domain_payload[category] = {
                "compiled": compiled_count,
                "raw": raw_count,
                "status": status,
            }
        by_domain_category[domain] = domain_payload
    return by_domain_category


def analyze_freshness(pages: list[PageRecord], now: datetime, stale_days: int, critical_stale_days: int) -> dict[str, Any]:
    stale_pages: list[dict[str, Any]] = []
    low_confidence: list[dict[str, Any]] = []
    for page in pages:
        if page.kind != "compiled":
            continue
        age_days = int((now - page.updated_at).total_seconds() // 86400) if page.updated_at else 99999
        score = CONFIDENCE_SCORE.get(page.confidence, 0.45)
        if age_days > stale_days or (page.domain in {"finance"} and age_days > critical_stale_days):
            stale_pages.append({
                "path": page.rel_path,
                "title": page.title,
                "domain": page.domain,
                "category": page.category,
                "age_days": age_days,
                "confidence": page.confidence,
            })
        if score < 0.5:
            low_confidence.append({
                "path": page.rel_path,
                "title": page.title,
                "domain": page.domain,
                "category": page.category,
                "confidence": page.confidence,
                "age_days": age_days,
            })
    stale_pages.sort(key=lambda item: (-int(item["age_days"]), item["path"]))
    low_confidence.sort(key=lambda item: (item["confidence"], -int(item["age_days"]), item["path"]))
    return {
        "stale_count": len(stale_pages),
        "low_confidence_count": len(low_confidence),
        "stale_sample": stale_pages[:30],
        "low_confidence_sample": low_confidence[:30],
    }


def analyze_links(pages: list[PageRecord]) -> dict[str, Any]:
    compiled = [page for page in pages if page.kind == "compiled"]
    link_counts = Counter()
    for page in pages:
        for link in page.links:
            link_counts[Path(link).stem.lower()] += 1
    orphan_like = [
        {
            "path": page.rel_path,
            "title": page.title,
            "domain": page.domain,
            "category": page.category,
        }
        for page in compiled
        if link_counts[page.path.stem.lower()] == 0 and not page.links
    ]
    return {
        "compiled_with_links": sum(1 for page in compiled if page.links),
        "compiled_total": len(compiled),
        "link_ratio": round(sum(1 for page in compiled if page.links) / max(len(compiled), 1), 3),
        "orphan_like_count": len(orphan_like),
        "orphan_like_sample": orphan_like[:30],
    }


def analyze_pending_raw(domains: Iterable[str]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    total = 0
    for domain in domains:
        config = get_domain_config(domain)
        state = _load_compiled_state(domain)
        pending: list[str] = []
        if config.raw_dir.exists():
            for path in sorted(config.raw_dir.rglob("*.md")):
                if path.name == "index.md":
                    continue
                try:
                    if _source_needs_compile(path, config.compiled_dir, state, domain=domain):
                        pending.append(path.relative_to(WORKSPACE_ROOT).as_posix())
                except Exception:
                    pending.append(path.relative_to(WORKSPACE_ROOT).as_posix())
        total += len(pending)
        payload[domain] = {"count": len(pending), "sample": pending[:30]}
    payload["total"] = total
    return payload


def build_actions(topic_results: list[dict[str, Any]], category_coverage: dict[str, Any], freshness: dict[str, Any], pending_raw: dict[str, Any], links: dict[str, Any]) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    for topic in topic_results:
        if topic["status"] in {"gap", "weak"}:
            actions.append({
                "priority": topic["priority"],
                "type": "learn_gap",
                "title": f"补齐：{topic['title']}",
                "domain": topic["domain"],
                "category": topic["category"],
                "reason": f"coverage={topic['confidence']} status={topic['status']}",
                "suggested_raw_dir": f"skills/rainevo/memory/MacClaw/{topic['domain']}/raw/{topic['category']}/",
                "missing_keywords": topic["missing_keywords"][:8],
            })
    for domain, categories in category_coverage.items():
        for category, stat in categories.items():
            if stat["status"] == "empty":
                actions.append({
                    "priority": "P1",
                    "type": "empty_category",
                    "title": f"{domain}/{category} compiled 为空",
                    "domain": domain,
                    "category": category,
                    "reason": "fixed category has no compiled page",
                    "suggested_raw_dir": f"skills/rainevo/memory/MacClaw/{domain}/raw/{category}/",
                })
    if int(pending_raw.get("total") or 0) > 0:
        actions.append({
            "priority": "P0",
            "type": "compile_pending",
            "title": "存在 raw 待编译",
            "reason": f"pending_raw={pending_raw['total']}",
            "command": ".venv/bin/python skills/rainevo/scripts/wiki_compile_gate.py --domain all --threshold 1 --post-check --json",
        })
    if freshness["stale_count"]:
        actions.append({
            "priority": "P1",
            "type": "refresh_stale",
            "title": "刷新过期 compiled 页面",
            "reason": f"stale_count={freshness['stale_count']}",
        })
    if links["link_ratio"] < 0.25:
        actions.append({
            "priority": "P1",
            "type": "link_enrichment",
            "title": "增强跨页面 wikilink / gbrain 关联",
            "reason": f"compiled link_ratio={links['link_ratio']}",
            "command": "python3 skills/rainevo/scripts/wiki_add_internal_links.py --help",
        })
    priority_order = {"P0": 0, "P1": 1, "P2": 2}
    actions.sort(key=lambda item: (priority_order.get(item.get("priority"), 9), item.get("type", ""), item.get("title", "")))
    return actions


def build_report(*, domains: list[str], stale_days: int, critical_stale_days: int, min_compiled_per_category: int) -> dict[str, Any]:
    now = utc_now()
    pages = iter_pages(domains)
    counts = {
        "pages_total": len(pages),
        "raw_total": sum(1 for page in pages if page.kind == "raw"),
        "compiled_total": sum(1 for page in pages if page.kind == "compiled"),
        "by_domain_kind": {},
    }
    for domain in domains:
        counts["by_domain_kind"][domain] = {
            "raw": sum(1 for page in pages if page.domain == domain and page.kind == "raw"),
            "compiled": sum(1 for page in pages if page.domain == domain and page.kind == "compiled"),
        }
    topic_results = analyze_mission_topics(pages, now, stale_days)
    category_coverage = analyze_category_coverage(pages, min_compiled_per_category)
    freshness = analyze_freshness(pages, now, stale_days, critical_stale_days)
    links = analyze_links(pages)
    pending_raw = analyze_pending_raw(domains)
    actions = build_actions(topic_results, category_coverage, freshness, pending_raw, links)
    return {
        "ok": True,
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "domains": domains,
        "thresholds": {
            "stale_days": stale_days,
            "critical_stale_days": critical_stale_days,
            "min_compiled_per_category": min_compiled_per_category,
        },
        "counts": counts,
        "mission_topics": topic_results,
        "category_coverage": category_coverage,
        "freshness": freshness,
        "links": links,
        "pending_raw": pending_raw,
        "actions": actions,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Rainevo 进化审计报告",
        "",
        f"生成时间：{report['generated_at']}",
        "",
        "## 总览",
        "",
        f"- 页面总数：{report['counts']['pages_total']}（raw={report['counts']['raw_total']} / compiled={report['counts']['compiled_total']}）",
        f"- 待编译 raw：{report['pending_raw']['total']}",
        f"- 过期 compiled：{report['freshness']['stale_count']}；低置信 compiled：{report['freshness']['low_confidence_count']}",
        f"- compiled 链接覆盖率：{report['links']['link_ratio']}（{report['links']['compiled_with_links']}/{report['links']['compiled_total']}）",
        "",
        "## 使命主题覆盖",
        "",
        "| 优先级 | 主题 | 状态 | 覆盖置信 | 命中页 | 缺失关键词 |",
        "|---|---|---:|---:|---:|---|",
    ]
    for topic in report["mission_topics"]:
        missing = "、".join(topic["missing_keywords"][:6]) or "-"
        lines.append(f"| {topic['priority']} | {topic['title']} | {topic['status']} | {topic['confidence']} | {len(topic['matched_pages'])} | {missing} |")
    lines.extend(["", "## 行动清单", ""])
    if report["actions"]:
        for idx, action in enumerate(report["actions"][:30], start=1):
            lines.append(f"{idx}. **[{action['priority']}] {action['title']}**（{action['type']}）")
            lines.append(f"   - 原因：{action.get('reason', '-')}")
            if action.get("suggested_raw_dir"):
                lines.append(f"   - 建议 raw 目录：`{action['suggested_raw_dir']}`")
            if action.get("command"):
                lines.append(f"   - 建议命令：`{action['command']}`")
    else:
        lines.append("- 暂无高优先级行动。")
    lines.extend(["", "## 分类覆盖薄弱项", ""])
    for domain, categories in report["category_coverage"].items():
        thin = [(cat, stat) for cat, stat in categories.items() if stat["status"] != "ok"]
        if not thin:
            continue
        lines.append(f"### {domain}")
        for category, stat in thin:
            lines.append(f"- {category}: compiled={stat['compiled']} raw={stat['raw']} status={stat['status']}")
    lines.extend(["", "## 待刷新样例", ""])
    for item in report["freshness"]["stale_sample"][:15]:
        lines.append(f"- `{item['path']}` age={item['age_days']}d confidence={item['confidence']}")
    lines.append("")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rainevo proactive evolution audit")
    parser.add_argument("--domain", choices=[*SUPPORTED_DOMAINS, "all"], default="all")
    parser.add_argument("--json", action="store_true", help="print JSON report")
    parser.add_argument("--write-report", action="store_true", help="write markdown/json artifacts under reports/ and state/")
    parser.add_argument("--stale-days", type=int, default=DEFAULT_STALE_DAYS)
    parser.add_argument("--critical-stale-days", type=int, default=DEFAULT_CRITICAL_STALE_DAYS)
    parser.add_argument("--min-compiled-per-category", type=int, default=DEFAULT_MIN_COMPILED_PER_CATEGORY)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    domains = list(SUPPORTED_DOMAINS) if args.domain == "all" else [args.domain]
    report = build_report(
        domains=domains,
        stale_days=args.stale_days,
        critical_stale_days=args.critical_stale_days,
        min_compiled_per_category=args.min_compiled_per_category,
    )
    if args.write_report:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        md_path = REPORT_DIR / f"rainevo_evolution_audit_{stamp}.md"
        json_path = STATE_DIR / "rainevo_evolution_audit_latest.json"
        md_path.write_text(render_markdown(report), encoding="utf-8")
        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["artifacts"] = {"markdown": str(md_path), "json": str(json_path)}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
