#!/usr/bin/env python3
"""
collect_reading_sources.py — 从豆瓣/微信读书等来源收集高质量读书笔记/读后感。

每天从不同分类中轮询选择（投资理财/商业管理/科技前沿/人文历史/个人成长），
确保覆盖面。收集 2 篇高质量笔记，写入 skills/rainevo/memory/MacClaw/reading/raw/。

Usage:
  python3 skills/rainevo/scripts/collect_reading_sources.py [--category CATEGORY] [--dry-run] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, unquote, urlparse

try:
    import httpx
except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
    httpx = None  # type: ignore[assignment]

try:
    import requests
except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
    requests = None  # type: ignore[assignment]

try:
    from bs4 import BeautifulSoup
except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
    BeautifulSoup = None  # type: ignore[assignment]

# ── Paths ────────────────────────────────────────────────────────────────────

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.wiki_manager.base_collector import BaseCollector, RawItem, SourceItem

RAW_READING_DIR = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "reading" / "raw"
STATE_DIR = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / ".state"
COLLECT_STATE_FILE = STATE_DIR / "collect_reading_wiki_state.json"

# ── Config ───────────────────────────────────────────────────────────────────

def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if not value:
        return default
    try:
        parsed = float(value)
        if parsed > 0:
            return parsed
    except ValueError:
        pass
    print(f"[WARN] Invalid {name}={value!r}; using default {default}", file=sys.stderr)
    return default


MAX_ARTICLES_PER_RUN = 2
MIN_CONTENT_LENGTH = 500
REQUEST_TIMEOUT = _env_float("RAINEVO_READING_REQUEST_TIMEOUT", 20.0)
PERPLEXITY_TIMEOUT = _env_float("RAINEVO_READING_PERPLEXITY_TIMEOUT", 60.0)
FETCH_DELAY_MIN = 1.0
FETCH_DELAY_MAX = 3.0
SEARCH_DELAY_MIN = 2.0
SEARCH_DELAY_MAX = 3.0
WEB_FETCH_DELAY_MIN = 3.0
WEB_FETCH_DELAY_MAX = 6.0
MAX_RESULTS_PER_QUERY = 5
MAX_TOTAL_RESULTS_PER_BOOK = 15
MAX_SEARCH_RESULTS_PER_BOOK = 5
MAX_FETCH_PER_BOOK = 4
MAX_CONTENT_CHARS = 5000
MAX_FETCH_RETRIES = 3
FETCH_RETRY_BASE_SECONDS = 1.0
# Model unified — uses skills.rainevo.core.llm_config default

DAILY_CATEGORIES = ["投资理财", "商业管理", "科技前沿", "人文历史", "个人成长"]

# Douban tag pages → category mapping
CATEGORY_DOUBAN_TAGS: Dict[str, List[str]] = {
    "投资理财": ["投资", "理财", "经济学", "金融", "股票", "价值投资"],
    "商业管理": ["管理", "商业", "创业", "营销", "企业", "战略"],
    "科技前沿": ["科技", "人工智能", "编程", "计算机", "互联网", "科普"],
    "人文历史": ["历史", "哲学", "心理学", "社会学", "文化", "传记"],
    "个人成长": ["个人成长", "自我提升", "思维", "心理学", "励志", "习惯"],
}

# Weread book categories
CATEGORY_WEREAD_IDS: Dict[str, List[str]] = {
    "投资理财": ["400", "401"],
    "商业管理": ["402", "403"],
    "科技前沿": ["404", "405"],
    "人文历史": ["406", "407"],
    "个人成长": ["408", "409"],
}

# Bing search keywords (used as supplement)
SEARCH_KEYWORDS: Dict[str, List[str]] = {
    "投资理财": ["价值投资 经典书籍 读后感 site:douban.com"],
    "商业管理": ["管理学 经典书籍 书评 site:douban.com"],
    "科技前沿": ["人工智能 科普书籍 读后感 site:douban.com"],
    "人文历史": ["历史经典 书籍 书评 site:douban.com"],
    "个人成长": ["自我提升 经典书籍 读后感 site:douban.com"],
}

READING_SEARCH_TEMPLATES = [
    "《{title}》 读书笔记",
    "《{title}》 思维导图",
    "《{title}》 核心观点",
    "《{title}》 书评",
    "《{title}》 金句摘录",
]

EXCLUDED_RESULT_DOMAINS = (
    "amazon.cn",
    "jd.com",
    "dangdang.com",
    "product.dangdang.com",
    "book.douban.com/subject",
)

HIGH_QUALITY_DOMAINS = ("zhihu.com", "jianshu.com", "douban.com/review")
MEDIUM_QUALITY_DOMAINS = ("csdn.net", "cnblogs.com")
SUMMARY_QUALITY_KEYWORDS = ("观点", "总结", "思考", "启发")
COMMERCIAL_KEYWORDS = ("购买", "价格", "折扣", "促销", "满减")
NON_HTML_EXTENSIONS = (".mp4", ".mp3", ".pdf", ".epub", ".mobi")

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
]

ORDERED_FM_KEYS = [
    "title", "type", "domain", "category", "sourceType", "sourcePath",
    "sources", "ingestedAt", "updatedAt", "status",
]


class ReadingCollector(BaseCollector):
    domain = "reading"
    raw_root = RAW_READING_DIR
    state_file = COLLECT_STATE_FILE
    source_globs: List[str] = []
    ordered_fm_keys = ORDERED_FM_KEYS

    @staticmethod
    def now_iso() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    def derive_source_id(self, source_path: Path, idx: int) -> str:
        return f"reading:{source_path.stem}"

    def collect(self, sources: List[SourceItem]) -> List[RawItem]:
        return []


# ── Helpers ──────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return ReadingCollector.now_iso()


def _today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _set_timeout_config(*, request_timeout: Optional[float] = None, perplexity_timeout: Optional[float] = None) -> None:
    global REQUEST_TIMEOUT, PERPLEXITY_TIMEOUT
    if request_timeout is not None and request_timeout > 0:
        REQUEST_TIMEOUT = request_timeout
    if perplexity_timeout is not None and perplexity_timeout > 0:
        PERPLEXITY_TIMEOUT = perplexity_timeout


def _random_ua() -> str:
    return random.choice(USER_AGENTS)


def _slugify(text: str, max_length: int = 80) -> str:
    """Create a readable filesystem-safe slug while preserving CJK text."""
    s = unicodedata.normalize("NFKC", str(text or "")).strip()
    s = s.replace(".", "-")
    chars: List[str] = []
    for char in s:
        if char.isalnum() or char in "_-":
            chars.append(char)
        else:
            chars.append("-")
    slug = re.sub(r"-+", "-", "".join(chars)).strip("-_.")
    return (slug[:max_length].strip("-_.") or "untitled")


def _yaml_quote(value: Any) -> str:
    return ReadingCollector.yaml_quote(value)


def _render_frontmatter(fm: Dict[str, Any]) -> str:
    return ReadingCollector().render_frontmatter(fm)


def _load_state() -> Dict[str, Any]:
    return ReadingCollector().load_state()


def _save_state(state: Dict[str, Any]) -> None:
    collector = ReadingCollector()
    collector.state = state
    collector.save_state()


def _content_hash(text: str) -> str:
    return ReadingCollector.content_hash(text)


def _get_existing_hashes() -> set:
    hashes = set()
    state = _load_state()
    for entry in state.values():
        if isinstance(entry, dict) and "content_hash" in entry:
            hashes.add(entry["content_hash"])
    return hashes


# ── HTTP Fetch ───────────────────────────────────────────────────────────────

def _detect_response_encoding(resp: requests.Response) -> str:
    """Detect HTTP response encoding: Content-Type → chardet → UTF-8 fallback."""
    content_type = resp.headers.get("Content-Type", "")
    match = re.search(r"charset=([\w.-]+)", content_type, re.IGNORECASE)
    if match:
        return match.group(1)

    try:
        import chardet

        detected = chardet.detect(resp.content or b"")
        encoding = detected.get("encoding") if detected else None
        confidence = float(detected.get("confidence") or 0) if detected else 0.0
        if encoding and confidence > 0.7:
            return str(encoding)
    except Exception:
        pass

    try:
        resp.content.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return resp.apparent_encoding or "utf-8"


def _fetch(url: str, timeout: Optional[float] = None) -> Optional[str]:
    if requests is None:
        print("[WARN] requests is not installed; cannot fetch pages", file=sys.stderr)
        return None
    effective_timeout = timeout if timeout is not None else REQUEST_TIMEOUT

    headers = {
        "User-Agent": _random_ua(),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    last_error: Exception | None = None
    for attempt in range(1, MAX_FETCH_RETRIES + 1):
        try:
            resp = requests.get(url, headers=headers, timeout=effective_timeout, allow_redirects=True)
            resp.raise_for_status()
            resp.encoding = _detect_response_encoding(resp)
            return resp.text
        except requests.RequestException as e:
            last_error = e
            if attempt >= MAX_FETCH_RETRIES:
                break
            backoff = FETCH_RETRY_BASE_SECONDS * (2 ** (attempt - 1))
            print(f"[WARN] fetch failed attempt={attempt}/{MAX_FETCH_RETRIES}: {url[:80]} ({e})", file=sys.stderr)
            time.sleep(backoff)
    print(f"[WARN] Failed to fetch {url[:80]}: exceeded {MAX_FETCH_RETRIES} attempts" + (f" ({last_error})" if last_error else ""), file=sys.stderr)
    return None


# ── Douban Tag Scraping ──────────────────────────────────────────────────────

def _scrape_douban_tag(tag: str, max_books: int = 5) -> List[Dict[str, str]]:
    """Scrape book list from a douban tag page."""
    url = f"https://book.douban.com/tag/{quote(tag)}"
    html = _fetch(url)
    if not html or BeautifulSoup is None:
        return []

    soup = BeautifulSoup(html, "html.parser")
    results = []

    for item in soup.select(".subject-item")[:max_books]:
        title_el = item.select_one("h2 a, .info h2 a, .title a")
        rating_el = item.select_one(".rating_nums, .rating .average")
        img_el = item.select_one("img")
        pub_el = item.select_one(".pub")

        if not title_el:
            continue

        title = title_el.get_text(strip=True)
        link = title_el.get("href", "")
        rating = rating_el.get_text(strip=True) if rating_el else ""
        pub_info = pub_el.get_text(strip=True) if pub_el else ""

        if link and title:
            results.append({
                "title": title,
                "url": link,
                "rating": rating,
                "pub_info": pub_info,
                "source_type": "douban",
            })

    return results


def _scrape_douban_book_page(url: str) -> Dict[str, Any]:
    """Scrape a douban book page for detailed info and reviews."""
    html = _fetch(url)
    if not html or BeautifulSoup is None:
        return {"title": "", "author": "", "rating": "", "content": "", "summary": ""}

    soup = BeautifulSoup(html, "html.parser")

    # Title
    title_el = soup.select_one("h1 span[property='v:itemreviewed'], #wrapper h1 span")
    title = title_el.get_text(strip=True) if title_el else ""

    # Author
    author_el = soup.select_one("#info a[href*='author'], #info span a, a[href*='author']")
    author = author_el.get_text(strip=True) if author_el else ""

    # Rating
    rating_el = soup.select_one("strong.ll.rating_num, [property='v:average']")
    rating = rating_el.get_text(strip=True) if rating_el else ""

    # Summary
    summary = ""
    intro_el = soup.select_one("#link-report .intro, #link-report")
    if intro_el:
        # Remove hidden content toggle elements
        for hidden in intro_el.select(".short, .hide"):
            hidden.decompose()
        summary = intro_el.get_text(separator="\n", strip=True)

    # Reviews
    content_parts = []
    for review in soup.select(".review-item .review-content, .review-content"):
        text = review.get_text(separator="\n", strip=True)
        if len(text) > 80:
            content_parts.append(text)

    if content_parts:
        content = "\n\n".join(content_parts[:3])
    elif summary:
        content = summary
    else:
        # Fallback: extract all text from main content area
        main = soup.select_one("#wrapper, .article, #content")
        if main:
            # Remove nav, sidebar, footer
            for tag in main.select("script, style, .nav, .aside, .footer, .related_info"):
                tag.decompose()
            content = main.get_text(separator="\n", strip=True)
        else:
            content = ""

    return {
        "title": title,
        "author": author,
        "rating": rating,
        "summary": summary,
        "content": content,
    }


# ── Weread Scraping ──────────────────────────────────────────────────────────

def _scrape_weread_book_info(url: str) -> Dict[str, Any]:
    """Scrape a weread book page for info."""
    html = _fetch(url)
    if not html or BeautifulSoup is None:
        return {"title": "", "author": "", "rating": "", "content": "", "summary": ""}

    soup = BeautifulSoup(html, "html.parser")

    title_el = soup.select_one(".bookTitle, .bookInfo_title, h1")
    title = title_el.get_text(strip=True) if title_el else ""

    author_el = soup.select_one(".bookInfo_author, .bookAuthor")
    author = author_el.get_text(strip=True) if author_el else ""

    rating_el = soup.select_one(".ratingScore, .bookInfo_rating")
    rating = rating_el.get_text(strip=True) if rating_el else ""

    # Extract description
    text = ""
    for tag in soup.select("script, style, nav, header, footer"):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = [l.strip() for l in text.splitlines() if len(l.strip()) > 3]
    text = "\n".join(lines)

    # Find 简介 section
    summary = ""
    content = ""
    for marker in ["内容简介", "作者简介", "精彩书摘", "书评精选", "目录"]:
        idx = text.find(marker)
        if idx >= 0:
            chunk = text[idx:idx + 2500]
            if not summary:
                summary = chunk
            if not content:
                content = chunk
            break

    if not content:
        content = text[:2500]
    if not summary:
        summary = text[:1200]

    return {
        "title": title,
        "author": author,
        "rating": rating,
        "summary": summary,
        "content": content,
    }


# ── Bing Search (supplement) ─────────────────────────────────────────────────

def _bing_search(query: str, num_results: int = 5) -> List[Dict[str, str]]:
    """Search Bing and return list of {title, url, snippet}."""
    params = quote(f"{query}&count={num_results}")
    url = f"https://www.bing.com/search?q={params}"
    html = _fetch(url)
    if not html or BeautifulSoup is None:
        return []

    soup = BeautifulSoup(html, "html.parser")
    results = []
    for item in soup.select(".b_algo"):
        title_el = item.select_one("h2 a")
        snippet_el = item.select_one(".b_caption p, .b_lineclamp2")
        if not title_el:
            continue
        title = title_el.get_text(strip=True)
        link = title_el.get("href", "")
        snippet = snippet_el.get_text(strip=True) if snippet_el else ""
        if link and title:
            results.append({"title": title, "url": link, "snippet": snippet})
    return results[:num_results]


# ── Generic Content Extraction ───────────────────────────────────────────────

def _extract_generic_content(html: str, snippet: str = "") -> Dict[str, Any]:
    """Extract content from a generic article/review page."""
    if BeautifulSoup is None:
        return {"title": "", "author": "", "rating": "", "summary": snippet, "content": snippet}

    soup = BeautifulSoup(html, "html.parser")
    result: Dict[str, Any] = {
        "title": "", "author": "", "rating": "", "summary": snippet, "content": "",
    }

    title_el = soup.select_one("h1, meta[property='og:title']")
    if title_el:
        result["title"] = title_el.get("content", "") if title_el.name == "meta" else title_el.get_text(strip=True)

    for tag in soup.select("script, style, nav, header, footer, .sidebar, .ad"):
        tag.decompose()

    article = soup.select_one(
        "article, .article-content, .post-content, .entry-content, .markdown-body, main, #content"
    )
    text = (article or soup).get_text(separator="\n", strip=True)[:5000]

    if text:
        result["content"] = text
    elif snippet:
        result["content"] = snippet

    return result




# ── Web Search + Reading Note Fetching ──────────────────────────────────────

def _normalize_search_url(url: str) -> str:
    """Normalize search engine redirect URLs to direct target URLs when possible."""
    if not url:
        return ""
    url = url.strip()
    parsed = urlparse(url)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        match = re.search(r"[?&]uddg=([^&]+)", url)
        if match:
            return unquote(match.group(1))
    if "bing.com" in parsed.netloc and parsed.path.startswith("/ck/"):
        match = re.search(r"[?&]u=([^&]+)", url)
        if match:
            return unquote(match.group(1))
    if parsed.scheme not in {"http", "https"}:
        return ""
    return url


def _search_engine_url(engine: str, query: str) -> str:
    encoded = quote(query)
    if engine == "duckduckgo":
        return f"https://duckduckgo.com/html/?q={encoded}"
    if engine == "baidu":
        return f"https://www.baidu.com/s?wd={encoded}"
    return f"https://www.bing.com/search?q={encoded}"


def _parse_search_results(html: str, engine: str, num_results: int) -> List[Dict[str, str]]:
    if BeautifulSoup is None:
        return []

    soup = BeautifulSoup(html, "html.parser")
    results: List[Dict[str, str]] = []

    if engine == "duckduckgo":
        selectors = [".result", ".web-result"]
        items = soup.select(", ".join(selectors))
        for item in items:
            title_el = item.select_one(".result__a, a.result__url, h2 a")
            snippet_el = item.select_one(".result__snippet, .snippet")
            if not title_el:
                continue
            title = title_el.get_text(" ", strip=True)
            link = _normalize_search_url(title_el.get("href", ""))
            snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
            if title and link:
                results.append({"title": title, "url": link, "snippet": snippet})
    elif engine == "baidu":
        for item in soup.select(".result, .c-container"):
            title_el = item.select_one("h3 a, .t a")
            snippet_el = item.select_one(".c-abstract, .content-right_8Zs40, .c-span-last")
            if not title_el:
                continue
            title = title_el.get_text(" ", strip=True)
            link = _normalize_search_url(title_el.get("href", ""))
            snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
            if title and link:
                results.append({"title": title, "url": link, "snippet": snippet})
    else:
        for item in soup.select(".b_algo"):
            title_el = item.select_one("h2 a")
            snippet_el = item.select_one(".b_caption p, .b_lineclamp2")
            if not title_el:
                continue
            title = title_el.get_text(" ", strip=True)
            link = _normalize_search_url(title_el.get("href", ""))
            snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
            if title and link:
                results.append({"title": title, "url": link, "snippet": snippet})

    deduped: List[Dict[str, str]] = []
    seen = set()
    for result in results:
        key = result["url"].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        deduped.append(result)
        if len(deduped) >= num_results:
            break
    return deduped


def _perplexity_search(book_title: str) -> Optional[Dict[str, str]]:
    """用 Perplexity Pro 搜索读书笔记/思维导图，返回结构化内容。"""
    title = str(book_title or "").strip()
    if not title:
        return None

    script_path = WORKSPACE_ROOT / "scripts" / "perplexity_search.py"
    if not script_path.exists():
        print(f"[WARN] Perplexity search script not found: {script_path}", file=sys.stderr)
        return None

    query = f"《{title}》读书笔记 思维导图 核心要点总结"
    try:
        completed = subprocess.run(
            [
                sys.executable,
                str(script_path),
                "--json",
                "--model",
                "pro",
                query,
            ],
            cwd=WORKSPACE_ROOT,
            capture_output=True,
            text=True,
            timeout=PERPLEXITY_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        print(f"[WARN] Perplexity search timed out: {title}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"[WARN] Perplexity search failed ({title}): {e}", file=sys.stderr)
        return None

    if completed.returncode != 0:
        stderr = completed.stderr.strip().replace("\n", " ")[:500]
        print(f"[WARN] Perplexity search failed ({title}): {stderr}", file=sys.stderr)
        return None

    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as e:
        print(f"[WARN] Perplexity JSON parse failed ({title}): {e}", file=sys.stderr)
        return None

    if not isinstance(payload, dict):
        return None

    answer = str(payload.get("answer") or "").strip()
    if not answer:
        return None

    source_urls: List[str] = []
    source_title = ""
    sources = payload.get("sources")
    if isinstance(sources, list):
        for source in sources:
            url = ""
            candidate_title = ""
            if isinstance(source, dict):
                url = str(source.get("url") or "").strip()
                candidate_title = str(source.get("title") or "").strip()
            elif isinstance(source, str):
                url = source.strip()
            if url and url not in source_urls:
                source_urls.append(url)
                if not source_title and candidate_title:
                    source_title = candidate_title

    return {
        "url": source_urls[0] if source_urls else f"https://www.perplexity.ai/search?q={quote(query)}",
        "title": source_title or f"Perplexity Pro：《{title}》读书笔记",
        "snippet": answer,
        "source": "perplexity",
        "query": query,
        "sources": json.dumps(source_urls, ensure_ascii=False),
    }


def _web_search(title: str, num_results: int = MAX_RESULTS_PER_QUERY) -> List[Dict[str, str]]:
    """Search public reading notes/mind maps for a book title."""
    perplexity_result = _perplexity_search(title)
    if perplexity_result:
        return [perplexity_result]
    if httpx is None:
        print("[WARN] httpx is not installed; public web search skipped", file=sys.stderr)
        return []

    queries = [template.format(title=title) for template in READING_SEARCH_TEMPLATES]
    all_results: List[Dict[str, str]] = []
    seen_urls = set()

    with httpx.Client(
        follow_redirects=True,
        timeout=REQUEST_TIMEOUT,
        headers={
            "User-Agent": _random_ua(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    ) as client:
        for idx, query in enumerate(queries[:5]):
            if idx > 0:
                time.sleep(random.uniform(SEARCH_DELAY_MIN, SEARCH_DELAY_MAX))
            query_results: List[Dict[str, str]] = []
            for engine in ("duckduckgo", "bing", "baidu"):
                try:
                    resp = client.get(_search_engine_url(engine, query))
                    resp.raise_for_status()
                    query_results = _parse_search_results(resp.text, engine, num_results)
                    if query_results:
                        break
                except Exception as e:
                    print(f"[WARN] Search failed ({engine}, {query}): {e}", file=sys.stderr)
                    continue

            for result in query_results:
                url = result.get("url", "").rstrip("/")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                result["query"] = query
                all_results.append(result)
                if len(all_results) >= MAX_TOTAL_RESULTS_PER_BOOK:
                    break
            if len(_score_and_filter_results(all_results, top_n=3)) >= 3:
                break
            if len(all_results) >= MAX_TOTAL_RESULTS_PER_BOOK:
                break

    return all_results


def _score_and_filter_results(results: List[Dict[str, str]], top_n: int = MAX_SEARCH_RESULTS_PER_BOOK) -> List[Dict[str, str]]:
    """Filter purchase/non-article results and rank likely high-quality notes."""
    scored: List[Tuple[int, Dict[str, str]]] = []
    seen = set()
    for result in results:
        title = result.get("title", "")
        url = result.get("url", "")
        snippet = result.get("snippet", "")
        lower_url = url.lower()
        lower_path = urlparse(lower_url).path
        text_blob = f"{title} {snippet}"

        if not title or not url or url.rstrip("/") in seen:
            continue
        if result.get("source") == "perplexity":
            ranked = dict(result)
            ranked["score"] = "10"
            scored.append((10, ranked))
            seen.add(url.rstrip("/"))
            continue
        if any(blocked in lower_url for blocked in EXCLUDED_RESULT_DOMAINS):
            continue
        if lower_path.endswith(NON_HTML_EXTENSIONS):
            continue
        if any(keyword in text_blob for keyword in COMMERCIAL_KEYWORDS):
            continue

        score = 0
        if len(snippet) > 200:
            score += 2
        if any(domain in lower_url for domain in HIGH_QUALITY_DOMAINS):
            score += 3
        if any(domain in lower_url for domain in MEDIUM_QUALITY_DOMAINS):
            score += 1
        if any(keyword in text_blob for keyword in SUMMARY_QUALITY_KEYWORDS):
            score += 1
        if any(keyword in text_blob for keyword in ("读书笔记", "思维导图", "书评", "金句")):
            score += 2

        ranked = dict(result)
        ranked["score"] = str(score)
        scored.append((score, ranked))
        seen.add(url.rstrip("/"))

    scored.sort(key=lambda item: (item[0], len(item[1].get("snippet", ""))), reverse=True)
    return [item[1] for item in scored[:top_n]]


def _extract_article_text(html: str) -> str:
    if BeautifulSoup is None:
        return ""

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select(
        "script, style, noscript, nav, header, footer, aside, iframe, form, "
        ".sidebar, .advert, .ad, .comments, .comment, .related, .recommend"
    ):
        tag.decompose()

    selectors = [
        "article", ".article-content", ".post-content", ".entry-content",
        ".markdown-body", ".rich_media_content", ".content", "main", "#content",
    ]
    blocks = []
    for selector in selectors:
        for el in soup.select(selector):
            text = el.get_text("\n", strip=True)
            if len(text) > 200:
                blocks.append(text)
        if blocks:
            break
    if not blocks:
        blocks.append(soup.get_text("\n", strip=True))

    lines = [line.strip() for line in "\n".join(blocks).splitlines() if len(line.strip()) > 1]
    return "\n".join(lines)[:MAX_CONTENT_CHARS]


def _web_fetch_content(result: Dict[str, str]) -> Dict[str, str]:
    """Fetch a search-result page and return clean article text."""
    if result.get("source") == "perplexity":
        return {**result, "content": result.get("snippet", "")}

    url = result.get("url", "")
    if not url:
        return {**result, "content": ""}
    if httpx is None:
        return {**result, "content": result.get("snippet", "")}

    time.sleep(random.uniform(WEB_FETCH_DELAY_MIN, WEB_FETCH_DELAY_MAX))
    headers = {
        "User-Agent": _random_ua(),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    try:
        with httpx.Client(follow_redirects=True, timeout=REQUEST_TIMEOUT, headers=headers) as client:
            resp = client.get(url)
            resp.raise_for_status()
            content_type = resp.headers.get("Content-Type", "")
            if "text/html" not in content_type and "application/xhtml" not in content_type and content_type:
                return {**result, "content": result.get("snippet", "")}
            text = _extract_article_text(resp.text)
            return {**result, "url": str(resp.url), "content": text or result.get("snippet", "")}
    except Exception as e:
        print(f"[WARN] Web content fetch failed ({url[:80]}): {e}", file=sys.stderr)
        return {**result, "content": result.get("snippet", "")}


def _format_search_material(search_results: List[Dict[str, str]], fetched_pages: List[Dict[str, str]]) -> str:
    lines = ["## 搜索结果摘要"]
    if not search_results:
        lines.append("（未找到有效搜索结果）")
    for idx, result in enumerate(search_results, 1):
        lines.extend([
            f"### 结果{idx}: {result.get('title', '')}",
            f"- URL: {result.get('url', '')}",
            f"- 摘要: {result.get('snippet', '')}",
            "",
        ])

    lines.append("## 搜索结果正文")
    if not fetched_pages:
        lines.append("（未抓取到有效正文）")
    for idx, page in enumerate(fetched_pages, 1):
        content = page.get("content", "").strip()[:MAX_CONTENT_CHARS]
        lines.extend([
            f"### 来源{idx}: {page.get('title', '')}",
            f"- URL: {page.get('url', '')}",
            "",
            content or page.get("snippet", ""),
            "",
        ])
    return "\n".join(lines).strip()


def _llm_extract(
    *,
    title: str,
    author: str,
    rating: str,
    summary: str,
    search_results: List[Dict[str, str]],
    fetched_pages: List[Dict[str, str]],
) -> Dict[str, str]:
    """Use LLM to extract core ideas, quotes and one-sentence summary."""
    material = "\n".join([
        "## 书籍信息",
        f"- 书名: 《{title}》",
        f"- 作者: {author or '未知'}",
        f"- 豆瓣评分: {rating or '未知'}",
        "",
        "## 豆瓣简介",
        summary.strip() or "（无）",
        "",
        _format_search_material(search_results, fetched_pages),
    ])[:28000]

    system_prompt = "你是一位资深读书笔记整理专家，擅长从公开读书笔记、书评和简介中提炼可信的核心观点与原文金句。"
    user_prompt = f"""
请根据以下书籍信息和网上收集的读书笔记/书评，提炼出结构化的核心观点和金句摘录。

要求：
1. 核心观点：提炼 5-8 个核心观点，每个观点 80-150 字，用中文表述。观点应覆盖书中最关键的思想/方法论/框架，而非简单复述目录。格式：`### 观点N：{{观点标题}}\n{{详细阐述}}`
2. 金句摘录：从搜索结果中提取 8-12 条原书金句，必须是从原文引用的句子。每条金句需标注来源。格式：`> "{{金句原文}}"（来源：来源N）`
3. 一句话总结：用一句话概括这本书的核心价值，适合作为阅读推荐语。格式：`> {{一句话总结}}`
4. 如果搜索结果不足以提取足够内容，标注哪些观点/金句是“基于豆瓣简介推断”，而非“从搜索结果提取”。
5. 输出 Markdown，包含且只包含 `## 一句话总结`、`## 核心观点`、`## 金句摘录` 三个二级标题。

{material}
""".strip()

    try:
        if str(WORKSPACE_ROOT) not in sys.path:
            sys.path.insert(0, str(WORKSPACE_ROOT))
        from skills.rainevo.core.llm_config import call_llm

        response = call_llm(
            user_prompt,
            
            system_prompt=system_prompt,
            temperature=0.3,
            max_tokens=4096,
        )
        if response.get("ok") and response.get("content"):
            return {"ok": "true", "content": str(response["content"]).strip(), "error": ""}
        return {
            "ok": "false",
            "content": _fallback_llm_content(search_results, fetched_pages, summary),
            "error": str(response.get("error", "LLM empty response")),
        }
    except Exception as e:
        return {"ok": "false", "content": _fallback_llm_content(search_results, fetched_pages, summary), "error": str(e)}


def _fallback_llm_content(
    search_results: List[Dict[str, str]],
    fetched_pages: Optional[List[Dict[str, str]]] = None,
    summary: str = "",
) -> str:
    lines = [
        "## 一句话总结",
        "> （LLM 提炼失败，待人工整理）",
        "",
        "## 核心观点",
        "（待人工整理。以下保留采集到的原始材料，避免因 LLM 失败丢失 source。）",
        "",
    ]
    if summary.strip():
        lines.extend(["### 原始简介", summary.strip()[:1200], ""])
    for idx, page in enumerate((fetched_pages or [])[:3], 1):
        content = page.get("content", "").strip()[:1200]
        if not content:
            continue
        lines.extend([
            f"### 抓取正文{idx}: {page.get('title', '')}",
            content,
        ])
        if page.get("url"):
            lines.append(f"- 来源: {page['url']}")
        lines.append("")
    for idx, result in enumerate(search_results[:5], 1):
        lines.append(f"### 参考{idx}: {result.get('title', '')}")
        if result.get("snippet"):
            lines.append(result["snippet"])
        if result.get("url"):
            lines.append(f"- 来源: {result['url']}")
        lines.append("")
    lines.extend([
        "## 金句摘录",
        "（待人工整理）",
    ])
    return "\n".join(lines).strip()


def _split_llm_sections(markdown: str) -> Dict[str, str]:
    sections = {"summary": "", "ideas": "", "quotes": ""}
    current = ""
    for line in markdown.splitlines():
        heading = line.strip()
        if heading.startswith("## 一句话总结"):
            current = "summary"
            continue
        if heading.startswith("## 核心观点"):
            current = "ideas"
            continue
        if heading.startswith("## 金句摘录"):
            current = "quotes"
            continue
        if current:
            sections[current] += line + "\n"
    for key, value in sections.items():
        sections[key] = value.strip()
    return sections


# ── Collection Orchestration ─────────────────────────────────────────────────

def collect_book_urls_for_category(category: str) -> List[Dict[str, str]]:
    """Collect book URLs for a given category from douban tags."""
    tags = CATEGORY_DOUBAN_TAGS.get(category, ["读书"])
    # Pick 1-2 random tags to avoid always hitting the same ones
    selected_tags = random.sample(tags, min(2, len(tags)))

    all_books: List[Dict[str, str]] = []
    seen_urls: set = set()

    for tag in selected_tags:
        if len(all_books) >= 10:
            break
        try:
            books = _scrape_douban_tag(tag, max_books=5)
            for b in books:
                if b["url"] not in seen_urls:
                    seen_urls.add(b["url"])
                    all_books.append(b)
            time.sleep(random.uniform(1, 2))
        except Exception as e:
            print(f"[WARN] Tag '{tag}' scraping failed: {e}", file=sys.stderr)
            continue

    # Shuffle to get variety across runs
    random.shuffle(all_books)
    return all_books


def process_book(
    book: Dict[str, str],
    category: str,
    existing_hashes: set,
    dry_run: bool,
    state: Dict[str, Any],
    collector: Optional[ReadingCollector] = None,
) -> Optional[Dict[str, str]]:
    """Process a single book: Douban intro → web notes → LLM extraction → raw file."""
    collector = collector or ReadingCollector(dry_run=dry_run)
    original_source_type = book.get("source_type", "douban")
    url = book["url"]

    print(f"[FETCH] {url[:80]}")
    time.sleep(random.uniform(FETCH_DELAY_MIN, FETCH_DELAY_MAX))

    # Phase 1: fetch book metadata / Douban intro.
    try:
        if "douban.com" in url:
            extracted = _scrape_douban_book_page(url)
        elif "weread.qq.com" in url:
            extracted = _scrape_weread_book_info(url)
        else:
            html = _fetch(url)
            if html:
                extracted = _extract_generic_content(html, book.get("snippet", ""))
            else:
                extracted = {
                    "title": book.get("title", ""),
                    "author": "",
                    "rating": book.get("rating", ""),
                    "content": book.get("snippet", ""),
                    "summary": book.get("snippet", ""),
                }
    except Exception as e:
        print(f"[WARN] Extraction failed; preserving source metadata fallback: {e}", file=sys.stderr)
        extracted = {
            "title": book.get("title", ""),
            "author": "",
            "rating": book.get("rating", ""),
            "content": book.get("snippet", ""),
            "summary": book.get("snippet", ""),
        }

    title = extracted.get("title") or book.get("title", "")
    author = extracted.get("author", "")
    rating = extracted.get("rating") or book.get("rating", "")
    summary = extracted.get("summary", "") or extracted.get("content", "") or book.get("snippet", "")

    if not title:
        print(f"[SKIP] No title for {url[:60]}")
        return None

    # Phase 2-3: web search and fetch public reading notes.
    print(f"[SEARCH] 《{title}》 reading notes")
    search_results = _score_and_filter_results(_web_search(title), top_n=MAX_SEARCH_RESULTS_PER_BOOK)
    print(f"[INFO] Search results kept: {len(search_results)}")

    fetched_pages: List[Dict[str, str]] = []
    for result in search_results[:MAX_FETCH_PER_BOOK]:
        page = _web_fetch_content(result)
        if len(page.get("content", "").strip()) >= 200:
            fetched_pages.append(page)

    # Keep searchable material even when page fetch fails.
    reference_material = "\n\n".join([
        summary.strip(),
        _format_search_material(search_results, fetched_pages),
    ]).strip()

    if len(reference_material) < MIN_CONTENT_LENGTH:
        parts = [f"# 《{title}》"]
        if author:
            parts.append(f"作者: {author}")
        if rating:
            parts.append(f"评分: {rating}")
        if book.get("pub_info"):
            parts.append(f"出版信息: {book['pub_info']}")
        if summary:
            parts.append(f"简介:\n{summary}")
        reference_material = "\n\n".join(parts)

    if len(reference_material.strip()) < MIN_CONTENT_LENGTH:
        print(f"[SKIP] Content too short ({len(reference_material.strip())} chars): {title[:40]}")
        return None

    # Dedup on book metadata + search/fetch material so better web material is tracked.
    content_h = _content_hash(reference_material)
    if content_h in existing_hashes:
        print(f"[SKIP] Duplicate: {title[:40]}")
        return None

    # Phase 4: LLM extraction. In dry-run use fallback sections to avoid spending tokens.
    if dry_run:
        llm_result = {
            "ok": "dry-run",
            "content": _fallback_llm_content(search_results, fetched_pages, summary),
            "error": "dry-run skipped LLM",
        }
    else:
        llm_result = _llm_extract(
            title=title,
            author=author,
            rating=rating,
            summary=summary,
            search_results=search_results,
            fetched_pages=fetched_pages,
        )
        if llm_result.get("ok") != "true":
            print(f"[WARN] LLM extraction fallback: {llm_result.get('error', '')}", file=sys.stderr)

    sections = _split_llm_sections(llm_result.get("content", ""))

    date_str = _today_iso()
    source_type = "websearch"
    title_slug = _slugify(title, max_length=60)
    filename = f"reading-{source_type}-{title_slug}-{date_str}.md"
    out_path = RAW_READING_DIR / filename

    now = _now_iso()
    source_urls = [url] + [r.get("url", "") for r in search_results if r.get("url")]
    fm: Dict[str, Any] = {
        "title": f"《{title}》读书笔记",
        "type": "source",
        "domain": "reading",
        "category": category,
        "sourceType": source_type,
        "sourcePath": url,
        "sources": source_urls[:8],
        "ingestedAt": now,
        "updatedAt": now,
        "status": "active",
    }

    body_lines = [
        f"# 《{title}》读书笔记",
        "",
        "## 来源",
        f"- 类型: {source_type}",
        f"- 原始来源: {original_source_type}",
        f"- 书籍: 《{title}》",
    ]
    if author:
        body_lines.append(f"- 作者: {author}")
    if rating:
        body_lines.append(f"- 评分: {rating}")
    if url:
        body_lines.append(f"- 豆瓣/原始链接: {url}")
    body_lines.extend([
        "",
        "## 一句话总结",
        sections.get("summary") or "> （待人工整理）",
        "",
        "## 豆瓣简介",
        summary.strip() or "（无）",
        "",
        "## 核心观点",
        sections.get("ideas") or "（待人工整理）",
        "",
        "## 金句摘录",
        sections.get("quotes") or "（待人工整理）",
        "",
        "## 搜索结果参考",
    ])

    if search_results:
        for idx, result in enumerate(search_results, 1):
            body_lines.extend([
                f"### 结果{idx}: {result.get('title', '')}",
                f"- URL: {result.get('url', '')}",
                f"- 查询: {result.get('query', '')}",
                f"- 评分: {result.get('score', '')}",
                f"- 摘要: {result.get('snippet', '')}",
                "",
            ])
    else:
        body_lines.extend(["（未找到有效搜索结果）", ""])

    body_lines.append("## 抓取正文参考")
    if fetched_pages:
        for idx, page in enumerate(fetched_pages, 1):
            body_lines.extend([
                f"### 来源{idx}: {page.get('title', '')}",
                f"- URL: {page.get('url', '')}",
                "",
                page.get("content", "").strip()[:MAX_CONTENT_CHARS],
                "",
            ])
    else:
        body_lines.extend(["（未抓取到有效正文，可参考搜索摘要。）", ""])

    raw_content = collector.render_frontmatter(fm) + "\n".join(body_lines).strip() + "\n"
    quality_report = collector.quality_check(raw_content)
    if not quality_report["passed"]:
        print(
            f"[COLLECT] WARN: quality check failed for {filename} score={quality_report['score']}",
            file=sys.stderr,
        )

    if dry_run:
        print(f"[DRY] Would write: {filename} ({len(reference_material)} chars, {len(fetched_pages)} pages)")
        return {"action": "collect", "file": filename, "url": url, "quality": quality_report}

    state_key = _slugify(f"{source_type}-{title}")[:60]
    collector.write_raw(
        RawItem(
            source_id=state_key,
            content_hash=content_h,
            output_path=out_path,
            content=raw_content,
        )
    )

    state[state_key] = {
        "content_hash": content_h,
        "collected_at": now,
        "source_url": url,
        "search_urls": [r.get("url", "") for r in search_results],
        "output_file": str(out_path),
        "category": category,
        "title": title,
        "llm_ok": llm_result.get("ok"),
        "llm_error": llm_result.get("error", ""),
    }

    print(f"[COLLECT] {filename} ({len(raw_content)} chars, {len(fetched_pages)} pages)")
    return {"action": "collect", "file": filename, "url": url, "quality": quality_report}


def collect(
    *,
    category: Optional[str] = None,
    dry_run: bool = False,
    limit: int = MAX_ARTICLES_PER_RUN,
    cross_category: bool = False,
) -> Dict[str, Any]:
    """Run the reading source collection."""
    collector = ReadingCollector(dry_run=dry_run)
    collector.raw_root.mkdir(parents=True, exist_ok=True)

    if category:
        today_category = category
    elif cross_category:
        today_category = "跨分类随机"
        print(f"[INFO] Cross-category mode: will pick from all categories")
    else:
        today_index = datetime.now().timetuple().tm_yday % len(DAILY_CATEGORIES)
        today_category = DAILY_CATEGORIES[today_index]

    print(f"[INFO] Today's category: {today_category}")

    state = collector.load_state()
    existing_hashes = _get_existing_hashes()

    # Cross-category mode: collect from ALL categories
    if cross_category:
        all_cross_books = []
        for cat in DAILY_CATEGORIES:
            cat_books = collect_book_urls_for_category(cat)
            all_cross_books.extend(cat_books)
            time.sleep(random.uniform(1, 2))
        random.shuffle(all_cross_books)
        books = all_cross_books
        print(f"[INFO] Cross-category: found {len(books)} candidate books across all categories")
    else:
        # Phase 1: Collect book URLs from douban tags (original behavior)
        books = collect_book_urls_for_category(today_category)
        print(f"[INFO] Found {len(books)} candidate books from douban tags")

    # Phase 2: Supplement with Bing search if we didn't get enough
    if len(books) < limit:
        keywords = SEARCH_KEYWORDS.get(today_category, [])
        for kw in keywords[:2]:
            try:
                bing_results = _bing_search(kw, num_results=5)
                for r in bing_results:
                    if "douban.com" in r["url"] or "weread.qq.com" in r["url"] or "zhihu.com" in r["url"]:
                        books.append({
                            "title": r["title"],
                            "url": r["url"],
                            "rating": "",
                            "pub_info": "",
                            "snippet": r.get("snippet", ""),
                            "source_type": "web",
                        })
                time.sleep(random.uniform(1, 2))
            except Exception as e:
                print(f"[WARN] Bing search failed: {e}", file=sys.stderr)
        print(f"[INFO] After Bing supplement: {len(books)} total candidates")

    if not books:
        print("[WARN] No books found. Exiting.")
        return {
            "wiki": "reading", "category": today_category,
            "candidates": 0, "collected": 0,
            "skipped_duplicate": 0, "skipped_short": 0, "failed": 0,
            "actions": [],
        }

    # Phase 3: Process each book
    collected = 0
    skipped_duplicate = 0
    skipped_short = 0
    failed = 0
    actions: List[Dict[str, str]] = []

    for book in books:
        if collected >= limit:
            break

        result = process_book(book, today_category, existing_hashes, dry_run, state, collector)
        if result:
            actions.append(result)
            collected += 1
            if not dry_run:
                # Track hash for dedup
                try:
                    state_key = _slugify(f"{book.get('source_type', 'douban')}-{book.get('title', '')}")[:60]
                    if state_key in state:
                        existing_hashes.add(state[state_key].get("content_hash", ""))
                except Exception:
                    pass
        else:
            failed += 1

    if not dry_run and collected > 0:
        collector.state = state
        collector.save_state()

    return {
        "wiki": "reading",
        "category": today_category,
        "candidates": len(books),
        "collected": collected,
        "skipped_or_failed": failed,
        "actions": actions,
    }


# ── CLI ──────────────────────────────────────────────────────────────────────

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="收集 Reading Wiki 读书笔记原始素材")
    parser.add_argument("--category", choices=DAILY_CATEGORIES, help="指定分类（默认按日期轮询）")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入文件")
    parser.add_argument("--limit", type=int, default=MAX_ARTICLES_PER_RUN, help=f"最大篇数（默认 {MAX_ARTICLES_PER_RUN}）")
    parser.add_argument("--cross-category", action="store_true", help="跨所有分类随机选书（取代按日轮询）")
    parser.add_argument("--request-timeout", type=float, default=None, help="HTTP 请求超时秒数（默认读取 RAINEVO_READING_REQUEST_TIMEOUT 或 20）")
    parser.add_argument("--perplexity-timeout", type=float, default=None, help="Perplexity 搜索超时秒数（默认读取 RAINEVO_READING_PERPLEXITY_TIMEOUT 或 60）")
    args = parser.parse_args(argv)

    _set_timeout_config(request_timeout=args.request_timeout, perplexity_timeout=args.perplexity_timeout)

    try:
        result = collect(category=args.category, dry_run=args.dry_run, limit=args.limit, cross_category=args.cross_category)
    except Exception as e:
        print(f"[FATAL] Collection failed: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1

    print(f"\n{'='*50}")
    print(f"Reading Wiki Collection Summary")
    print(f"{'='*50}")
    print(f"  category:              {result['category']}")
    print(f"  candidates:            {result['candidates']}")
    print(f"  collected:             {result['collected']}")
    print(f"  skipped/failed:        {result['skipped_or_failed']}")

    if args.dry_run:
        print("\n[DRY RUN] No files were written.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
