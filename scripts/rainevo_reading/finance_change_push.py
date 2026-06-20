#!/usr/bin/env python3
"""Phase 2: Change push — find newly updated/created pages since last seen.

Reads manifest + watchlist, scores changes, outputs markdown push report.

Usage:
    python3 finance_change_push.py               # update last_seen + output
    python3 finance_change_push.py --dry-run      # only output, no last_seen update
    python3 finance_change_push.py --dry-run | cat  # pipe to other tools
"""

from __future__ import annotations

import json
import os
import re
import sys
import yaml
from datetime import datetime, timezone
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
WATCHLIST_PATH = STATE_DIR / "watchlist.yaml"
LAST_SEEN_PATH = STATE_DIR / "push_last_seen.json"

# ---------------------------------------------------------------------------
# Scoring logic
# ---------------------------------------------------------------------------

def load_watchlist() -> Dict[str, Any]:
    """Load watchlist from yaml."""
    if not WATCHLIST_PATH.exists():
        return {"stock_codes": [], "themes": [], "risk_terms": []}
    with open(WATCHLIST_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_last_seen() -> Dict[str, Any]:
    """Load last seen state, or initialize empty."""
    if LAST_SEEN_PATH.exists():
        with open(LAST_SEEN_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"timestamp": 0, "paths": []}


def save_last_seen(timestamp: int, paths: List[str]) -> None:
    """Persist last seen state."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    data = {
        "timestamp": timestamp,
        "timestamp_iso": datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(),
        "paths": sorted(paths),
    }
    LAST_SEEN_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def score_entry(
    entry: Dict[str, Any],
    watchlist: Dict[str, Any],
) -> int:
    """Score a manifest entry based on watchlist hits.

    Scoring rules:
      - watchlist stock_code hit  → +30
      - watchlist theme hit       → +20
      - risk_terms hit            → +25
      - category = 每日信息汇总    → +15
      - confidence = high         → +10
      - 个股分析 + watchlist      → +40
    """
    score = 0
    reasons: List[str] = []

    stock_codes = watchlist.get("stock_codes", [])
    themes = watchlist.get("themes", [])
    risk_terms = watchlist.get("risk_terms", [])

    entry_code = (entry.get("stock_code") or "").upper()
    entry_category = entry.get("category", "")
    entry_confidence = (entry.get("confidence") or "").lower()
    entry_title = entry.get("title", "")
    entry_path = entry.get("path", "")

    # Stock code hit
    if entry_code and entry_code in [s.upper() for s in stock_codes]:
        score += 30
        reasons.append(f"持仓代码命中: {entry_code}")

    # Theme hit (category or tags match)
    entry_tags = entry.get("tags", [])
    if isinstance(entry_tags, str):
        entry_tags = [entry_tags]
    for theme in themes:
        if theme in entry_category or theme in entry_title or theme in entry_path:
            score += 20
            reasons.append(f"主题命中: {theme}")
            break
        for tag in entry_tags:
            if theme in tag:
                score += 20
                reasons.append(f"标签主题命中: {theme}")
                break

    # Risk terms hit (in title or path)
    for term in risk_terms:
        if term in entry_title or term in entry_path:
            score += 25
            reasons.append(f"风险词命中: {term}")
            break

    # Category bonus
    if entry_category == "每日信息汇总":
        score += 15

    # Confidence bonus
    if entry_confidence == "high":
        score += 10
        reasons.append("高确定性")

    # 个股分析 + watchlist stock
    if entry_category == "个股分析" and entry_code in [s.upper() for s in stock_codes]:
        score += 40
        reasons.append("个股分析+持仓")

    return score


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Find and score changed/updated pages")
    parser.add_argument("--dry-run", action="store_true", help="Don't update last_seen")
    args = parser.parse_args()

    # Load data
    if not MANIFEST_PATH.exists():
        print("Manifest not found; run finance_manifest.py first", file=sys.stderr)
        return 1

    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    watchlist = load_watchlist()
    last_seen = load_last_seen()

    entries = manifest.get("entries", [])
    last_seen_ts = last_seen.get("timestamp", 0)
    last_seen_paths = set(last_seen.get("paths", []))

    now_ts = int(datetime.now().timestamp())

    # Find new/updated entries since last seen
    scored: List[Tuple[int, Dict[str, Any], List[str]]] = []

    for entry in entries:
        mtime = entry.get("mtime", 0)
        path = entry.get("path", "")

        if mtime > last_seen_ts and path not in last_seen_paths:
            score_val = score_entry(entry, watchlist)
            reasons = []
            # Recalculate reasons for display
            stock_codes = watchlist.get("stock_codes", [])
            themes = watchlist.get("themes", [])
            risk_terms = watchlist.get("risk_terms", [])
            entry_code = (entry.get("stock_code") or "").upper()
            entry_category = entry.get("category", "")
            entry_confidence = (entry.get("confidence") or "").lower()
            entry_title = entry.get("title", "")
            entry_tags = entry.get("tags", [])

            if entry_code and entry_code in [s.upper() for s in stock_codes]:
                reasons.append(f"持仓代码命中: {entry_code}")
            for theme in themes:
                if theme in entry_category or theme in entry_title or theme in path:
                    reasons.append(f"主题命中: {theme}")
                    break
                for tag in (entry_tags if isinstance(entry_tags, list) else []):
                    if theme in tag:
                        reasons.append(f"标签主题命中: {theme}")
                        break
            for term in risk_terms:
                if term in entry_title or term in path:
                    reasons.append(f"风险词: {term}")
                    break
            if entry_confidence == "high":
                if "高确定性" not in reasons:
                    reasons.append("高确定性")
            if entry_category == "个股分析" and entry_code in [s.upper() for s in stock_codes]:
                if "个股分析+持仓" not in reasons:
                    reasons.append("个股分析+持仓")

            scored.append((score_val, entry, reasons))

    # Sort by score descending
    scored.sort(key=lambda x: x[0], reverse=True)

    # Output markdown
    if not scored:
        # Silent when no hits
        return 0

    print("# 金融域变更推送 — 新增/更新页面")
    print(f"> 生成时间: {datetime.now().isoformat()}")
    print(f"> 本次变更数: {len(scored)}")
    print()

    for score_val, entry, reasons in scored:
        title = entry.get("title", "?")
        path = entry.get("path", "")
        category = entry.get("category", "")
        updated = entry.get("updated", "?")
        reason_str = ", ".join(reasons) if reasons else "常规更新"
        print(f"[{score_val:3d}] {path} | {title} | {reason_str}")

    print()
    print("---")

    # Update last_seen (unless dry-run)
    if not args.dry_run:
        all_paths = set(entry.get("path", "") for entry in entries if entry.get("mtime", 0) > last_seen_ts)
        save_last_seen(now_ts, list(all_paths))
        print(f"\n> last_seen 已更新至 {datetime.fromtimestamp(now_ts).isoformat()}")
    else:
        print(f"\n> [dry-run] last_seen 未更新")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
