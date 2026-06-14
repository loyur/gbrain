#!/usr/bin/env python3
"""A-share retail sentiment crawler for XiaoHongShu and Xueqiu."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
WIKI_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/finance"
RAW_ROOT = WIKI_ROOT / "raw/散户情绪"
COMPILED_ROOT = WIKI_ROOT / "compiled/散户情绪"

XHS_KEYWORDS = ["A股", "今日A股", "A股 复盘", "A股 散户", "A股 情绪", "A股 亏钱"]
THEME_KEYWORDS = [
    "半导体",
    "机器人",
    "AI",
    "算力",
    "券商",
    "新能源",
    "光伏",
    "电池",
    "消费",
    "医药",
    "地产",
    "军工",
    "黄金",
    "银行",
    "中字头",
    "北交所",
    "科创",
    "创业板",
    "沪深300",
]
SENTIMENT_WORDS = ["涨", "跌", "亏", "赚", "牛市", "熊市", "割肉", "抄底", "回本", "满仓", "空仓", "踏空", "恐慌"]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", dest="target_date", help="YYYY-MM-DD，默认当天")
    parser.add_argument("--window", required=True, choices=("midday", "evening"))
    parser.add_argument("--xhs-limit", type=int, default=8)
    parser.add_argument("--xueqiu-limit", type=int, default=20)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def resolve_date(raw: str | None) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date() if raw else date.today()


def run_command(cmd: list[str], timeout: int = 90) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    proc = subprocess.run(
        cmd,
        cwd=WORKSPACE_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
        env=env,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_jsonish(text: str) -> list[Any]:
    data = text.strip()
    if not data:
        return []
    try:
        loaded = json.loads(data)
        return loaded if isinstance(loaded, list) else [loaded]
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    idx = 0
    items: list[Any] = []
    while idx < len(data):
        while idx < len(data) and data[idx] in " \t\r\n,":
            idx += 1
        if idx >= len(data):
            break
        try:
            value, end = decoder.raw_decode(data, idx)
        except json.JSONDecodeError:
            break
        items.append(value)
        idx = end
    return items


def flatten_dict_items(items: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            rows.append(item)
        elif isinstance(item, list):
            rows.extend(x for x in item if isinstance(x, dict))
    return rows


def crawl_xhs(limit: int) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for keyword in XHS_KEYWORDS:
        rc, stdout, stderr = run_command(
            ["opencli", "xiaohongshu", "search", keyword, "--limit", str(limit), "-f", "json"],
            timeout=120,
        )
        if rc != 0:
            errors.append({"keyword": keyword, "error": (stderr or stdout).strip()[-500:]})
            continue
        for row in flatten_dict_items(parse_jsonish(stdout)):
            url = str(row.get("url") or "")
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            row["keyword"] = keyword
            results.append(row)
    return {"ok": not errors or bool(results), "items": results, "errors": errors}


def crawl_xueqiu(limit: int) -> dict[str, Any]:
    payload: dict[str, Any] = {"hot_posts": [], "hot_stocks": [], "errors": []}
    commands = {
        "hot_posts": ["opencli", "xueqiu", "hot", "--limit", str(limit), "-f", "json"],
        "hot_stocks": ["opencli", "xueqiu", "hot-stock", "--limit", str(limit), "-f", "json"],
    }
    for key, cmd in commands.items():
        rc, stdout, stderr = run_command(cmd, timeout=120)
        if rc != 0:
            payload["errors"].append({"target": key, "error": (stderr or stdout).strip()[-500:]})
            continue
        payload[key] = flatten_dict_items(parse_jsonish(stdout))
    payload["ok"] = not payload["errors"] or bool(payload["hot_posts"] or payload["hot_stocks"])
    return payload


def text_of(row: dict[str, Any]) -> str:
    parts = [row.get("title"), row.get("text"), row.get("name"), row.get("symbol")]
    return " ".join(str(part) for part in parts if part)


def keyword_counts(rows: list[dict[str, Any]], keywords: list[str]) -> list[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for row in rows:
        haystack = text_of(row)
        for keyword in keywords:
            if keyword.lower() in haystack.lower():
                counts[keyword] += 1
    return counts.most_common()


def brief_rows(rows: list[dict[str, Any]], fields: list[str], limit: int) -> list[str]:
    lines: list[str] = []
    for idx, row in enumerate(rows[:limit], start=1):
        chunks = []
        for field in fields:
            value = row.get(field)
            if value not in (None, ""):
                chunks.append(f"{field}={value}")
        url = row.get("url")
        if url:
            chunks.append(f"url={url}")
        lines.append(f"{idx}. " + "；".join(chunks))
    return lines or ["- 无可用样本。"]


def render_section(target_date: date, window: str, raw: dict[str, Any]) -> str:
    generated_at = raw["generated_at"]
    xhs_items = raw["xiaohongshu"].get("items", [])
    xq_posts = raw["xueqiu"].get("hot_posts", [])
    xq_stocks = raw["xueqiu"].get("hot_stocks", [])
    all_text_rows = [*xhs_items, *xq_posts, *xq_stocks]
    themes = keyword_counts(all_text_rows, THEME_KEYWORDS)
    sentiment = keyword_counts(all_text_rows, SENTIMENT_WORDS)
    marker = f"retail-sentiment:{window}"

    lines = [
        f"<!-- {marker}:start -->",
        f"## {window} 采集（{generated_at}）",
        "",
        "### 摘要",
        "",
        f"- 小红书样本：{len(xhs_items)}；雪球热帖：{len(xq_posts)}；雪球热股：{len(xq_stocks)}。",
    ]
    if themes:
        lines.append("- 高频主题：" + "、".join(f"{k}({v})" for k, v in themes[:10]) + "。")
    if sentiment:
        lines.append("- 情绪词：" + "、".join(f"{k}({v})" for k, v in sentiment[:10]) + "。")
    if raw["xiaohongshu"].get("errors"):
        lines.append(f"- 小红书错误数：{len(raw['xiaohongshu']['errors'])}。")
    if raw["xueqiu"].get("errors"):
        lines.append(f"- 雪球错误数：{len(raw['xueqiu']['errors'])}。")

    lines.extend(["", "### 小红书 A股讨论样本", ""])
    lines.extend(brief_rows(xhs_items, ["keyword", "rank", "title", "author", "likes", "published_at"], 20))
    lines.extend(["", "### 雪球热门动态样本", ""])
    lines.extend(brief_rows(xq_posts, ["rank", "author", "text", "likes"], 20))
    lines.extend(["", "### 雪球热门股票", ""])
    lines.extend(brief_rows(xq_stocks, ["rank", "symbol", "name", "price", "changePercent", "heat"], 20))
    lines.extend(["", f"<!-- {marker}:end -->", ""])
    return "\n".join(lines)


def upsert_section(page_path: Path, target_date: date, section: str, window: str) -> str:
    header = f"# {target_date.isoformat()} 散户情绪\n\n> 自动生成；来源：小红书主站搜索与雪球热门动态/热股；用途：观察 A 股散户讨论主题，不构成投资建议。\n\n"
    marker_re = re.compile(
        rf"<!-- retail-sentiment:{re.escape(window)}:start -->.*?<!-- retail-sentiment:{re.escape(window)}:end -->\n?",
        flags=re.S,
    )
    if page_path.exists():
        current = page_path.read_text(encoding="utf-8")
        if marker_re.search(current):
            return marker_re.sub(section + "\n", current)
        return current.rstrip() + "\n\n" + section + "\n"
    return header + section + "\n"


def main() -> int:
    args = parse_args()
    target = resolve_date(args.target_date)
    raw = {
        "date": target.isoformat(),
        "window": args.window,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "xiaohongshu": crawl_xhs(args.xhs_limit),
        "xueqiu": crawl_xueqiu(args.xueqiu_limit),
    }

    if args.dry_run:
        print(json.dumps({"date": raw["date"], "window": args.window, "xhs": len(raw["xiaohongshu"]["items"]), "xueqiu_hot": len(raw["xueqiu"]["hot_posts"])}, ensure_ascii=False))
        return 0

    RAW_ROOT.mkdir(parents=True, exist_ok=True)
    COMPILED_ROOT.mkdir(parents=True, exist_ok=True)
    raw_path = RAW_ROOT / f"{target.isoformat()}_{args.window}.json"
    page_path = COMPILED_ROOT / f"{target.isoformat()}.md"
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    section = render_section(target, args.window, raw)
    page_path.write_text(upsert_section(page_path, target, section, args.window), encoding="utf-8")
    print(json.dumps({"ok": True, "raw_path": str(raw_path), "compiled_path": str(page_path)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
