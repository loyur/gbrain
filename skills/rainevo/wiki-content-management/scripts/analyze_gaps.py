#!/usr/bin/env python3
"""Analyze [!gap] placeholders in macwiki finance files — count, classify, report."""
from __future__ import annotations
import re, json
from collections import Counter
from pathlib import Path

WIKI_DIR = Path.home() / ".hermes/skills/rainevo/memory/macwiki/finance"
GAP_RE = re.compile(r'^> \[!(?:gap|data_missing)\].*$', re.MULTILINE)

def classify_gap(text: str) -> str:
    """Simple classifier for gap types."""
    gap_lines = GAP_RE.findall(text)
    types = Counter()
    for line in gap_lines:
        line_lower = line.lower()
        if any(kw in line_lower for kw in ("业务", "商业", "模式", "靠什么", "赚", "产品")):
            types["A:业务/商业"] += 1
        elif any(kw in line_lower for kw in ("财务", "营收", "利润", "毛利率", "费用")):
            types["B:财务"] += 1
        elif any(kw in line_lower for kw in ("增长", "催化", "驱动", "订单", "产能")):
            types["C:增长"] += 1
        elif any(kw in line_lower for kw in ("风险", "提示", "不确定性")):
            types["D:风险"] += 1
        elif any(kw in line_lower for kw in ("核心", "矛盾", "判断", "关注")):
            types["E:判断/矛盾"] += 1
        else:
            types["F:其他/截断"] += 1
    return types.most_common(1)[0][0] if types else "F:其他/截断"

def main() -> int:
    total_gaps = 0
    file_gaps: list[dict] = []
    type_counts: Counter = Counter()

    for md_path in sorted(WIKI_DIR.rglob("*.md")):
        text = md_path.read_text(encoding="utf-8")
        gaps = GAP_RE.findall(text)
        if gaps:
            rel = str(md_path.relative_to(WIKI_DIR))
            file_gaps.append({
                "path": rel,
                "count": len(gaps),
                "primary_type": classify_gap(text),
            })
            total_gaps += len(gaps)
            type_counts[classify_gap(text)] += len(gaps)

    # Sort by gap count desc
    file_gaps.sort(key=lambda x: x["count"], reverse=True)

    report = {
        "total_gaps": total_gaps,
        "total_files": len(file_gaps),
        "type_distribution": dict(type_counts.most_common()),
        "top_files": file_gaps[:20],
        "summary": {
            f"{f['path']}: {f['count']} gaps ({f['primary_type']})"
            for f in file_gaps[:10]
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
