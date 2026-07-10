#!/usr/bin/env python3
"""AI 每日内容爬虫 — 覆盖 8 个数据源，产出写入 macraw/ai/ 对应子目录。

数据源：
  1. arXiv AI/ML 每日论文 (cs.AI, cs.LG, cs.CL)
  2. HuggingFace Daily Papers
  3. Hacker News AI 热帖
  4. HuggingFace Trending Models
  5. 机器之心 (jiqizhixin.com) RSS
  6. 量子位 (qbitai.com) RSS
  7. OpenAI 官方博客 RSS
  8. Anthropic 官方博客 RSS

输出规则：
  - 每个 source 独立 JSON 文件，日期命名 YYYY-MM-DD-<source>.json
  - 顶层含 date, generated_at, source_name, items[]
  - 单个源请求失败不中断其他源（try/except 包裹）
  - 空产出仍写入空 items 数组的 JSON

铁律：源文档只进 macraw；进 macwiki 必须经 wiki compile 主流程的 LLM 编译。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import arxiv
import feedparser
import requests

# ── 路径常量 ────────────────────────────────────────────────────────────────────
WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
MACRAW_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macraw/ai"

# 子目录映射：source_name -> 子目录名
DIR_MAP: dict[str, str] = {
    "arxiv": "AI技术与模型",
    "hf-papers": "AI热点与信息",
    "hn": "AI热点与信息",
    "hf-models": "AI工程与工具链",
    "jiqizhixin": "AI热点与信息",
    "qbitai": "AI热点与信息",
    "openai": "AI热点与信息",
    "anthropic": "AI热点与信息",
}

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
HTTP_TIMEOUT = 30  # 单次请求超时秒数
OLLAMA_BASE = "http://localhost:11434"
DENOISE_TIMEOUT = 30  # 3B 去噪单次调用超时秒数

# 各源需要去噪的文本字段映射（source_name -> [field_name, ...]）
# 不在列表中的源不做去噪（如 hf-models 纯结构化字段）
DENOISE_FIELDS: dict[str, list[str]] = {
    "arxiv": ["title", "abstract"],
    "hf-papers": ["title"],
    "hn": ["title"],
    "jiqizhixin": ["title", "summary"],
    "qbitai": ["title", "summary"],
    "openai": ["title", "summary"],
    "anthropic": ["title", "summary"],
}


# ── 工具函数 ────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI 每日内容爬虫")
    parser.add_argument("--date", dest="target_date", help="YYYY-MM-DD，默认当天")
    parser.add_argument("--dry-run", action="store_true", help="dry-run 模式，不写文件")
    parser.add_argument("--skip-denoise", action="store_true", help="跳过 3B 模型去噪，直接写原始数据")
    parser.add_argument("--denoise-model", default="qwen2.5-3b-clean", help="ollama 去噪模型名（默认 qwen2.5-3b-clean）")
    return parser.parse_args()


def resolve_date(raw: str | None) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date() if raw else date.today()


def make_envelope(source_name: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """构造标准 JSON envelope。"""
    return {
        "date": date.today().isoformat(),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_name": source_name,
        "items": items,
    }


def write_output(source_name: str, target: date, envelope: dict[str, Any]) -> str:
    """写入 JSON 到 macraw 子目录，返回文件路径。"""
    subdir_name = DIR_MAP.get(source_name, "AI热点与信息")
    out_dir = MACRAW_ROOT / subdir_name
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{target.isoformat()}-{source_name}.json"
    out_path = out_dir / filename
    out_path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(out_path)


def http_get(url: str, **kwargs: Any) -> requests.Response:
    """带超时和 UA 的 HTTP GET。"""
    kwargs.setdefault("timeout", HTTP_TIMEOUT)
    kwargs.setdefault("headers", {})
    kwargs["headers"].setdefault("User-Agent", USER_AGENT)
    # 国内站点绕过代理（避免 proxy 导致连接失败）
    bypass_proxy_hosts = ("jiqizhixin.com", "qbitai.com")
    host = ""
    try:
        from urllib.parse import urlparse
        host = urlparse(url).hostname or ""
    except Exception:
        pass
    if any(h in host for h in bypass_proxy_hosts):
        kwargs["proxies"] = {"http": None, "https": None}
    return requests.get(url, **kwargs)


def denoise_text(text: str, model: str = "qwen2.5-3b-clean") -> str:
    """调用本地 ollama 3B 模型对文本做去噪处理。

    清理文本中的噪声（广告、水印、重复内容、无意义标签），保留核心信息。
    调用失败时返回原文，不阻塞流程。
    """
    text = text.strip()
    if not text or len(text) < 5:
        return text
    prompt = (
        "请清理以下文本中的噪声（广告、水印、重复内容、无意义标签），"
        "保留核心信息，直接输出清理后文本，不要解释：\n\n"
        + text
    )
    try:
        resp = requests.post(
            f"{OLLAMA_BASE}/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.1},
            },
            timeout=DENOISE_TIMEOUT,
        )
        resp.raise_for_status()
        result = resp.json()
        cleaned = result.get("response", "").strip()
        return cleaned if cleaned else text
    except Exception as exc:
        print(f"[warn] 3B 去噪失败: {exc}", file=sys.stderr)
        return text


def denoise_items(
    items: list[dict[str, Any]],
    source_name: str,
    model: str = "qwen2.5-3b-clean",
) -> list[dict[str, Any]]:
    """对单个源的所有 items 执行 3B 去噪，逐条独立调用，失败不阻塞。

    在每个 item 上标记 _denoised: true/false。
    """
    fields = DENOISE_FIELDS.get(source_name, [])
    if not fields:
        # 该源无需去噪
        for item in items:
            item["_denoised"] = False
        return items

    for item in items:
        any_denoised = False
        for field in fields:
            val = item.get(field, "")
            if isinstance(val, str) and len(val.strip()) >= 5:
                cleaned = denoise_text(val, model)
                if cleaned != val:
                    item[field] = cleaned
                    any_denoised = True
        item["_denoised"] = any_denoised

    return items


# ── 数据源 1: arXiv AI/ML 每日论文 ─────────────────────────────────────────────

def fetch_arxiv(target: date) -> list[dict[str, Any]]:
    """从 arXiv 抓取最近 24h 的 AI/ML 论文，按 category 各取 top 10。"""
    categories = ["cs.AI", "cs.LG", "cs.CL"]
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    yesterday = target - timedelta(days=1)
    # arXiv 礼貌策略：6s 间隔（官方建议 3s，但多次重试需要更长间隔）
    client = arxiv.Client(
        page_size=10,
        delay_seconds=6.0,
    )

    for cat in categories:
        for attempt in range(3):  # 最多重试 3 次
            try:
                search = arxiv.Search(
                    query=f"cat:{cat}",
                    sort_by=arxiv.SortCriterion.SubmittedDate,
                    max_results=10,
                )
                for result in client.results(search):
                    pub_date = result.published.date() if result.published else None
                    # 过滤：只要最近 2 天内的（容错时区差异）
                    if pub_date and pub_date < yesterday:
                        continue
                    url = result.entry_id
                    if url in seen_urls:
                        continue
                    seen_urls.add(url)
                    items.append({
                        "title": result.title.strip(),
                        "abstract": result.summary.strip(),
                        "authors": [a.name for a in result.authors],
                        "categories": result.categories,
                        "url": url,
                        "published": result.published.isoformat() if result.published else None,
                    })
                break  # 成功则跳出重试循环
            except Exception as exc:
                if attempt < 2:
                    wait = 10 * (attempt + 1)  # 10s, 20s
                    print(f"[warn] arXiv category={cat} 抓取失败 (attempt {attempt+1}/3): {exc}, {wait}s 后重试", file=sys.stderr)
                    time.sleep(wait)
                else:
                    print(f"[warn] arXiv category={cat} 3 次重试均失败: {exc}", file=sys.stderr)

    # 去重后取 top 30（每 cat 10 * 3 cat）
    return items[:30]


# ── 数据源 2: HuggingFace Daily Papers ─────────────────────────────────────────

def fetch_hf_daily_papers() -> list[dict[str, Any]]:
    """从 HuggingFace API 抓取每日热门论文 top 20。"""
    try:
        resp = http_get("https://huggingface.co/api/daily_papers", timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        items = []
        for p in data[:20]:
            items.append({
                "title": p.get("title", ""),
                "paper_url": p.get("paper", ""),
                "repo_url": p.get("repo", ""),
                "upvotes": p.get("upvotes", 0),
            })
        return items
    except Exception as exc:
        print(f"[warn] HuggingFace Daily Papers 抓取失败: {exc}", file=sys.stderr)
        return []


# ── 数据源 3: Hacker News AI 热帖 ────────────────────────────────────────────

def fetch_hacker_news() -> list[dict[str, Any]]:
    """从 HN Algolia API 抓取 AI 相关热帖（48h 窗口 + 多关键词去重）。

    Algolia 的 OR 查询在超过 ~4 个 term 后返回 0 结果，
    因此分多个独立查询并行抓取后按 story ID 去重、按 points 降序排列。
    """
    try:
        two_days_ts = int((datetime.now() - timedelta(days=2)).timestamp())
        queries = ["AI", "LLM", "GPT", "Claude", "Llama", "Mistral", "deepseek"]
        seen: set[str] = set()
        items: list[dict[str, Any]] = []

        for q in queries:
            try:
                params = {
                    "query": q,
                    "tags": "story",
                    "numericFilters": f"created_at_i>{two_days_ts}",
                    "hitsPerPage": 10,
                }
                resp = requests.get(
                    "https://hn.algolia.com/api/v1/search",
                    params=params,
                    timeout=HTTP_TIMEOUT,
                    headers={"User-Agent": USER_AGENT},
                )
                resp.raise_for_status()
                for h in resp.json().get("hits", []):
                    story_id = h.get("objectID", "")
                    if story_id in seen:
                        continue
                    seen.add(story_id)
                    items.append({
                        "title": h.get("title", ""),
                        "url": h.get("url", ""),
                        "points": h.get("points", 0),
                        "num_comments": h.get("num_comments", 0),
                        "author": h.get("author", ""),
                        "created_at": h.get("created_at", ""),
                    })
            except Exception:
                continue  # 单个查询失败不阻塞其他

        # 按热度降序，取 top 30
        items.sort(key=lambda x: x.get("points", 0), reverse=True)
        return items[:30]
    except Exception as exc:
        print(f"[warn] Hacker News 抓取失败: {exc}", file=sys.stderr)
        return []


# ── 数据源 4: HuggingFace Trending Models ──────────────────────────────────────

def fetch_hf_trending_models() -> list[dict[str, Any]]:
    """从 HuggingFace API 抓取 trending models top 30。
    
    HF API 已移除 sort=trending 参数，改用 likes 排序取热门模型。
    """
    try:
        url = "https://huggingface.co/api/models?sort=likes&direction=-1&limit=30"
        resp = http_get(url, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        items = []
        for m in data[:30]:
            model_id = m.get("id", m.get("_id", m.get("modelId", "")))
            items.append({
                "model_id": model_id,
                "author": model_id.split("/")[0] if "/" in model_id else "",
                "downloads": m.get("downloads", 0),
                "likes": m.get("likes", 0),
                "tags": m.get("tags", []),
                "last_modified": m.get("lastModified", m.get("createdAt", "")),
            })
        return items
    except Exception as exc:
        print(f"[warn] HuggingFace Trending Models 抓取失败: {exc}", file=sys.stderr)
        return []


# ── 数据源 5-8: RSS 通用解析器 ─────────────────────────────────────────────────

def fetch_rss(feed_url: str, limit: int) -> list[dict[str, Any]]:
    """通用 RSS feed 解析器，返回 title, url, published, summary。"""
    try:
        resp = http_get(feed_url, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
        items = []
        for entry in feed.entries[:limit]:
            summary = ""
            # 尝试多种 summary 字段
            for field in ("summary", "description", "content"):
                val = entry.get(field)
                if isinstance(val, str) and val.strip():
                    summary = val.strip()[:500]  # 截断避免过长
                    break
                elif isinstance(val, list) and val:
                    first = val[0]
                    if isinstance(first, dict):
                        summary = first.get("value", "").strip()[:500]
                        break
            published = entry.get("published", entry.get("updated", ""))
            link = entry.get("link", "")
            items.append({
                "title": entry.get("title", "").strip(),
                "url": link,
                "published": published,
                "summary": summary,
            })
        return items
    except Exception as exc:
        print(f"[warn] RSS {feed_url} 解析失败: {exc}", file=sys.stderr)
        return []


def fetch_jiqizhixin() -> list[dict[str, Any]]:
    """机器之心（jiqizhixin.com），取最新 15 篇。

    jiqizhixin.com 全站已重构为数据服务付费墙（2026），
    无法通过 RSS/API/页面直接抓取。
    改用 cn.bing.com 搜索 site:jiqizhixin.com 提取最新文章。
    """
    items: list[dict[str, Any]] = []

    # 方案 1: 通过 cn.bing.com 搜索最近文章（cn 版对爬虫更友好）
    try:
        import html as html_mod
        search_url = "https://cn.bing.com/search"
        params = {
            "q": "site:jiqizhixin.com articles AI",
            "setlang": "zh-Hans",
            "count": "20",
        }
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "identity",
        }
        session = requests.Session()
        resp = session.get(search_url, params=params, headers=headers, timeout=HTTP_TIMEOUT, allow_redirects=True)
        resp.raise_for_status()
        text = resp.text

        # Bing 搜索结果解析：提取 jiqizhixin 文章链接和标题
        seen_urls: set[str] = set()
        # 匹配 Bing 搜索结果中的链接和标题
        pattern = re.compile(
            r'<li[^>]*class="b_algo"[^>]*>.*?'
            r'<a[^>]+href="(https?://www\.jiqizhixin\.com/[^"]+)"[^>]*>'
            r'(.*?)</a>',
            re.DOTALL,
        )
        for url, raw_title in pattern.findall(text):
            title = re.sub(r"<[^>]+>", "", raw_title).strip()
            title = html_mod.unescape(title)
            if not title or url in seen_urls:
                continue
            seen_urls.add(url)
            items.append({
                "title": title,
                "url": url,
                "published": "",
                "summary": "",
            })
            if len(items) >= 15:
                break

        # 回退模式：直接从 HTML 中提取 URL
        if len(items) < 5:
            url_pattern = re.compile(r'(https?://www\.jiqizhixin\.com/articles/\d{4}-\d{2}-\d{2}-\d+)')
            for url in set(url_pattern.findall(text)):
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                items.append({
                    "title": url.split("/")[-1].replace("-", " "),
                    "url": url,
                    "published": "",
                    "summary": "",
                })
                if len(items) >= 15:
                    break

        if items:
            return items
    except Exception as exc:
        print(f"[warn] 机器之心 Bing 搜索抓取失败: {exc}", file=sys.stderr)

    if not items:
        print(
            "[warn] 机器之心 (jiqizhixin.com) 全站已转为付费墙，"
            "搜索引擎缓存也未命中。该源暂时无法抓取。",
            file=sys.stderr,
        )

    return items[:15]


def fetch_qbitai() -> list[dict[str, Any]]:
    """量子位 RSS，取最新 10 篇。"""
    return fetch_rss("https://www.qbitai.com/rss", 10)


def fetch_openai_blog() -> list[dict[str, Any]]:
    """OpenAI 官方博客 RSS，取最近 3 篇。"""
    return fetch_rss("https://openai.com/blog/rss.xml", 3)


def fetch_anthropic_blog() -> list[dict[str, Any]]:
    """Anthropic 官方新闻。
    
    Anthropic 没有公开 RSS feed，使用 web scraping 抓取新闻页面。
    备用方案：若网络不可用则返回空列表。
    """
    try:
        # Anthropic 新闻页面
        resp = http_get("https://www.anthropic.com/news", timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        html = resp.text
        # 简单提取：从 HTML 中找新闻标题和链接
        items = []
        seen: set[str] = set()
        # 先提取所有 /news/* 链接
        pattern = re.compile(r'href="(/news/[^"]+)"', re.IGNORECASE)
        for m in pattern.finditer(html):
            href = m.group(1)
            if href in seen or href.endswith("/"):
                continue
            seen.add(href)
            items.append({
                "title": href.split("/")[-1].replace("-", " ").title(),
                "url": f"https://www.anthropic.com{href}",
                "published": "",
                "summary": "",
            })
        return items[:3]  # 只取前 3 篇
    except Exception as exc:
        print(f"[warn] Anthropic 博客抓取失败: {exc}", file=sys.stderr)
        return []


# ── 主流程 ────────────────────────────────────────────────────────────────────

# 数据源注册表：name -> fetch_function
SOURCES: list[tuple[str, str, Any]] = [
    ("arxiv", "arXiv AI/ML 每日论文", fetch_arxiv),
    ("hf-papers", "HuggingFace Daily Papers", fetch_hf_daily_papers),
    ("hn", "Hacker News AI 热帖", fetch_hacker_news),
    ("hf-models", "HuggingFace Trending Models", fetch_hf_trending_models),
    ("jiqizhixin", "机器之心", fetch_jiqizhixin),
    ("qbitai", "量子位", fetch_qbitai),
    ("openai", "OpenAI 官方博客", fetch_openai_blog),
    ("anthropic", "Anthropic 官方博客", fetch_anthropic_blog),
]


def main() -> int:
    args = parse_args()
    target = resolve_date(args.target_date)

    results: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for source_name, source_label, fetch_fn in SOURCES:
        try:
            # 判断 fetch_fn 是否需要 target 参数
            import inspect
            sig = inspect.signature(fetch_fn)
            if "target" in sig.parameters:
                items = fetch_fn(target)
            else:
                items = fetch_fn()

            if not isinstance(items, list):
                items = []
                errors.append(f"{source_label}: 返回值非列表")

            # 3B 去噪预处理（在写盘前）
            if not args.skip_denoise and items:
                try:
                    denoise_items(items, source_name, model=args.denoise_model)
                    print(f"[denoise] {source_label}: {len(items)} 条已去噪")
                except Exception as exc:
                    print(f"[warn] {source_label} 去噪异常（继续写原始数据）: {exc}", file=sys.stderr)

            envelope = make_envelope(source_name, items)
            results[source_name] = {"ok": True, "item_count": len(items), "envelope": envelope}

            if not args.dry_run:
                out_path = write_output(source_name, target, envelope)
                results[source_name]["path"] = out_path
                print(f"[ok] {source_label}: {len(items)} 条 -> {out_path}")
            else:
                print(f"[dry] {source_label}: {len(items)} 条")

        except Exception as exc:
            errors.append(f"{source_label}: {exc}")
            # 失败也写入空 items 的 JSON
            envelope = make_envelope(source_name, [])
            envelope["error"] = str(exc)
            results[source_name] = {"ok": False, "error": str(exc), "item_count": 0, "envelope": envelope}
            if not args.dry_run:
                try:
                    out_path = write_output(source_name, target, envelope)
                    print(f"[err] {source_label}: 写入空文件 -> {out_path}")
                except Exception:
                    print(f"[err] {source_label}: 写入也失败", file=sys.stderr)
            else:
                print(f"[err] {source_label}: {exc}")

    # 汇总
    total_items = sum(r["item_count"] for r in results.values())
    failed_count = sum(1 for r in results.values() if not r.get("ok"))
    summary = {
        "date": target.isoformat(),
        "total_sources": len(SOURCES),
        "failed_sources": failed_count,
        "total_items": total_items,
        "sources": {k: {"ok": v["ok"], "item_count": v["item_count"]} for k, v in results.items()},
    }
    if errors:
        summary["errors"] = errors

    if args.dry_run:
        print("\n=== dry-run 汇总 ===")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"\n完成: {total_items} 条来自 {len(SOURCES)} 个源, {failed_count} 个源失败")

    return 1 if failed_count > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
