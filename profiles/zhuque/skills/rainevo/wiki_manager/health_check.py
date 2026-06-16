#!/usr/bin/env python3
"""
gbrain Wiki 健康度自检脚本

检查项：
  empty            页面正文 < 50 字符
  category         缺少 category 字段
  tags             缺少 tags 字段
  outdated         date 距今超过 365 天且无更新
  orphan           无 inbound links（孤立页面）
  compiled_quality compiled 页面中 heuristic/低质量标记

使用方式：
  python3 skills/rainevo/scripts/wiki_health_check.py                       # 完整检查
  python3 skills/rainevo/scripts/wiki_health_check.py --check empty,orphan  # 特定检查项
  python3 skills/rainevo/scripts/wiki_health_check.py --tag wiki            # 只检查带 wiki tag 的页面

退出码：0=全部健康, 1=有问题页面
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ._shared import WORKSPACE_ROOT, get_domain_config, load_markdown

# ── constants ───────────────────────────────────────────────────────────────
DOMAINS = ("ai", "finance", "reading")
ALL_CHECKS = {"empty", "category", "tags", "outdated", "orphan", "compiled_quality"}
NOW = datetime.now(timezone.utc)
STALE_DAYS = 365
MIN_BODY_LENGTH = 50

# heuristic markers for low-quality compiled pages
LOW_QUALITY_MARKERS = [
    "heuristic",
    "low confidence",
    "auto-generated stub",
    "placeholder",
    "待编译",
    "待完善",
    "TODO",
    "FIXME",
]


# ── helpers ─────────────────────────────────────────────────────────────────


def _parse_date(value: Any) -> datetime | None:
    """Parse a frontmatter date value; returns None on failure.

    Accepts: ISO strings (2026-04-29, 2026-04-29T01:36:04+00:00),
    datetime.date, datetime.datetime, or None.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value
    s = str(value).strip()
    if not s:
        return None
    # try ISO formats
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S%z",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    return None


def _collect_pages() -> list[dict[str, Any]]:
    """Walk raw + compiled dirs across all domains; return page records."""
    pages: list[dict[str, Any]] = []

    for domain in DOMAINS:
        try:
            cfg = get_domain_config(domain)
        except ValueError:
            continue

        for dir_type, root in [("raw", cfg.raw_dir), ("compiled", cfg.compiled_dir)]:
            if not root.exists():
                continue
            for path in sorted(root.rglob("*.md")):
                # skip _weekly_distill and special root files that wrap other content
                rel = path.relative_to(root).as_posix()
                if path.name in ("index.md", "log.md") and dir_type == "compiled":
                    continue

                try:
                    frontmatter, body = load_markdown(path)
                except Exception:
                    continue

                pages.append(
                    {
                        "domain": domain,
                        "dir_type": dir_type,
                        "path": path,
                        "rel_path": f"{domain}/{dir_type}/{rel}",
                        "slug": path.stem,
                        "frontmatter": frontmatter,
                        "body": body,
                    }
                )

    return pages


def _filter_by_domain(pages: list[dict[str, Any]], domain: str) -> list[dict[str, Any]]:
    normalized = str(domain or "all").strip().lower()
    if normalized == "all":
        return pages
    return [page for page in pages if page["domain"] == normalized]


def _extract_tags(frontmatter: dict[str, Any]) -> list[str]:
    """Extract tags from frontmatter, handling list / string / absent."""
    raw = frontmatter.get("tags")
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if t]
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        # try comma / space separated
        return [t.strip() for t in re.split(r"[,，\s]+", s) if t.strip()]
    return []


def _extract_wiki_links(body: str) -> list[str]:
    """Return slugs referenced via [[…]] wiki links in body text."""
    return re.findall(r"\[\[([^\]|#]+?)(?:[|#][^\]]+)?\]\]", body)


def _build_link_graph(pages: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Build inbound-link graph: slug_lower -> set of slug(s) that link to it.

    Sources of links:
    1. [[slug]] wiki-style links in body
    2. sources frontmatter field (compiled → raw references)
    3. raw_file in provenance (compiled → raw references)
    """
    # pre-build slug index: lowercased slug -> set of original slugs
    slug_index: dict[str, set[str]] = defaultdict(set)
    for p in pages:
        slug_index[p["slug"].lower()].add(p["slug"])

    # step 1: collect outgoing links per slug
    outgoing: dict[str, set[str]] = defaultdict(set)
    for p in pages:
        src_slug = p["slug"].lower()
        targets: set[str] = set()

        # (a) [[slug]] wiki links from body
        for raw in _extract_wiki_links(p["body"]):
            t = raw.strip()
            if t:
                targets.add(Path(t).stem.lower())

        # (b) sources frontmatter → raw file references
        sources = p["frontmatter"].get("sources")
        if isinstance(sources, list):
            for s in sources:
                s = str(s).strip()
                if s:
                    targets.add(Path(s).stem.lower())
        elif isinstance(sources, str) and sources.strip():
            targets.add(Path(sources.strip()).stem.lower())

        # (c) provenance.raw_file → raw file references
        provenance = p["frontmatter"].get("provenance")
        if isinstance(provenance, dict):
            raw_file = provenance.get("raw_file", "")
            if raw_file:
                targets.add(Path(str(raw_file)).stem.lower())

        outgoing[src_slug] = targets

    # step 2: invert to inbound (normalize all slugs to lowercase)
    inbound: dict[str, set[str]] = defaultdict(set)
    for src, target_set in outgoing.items():
        for tgt in target_set:
            # match against actual page slugs (case-insensitive)
            if tgt in slug_index:
                for original_slug in slug_index[tgt]:
                    inbound[original_slug].add(src)

    return dict(inbound)


# ── check functions ─────────────────────────────────────────────────────────


def check_empty(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pages with stripped body < MIN_BODY_LENGTH chars."""
    issues = []
    for p in pages:
        body = p["body"].strip()
        # for raw ingestion stubs, skip the ## Source / ## Content boilerplate
        # and extract real content
        if p["dir_type"] == "raw":
            # raw pages may wrap real content after ## Content
            m = re.search(r"##\s*Content\s*\n", body)
            if m:
                body = body[m.end() :].strip()
                # unwrap code fences
                if body.startswith("```"):
                    body = re.sub(r"^```[a-z]*\s*", "", body, count=1)
                    body = re.sub(r"\n```\s*$", "", body, count=1)
        if len(body) < MIN_BODY_LENGTH:
            issues.append(
                {
                    "rel_path": p["rel_path"],
                    "domain": p["domain"],
                    "check": "empty",
                    "detail": f"body length {len(body)} < {MIN_BODY_LENGTH}",
                }
            )
    return issues


def check_category(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pages missing the 'category' field in frontmatter."""
    issues = []
    for p in pages:
        if "category" not in p["frontmatter"]:
            issues.append(
                {
                    "rel_path": p["rel_path"],
                    "domain": p["domain"],
                    "check": "category",
                    "detail": "missing category field",
                }
            )
    return issues


def check_tags(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pages with no tags or empty tags."""
    issues = []
    for p in pages:
        tags = _extract_tags(p["frontmatter"])
        if not tags:
            issues.append(
                {
                    "rel_path": p["rel_path"],
                    "domain": p["domain"],
                    "check": "tags",
                    "detail": "missing or empty tags field",
                }
            )
    return issues


def check_outdated(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pages whose most recent date field is > STALE_DAYS ago."""
    issues = []
    cutoff = NOW - timedelta(days=STALE_DAYS)
    for p in pages:
        fm = p["frontmatter"]
        # prefer 'updated', fall back to 'created', then 'date'
        candidates = [
            _parse_date(fm.get("updated")),
            _parse_date(fm.get("created")),
            _parse_date(fm.get("date")),
            _parse_date(fm.get("updatedAt")),
            _parse_date(fm.get("ingestedAt")),
        ]
        latest = None
        for dt in candidates:
            if dt is not None and (latest is None or dt > latest):
                latest = dt
        if latest is None:
            # no date at all → skip (not explicitly stale, just unknown)
            continue
        if latest < cutoff:
            issues.append(
                {
                    "rel_path": p["rel_path"],
                    "domain": p["domain"],
                    "check": "outdated",
                    "detail": f"last updated {latest.date().isoformat()} ({ (NOW - latest).days } days ago)",
                }
            )
    return issues


def check_orphan(
    pages: list[dict[str, Any]], inbound: dict[str, set[str]] | None = None
) -> list[dict[str, Any]]:
    """Pages with no inbound wiki links from any other page."""
    if inbound is None:
        inbound = _build_link_graph(pages)
    issues = []
    all_slugs = {p["slug"] for p in pages}
    for p in pages:
        slug = p["slug"]
        refs = inbound.get(slug, set())
        # exclude self-references (case-insensitive)
        refs = {r for r in refs if r.lower() != slug.lower()}
        if not refs:
            issues.append(
                {
                    "rel_path": p["rel_path"],
                    "domain": p["domain"],
                    "check": "orphan",
                    "detail": "no inbound links from other pages",
                }
            )
    return issues


def check_compiled_quality(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compiled pages with heuristic / low-quality markers."""
    issues = []
    for p in pages:
        if p["dir_type"] != "compiled":
            continue
        fm = p["frontmatter"]
        body_lower = p["body"].lower()

        reasons: list[str] = []

        # confidence == low
        confidence = str(fm.get("confidence", "")).strip().lower()
        if confidence == "low":
            reasons.append("confidence=low")

        # llm_attempts with errors
        provenance = fm.get("provenance")
        if isinstance(provenance, dict):
            attempts = provenance.get("llm_attempts", [])
            if isinstance(attempts, list):
                for a in attempts:
                    if isinstance(a, dict) and str(a.get("ok", "")).lower() in ("false", "no"):
                        reasons.append(f"llm_attempt error: {a.get('error', 'unknown')}")
                        break  # one error is enough

        # heuristic markers in body
        for marker in LOW_QUALITY_MARKERS:
            if marker.lower() in body_lower:
                reasons.append(f"body contains '{marker}'")

        # AUTO-GENERATED block: extract content WITHIN the block
        # (not outside it). If the auto-generated content itself is minimal,
        # the compilation produced a near-empty result.
        m_ag = re.search(
            r"<!--\s*AUTO-GENERATED.*?START\s*-->(.*?)<!--\s*AUTO-GENERATED.*?END\s*-->",
            p["body"],
            flags=re.DOTALL,
        )
        if m_ag:
            inner = m_ag.group(1)
            # remove markdown decorations to get plain text length
            text = re.sub(r"^#+\s+.+", "", inner, flags=re.MULTILINE)
            text = re.sub(
                r"\*\*|\||`|\[|\]|\(|\)|>|(?<!\w)-(?!\w)", "", text
            )
            text = re.sub(r"\s+", " ", text).strip()
            if len(text) < 100:
                reasons.append(
                    f"auto-generated block has minimal content ({len(text)} chars)"
                )

        if reasons:
            issues.append(
                {
                    "rel_path": p["rel_path"],
                    "domain": p["domain"],
                    "check": "compiled_quality",
                    "detail": "; ".join(reasons),
                }
            )

    return issues


# ── main ────────────────────────────────────────────────────────────────────


def _filter_by_tag(
    pages: list[dict[str, Any]], tag: str
) -> list[dict[str, Any]]:
    """Return only pages whose tags include the given tag (case-insensitive)."""
    tag_lower = tag.strip().lower()
    return [
        p
        for p in pages
        if any(t.lower() == tag_lower for t in _extract_tags(p["frontmatter"]))
    ]


def _run_checks(
    pages: list[dict[str, Any]],
    active_checks: set[str],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, set[str]] | None]:
    """Run selected checks; return (results_by_check, inbound_graph)."""
    results: dict[str, list[dict[str, Any]]] = {}

    inbound: dict[str, set[str]] | None = None
    if "orphan" in active_checks:
        inbound = _build_link_graph(pages)

    check_map = {
        "empty": lambda: check_empty(pages),
        "category": lambda: check_category(pages),
        "tags": lambda: check_tags(pages),
        "outdated": lambda: check_outdated(pages),
        "orphan": lambda: check_orphan(pages, inbound),
        "compiled_quality": lambda: check_compiled_quality(pages),
    }

    for check_name in sorted(active_checks):
        results[check_name] = check_map[check_name]()

    return results, inbound


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="gbrain Wiki 健康度自检",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--check",
        type=str,
        default="all",
        help=f"要运行的检查项，逗号分隔。可选: {','.join(sorted(ALL_CHECKS))}, all (默认: all)",
    )
    parser.add_argument(
        "--tag",
        type=str,
        default=None,
        help="只检查带指定 tag 的页面",
    )
    parser.add_argument(
        "--domain",
        choices=[*DOMAINS, "all"],
        default="all",
        help="只检查指定 Wiki domain (默认: all)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=None,
        help="JSON 报告输出目录 (默认: WORKSPACE/logs)",
    )
    args = parser.parse_args(argv)

    # resolve active checks
    if args.check.strip().lower() == "all":
        active_checks = ALL_CHECKS.copy()
    else:
        active_checks = set()
        for name in args.check.split(","):
            name = name.strip().lower()
            if name in ALL_CHECKS:
                active_checks.add(name)
            else:
                print(f"⚠️  未知检查项: {name}，已跳过 (可选: {', '.join(sorted(ALL_CHECKS))})")
        if not active_checks:
            print("❌ 没有有效的检查项")
            return 2

    # collect pages
    pages = _filter_by_domain(_collect_pages(), args.domain)

    # apply tag filter
    if args.tag:
        pages = _filter_by_tag(pages, args.tag)
        if not pages:
            print(f"⚠️  没有找到带 tag='{args.tag}' 的页面")
            return 1

    # build domain summary
    domain_counts: dict[str, dict[str, int]] = {}
    for p in pages:
        d = p["domain"]
        if d not in domain_counts:
            domain_counts[d] = {"raw": 0, "compiled": 0, "total": 0}
        domain_counts[d][p["dir_type"]] += 1
        domain_counts[d]["total"] += 1

    # run checks
    results, _inbound = _run_checks(pages, active_checks)

    # compile summary
    total_issues = sum(len(issues) for issues in results.values())
    has_issues = total_issues > 0

    # ── console report ──────────────────────────────────────────────────
    print("=" * 60)
    print("📋 gbrain Wiki 健康度报告")
    print(f"   时间: {NOW.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    print(f"   检查项: {', '.join(sorted(active_checks))}")
    if args.tag:
        print(f"   Tag 过滤: {args.tag}")
    print("=" * 60)

    print(f"\n📊 页面统计 (检查范围: {len(pages)} 页)")
    for domain, counts in sorted(domain_counts.items()):
        print(f"   {domain}: {counts['total']} 页 (raw={counts['raw']}, compiled={counts['compiled']})")

    print(f"\n🔍 检查结果: {'❌ 有问题' if has_issues else '✅ 全部健康'}")
    print(f"   问题总数: {total_issues}")

    for check_name in sorted(results):
        issues = results[check_name]
        label = {
            "empty": "空内容",
            "category": "缺少分类",
            "tags": "缺少标签",
            "outdated": "过时页面",
            "orphan": "孤立页面",
            "compiled_quality": "编译质量",
        }.get(check_name, check_name)

        icon = "❌" if issues else "✅"
        print(f"\n  {icon} {label}: {len(issues)} 个问题")

        if issues:
            # group by domain
            by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for i in issues:
                by_domain[i["domain"]].append(i)
            for domain, items in sorted(by_domain.items()):
                print(f"     [{domain}] {len(items)} 页:")
                for item in items[:10]:  # show first 10
                    print(f"       • {item['rel_path']}")
                    print(f"         {item['detail']}")
                if len(items) > 10:
                    print(f"       ... 还有 {len(items) - 10} 页")

    print("\n" + "=" * 60)

    # ── JSON report ─────────────────────────────────────────────────────
    today_str = NOW.strftime("%Y-%m-%d")
    output_dir = Path(args.output_dir) if args.output_dir else (WORKSPACE_ROOT / "logs")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"wiki_health_{today_str}.json"

    report = {
        "timestamp": NOW.isoformat(),
        "checks": sorted(active_checks),
        "tag_filter": args.tag,
        "summary": {
            "total_pages": len(pages),
            "total_issues": total_issues,
            "healthy": not has_issues,
            "by_domain": {
                d: {"raw": c["raw"], "compiled": c["compiled"], "total": c["total"]}
                for d, c in sorted(domain_counts.items())
            },
            "by_check": {name: len(issues) for name, issues in sorted(results.items())},
        },
        "issues": results,
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"📄 JSON 报告: {output_path}")
    print(f"   退出码: {1 if has_issues else 0}")

    return 1 if has_issues else 0


if __name__ == "__main__":
    sys.exit(main())
