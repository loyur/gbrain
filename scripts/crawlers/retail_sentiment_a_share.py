#!/usr/bin/env python3
"""A-share retail sentiment crawler for XiaoHongShu and Xueqiu.

The crawler stores raw fetched content first, then compiles a dated Wiki section
with an LLM. Search result URLs are only entry points; the compiled Wiki uses
fetched note/post/comment content.
"""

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
MACRAW_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macraw"
MACWIKI_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/finance"
RAW_ROOT = MACRAW_ROOT / "finance/raw/散户情绪"
COMPILED_ROOT = MACWIKI_ROOT / "散户情绪"

XHS_KEYWORDS = [
    "A股", "今日A股", "A股 复盘", "A股 散户", "A股 情绪", "A股 亏钱",
    "A股大涨", "A股大跌", "A股暴跌", "A股涨停", "A股 满仓", "A股 加仓",
]
# 微博搜索额外覆盖的板块主题词（"A股 + 板块"组合，保证相关性）。
WEIBO_THEME_KEYWORDS = [
    "A股 半导体", "A股 AI", "A股 机器人", "A股 新能源",
    "A股 券商", "A股 军工", "A股 医药", "A股 银行",
]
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
    parser.add_argument("--xhs-limit", type=int, default=10, help="每个小红书关键词的搜索条数")
    parser.add_argument("--xhs-detail-limit", type=int, default=30, help="最多抓取小红书正文条数")
    parser.add_argument("--xhs-comment-notes", type=int, default=8, help="最多抓取评论的小红书笔记数")
    parser.add_argument("--xhs-comments-limit", type=int, default=8, help="每篇小红书笔记最多抓取评论数")
    parser.add_argument("--xueqiu-limit", type=int, default=20, help="雪球热帖/热股抓取条数")
    parser.add_argument("--xueqiu-stock-comments", type=int, default=12, help="最多抓取讨论的雪球热股数")
    parser.add_argument("--xueqiu-comments-limit", type=int, default=10, help="每只雪球热股最多抓取讨论数")
    parser.add_argument("--weibo-limit", type=int, default=20, help="每个微博关键词的搜索条数")
    parser.add_argument("--llm-timeout", type=int, default=120, help="LLM 编译超时秒数")
    parser.add_argument("--disable-llm", action="store_true", help="跳过 LLM 编译，仅输出规则摘要")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def resolve_date(raw: str | None) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date() if raw else date.today()


def run_command(cmd: list[str], timeout: int = 120) -> tuple[int, str, str]:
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


def parse_field_value_output(text: str) -> dict[str, Any]:
    """Parse OpenCLI xiaohongshu note yaml-ish field/value output."""
    rows = parse_jsonish(text)
    if rows and all(isinstance(x, str) for x in rows):
        values = [str(x) for x in rows]
        return {values[i]: values[i + 1] for i in range(0, len(values) - 1, 2)}

    parsed: dict[str, Any] = {}
    current: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("- "):
            line = line[2:].strip()
        if not line:
            continue
        if line.startswith("field:"):
            current = line.split(":", 1)[1].strip()
            continue
        if line.startswith("value:") and current:
            parsed[current] = line.split(":", 1)[1].strip().strip("'\"")
            current = None
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            key = key.strip()
            value = value.strip().strip("'\"")
            if key and value:
                parsed[key] = value
    return parsed


def crawl_xhs_search(limit: int) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for keyword in XHS_KEYWORDS:
        rc, stdout, stderr = run_command(
            ["opencli", "xiaohongshu", "search", keyword, "--limit", str(limit), "-f", "json"],
            timeout=120,
        )
        if rc != 0:
            errors.append({"stage": "search", "keyword": keyword, "error": (stderr or stdout).strip()[-500:]})
            continue
        for row in flatten_dict_items(parse_jsonish(stdout)):
            url = str(row.get("url") or "")
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            row["keyword"] = keyword
            results.append(row)
    return results, errors


def crawl_xhs_note(row: dict[str, Any]) -> dict[str, Any]:
    url = str(row.get("url") or "")
    if not url:
        return {**row, "detail_ok": False, "detail_error": "missing url"}
    rc, stdout, stderr = run_command(["opencli", "xiaohongshu", "note", url, "-f", "yaml"], timeout=150)
    if rc != 0:
        return {**row, "detail_ok": False, "detail_error": (stderr or stdout).strip()[-500:]}
    detail = parse_field_value_output(stdout)
    return {**row, "detail_ok": True, "detail": detail}


def crawl_xhs_comments(url: str, limit: int) -> list[dict[str, Any]]:
    if not url or limit <= 0:
        return []
    rc, stdout, _stderr = run_command(
        ["opencli", "xiaohongshu", "comments", url, "--limit", str(limit), "-f", "json"],
        timeout=150,
    )
    if rc != 0:
        return []
    return flatten_dict_items(parse_jsonish(stdout))


def crawl_xhs(limit: int, detail_limit: int, comment_notes: int, comments_limit: int) -> dict[str, Any]:
    search_rows, errors = crawl_xhs_search(limit)
    items: list[dict[str, Any]] = []
    for row in search_rows[:detail_limit]:
        item = crawl_xhs_note(row)
        if len(items) < comment_notes:
            item["comments"] = crawl_xhs_comments(str(row.get("url") or ""), comments_limit)
        items.append(item)
    return {"ok": not errors or bool(items), "search_items": search_rows, "items": items, "errors": errors}


def crawl_xueqiu(limit: int, stock_comments: int, comments_limit: int) -> dict[str, Any]:
    payload: dict[str, Any] = {"hot_posts": [], "hot_stocks": [], "stock_discussions": [], "errors": []}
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

    a_share_symbols = [
        str(row.get("symbol") or "")
        for row in payload["hot_stocks"]
        if re.match(r"^(SH|SZ|BJ)\d{6}$", str(row.get("symbol") or ""))
    ]
    for symbol in a_share_symbols[:stock_comments]:
        rc, stdout, stderr = run_command(
            ["opencli", "xueqiu", "comments", symbol, "--limit", str(comments_limit), "-f", "json"],
            timeout=120,
        )
        if rc != 0:
            payload["errors"].append({"target": f"comments:{symbol}", "error": (stderr or stdout).strip()[-500:]})
            continue
        payload["stock_discussions"].append(
            {"symbol": symbol, "items": flatten_dict_items(parse_jsonish(stdout))}
        )

    payload["ok"] = not payload["errors"] or bool(payload["hot_posts"] or payload["hot_stocks"] or payload["stock_discussions"])
    return payload


def crawl_weibo(limit: int) -> dict[str, Any]:
    """微博散户情绪搜索（opencli weibo search）。

    搜索两批关键词：XHS_KEYWORDS（大盘+散户情绪口语词）和
    WEIBO_THEME_KEYWORDS（"A股+板块"组合，补充板块维度情绪）。
    title 即帖子正文（weibo search 不返回 likes/text，正文落在 title）。
    """
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for keyword in [*XHS_KEYWORDS, *WEIBO_THEME_KEYWORDS]:
        rc, stdout, stderr = run_command(
            ["opencli", "weibo", "search", keyword, "--limit", str(limit), "-f", "json"],
            timeout=90,
        )
        if rc != 0:
            errors.append({"stage": "search", "keyword": keyword, "error": (stderr or stdout).strip()[-500:]})
            continue
        for row in flatten_dict_items(parse_jsonish(stdout)):
            post_id = str(row.get("id") or "")
            title = str(row.get("title") or "").strip()
            if not title:
                continue
            if post_id and post_id in seen_ids:
                continue
            if post_id:
                seen_ids.add(post_id)
            row["keyword"] = keyword
            results.append(row)
    return {"ok": not errors or bool(results), "items": results, "errors": errors}


def interleave_by_keyword(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """跨关键词轮转取样（round-robin），避免前 N 条被单一关键词独占。

    crawl_weibo 按关键词循环 append，线性取前 N 会全是第一个关键词的结果。
    这里按 keyword 分组后轮转排列，保证每个关键词都有代表。
    关键词顺序交替排列（口语词/板块词交叉），让板块词也能进前 N 条。
    """
    buckets: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for item in items:
        kw = str(item.get("keyword") or "")
        if kw not in buckets:
            buckets[kw] = []
            order.append(kw)
        buckets[kw].append(item)
    # 交替排列关键词顺序：把"板块词"（WEIBO_THEME_KEYWORDS）插到口语词之间，
    # 使 round-robin 第一轮就能覆盖板块词，而非全部排在口语词之后。
    theme_set = set(WEIBO_THEME_KEYWORDS)
    theme_kws = [kw for kw in order if kw in theme_set]
    slang_kws = [kw for kw in order if kw not in theme_set]
    mixed_order: list[str] = []
    for i in range(max(len(slang_kws), len(theme_kws))):
        if i < len(slang_kws):
            mixed_order.append(slang_kws[i])
        if i < len(theme_kws):
            mixed_order.append(theme_kws[i])
    result: list[dict[str, Any]] = []
    max_len = max((len(buckets[kw]) for kw in mixed_order), default=0)
    for i in range(max_len):
        for kw in mixed_order:
            if i < len(buckets[kw]):
                result.append(buckets[kw][i])
    return result


def text_of(row: dict[str, Any]) -> str:
    detail = row.get("detail") if isinstance(row.get("detail"), dict) else {}
    parts = [
        row.get("title"),
        row.get("text"),
        row.get("name"),
        row.get("symbol"),
        detail.get("title"),
        detail.get("content"),
        detail.get("tags"),
    ]
    return " ".join(str(part) for part in parts if part)


def keyword_counts(rows: list[dict[str, Any]], keywords: list[str]) -> list[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for row in rows:
        haystack = text_of(row)
        for keyword in keywords:
            if keyword.lower() in haystack.lower():
                counts[keyword] += 1
    return counts.most_common()


def truncate(text: str, limit: int = 500) -> str:
    normalized = re.sub(r"\s+", " ", str(text or "")).strip()
    return normalized[:limit] + ("..." if len(normalized) > limit else "")


def build_llm_source(raw: dict[str, Any], max_chars: int = 18000) -> str:
    blocks: list[str] = []
    blocks.append(f"采集时间: {raw['generated_at']} window={raw['window']}")
    blocks.append("## 小红书正文")
    for item in raw["xiaohongshu"].get("items", [])[:20]:
        detail = item.get("detail") if isinstance(item.get("detail"), dict) else {}
        blocks.append(
            "\n".join(
                [
                    f"- keyword: {item.get('keyword')}",
                    f"  title: {detail.get('title') or item.get('title')}",
                    f"  author: {detail.get('author') or item.get('author')}",
                    f"  likes: {detail.get('likes') or item.get('likes')}",
                    f"  content: {truncate(detail.get('content') or item.get('title'), 900)}",
                    f"  comments: {truncate(json.dumps(item.get('comments', [])[:5], ensure_ascii=False), 900)}",
                ]
            )
        )
    blocks.append("## 雪球热门动态")
    for item in raw["xueqiu"].get("hot_posts", [])[:20]:
        blocks.append(f"- author: {item.get('author')} likes: {item.get('likes')} text: {truncate(item.get('text'), 900)}")
    blocks.append("## 雪球热股讨论")
    for group in raw["xueqiu"].get("stock_discussions", [])[:8]:
        blocks.append(f"### {group.get('symbol')}")
        for item in group.get("items", [])[:8]:
            blocks.append(f"- author: {item.get('author')} likes: {item.get('likes')} text: {truncate(item.get('text'), 700)}")
    blocks.append("## 微博")
    for item in interleave_by_keyword(raw["weibo"].get("items", []))[:20]:
        blocks.append(
            "\n".join(
                [
                    f"- keyword: {item.get('keyword')}",
                    f"  author: {item.get('author')}",
                    f"  time: {item.get('time')}",
                    f"  text: {truncate(item.get('title'), 900)}",
                ]
            )
        )
    text = "\n".join(blocks)
    if len(text) <= max_chars:
        return text
    # 按 block 边界截断，避免末尾帖子被腰斩成半句喂给 LLM。
    cut = text.rfind("\n- ", 0, max_chars)
    if cut > 0:
        return text[:cut]
    return text[:max_chars]


def call_llm_with_timeout(prompt: str, timeout: int) -> str:
    code = f"""
import sys
sys.path.insert(0, {str(WORKSPACE_ROOT)!r})
from skills.rainevo.core.llm_config import call_llm
prompt = sys.stdin.read()
result = call_llm(
    prompt,
    system_prompt="你是 Rainevo 金融 Wiki 编译员，只基于输入材料提炼散户情绪，不给投资建议。",
    max_tokens=1800,
    temperature=0.25,
    timeout={timeout},
    route="sentiment",
)
if result.get("ok"):
    print(result.get("content") or "")
else:
    raise SystemExit(str(result.get("error") or "rainevo_llm_failed"))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        input=prompt,
        cwd=WORKSPACE_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout + 5,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip()[-800:])
    return proc.stdout.strip()


def compile_with_llm(raw: dict[str, Any], disable_llm: bool, timeout: int) -> dict[str, Any]:
    xhs_items = raw["xiaohongshu"].get("items", [])
    xq_posts = raw["xueqiu"].get("hot_posts", [])
    xq_discussions = [item for group in raw["xueqiu"].get("stock_discussions", []) for item in group.get("items", [])]
    weibo_items = raw["weibo"].get("items", [])
    # theme/sentiment 词频统计只用小红书+雪球，微博板块搜索词会系统性 bias
    # （如"A股 半导体"搜出的帖子必然 mention 半导体，属自证预言）。
    stat_rows = [*xhs_items, *xq_posts, *xq_discussions, *raw["xueqiu"].get("hot_stocks", [])]
    themes = keyword_counts(stat_rows, THEME_KEYWORDS)
    sentiment = keyword_counts(stat_rows, SENTIMENT_WORDS)

    fallback = "\n".join(
        [
            "## LLM 编译摘要",
            "",
            "- LLM 未启用或调用失败，以下为规则摘要。",
            f"- 小红书正文样本：{len(xhs_items)}；雪球热帖：{len(xq_posts)}；雪球个股讨论：{len(xq_discussions)}；微博帖子：{len(weibo_items)}。",
            "- 高频主题：" + ("、".join(f"{k}({v})" for k, v in themes[:10]) if themes else "无"),
            "- 情绪词：" + ("、".join(f"{k}({v})" for k, v in sentiment[:10]) if sentiment else "无"),
        ]
    )
    if disable_llm:
        return {"ok": False, "content": fallback, "error": "disabled"}

    prompt = f"""你是金融 Wiki 编译员。请只基于下面抓取到的小红书笔记正文、评论、雪球热帖、热股讨论和微博帖子，编译 A 股散户情绪观察。

要求：
1. 不要给投资建议，不要预测涨跌。
2. 不要逐条复述 URL；重点总结散户在聊什么、情绪是什么、关注哪些板块/个股/叙事。
3. 区分“小红书观察”、“雪球观察”和“微博观察”。
4. 标注噪声、带货/课程/玄学/技术指标类内容的比例或迹象。
5. 输出 Markdown，使用以下标题：
   ## LLM 编译摘要
   ## 散户主要情绪
   ## 热议主题与板块
   ## 小红书观察
   ## 雪球观察
   ## 微博观察
   ## 噪声与风险
   ## 后续可跟踪问题

抓取内容：
{build_llm_source(raw)}
"""
    try:
        content = call_llm_with_timeout(prompt, timeout).strip()
        if content:
            if "##" not in content:
                content = "## LLM 编译摘要\n\n" + content
            return {"ok": True, "content": content, "error": ""}
        return {"ok": False, "content": fallback, "error": "empty_llm_output"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "content": fallback, "error": f"llm_timeout_after_{timeout}s"}
    except Exception as exc:
        return {"ok": False, "content": fallback, "error": f"{type(exc).__name__}: {exc}"}


def brief_rows(rows: list[dict[str, Any]], fields: list[str], limit: int) -> list[str]:
    lines: list[str] = []
    for idx, row in enumerate(rows[:limit], start=1):
        chunks = []
        for field in fields:
            value = row.get(field)
            if value not in (None, ""):
                chunks.append(f"{field}={truncate(value, 180)}")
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
    xq_discussions = [item for group in raw["xueqiu"].get("stock_discussions", []) for item in group.get("items", [])]
    weibo_items = raw["weibo"].get("items", [])
    marker = f"retail-sentiment:{window}"
    llm = raw.get("llm_compile") or {}

    lines = [
        f"<!-- {marker}:start -->",
        f"## {window} 采集（{generated_at}）",
        "",
        "### 数据范围",
        "",
        f"- 小红书正文：{len(xhs_items)}；雪球热帖：{len(xq_posts)}；雪球热股：{len(xq_stocks)}；雪球个股讨论：{len(xq_discussions)}；微博帖子：{len(weibo_items)}。",
        f"- LLM 编译：{'成功' if llm.get('ok') else '降级'}。",
    ]
    if llm.get("error"):
        lines.append(f"- LLM 备注：`{truncate(llm.get('error'), 220)}`。")
    if raw["xiaohongshu"].get("errors"):
        lines.append(f"- 小红书错误数：{len(raw['xiaohongshu']['errors'])}。")
    if raw["xueqiu"].get("errors"):
        lines.append(f"- 雪球错误数：{len(raw['xueqiu']['errors'])}。")
    if raw["weibo"].get("errors"):
        lines.append(f"- 微博错误数：{len(raw['weibo']['errors'])}。")

    lines.extend(["", str(llm.get("content") or "").strip(), "", "### 证据样本：小红书正文", ""])
    xhs_briefs: list[dict[str, Any]] = []
    for item in xhs_items[:12]:
        detail = item.get("detail") if isinstance(item.get("detail"), dict) else {}
        xhs_briefs.append(
            {
                "keyword": item.get("keyword"),
                "title": detail.get("title") or item.get("title"),
                "author": detail.get("author") or item.get("author"),
                "content": detail.get("content"),
                "likes": detail.get("likes") or item.get("likes"),
                "url": item.get("url"),
            }
        )
    lines.extend(brief_rows(xhs_briefs, ["keyword", "title", "author", "likes", "content"], 12))
    lines.extend(["", "### 证据样本：雪球热帖", ""])
    lines.extend(brief_rows(xq_posts, ["rank", "author", "likes", "text"], 12))
    lines.extend(["", "### 证据样本：雪球热股讨论", ""])
    discussion_rows = []
    for group in raw["xueqiu"].get("stock_discussions", [])[:6]:
        for item in group.get("items", [])[:4]:
            discussion_rows.append({**item, "symbol": group.get("symbol")})
    lines.extend(brief_rows(discussion_rows, ["symbol", "author", "likes", "text"], 20))
    lines.extend(["", "### 雪球热门股票", ""])
    lines.extend(brief_rows(xq_stocks, ["rank", "symbol", "name", "price", "changePercent", "heat"], 20))
    lines.extend(["", "### 证据样本：微博", ""])
    lines.extend(brief_rows(interleave_by_keyword(weibo_items), ["keyword", "author", "time", "title"], 12))
    lines.extend(["", f"<!-- {marker}:end -->", ""])
    return "\n".join(lines)


FRONTMATTER_TEMPLATE = """---
title: "{date} 散户情绪"
type: analysis
tags: [散户情绪, retail-sentiment, "{date_tag}"]
category: 散户情绪
domain: finance
created: {iso_date}
provenance:
  workflow: self-contained-crawl
  source:
    - 小红书主站正文/评论
    - 雪球热门动态/热股讨论
    - 微博帖子
---

"""


def upsert_section(page_path: Path, target_date: date, section: str, window: str) -> str:
    header_no_fm = f"# {target_date.isoformat()} 散户情绪\n\n> 自动生成；来源：小红书主站正文/评论、雪球热门动态/热股讨论与微博帖子；用途：观察 A 股散户讨论主题，不构成投资建议。\n\n"
    fm = FRONTMATTER_TEMPLATE.format(
        date=target_date.isoformat(),
        date_tag=target_date.isoformat().replace("-", ""),
        iso_date=target_date.isoformat(),
    )
    marker_re = re.compile(
        rf"<!-- retail-sentiment:{re.escape(window)}:start -->.*?<!-- retail-sentiment:{re.escape(window)}:end -->\n?",
        flags=re.S,
    )
    if page_path.exists():
        current = page_path.read_text(encoding="utf-8")
        has_fm = current.startswith("---")
        body = current if has_fm else fm + current
        if marker_re.search(body):
            return marker_re.sub(section + "\n", body)
        return body.rstrip() + "\n\n" + section + "\n"
    return fm + header_no_fm + section + "\n"


def has_usable_data(raw: dict[str, Any]) -> bool:
    """两个源都拿不到任何实质内容时判定为不可用。

    历史上 Browser Bridge 扩展断开（BROWSER_CONNECT / exitCode 69）会导致
    小红书搜索与雪球热门全部抓空；此时若仍喂给 LLM，会产出纯幻觉的情绪报告。
    这里要求“至少有一个源拿到了内容”，否则视为采集失败。
    """
    xhs_items = raw["xiaohongshu"].get("items", [])
    xq_posts = raw["xueqiu"].get("hot_posts", [])
    xq_stocks = raw["xueqiu"].get("hot_stocks", [])
    xq_discussions = [item for group in raw["xueqiu"].get("stock_discussions", []) for item in group.get("items", [])]
    weibo_items = raw["weibo"].get("items", [])
    return bool(xhs_items or xq_posts or xq_stocks or xq_discussions or weibo_items)


def extract_browser_bridge_errors(raw: dict[str, Any]) -> list[dict[str, str]]:
    """从抓取错误里提炼最关键的失败原因（供失败段落展示）。"""
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for src in ("xiaohongshu", "xueqiu", "weibo"):
        for err in raw.get(src, {}).get("errors", []):
            text = str(err.get("error") or "")
            if "BROWSER_CONNECT" in text or "Browser Bridge" in text:
                key = "browser_bridge"
            elif "exitCode" in text:
                key = f"exit:{text.split('exitCode:', 1)[1].strip().splitlines()[0]}"
            else:
                key = text.strip().splitlines()[0][:120] if text.strip() else "unknown"
            if key in seen:
                continue
            seen.add(key)
            out.append({"source": src, "stage": str(err.get("stage") or err.get("target") or ""), "kind": key})
    return out


def build_failure_section(target_date: date, window: str, raw: dict[str, Any]) -> str:
    """采集失败时写入 Wiki 的诚实段落：不编造任何情绪结论。"""
    generated_at = raw["generated_at"]
    marker = f"retail-sentiment:{window}"
    causes = extract_browser_bridge_errors(raw)
    cause_lines = [
        f"- `{c['source']}` / `{c['stage']}` → `{c['kind']}`" for c in causes
    ] or ["- 未知错误（见当日 raw json 的 errors 字段）。"]
    lines = [
        f"<!-- {marker}:start -->",
        f"## {window} 采集（{generated_at}）—— 采集失败",
        "",
        "> ⚠️ **本次采集未取得任何小红书正文、雪球动态或微博帖子，以下段落不包含任何情绪结论。**",
        "> 当数据源全空时，LLM 不参与编译，以免凭空编造散户情绪。",
        "",
        "### 数据范围",
        "",
        f"- 小红书正文：0；雪球热帖：0；雪球热股：0；雪球个股讨论：0；微博帖子：0。",
        "- LLM 编译：**跳过**（无可用数据，禁止幻觉）。",
        "",
        "### 失败原因",
        "",
        *cause_lines,
        "",
        "### 处置建议",
        "",
        "- 若错误为 `browser_bridge`：确认 Chrome/Chromium 已打开，且 Browser Bridge 扩展已启用；",
        "  执行 `opencli daemon stop && opencli doctor`，确认 `Extension: connected` 后重跑。",
        "- 本段会在下次成功采集时被自动覆盖。",
        "",
        f"<!-- {marker}:end -->",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    args = parse_args()
    target = resolve_date(args.target_date)
    raw = {
        "date": target.isoformat(),
        "window": args.window,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "xiaohongshu": crawl_xhs(args.xhs_limit, args.xhs_detail_limit, args.xhs_comment_notes, args.xhs_comments_limit),
        "xueqiu": crawl_xueqiu(args.xueqiu_limit, args.xueqiu_stock_comments, args.xueqiu_comments_limit),
        "weibo": crawl_weibo(args.weibo_limit),
    }

    # 守卫：两个源都抓空时禁止 LLM 编译（防幻觉），写诚实失败段，返回非零退出码让 cron 上报。
    if not has_usable_data(raw):
        raw["llm_compile"] = {
            "ok": False,
            "content": "",
            "error": "no_usable_data: 小红书、雪球与微博均无任何采集内容，已跳过 LLM 编译以防幻觉。",
        }
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "date": raw["date"],
                        "window": args.window,
                        "xhs_details": 0,
                        "xueqiu_hot": 0,
                        "xueqiu_discussions": 0,
                        "weibo_items": 0,
                        "llm_ok": False,
                        "no_usable_data": True,
                        "causes": extract_browser_bridge_errors(raw),
                    },
                    ensure_ascii=False,
                )
            )
            return 3
        RAW_ROOT.mkdir(parents=True, exist_ok=True)
        COMPILED_ROOT.mkdir(parents=True, exist_ok=True)
        raw_path = RAW_ROOT / f"{target.isoformat()}_{args.window}.json"
        page_path = COMPILED_ROOT / f"{target.isoformat()}.md"
        raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        failure_section = build_failure_section(target, args.window, raw)
        page_path.write_text(upsert_section(page_path, target, failure_section, args.window), encoding="utf-8")
        print(
            json.dumps(
                {
                    "ok": False,
                    "no_usable_data": True,
                    "raw_path": str(raw_path),
                    "compiled_path": str(page_path),
                    "llm_ok": False,
                    "causes": extract_browser_bridge_errors(raw),
                },
                ensure_ascii=False,
            )
        )
        return 3

    raw["llm_compile"] = compile_with_llm(raw, args.disable_llm, args.llm_timeout)

    if args.dry_run:
        print(
            json.dumps(
                {
                    "date": raw["date"],
                    "window": args.window,
                    "xhs_details": len(raw["xiaohongshu"]["items"]),
                    "xueqiu_hot": len(raw["xueqiu"]["hot_posts"]),
                    "xueqiu_discussions": sum(len(g.get("items", [])) for g in raw["xueqiu"]["stock_discussions"]),
                    "weibo_items": len(raw["weibo"]["items"]),
                    "llm_ok": raw["llm_compile"]["ok"],
                },
                ensure_ascii=False,
            )
        )
        return 0

    RAW_ROOT.mkdir(parents=True, exist_ok=True)
    COMPILED_ROOT.mkdir(parents=True, exist_ok=True)
    raw_path = RAW_ROOT / f"{target.isoformat()}_{args.window}.json"
    page_path = COMPILED_ROOT / f"{target.isoformat()}.md"
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    section = render_section(target, args.window, raw)
    page_path.write_text(upsert_section(page_path, target, section, args.window), encoding="utf-8")
    print(json.dumps({"ok": True, "raw_path": str(raw_path), "compiled_path": str(page_path), "llm_ok": raw["llm_compile"]["ok"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
