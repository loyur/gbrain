#!/usr/bin/env python3
"""Phase 4: Generate structured topic report from compiled manifest.

Filters manifest by topic category/tags/stock_code, produces markdown.

Usage:
    python3 finance_topic_report.py --topic AI算力 --since 7
    python3 finance_topic_report.py --topic 稀土 --since 30
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def _find_workspace_root(start: Path) -> Path:
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")


WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo_reading"
MANIFEST_PATH = STATE_DIR / "finance_compiled_manifest.json"

# ---------------------------------------------------------------------------
# Topic mapping
# ---------------------------------------------------------------------------

TOPIC_MAP = {
    "AI算力": {
        "categories": ["AI算力"],
        "tags_contains": ["算力", "AI", "算租", "光模块", "液冷", "PCB", "DrMOS"],
    },
    "稀土": {
        "categories": ["周期行业"],
        "tags_contains": ["稀土", "氧化镝", "镝"],
        "stock_codes": ["000831.SZ"],
        "stock_names": ["中国稀土"],
    },
    "持仓": {
        "categories": [],
        "stock_codes": ["000831.SZ", "688347.SH"],
    },
    "政策": {
        "categories": ["政策"],
        "tags_contains": ["政策", "监管"],
    },
    "QMT": {
        "categories": ["交易规则", "方法论"],
        "tags_contains": ["量化", "QMT", "交易", "策略"],
    },
}


def match_topic(entry: Dict[str, Any], topic: str) -> bool:
    """Check if a manifest entry matches the given topic."""
    config = TOPIC_MAP.get(topic)
    if not config:
        # Fallback: match by category name containing topic
        return topic in entry.get("category", "")

    categories = config.get("categories", [])
    tags_contains = config.get("tags_contains", [])
    stock_codes = config.get("stock_codes", [])
    stock_names = config.get("stock_names", [])

    entry_category = entry.get("category", "")
    entry_tags = entry.get("tags", [])
    if isinstance(entry_tags, str):
        entry_tags = [entry_tags]
    entry_code = (entry.get("stock_code") or "").upper()
    entry_name = entry.get("stock_name", "")

    # Category match
    if entry_category in categories:
        return True

    # Stock code match
    if entry_code and entry_code in [s.upper() for s in stock_codes]:
        return True

    # Stock name match
    if entry_name and entry_name in stock_names:
        return True

    # Tag contains match
    for tag in entry_tags:
        for pattern in tags_contains:
            if pattern in tag:
                return True

    return False


def extract_section_content(path: Path, section_markers: List[str]) -> List[str]:
    """Extract lines from a markdown file near section markers."""
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []

    lines = []
    for marker in section_markers:
        idx = text.find(marker)
        if idx != -1:
            # Get the heading line and next ~5 lines
            chunk = text[idx:idx+1000]
            for line in chunk.splitlines()[:10]:
                line = line.strip()
                if line and not line.startswith("<!--"):
                    lines.append(line)
            break

    if not lines:
        # Fallback: first non-frontmatter content
        body = text
        if body.startswith("---"):
            end = body.find("---", 3)
            if end != -1:
                body = body[end + 3:]
        for line in body.splitlines()[:20]:
            line = line.strip()
            if line and not line.startswith("<!--") and not line.startswith("---"):
                lines.append(line)

    return lines[:8]


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Generate topic report from manifest")
    parser.add_argument("--topic", required=True, help="Topic name (AI算力/稀土/持仓/政策/QMT)")
    parser.add_argument("--since", type=int, default=7, help="Days to look back (default: 7)")
    args = parser.parse_args()

    if not MANIFEST_PATH.exists():
        print("Manifest not found; run finance_manifest.py first", file=sys.stderr)
        return 1

    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    entries = manifest.get("entries", [])
    now = datetime.now(tz=timezone.utc)
    cutoff_ts = int((now - timedelta(days=args.since)).timestamp())

    # Filter by topic and recency
    matched: List[Tuple[int, Dict[str, Any]]] = []
    for entry in entries:
        if not match_topic(entry, args.topic):
            continue
        mtime = entry.get("mtime", 0)
        if mtime < cutoff_ts:
            continue
        matched.append((mtime, entry))

    # Sort by mtime descending
    matched.sort(key=lambda x: x[0], reverse=True)

    topic_label = args.topic
    report_date = now.strftime("%Y-%m-%d")

    # Build report
    report_lines = []
    report_lines.append(f"# 【专题】{topic_label} — {report_date}")
    report_lines.append(f"")
    report_lines.append(f"> 统计范围：近 {args.since} 天（{cutoff_ts}） | 命中文档数：{len(matched)}")
    report_lines.append(f"")

    # -- 本周新增事实 --
    report_lines.append(f"## 本周新增事实")
    if matched:
        # Group by category for readability
        from collections import defaultdict
        by_category: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for _, entry in matched:
            cat = entry.get("category", "未分类")
            by_category[cat].append(entry)

        for cat, cat_entries in sorted(by_category.items()):
            report_lines.append(f"")
            report_lines.append(f"### {cat}（{len(cat_entries)} 篇）")
            for entry in cat_entries:
                title = entry.get("title", "?")
                path = entry.get("path", "")
                date = entry.get("date", entry.get("updated", "?"))
                report_lines.append(f"- **{title}** — ({date})")
                # Get first few content lines
                full_path = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "compiled" / path
                summary = extract_section_content(Path(full_path), ["核心判断", "关键信息", "## 一", "## 摘要"])
                for s_line in summary:
                    report_lines.append(f"  - {s_line[:120]}")
    else:
        report_lines.append(f"- 近 {args.since} 天内无新增/更新文档")
    report_lines.append(f"")

    # -- 变化 --
    report_lines.append(f"## 变化")
    report_lines.append(f"- 近 {args.since} 天共 {len(matched)} 篇相关文档更新")
    if matched:
        earliest = matched[-1][1] if matched else None
        latest = matched[0][1] if matched else None
        if earliest:
            report_lines.append(f"- 最早更新: {earliest.get('date', '?')} — {earliest.get('title','')}")
        if latest:
            report_lines.append(f"- 最近更新: {latest.get('date', '?')} — {latest.get('title','')}")
    report_lines.append(f"")

    # -- 确定性 --
    report_lines.append(f"## 确定性")
    high_conf = [e for _, e in matched if (e.get("confidence") or "").lower() == "high"]
    mid_conf = [e for _, e in matched if (e.get("confidence") or "").lower() == "medium"]
    if high_conf:
        report_lines.append(f"- ✅ **高确定性** ({len(high_conf)} 篇):")
        for e in high_conf:
            report_lines.append(f"  - {e.get('title','?')} ({e.get('path','')})")
    if mid_conf:
        report_lines.append(f"- 🔶 **中等确定性** ({len(mid_conf)} 篇)")
    report_lines.append(f"- 建议交叉验证所有 medium 级别的信息来源")
    report_lines.append(f"")

    # -- 风险/待验证 --
    report_lines.append(f"## 风险/待验证")
    risks_found = False
    for _, entry in matched:
        title = entry.get("title", "")
        path = entry.get("path", "")
        # Check for risk keywords in content
        full_path = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "compiled" / path
        if Path(full_path).exists():
            try:
                text = Path(full_path).read_text(encoding="utf-8", errors="replace")
                for risk_marker in ["风险", "矛盾", "待核实", "冲突", "gap", "contradiction"]:
                    if risk_marker in text:
                        report_lines.append(f"- ⚠️ {title} — 包含 \"{risk_marker}\"")
                        risks_found = True
                        break
            except Exception:
                pass
    if not risks_found:
        report_lines.append(f"- 本文档中未检测到明确风险标记")
    report_lines.append(f"")

    # -- 推荐阅读 --
    report_lines.append(f"## 推荐阅读")
    for i, (_, entry) in enumerate(matched[:10]):
        path = entry.get("path", "")
        title = entry.get("title", "?")
        updated = entry.get("updated", entry.get("date", "?"))
        conf = entry.get("confidence", "?")
        report_lines.append(f"- {path} (updated: {updated}, confidence: {conf})")
        report_lines.append(f"  → {title}")

    # Output
    print("\n".join(report_lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
