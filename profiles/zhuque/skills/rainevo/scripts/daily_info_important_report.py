#!/usr/bin/env python3
"""Generate daily_news_important JSON from compiled daily-info wiki markdown.

Reads the compiled markdown from
    skills/rainevo/memory/MacClaw/finance/compiled/每日信息汇总/{date}.md
and writes a compatible JSON to
    state/reports/daily_news_important/{date}.json

Output fields: date, generated_at, source, summary_items, formatted_summary
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional



def _find_workspace_root(start: Path) -> Path:
    """Find the OpenClaw workspace root from script or symlink paths."""
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")


WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
DAILY_INFO_WIKI_DIR = (
    WORKSPACE_ROOT
    / "skills"
    / "rainevo"
    / "memory"
    / "MacClaw"
    / "finance"
    / "compiled"
    / "每日信息汇总"
)
DAILY_NEWS_IMPORTANT_DIR = WORKSPACE_ROOT / "state" / "reports" / "daily_news_important"

_A_SHARE_CODE_RE = re.compile(
    r"(?<!\d)(?:[036]\d{5})(?:\.(?:SH|SZ|BJ))?(?!\d)", re.IGNORECASE
)
_DAILY_INFO_DETAIL_MARKERS = (
    "详细条目",
    "纪要明细",
    "纪要详情",
    "股票列表",
    "相关标的",
    "个股列表",
)


def _is_noise(text: str) -> bool:
    """Filter out detail-list / stock-code-dense text from wiki."""
    clean = str(text or "").strip()
    if not clean:
        return True
    if any(marker in clean for marker in _DAILY_INFO_DETAIL_MARKERS):
        return True
    code_count = len(_A_SHARE_CODE_RE.findall(clean))
    return code_count >= 3 or (code_count >= 2 and len(clean) <= 80)


def parse_wiki_to_items(markdown_text: str) -> Optional[Dict[str, Any]]:
    """Parse compiled daily-info wiki markdown to structured dict."""
    if not markdown_text or not markdown_text.strip():
        return None

    # Skip YAML front matter
    body = markdown_text
    if body.startswith("---"):
        end = body.find("---", 3)
        if end != -1:
            body = body[end + 3:]

    lines = body.splitlines()
    items: List[str] = []
    current_section = ""

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped == "---":
            continue

        m_h2 = re.match(r"^##\s+(.+)", stripped)
        if m_h2:
            current_section = m_h2.group(1).strip()
            continue

        m_h3 = re.match(r"^###\s+(.+)", stripped)
        if m_h3:
            text = (
                f"【{current_section}】{m_h3.group(1).strip()}"
                if current_section
                else m_h3.group(1).strip()
            )
            if not _is_noise(text):
                items.append(text)
            continue

        m_bold = re.match(r"^\*\*(.+?)\*\*[:：]?\s*(.*)", stripped)
        if m_bold and not stripped.startswith("|"):
            bold_title = m_bold.group(1).strip()
            rest = m_bold.group(2).strip()
            if rest:
                text = f"  · {bold_title}: {rest}" if items else f"{bold_title}: {rest}"
            else:
                text = f"  · {bold_title}" if items else bold_title
            if not _is_noise(text):
                items.append(text)
            continue

        if stripped.startswith("-") and not stripped.startswith("---") and not stripped.startswith("|-"):
            content = stripped.lstrip("- ").strip()
            if content and len(content) > 6 and not _is_noise(content):
                items.append(f"  - {content}")
                continue

    if not items:
        clean_lines = [
            ln.strip() for ln in body.splitlines() if not _is_noise(ln.strip())
        ]
        clean = "\n".join(clean_lines).strip()[:1500]
        if not clean:
            return None
        return {
            "formatted_summary": clean,
            "important_news_summary": clean,
            "items": [],
        }

    formatted = "\n".join(items)
    if len(formatted) > 2000:
        formatted = formatted[:2000] + "\n...(截断)"

    return {
        "formatted_summary": formatted,
        "important_news_summary": formatted,
        "items": items,
    }


def generate_important_report(date_str: str, dry_run: bool = False) -> Dict[str, Any]:
    """Generate the important report JSON for a given date."""
    wiki_path = DAILY_INFO_WIKI_DIR / f"{date_str}.md"
    if not wiki_path.exists():
        return {
            "ok": False,
            "error": f"wiki 文件不存在: {wiki_path}",
            "date": date_str,
        }

    markdown_text = wiki_path.read_text(encoding="utf-8")
    parsed = parse_wiki_to_items(markdown_text)
    if parsed is None:
        return {
            "ok": False,
            "error": "wiki 解析结果为空",
            "date": date_str,
        }

    output = {
        "date": date_str,
        "generated_at": datetime.now().isoformat(),
        "source": str(wiki_path),
        "summary_items": parsed.get("items", []),
        "formatted_summary": parsed.get("formatted_summary", ""),
    }

    out_path = DAILY_NEWS_IMPORTANT_DIR / f"{date_str}.json"

    if dry_run:
        return {
            "ok": True,
            "date": date_str,
            "dry_run": True,
            "would_write": str(out_path),
            "summary_length": len(output["formatted_summary"]),
            "item_count": len(output["summary_items"]),
        }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    return {
        "ok": True,
        "date": date_str,
        "written": str(out_path),
        "summary_length": len(output["formatted_summary"]),
        "item_count": len(output["summary_items"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate daily_news_important JSON from compiled wiki."
    )
    parser.add_argument("--date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    result = generate_important_report(args.date, dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
