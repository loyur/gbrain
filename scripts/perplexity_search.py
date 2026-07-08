#!/usr/bin/env python3
"""Search Perplexity Pro via the web SSE endpoint using exported cookies.

Usage:
    python3 scripts/perplexity_search.py "搜索内容" [--model auto|pro|reasoning] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from curl_cffi import requests


ENDPOINT = "https://www.perplexity.ai/rest/sse/perplexity_ask"
COOKIE_PATH = Path("~/.hermes/perplexity_cookies.json").expanduser()
MODEL_CHOICES = ("auto", "pro", "reasoning")

# Proxy configuration — auto-detect from environment or ClashX default
_PROXY_CANDIDATES = [
    os.environ.get("https_proxy"),
    os.environ.get("HTTPS_PROXY"),
    os.environ.get("http_proxy"),
    os.environ.get("HTTP_PROXY"),
    "http://127.0.0.1:7890",  # ClashX Meta default
]


def detect_proxy() -> dict[str, str] | None:
    """Detect a working proxy from environment or common local defaults."""
    for candidate in _PROXY_CANDIDATES:
        if not candidate:
            continue
        proxy = candidate.rstrip("/")
        if proxy.startswith(("http://", "socks5://", "socks5h://", "https://")):
            return {"http": proxy, "https": proxy}
    return None


class PerplexitySearchError(RuntimeError):
    """Raised when the Perplexity request or response cannot be used."""


def eprint(message: str) -> None:
    print(message, file=sys.stderr)


def load_cookie_header(cookie_path: Path = COOKIE_PATH) -> str:
    """Load Chrome-exported cookies and format them as an HTTP Cookie header."""
    if not cookie_path.exists():
        raise PerplexitySearchError(
            f"Cookie 文件不存在：{cookie_path}\n"
            "请先运行 python3 scripts/perplexity_refresh_cookies.py 刷新 cookies。"
        )

    try:
        raw = json.loads(cookie_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PerplexitySearchError(f"Cookie 文件不是有效 JSON：{cookie_path}: {exc}") from exc
    except OSError as exc:
        raise PerplexitySearchError(f"无法读取 Cookie 文件：{cookie_path}: {exc}") from exc

    if not isinstance(raw, list):
        raise PerplexitySearchError("Cookie 文件格式错误：顶层应为 cookie 对象数组。")

    pairs: list[str] = []
    has_session_token = False
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        value = str(item.get("value", ""))
        domain = str(item.get("domain", ""))
        if not name or value == "":
            continue
        if domain and "perplexity.ai" not in domain:
            continue
        if name == "__Secure-next-auth.session-token":
            has_session_token = True
        pairs.append(f"{name}={value}")

    if not pairs:
        raise PerplexitySearchError(
            "Cookie 文件中没有可用于 perplexity.ai 的 cookie。"
        )
    if not has_session_token:
        raise PerplexitySearchError(
            "Cookie 文件缺少 __Secure-next-auth.session-token；"
            "请运行 python3 scripts/perplexity_refresh_cookies.py 刷新已登录 Perplexity Pro 的 Chrome cookies。"
        )
    return "; ".join(pairs)


def build_payload(query: str, model: str) -> dict[str, Any]:
    return {
        "version": "2.1",
        "source": "default",
        "model": model,
        "query_str": query,
        "messages": [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": query},
        ],
    }


def extract_data_lines(event: str) -> str | None:
    """Return concatenated SSE data lines for one event, ignoring other fields."""
    data_lines: list[str] = []
    for line in event.splitlines():
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if not data_lines:
        return None
    return "\n".join(data_lines)


def iter_sse_json(text: str) -> list[dict[str, Any]]:
    """Parse a complete SSE response into JSON payloads.

    Perplexity events are separated by blank lines. Normalize CRLF first and
    parse only the `data:` fields; `text` fields inside the JSON are search
    steps/keywords and must not be treated as the final answer.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    payloads: list[dict[str, Any]] = []
    for event in normalized.split("\n\n"):
        event = event.strip()
        if not event:
            continue
        data = extract_data_lines(event)
        if not data or data == "[DONE]":
            continue
        try:
            payload = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            payloads.append(payload)
    return payloads


def chunks_to_text(chunks: Any) -> str:
    if not isinstance(chunks, list):
        return ""
    parts: list[str] = []
    for chunk in chunks:
        if isinstance(chunk, str):
            parts.append(chunk)
        elif isinstance(chunk, dict):
            text = chunk.get("text") or chunk.get("content") or chunk.get("markdown")
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts)


def extract_answer(payload: dict[str, Any]) -> str:
    blocks = payload.get("blocks")
    if not isinstance(blocks, list):
        return ""

    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("intended_usage") != "ask_text_0_markdown":
            continue
        markdown_block = block.get("markdown_block")
        if isinstance(markdown_block, dict):
            answer = chunks_to_text(markdown_block.get("chunks"))
            if answer:
                return answer
            markdown = markdown_block.get("markdown") or markdown_block.get("text")
            if isinstance(markdown, str):
                return markdown
    return ""


def normalize_sources(sources: Any) -> list[dict[str, Any]]:
    if not isinstance(sources, list):
        return []

    normalized: list[dict[str, Any]] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        metadata = source.get("metadata") if isinstance(source.get("metadata"), dict) else {}
        url = source.get("url") or metadata.get("url")
        title = source.get("title") or metadata.get("title") or metadata.get("name")
        snippet = source.get("snippet") or source.get("text") or metadata.get("snippet")
        item: dict[str, Any] = {}
        if title:
            item["title"] = title
        if url:
            item["url"] = url
        if snippet:
            item["snippet"] = snippet
        if metadata:
            item["metadata"] = metadata
        if item:
            normalized.append(item)
    return normalized


def normalize_related_queries(related_queries: Any) -> list[str]:
    if not isinstance(related_queries, list):
        return []

    queries: list[str] = []
    for item in related_queries:
        if isinstance(item, str):
            queries.append(item)
        elif isinstance(item, dict):
            query = item.get("query") or item.get("text") or item.get("question")
            if isinstance(query, str):
                queries.append(query)
    return queries


def parse_response(text: str) -> dict[str, Any]:
    payloads = iter_sse_json(text)
    if not payloads:
        raise PerplexitySearchError("未能解析 Perplexity SSE 响应。")

    answer = ""
    sources: list[dict[str, Any]] = []
    related_queries: list[str] = []

    for payload in payloads:
        candidate_answer = extract_answer(payload)
        if candidate_answer:
            answer = candidate_answer
        if "sources" in payload:
            candidate_sources = normalize_sources(payload.get("sources"))
            if candidate_sources:
                sources = candidate_sources
        if "related_queries" in payload:
            candidate_related = normalize_related_queries(payload.get("related_queries"))
            if candidate_related:
                related_queries = candidate_related

    if not answer:
        raise PerplexitySearchError(
            "Perplexity 响应中没有找到 ask_text_0_markdown 回答块；"
            "Cookie 可能失效，或响应结构已变更。"
        )

    return {
        "answer": answer,
        "sources": sources,
        "related_queries": related_queries,
    }


def request_perplexity(query: str, model: str, timeout: int = 120) -> dict[str, Any]:
    cookie_header = load_cookie_header()
    headers = {
        "Accept": "text/event-stream, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
        "Content-Type": "application/json",
        "Cookie": cookie_header,
        "Origin": "https://www.perplexity.ai",
        "Referer": "https://www.perplexity.ai/",
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
    }

    proxy = detect_proxy()
    try:
        response = requests.post(
            ENDPOINT,
            headers=headers,
            json=build_payload(query, model),
            timeout=timeout,
            impersonate="chrome124",
            proxies=proxy,
        )
    except Exception as exc:  # curl_cffi raises several transport exception types.
        raise PerplexitySearchError(f"请求 Perplexity 失败：{exc}") from exc

    if response.status_code in {401, 403}:
        raise PerplexitySearchError(
            f"Perplexity 返回 {response.status_code}：Cookie 已过期/失效，"
            "请运行 python3 scripts/perplexity_refresh_cookies.py 刷新已登录 Pro 账号的 cookies。"
        )
    if response.status_code >= 400:
        body_preview = response.text[:500].replace("\n", " ")
        raise PerplexitySearchError(
            f"Perplexity 返回 HTTP {response.status_code}：{body_preview}"
        )

    content_type = response.headers.get("content-type", "")
    if "text/html" in content_type.lower() and "login" in response.text.lower():
        raise PerplexitySearchError(
            "Perplexity 返回登录页面：Cookie 已过期/失效，请运行 python3 scripts/perplexity_refresh_cookies.py 刷新 cookies。"
        )

    return parse_response(response.text)


def render_markdown(result: dict[str, Any]) -> str:
    lines = [result["answer"].rstrip(), ""]
    sources = result.get("sources") or []
    if sources:
        lines.append("## Sources")
        for index, source in enumerate(sources, start=1):
            title = source.get("title") or source.get("url") or f"Source {index}"
            url = source.get("url")
            snippet = source.get("snippet")
            if url:
                lines.append(f"{index}. [{title}]({url})")
            else:
                lines.append(f"{index}. {title}")
            if snippet:
                lines.append(f"   - {snippet}")
    return "\n".join(lines).rstrip() + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="使用 Perplexity Pro Cookie 调用 Perplexity 搜索并输出回答。"
    )
    parser.add_argument("query", help="搜索内容")
    parser.add_argument(
        "--model",
        choices=MODEL_CHOICES,
        default=os.environ.get("PERPLEXITY_MODEL", "pro"),
        help="Perplexity 模型：auto=concise/turbo，pro=copilot/pplx_pro，reasoning=copilot/pllx_reasoning（默认：pro）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="输出结构化 JSON：answer, sources, related_queries",
    )
    args = parser.parse_args(argv)
    if args.model not in MODEL_CHOICES:
        parser.error("--model 必须是 auto、pro 或 reasoning")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    try:
        result = request_perplexity(args.query, args.model)
    except PerplexitySearchError as exc:
        eprint(f"错误：{exc}")
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(result), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
