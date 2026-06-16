#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
韭研公社爬虫 - 从 jiuyangongshe.com 抓取内容

网站架构: Nuxt.js SSR，数据在 window.__NUXT__ 中
- 列表页: /study_hot (最新热度), /study_publish (最新发布), /study_action (最新互动)
- 文章详情: /a/{article_id}

数据来源:
- 列表页 NUXT: article_id, title, subtitle, user, stock_list, forward/like/comment_count, create_time
- 详情页 NUXT: 完整 content (HTML)

v3: curl_cffi (impersonate=chrome TLS 指纹) + 持久化登录态 + 异步预处理
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from curl_cffi import requests as curllib

WORKSPACE_ROOT = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.crawlers.anti_crawl import (
    RateLimiter,
    async_random_delay,
    random_request_jitter,
    retry_async_call,
)
from urllib.parse import urljoin
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item
from skills.SupremeFormless.data.crawlers.postgres_text import remove_nul_bytes, sanitize_postgres_text
from skills.SupremeFormless.scripts.ops.crawler_status_checker import update_crawler_status

try:
    from skills.SupremeFormless.scoring.pool.constants import POOL_CANDIDATE, to_table
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from skills.SupremeFormless.scoring.pool.constants import POOL_CANDIDATE, to_table

logger = logging.getLogger(__name__)

CST = timezone(timedelta(hours=8))
CONTENT_HASH_UNIQUE_MARKER = "uq_news_data_source_content_hash_active"

# ─── 持久化登录态 ─────────────────────────────────────────────────
_SESSION_FILE = Path(__file__).resolve().parent / ".jiuyan_session.json"


def _load_saved_session() -> Optional[Dict[str, str]]:
    """Load saved cookies from .jiuyan_session.json."""
    try:
        if _SESSION_FILE.exists():
            with open(_SESSION_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data:
                logger.info("Loaded saved session cookies (%d keys)", len(data))
                return data
    except Exception as exc:
        logger.warning("Failed to load saved session: %s", exc)
    return None


def _save_session(cookies: Dict[str, str]) -> None:
    """Persist session cookies to .jiuyan_session.json."""
    try:
        with open(_SESSION_FILE, "w", encoding="utf-8") as f:
            json.dump(cookies, f, ensure_ascii=False, indent=2)
        logger.info("Saved session cookies to %s (%d keys)", _SESSION_FILE, len(cookies))
    except Exception as exc:
        logger.warning("Failed to save session: %s", exc)
_LIST_PAGE_KEYS = {"study_hot", "study_publish", "study_action", "focus", "announcement", "study_30"}
_ALLOWED_CATEGORY_IDS = {96, 97, 101, 102}
_PRIORITY_TOPICS = ("交易计划", "投资笔记", "市场分析", "今日行情")
_CONTENT_RESTRICTED_MARKERS = (
    "请求存在威胁，已被拦截",
    "登录后可见",
    "请先登录",
    "请登录后查看",
)
_LOGIN_ENDPOINT_CANDIDATES = ("/api/v1/user/login", "/api/login")
_CONTENT_TEXT_LIMIT = 20000
_DETAIL_DELAY_RANGE = (10.0, 22.0)
_LIST_DELAY_RANGE = (4.0, 9.0)
_REQUEST_TIMEOUT = (10, 20)
_COOLDOWN_REQUESTS = 12
_COOLDOWN_RANGE = (90.0, 180.0)
_BACKOFF_DELAYS = (2.0, 4.0, 8.0, 16.0, 30.0)
_DETAIL_MAX_RETRIES = 2
_DETAIL_RETRY_DELAY_RANGE = (5.0, 10.0)
_RETRIABLE_HTTP_STATUS = {429, 500, 502, 503, 504}
_DEFAULT_MAX_CONCURRENCY = 1

# ─── API 403 熔断配置 ──────────────────────────────────────────────
_API_PROBE_ENABLED = os.environ.get(
    "JIUYAN_DETAIL_API_PROBE_ENABLED", "1"
).strip().lower() not in {"0", "false", "no"}
_API_403_CIRCUIT_BREAK_THRESHOLD = int(os.environ.get("JIUYAN_API_403_CB_THRESHOLD", "1"))
_ENV_DETAIL_PAGES_PER_RUN = os.environ.get("JIUYAN_DETAIL_PAGES_PER_RUN")

# ─── SSR 列表页重试配置 ──────────────────────────────────────────
# 高峰期 SSR 列表页（/plan, /study_hot 等）超时率 26%-42%，若不重试则
# 直接丢弃整页数据。指数退避 + jitter，至少 3 次，间隔 3-5s，上限 30s。
_SSR_LIST_RETRY_COUNT = 2
_SSR_LIST_RETRY_BASE = 10.0
_SSR_LIST_RETRY_MAX = 30.0
_SSR_PAGE_PATHS = {"/plan", "/study_hot", "/study_publish", "/study_action", "/study_30"}

_PARSE_NUXT_JS = str(
    Path(__file__).resolve().parent / "parse_nuxt.js"
)

# ─── 股票代码正则 (A 股) ───────────────────────────────────────
_STOCK_CODE_RE = re.compile(
    r"\b(sh|sz|bj)?(\d{6})\b", re.IGNORECASE
)

_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.jiuyangongshe.com/",
}

_USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
]

_API_BASE_URL = "https://app.jiuyangongshe.com/jystock-app"
_API_TOKEN_SECRET = os.environ.get("JIUYAN_API_SECRET", "")
if not _API_TOKEN_SECRET:
    raise RuntimeError("JIUYAN_API_SECRET 环境变量未设置")
_API_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": "https://www.jiuyangongshe.com",
    "Referer": "https://www.jiuyangongshe.com/",
    "X-Requested-With": "XMLHttpRequest",
    "platform": "3",
}


class JiuYanArticleNotFoundError(Exception):
    """Raised when Jiuyan API confirms an article has been deleted/off-shelved."""

    def __init__(self, article_id: str, message: str = "文章不存在"):
        self.article_id = article_id
        self.message = message
        super().__init__(f"article {article_id} not found: {message}")


def _is_api_article_not_found(endpoint: str, payload: Dict[str, Any], body: Dict[str, Any]) -> bool:
    if endpoint != "/api/v1/article/detail":
        return False
    err_code = str(body.get("errCode", ""))
    msg = str(body.get("msg") or "")
    return err_code == "9" and "文章不存在" in msg and bool(payload.get("article_id"))


def _strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html or "")
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    return re.sub(r"\s+", " ", text).strip()


def _find_matching(src: str, start: int, opener: str, closer: str) -> int:
    depth = 0
    quote = ""
    escaped = False
    for i in range(start, len(src)):
        ch = src[i]
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
            continue
        if ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _extract_nuxt_expression(html: str) -> Optional[str]:
    marker = "window.__NUXT__="
    start = html.find(marker)
    if start < 0:
        return None
    end = html.find("</script>", start)
    if end < 0:
        return None
    return html[start + len(marker):end].strip().rstrip(";")


def _split_top_level(src: str) -> List[str]:
    parts = []
    quote = ""
    escaped = False
    depth_paren = depth_brace = depth_bracket = 0
    start = 0
    for i, ch in enumerate(src):
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
            continue
        if ch == "(":
            depth_paren += 1
        elif ch == ")":
            depth_paren -= 1
        elif ch == "{":
            depth_brace += 1
        elif ch == "}":
            depth_brace -= 1
        elif ch == "[":
            depth_bracket += 1
        elif ch == "]":
            depth_bracket -= 1
        elif ch == "," and depth_paren == depth_brace == depth_bracket == 0:
            parts.append(src[start:i].strip())
            start = i + 1
    tail = src[start:].strip()
    if tail:
        parts.append(tail)
    return parts


# _JSParser is a fallback for environments where Node.js is unavailable.
# Primary NUXT parsing now goes through _parse_nuxt_via_node → parse_nuxt.js.
class _JSParser:
    def __init__(self, src: str, env: Optional[Dict[str, Any]] = None):
        self.src = src
        self.env = env or {}
        self.i = 0
        self.n = len(src)

    def parse(self) -> Any:
        self._skip_ws()
        value = self._parse_value()
        self._skip_ws()
        return value

    def _peek(self, offset: int = 0) -> str:
        idx = self.i + offset
        if idx >= self.n:
            return ""
        return self.src[idx]

    def _skip_ws(self) -> None:
        while self.i < self.n:
            ch = self.src[self.i]
            if ch.isspace():
                self.i += 1
                continue
            if self.src.startswith("//", self.i):
                newline = self.src.find("\n", self.i)
                self.i = self.n if newline < 0 else newline + 1
                continue
            if self.src.startswith("/*", self.i):
                end = self.src.find("*/", self.i + 2)
                self.i = self.n if end < 0 else end + 2
                continue
            break

    def _consume(self, token: str) -> bool:
        self._skip_ws()
        if self.src.startswith(token, self.i):
            self.i += len(token)
            return True
        return False

    def _parse_value(self) -> Any:
        self._skip_ws()
        ch = self._peek()
        if ch == "{":
            return self._parse_object()
        if ch == "[":
            return self._parse_array()
        if ch in ('"', "'"):
            return self._parse_string()
        if ch == "(":
            self.i += 1
            value = self._parse_value()
            self._skip_ws()
            if self._peek() == ")":
                self.i += 1
            return value
        if ch == "-" or ch.isdigit():
            return self._parse_number()
        if ch == "." and self._peek(1).isdigit():
            return self._parse_number()
        if self._consume("true"):
            return True
        if self._consume("false"):
            return False
        if self._consume("null"):
            return None
        if self._consume("undefined"):
            return None
        if self._consume("void 0"):
            return None
        if self._consume("!0"):
            return True
        if self._consume("!1"):
            return False
        if self.src.startswith("function", self.i):
            raise ValueError("Unsupported function literal in NUXT payload")
        return self._parse_identifier_ref()

    def _parse_string(self) -> str:
        quote = self.src[self.i]
        self.i += 1
        chars: List[str] = []
        while self.i < self.n:
            ch = self.src[self.i]
            self.i += 1
            if ch == quote:
                break
            if ch != "\\":
                chars.append(ch)
                continue
            if self.i >= self.n:
                break
            esc = self.src[self.i]
            self.i += 1
            if esc == "u" and self.i + 4 <= self.n:
                hex_part = self.src[self.i:self.i + 4]
                if re.fullmatch(r"[0-9a-fA-F]{4}", hex_part):
                    chars.append(chr(int(hex_part, 16)))
                    self.i += 4
                    continue
            if esc == "x" and self.i + 2 <= self.n:
                hex_part = self.src[self.i:self.i + 2]
                if re.fullmatch(r"[0-9a-fA-F]{2}", hex_part):
                    chars.append(chr(int(hex_part, 16)))
                    self.i += 2
                    continue
            chars.append({
                "n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f",
                "\\": "\\", "/": "/", '"': '"', "'": "'",
            }.get(esc, esc))
        return "".join(chars)

    def _parse_number(self) -> Any:
        start = self.i
        if self._peek() == "-":
            self.i += 1
        while self._peek().isdigit():
            self.i += 1
        if self._peek() == ".":
            self.i += 1
            while self._peek().isdigit():
                self.i += 1
        if self._peek() in ("e", "E"):
            self.i += 1
            if self._peek() in ("+", "-"):
                self.i += 1
            while self._peek().isdigit():
                self.i += 1
        raw = self.src[start:self.i]
        return float(raw) if any(c in raw for c in ".eE") else int(raw)

    def _parse_identifier(self) -> str:
        self._skip_ws()
        start = self.i
        while self.i < self.n and re.match(r"[$A-Za-z0-9_]", self.src[self.i]):
            self.i += 1
        return self.src[start:self.i]

    def _parse_identifier_ref(self) -> Any:
        name = self._parse_identifier()
        if not name:
            raise ValueError(f"Unexpected token near: {self.src[self.i:self.i + 40]}")
        if name == "NaN":
            value: Any = None
        elif name == "Infinity":
            value = float("inf")
        else:
            value = self.env.get(name)
        while True:
            self._skip_ws()
            if self._peek() == ".":
                self.i += 1
                prop = self._parse_identifier()
                value = value.get(prop) if isinstance(value, dict) else None
                continue
            if self._peek() == "[":
                self.i += 1
                key = self._parse_value()
                self._skip_ws()
                if self._peek() == "]":
                    self.i += 1
                if isinstance(value, list) and isinstance(key, int) and 0 <= key < len(value):
                    value = value[key]
                elif isinstance(value, dict):
                    value = value.get(key)
                else:
                    value = None
                continue
            break
        return value

    def _parse_array(self) -> List[Any]:
        self.i += 1
        arr = []
        while True:
            self._skip_ws()
            if self._peek() == "]":
                self.i += 1
                return arr
            if self._peek() == ",":
                arr.append(None)
                self.i += 1
                continue
            arr.append(self._parse_value())
            self._skip_ws()
            if self._peek() == ",":
                self.i += 1
                continue
            if self._peek() == "]":
                self.i += 1
                return arr

    def _parse_object_key(self) -> Any:
        self._skip_ws()
        ch = self._peek()
        if ch in ('"', "'"):
            return self._parse_string()
        if ch.isdigit() or ch == "-":
            return self._parse_number()
        return self._parse_identifier()

    def _parse_object(self) -> Dict[str, Any]:
        self.i += 1
        obj: Dict[str, Any] = {}
        while True:
            self._skip_ws()
            if self._peek() == "}":
                self.i += 1
                return obj
            key = self._parse_object_key()
            self._skip_ws()
            if self._peek() == ":":
                self.i += 1
                value = self._parse_value()
            else:
                value = self.env.get(key) if isinstance(key, str) else None
            obj[str(key)] = value
            self._skip_ws()
            if self._peek() == ",":
                self.i += 1
                continue
            if self._peek() == "}":
                self.i += 1
                return obj


def _extract_function_return(body: str) -> Optional[str]:
    quote = ""
    escaped = False
    depth_paren = depth_brace = depth_bracket = 0
    return_start = -1
    i = 0
    while i < len(body):
        ch = body[i]
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            i += 1
            continue
        if ch == "(":
            depth_paren += 1
        elif ch == ")":
            depth_paren -= 1
        elif ch == "{":
            depth_brace += 1
        elif ch == "}":
            depth_brace -= 1
        elif ch == "[":
            depth_bracket += 1
        elif ch == "]":
            depth_bracket -= 1
        elif depth_paren == depth_brace == depth_bracket == 0 and body.startswith("return", i):
            return_start = i + len("return")
            break
        i += 1
    if return_start < 0:
        return None
    i = return_start
    quote = ""
    escaped = False
    depth_paren = depth_brace = depth_bracket = 0
    while i < len(body):
        ch = body[i]
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
        elif ch == "(":
            depth_paren += 1
        elif ch == ")":
            depth_paren -= 1
        elif ch == "{":
            depth_brace += 1
        elif ch == "}":
            depth_brace -= 1
        elif ch == "[":
            depth_bracket += 1
        elif ch == "]":
            depth_bracket -= 1
        elif ch == ";" and depth_paren == depth_brace == depth_bracket == 0:
            return body[return_start:i].strip()
        i += 1
    return body[return_start:].strip()


def _split_js_statements(src: str) -> List[str]:
    parts = []
    start = 0
    quote = ""
    escaped = False
    depth_paren = depth_brace = depth_bracket = 0
    for i, ch in enumerate(src):
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
            continue
        if ch == "(":
            depth_paren += 1
        elif ch == ")":
            depth_paren -= 1
        elif ch == "{":
            depth_brace += 1
        elif ch == "}":
            depth_brace -= 1
        elif ch == "[":
            depth_bracket += 1
        elif ch == "]":
            depth_bracket -= 1
        elif ch == ";" and depth_paren == depth_brace == depth_bracket == 0:
            part = src[start:i].strip()
            if part:
                parts.append(part)
            start = i + 1
    tail = src[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _assign_js_path(env: Dict[str, Any], target: str, value: Any) -> bool:
    parts = [p for p in target.split(".") if p]
    if not parts:
        return False
    root = parts[0]
    if not re.fullmatch(r"[$A-Za-z_][$A-Za-z0-9_]*", root):
        return False
    current = env.get(root)
    if current is None or not isinstance(current, dict):
        current = {}
        env[root] = current
    for prop in parts[1:-1]:
        if not re.fullmatch(r"[$A-Za-z_][$A-Za-z0-9_]*", prop):
            return False
        child = current.get(prop)
        if not isinstance(child, dict):
            child = {}
            current[prop] = child
        current = child
    if len(parts) == 1:
        env[root] = value
    else:
        current[parts[-1]] = value
    return True


def _eval_iife_prelude(body: str, env: Dict[str, Any]) -> None:
    return_pos = body.find("return")
    prelude = body if return_pos < 0 else body[:return_pos]
    for statement in _split_js_statements(prelude):
        if "=" not in statement:
            continue
        left, right = statement.split("=", 1)
        left = left.strip()
        right = right.strip()
        if not re.fullmatch(r"[$A-Za-z_][$A-Za-z0-9_]*(?:\.[$A-Za-z_][$A-Za-z0-9_]*)*", left):
            continue
        try:
            value = _JSParser(right, env=env).parse()
        except Exception:
            continue
        _assign_js_path(env, left, value)


def _jiuyan_api_headers(referer: str = "") -> Dict[str, str]:
    timestamp = str(int(time.time() * 1000))
    token = hashlib.md5(f"{_API_TOKEN_SECRET}{timestamp}".encode("utf-8")).hexdigest()
    headers = random_request_jitter(_API_HEADERS)
    headers["timestamp"] = timestamp
    headers["token"] = token
    if referer:
        headers["Referer"] = referer
    return headers


def _post_jiuyan_api_sync(
    endpoint: str, payload: Dict[str, Any], *, referer: str = "", client: Optional[curllib.Session] = None
) -> Optional[Any]:
    """同步版本的韭研社 API 请求（用于同步函数中调用）"""
    try:
        def _do(c: curllib.Session):
            resp = c.post(
                f"{_API_BASE_URL}{endpoint}",
                headers=_jiuyan_api_headers(referer),
                json=payload,
                timeout=_REQUEST_TIMEOUT,
            )
            return resp.json()

        if client:
            body = _do(client)
        else:
            with curllib.Session(timeout=30, impersonate="chrome") as c:
                body = _do(c)

        if not isinstance(body, dict):
            return None
        if str(body.get("errCode", "0")) not in ("", "0"):
            logger.warning("API fallback returned errCode=%s msg=%s", body.get("errCode"), body.get("msg"))
            if _is_api_article_not_found(endpoint, payload, body):
                raise JiuYanArticleNotFoundError(
                    str(payload["article_id"]),
                    str(body.get("msg") or "文章不存在"),
                )
            return None
        return body.get("data")
    except JiuYanArticleNotFoundError:
        raise
    except Exception as exc:
        logger.warning("API fallback failed %s: %s", endpoint, exc)
        return None


async def _post_jiuyan_api(
    endpoint: str, payload: Dict[str, Any], *, referer: str = "", client: Optional[curllib.AsyncSession] = None
) -> Optional[Any]:
    try:
        async def _do(c: curllib.AsyncSession):
            resp = await retry_async_call(
                lambda: c.post(
                    f"{_API_BASE_URL}{endpoint}",
                    headers=_jiuyan_api_headers(referer),
                    json=payload,
                    timeout=_REQUEST_TIMEOUT,
                ),
                max_retries=3,
                base_delay=2.0,
                max_delay=8.0,
                label=f"jiuyan api {endpoint}",
            )
            return resp.json()

        if client:
            body = await _do(client)
        else:
            async with curllib.AsyncSession(timeout=30, impersonate="chrome") as c:
                body = await _do(c)

        if not isinstance(body, dict):
            return None
        if str(body.get("errCode", "0")) not in ("", "0"):
            logger.warning("API fallback returned errCode=%s msg=%s", body.get("errCode"), body.get("msg"))
            if _is_api_article_not_found(endpoint, payload, body):
                raise JiuYanArticleNotFoundError(
                    str(payload["article_id"]),
                    str(body.get("msg") or "文章不存在"),
                )
            return None
        return body.get("data")
    except JiuYanArticleNotFoundError:
        raise
    except Exception as exc:
        logger.warning("API fallback failed %s: %s", endpoint, exc)
        return None


def _has_mappable_article(data: Any) -> bool:
    for article_list in _find_article_lists(data):
        for raw_item in article_list:
            if isinstance(raw_item, dict) and _map_article_summary(raw_item):
                return True
    return False


def _hydrate_sparse_nuxt_data(data: Any) -> Any:
    if not isinstance(data, dict) or _has_mappable_article(data):
        return data
    route_path = str(data.get("routePath") or "")
    d_raw = data.get("data")
    if isinstance(d_raw, list) and d_raw:
        d0 = d_raw[0]
    elif isinstance(d_raw, dict):
        d0 = d_raw
    else:
        d0 = None
    if not isinstance(d0, dict):
        return data

    if route_path.startswith("/industryChain"):
        api_data = _post_jiuyan_api_sync(
            "/api/v1/industry/list",
            {"keyword": "", "start": 1, "limit": 15},
            referer="https://www.jiuyangongshe.com/industryChain",
        )
        rows = api_data.get("result") if isinstance(api_data, dict) else api_data
        if isinstance(rows, list):
            normalized = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = dict(row)
                if item.get("industry_id") and not item.get("article_id"):
                    item["article_id"] = item.get("industry_id")
                normalized.append(item)
            d0["list"] = normalized
    elif route_path.startswith("/timeline"):
        api_data = _post_jiuyan_api_sync(
            "/api/v1/timeline/list",
            {"start": 1, "limit": 20},
            referer="https://www.jiuyangongshe.com/timeline",
        )
        flattened = []
        if isinstance(api_data, list):
            for group in api_data:
                if not isinstance(group, dict):
                    continue
                for row in group.get("list") or []:
                    if isinstance(row, dict):
                        flattened.append(row)
        if flattened:
            d0["list"] = flattened
    elif route_path and (route_path == "/action" or route_path.startswith("/action/")):
        api_data = _post_jiuyan_api_sync(
            "/api/v1/timeline/list",
            {"start": 1, "limit": 20},
            referer="https://www.jiuyangongshe.com/timeline",
        )
        flattened = []
        if isinstance(api_data, list):
            for group in api_data:
                if not isinstance(group, dict):
                    continue
                for row in group.get("list") or []:
                    if isinstance(row, dict):
                        flattened.append(row)
        if flattened:
            d0["list"] = flattened
    return data


def _parse_nuxt_via_node(html: str) -> Optional[Any]:
    """Use Node.js to eval the window.__NUXT__ expression natively.

    This replaces the 500+ line _JSParser / _eval_iife_prelude / _extract_function_return
    stack with a single subprocess call. Node.js handles IIFEs, unicode escapes, identifier
    resolution, and all other JS semantics correctly.
    """
    expr = _extract_nuxt_expression(html)
    if not expr:
        return None

    fd, tmpfile = tempfile.mkstemp(suffix=".txt", prefix="nuxt_")
    try:
        os.write(fd, expr.encode("utf-8"))
        os.close(fd)

        result = subprocess.run(
            ["node", _PARSE_NUXT_JS, tmpfile],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if result.returncode != 0:
            logger.warning("parse_nuxt.js exited %d: %s", result.returncode, result.stdout[:200])
            return None

        data = json.loads(result.stdout)
        if data.get("ok"):
            return _hydrate_sparse_nuxt_data(data["data"])

        logger.warning("parse_nuxt.js failed: %s", data.get("error", "unknown"))
        return None
    except FileNotFoundError:
        logger.warning("node not found, falling back to _JSParser")
        return None
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as e:
        logger.warning("parse_nuxt.js error: %s", e)
        return None
    finally:
        try:
            os.unlink(tmpfile)
        except OSError:
            pass


def _parse_nuxt_data_from_html(html: str) -> Optional[Any]:
    # Primary path: Node.js eval — correct, fast, and resilient to JS bundle changes.
    result = _parse_nuxt_via_node(html)
    if result is not None:
        return result

    # Fallback: in-process _JSParser when Node.js is unavailable.
    expr = _extract_nuxt_expression(html)
    if not expr:
        return None
    try:
        stripped = expr.strip()
        if stripped.startswith("(function") or stripped.startswith("function"):
            fn_start = stripped.find("function")
            params_open = stripped.find("(", fn_start)
            params_close = _find_matching(stripped, params_open, "(", ")")
            body_open = stripped.find("{", params_close)
            body_close = _find_matching(stripped, body_open, "{", "}")
            if min(params_open, params_close, body_open, body_close) < 0:
                raise ValueError("Malformed __NUXT__ IIFE")
            params = [
                p.strip()
                for p in _split_top_level(stripped[params_open + 1:params_close])
                if p.strip()
            ]
            args_open = stripped.find("(", body_close + 1)
            args_close = _find_matching(stripped, args_open, "(", ")")
            if min(args_open, args_close) < 0:
                raise ValueError("Malformed __NUXT__ args")
            args_src = stripped[args_open + 1:args_close].strip()
            args = _JSParser(f"[{args_src}]").parse() if args_src else []
            env = {name: args[idx] if idx < len(args) else None for idx, name in enumerate(params)}
            body = stripped[body_open + 1:body_close]
            _eval_iife_prelude(body, env)
            return_src = _extract_function_return(body)
            if not return_src:
                return None
            return _hydrate_sparse_nuxt_data(_JSParser(return_src, env=env).parse())
        return _hydrate_sparse_nuxt_data(_JSParser(stripped).parse())
    except Exception as e:
        logger.warning("Parse __NUXT__ failed: %s", e)
        return None


def _normalize_stock_list(raw: Any) -> List[Dict[str, str]]:
    stocks = []
    seen = set()
    if not isinstance(raw, list):
        return stocks
    for item in raw:
        if isinstance(item, dict):
            code = item.get("code") or item.get("ts_code") or item.get("stock_code") or ""
            name = item.get("name") or item.get("stock_name") or ""
        elif isinstance(item, str):
            code = item
            name = ""
        else:
            continue
        code = _normalize_stock_code(str(code))
        if code and code not in seen:
            seen.add(code)
            stocks.append({"name": str(name), "code": code})
    return stocks


def _normalize_category_ids(raw: Any) -> List[int]:
    values = []
    if isinstance(raw, (list, tuple, set)):
        values.extend(raw)
    elif isinstance(raw, dict):
        values.extend(list(raw.keys()))
        values.extend(list(raw.values()))
    elif raw is not None:
        values.append(raw)
    result = []
    seen = set()
    for value in values:
        if isinstance(value, str):
            for part in re.split(r"[,\s]+", value.strip()):
                if part.isdigit():
                    num = int(part)
                    if num not in seen:
                        seen.add(num)
                        result.append(num)
            continue
        if isinstance(value, (int, float)) and int(value) == value:
            num = int(value)
            if num not in seen:
                seen.add(num)
                result.append(num)
    return result


def _candidate_article_dict(item: Any) -> Optional[Dict[str, Any]]:
    queue = [item]
    while queue:
        current = queue.pop(0)
        if isinstance(current, dict):
            if current.get("article_id") and current.get("title"):
                return current
            queue.extend(v for v in current.values() if isinstance(v, (dict, list)))
        elif isinstance(current, list):
            queue.extend(v for v in current if isinstance(v, (dict, list)))
    return None


def _looks_like_article_list(value: Any) -> bool:
    if not isinstance(value, list) or not value:
        return False
    matched = 0
    for item in value:
        if _candidate_article_dict(item):
            matched += 1
            if matched >= 2:
                return True
    return matched > 0


def _extract_create_time(item: Dict[str, Any]) -> str:
    create_time = item.get("create_time") or item.get("date") or ""
    timeline = item.get("timeline")
    if not create_time and isinstance(timeline, dict):
        create_time = timeline.get("create_time") or timeline.get("date") or ""
    action_info = item.get("action_info")
    if not create_time and isinstance(action_info, dict):
        create_time = action_info.get("create_time") or action_info.get("time") or ""
    return str(create_time or "")


def _append_stock(stock_list: List[Dict[str, str]], name: Any = "", code: Any = "") -> None:
    normalized = _normalize_stock_code(str(code or ""))
    if not normalized:
        return
    if any(stock.get("code") == normalized for stock in stock_list):
        return
    stock_list.append({"name": str(name or ""), "code": normalized})


def _collect_article_stocks(item: Dict[str, Any]) -> List[Dict[str, str]]:
    stocks = _normalize_stock_list(item.get("stock_list") or item.get("stockList"))
    _append_stock(stocks, item.get("name") or item.get("stock_name"), item.get("code") or item.get("stock_code"))
    action_info = item.get("action_info")
    if isinstance(action_info, dict):
        _append_stock(
            stocks,
            action_info.get("name") or action_info.get("stock_name"),
            action_info.get("code") or action_info.get("stock_code"),
        )
    return stocks


def _map_action_field_article(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    article = item.get("article")
    if not isinstance(article, dict):
        article = item
    article_id = article.get("article_id")
    title = article.get("title")
    if not article_id or not title:
        return None
    source = dict(item)
    source.update(article)
    return {
        "article_id": str(article_id),
        "title": str(title),
        "create_time": _extract_create_time(source),
        "stock_list": _collect_article_stocks(source),
        "categoryIdSet": [],
    }


def _map_industry_chain_article(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    article_id = item.get("article_id") or item.get("industry_id")
    title = item.get("title")
    if not article_id or not title:
        return None
    stock_list = _normalize_stock_list(item.get("stock_list") or item.get("stockList"))
    # P0: industry/list API returns content directly — capture it instead of
    # trying to fetch via article/detail (which would fail because industry_id ≠ article_id).
    content = item.get("content") or ""
    return {
        "article_id": str(article_id),
        "title": str(title),
        "create_time": _extract_create_time(item),
        "stock_list": stock_list,
        "categoryIdSet": [],
        "content_text": _strip_html(content),
        "content_raw": content,
        "_has_api_content": True,
    }


def _map_timeline_article(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    article_id = item.get("article_id")
    title = item.get("title")
    if not article_id or not title:
        return None
    return {
        "article_id": str(article_id),
        "title": str(title),
        "create_time": _extract_create_time(item),
        "stock_list": _collect_article_stocks(item),
        "categoryIdSet": [],
    }


def _map_plan_article(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    article_id = item.get("article_id")
    title = item.get("title")
    if not article_id or not title:
        return None
    create_time = item.get("create_time") or ""
    stock_code = item.get("stock_code", "")
    stock_name = item.get("stock_name", "")
    stock_list = []
    if stock_code:
        stock_list.append({"name": str(stock_name), "code": str(stock_code)})
    return {
        "article_id": str(article_id),
        "title": str(title),
        "create_time": str(create_time),
        "stock_list": stock_list,
        "categoryIdSet": [],
    }


def _map_article_summary(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    source = dict(item)
    nested = _candidate_article_dict(item)
    if not nested:
        return None
    if nested is not item:
        source.update(nested)
    title = source.get("title")
    article_id = source.get("article_id")
    if not article_id or not title:
        return None
    return {
        "article_id": str(article_id),
        "title": str(title),
        "create_time": _extract_create_time(source),
        "stock_list": _collect_article_stocks(source),
        "categoryIdSet": _normalize_category_ids(
            source.get("categoryIdSet") or source.get("category_id_set")
        ),
    }


def _should_keep_article(article: Dict[str, Any]) -> bool:
    category_ids = set(article.get("categoryIdSet") or [])
    if not category_ids:
        return True
    return bool(category_ids & _ALLOWED_CATEGORY_IDS)


def _find_article_lists(data: Any, page_key: Optional[str] = None) -> List[List[Dict[str, Any]]]:
    found: List[List[Dict[str, Any]]] = []
    seen = set()
    roots: List[Any] = []

    def add_list(candidate: Any) -> None:
        if not _looks_like_article_list(candidate):
            return
        list_id = id(candidate)
        if list_id in seen:
            return
        seen.add(list_id)
        found.append(candidate)

    def locate_roots(node: Any) -> None:
        if isinstance(node, dict):
            if page_key and page_key in node:
                roots.append(node[page_key])
            for value in node.values():
                locate_roots(value)
        elif isinstance(node, list):
            for item in node:
                locate_roots(item)

    def walk_lists(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "list":
                    add_list(value)
                walk_lists(value)
        elif isinstance(node, list):
            add_list(node)
            for item in node:
                walk_lists(item)

    if page_key:
        locate_roots(data)
    search_roots = roots or [data]
    for root in search_roots:
        walk_lists(root)
    return found


def _extract_list_from_nuxt_page(html: str, page_key: Optional[str] = None) -> List[Dict[str, Any]]:
    data = _parse_nuxt_data_from_html(html)
    if data is None:
        return []
    articles = []
    seen_ids = set()

    if page_key == "action":
        d_raw = data.get("data") if isinstance(data, dict) else None
        d0 = None
        if isinstance(d_raw, list) and d_raw:
            d0 = d_raw[0]
        elif isinstance(d_raw, dict):
            d0 = d_raw
        if not isinstance(d0, dict):
            d0 = {}
        for field in d0.get("actionFieldList", []):
            if not isinstance(field, dict):
                continue
            article_list = field.get("list", [])
            if not isinstance(article_list, list):
                continue
            for raw_item in article_list:
                if not isinstance(raw_item, dict):
                    continue
                article = _map_action_field_article(raw_item)
                if not article:
                    continue
                article_id = article["article_id"]
                if article_id in seen_ids:
                    continue
                seen_ids.add(article_id)
                articles.append(article)
        return articles

    if page_key == "industryChain":
        for article_list in _find_article_lists(data, page_key=page_key):
            for raw_item in article_list:
                article = _map_industry_chain_article(raw_item) if isinstance(raw_item, dict) else None
                if not article:
                    continue
                article_id = article["article_id"]
                if article_id in seen_ids:
                    continue
                seen_ids.add(article_id)
                articles.append(article)
        return articles

    if page_key == "timeline":
        for article_list in _find_article_lists(data, page_key=page_key):
            for raw_item in article_list:
                article = _map_timeline_article(raw_item) if isinstance(raw_item, dict) else None
                if not article:
                    continue
                article_id = article["article_id"]
                if article_id in seen_ids:
                    continue
                seen_ids.add(article_id)
                articles.append(article)
        return articles

    if page_key == "plan":
        d_raw = data.get("data") if isinstance(data, dict) else None
        d0 = None
        if isinstance(d_raw, list) and d_raw:
            d0 = d_raw[0]
        elif isinstance(d_raw, dict):
            d0 = d_raw
        if not isinstance(d0, dict):
            d0 = {}
        stock_data = d0.get("stockData", [])
        if isinstance(stock_data, list):
            for raw_item in stock_data:
                if not isinstance(raw_item, dict):
                    continue
                article = _map_plan_article(raw_item)
                if not article:
                    continue
                article_id = article["article_id"]
                if article_id in seen_ids:
                    continue
                seen_ids.add(article_id)
                articles.append(article)
        return articles

    for article_list in _find_article_lists(data, page_key=page_key):
        for raw_item in article_list:
            article = _map_article_summary(raw_item) if isinstance(raw_item, dict) else None
            if not article or not _should_keep_article(article):
                continue
            article_id = article["article_id"]
            if article_id in seen_ids:
                continue
            seen_ids.add(article_id)
            articles.append(article)
    return articles


def _find_best_detail_node(data: Any, article_id: str) -> Optional[Dict[str, Any]]:
    best = None
    best_score = -1

    def walk(node: Any) -> None:
        nonlocal best, best_score
        if isinstance(node, dict):
            score = 0
            if str(node.get("article_id") or "") == article_id:
                score += 4
            if node.get("content"):
                score += 3
            if node.get("title"):
                score += 2
            if node.get("create_time"):
                score += 1
            if node.get("stock_list"):
                score += 1
            if score > best_score:
                best = node
                best_score = score
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    return best if best_score > 0 else None


def _extract_nuxt_data_simple(html: str, article_id: str, url: str) -> Optional[Dict[str, Any]]:
    data = _parse_nuxt_data_from_html(html)
    if data is None:
        return None
    node = _find_best_detail_node(data, article_id)
    if not node:
        return None
    content = node.get("content") or ""
    return {
        "article_id": article_id,
        "url": url,
        "title": node.get("title") or "",
        "create_time": node.get("create_time") or "",
        "stock_list": _normalize_stock_list(node.get("stock_list") or node.get("stockList")),
        "content_raw": content,
        "content_text": _strip_html(content),
    }


def _extract_detail_from_api_data(data: Any, article_id: str, url: str) -> Optional[Dict[str, Any]]:
    if not isinstance(data, dict):
        return None
    detail_id = str(data.get("article_id") or data.get("id") or article_id)
    content = data.get("content") or data.get("content_raw") or data.get("subtitle") or ""
    return {
        "article_id": detail_id,
        "url": url,
        "title": data.get("title") or "",
        "create_time": data.get("create_time") or data.get("publish_time") or "",
        "stock_list": _collect_article_stocks(data),
        "content_raw": content,
        "content_text": _strip_html(content),
    }


def _extract_stock_codes_from_text(text: str) -> List[str]:
    codes = set()
    for m in _STOCK_CODE_RE.finditer(text):
        prefix = m.group(1) or ""
        code = m.group(2)
        if len(code) == 6 and code.isdigit():
            codes.add(f"{prefix.lower()}{code}")
    return list(codes)


def _normalize_stock_code(raw: str) -> str:
    normalized = normalize_ts_code(str(raw or ""))
    return normalized or str(raw or "").strip().upper()


# ─── 轻量 regex 提取（供 crawl4ai CDP 路径使用）─────────────────

def _decode_unicode(s: str) -> str:
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), s)


def _decode_js_string(s: str) -> str:
    try:
        return json.loads(f'"{s}"')
    except Exception:
        return s.replace(r"\"", '"').replace(r"\/", "/").replace(r"\n", "\n").replace(r"\r", "")


def _extract_list_from_html(html: str) -> List[Dict[str, Any]]:
    articles = []
    nuxt_start = html.find("window.__NUXT__=")
    if nuxt_start < 0:
        return articles

    nuxt_end = html.find("</script>", nuxt_start)
    nuxt_block = html[nuxt_start:nuxt_end]
    decoded = _decode_unicode(nuxt_block)

    list_start = decoded.find("list:[")
    if list_start < 0:
        return articles

    depth = 0
    list_content_start = list_start + len("list:[")
    list_content_chars = []
    for ch in decoded[list_content_start:]:
        if ch == "[":
            depth += 1
            list_content_chars.append(ch)
        elif ch == "]":
            depth -= 1
            list_content_chars.append(ch)
            if depth == 0:
                break
        else:
            list_content_chars.append(ch)

    list_str = "".join(list_content_chars)

    objects = []
    depth = 0
    start = -1
    for i, ch in enumerate(list_str):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                objects.append(list_str[start : i + 1])
                start = -1

    for obj_str in objects:
        item: Dict[str, Any] = {}
        id_m = re.search(r'\barticle_id\s*:\s*"([^"]+)"', obj_str)
        if id_m:
            item["article_id"] = id_m.group(1)
        title_m = re.search(r'\btitle\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', obj_str)
        if title_m:
            item["title"] = _decode_js_string(title_m.group(1))
        subtitle_m = re.search(r'\bsubtitle\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', obj_str)
        if subtitle_m:
            item["subtitle"] = _decode_js_string(subtitle_m.group(1))
        create_m = re.search(r'\bcreate_time\s*:\s*"([^"]+)"', obj_str)
        if create_m:
            item["create_time"] = create_m.group(1)
        nick_m = re.search(r"\buser\s*:\s*\{[^}]*?\bnickname\s*:\s*\"([^\"]+)\"", obj_str)
        if nick_m:
            item["nickname"] = nick_m.group(1)
        for field in ["forward_count", "like_count", "comment_count", "step_count", "collect_count"]:
            fm = re.search(rf"\b{field}\s*:\s*(\d+)", obj_str)
            if fm:
                item[field] = int(fm.group(1))
        stocks = []
        for sm in re.finditer(r"\bstock_list\s*:\s*\[([^\]]+)\]", obj_str, re.DOTALL):
            stock_str = sm.group(1)
            for stock_m in re.finditer(r'\bname\s*:\s*"([^"]+)"[^}]*?\bcode\s*:\s*"([^"]+)"', stock_str):
                stocks.append({"name": _decode_js_string(stock_m.group(1)), "code": stock_m.group(2).lower()})
        if stocks:
            item["stock_list"] = stocks
        if item.get("article_id") and item.get("title"):
            articles.append(item)
    return articles


def _extract_detail_from_html(html: str, article_id: str, url: str) -> Optional[Dict[str, Any]]:
    nuxt_start = html.find("window.__NUXT__=")
    if nuxt_start < 0:
        return None
    nuxt_end = html.find("</script>", nuxt_start)
    nuxt_block = html[nuxt_start:nuxt_end]
    decoded = _decode_unicode(nuxt_block)

    data: Dict[str, Any] = {}
    m = re.search(r'\btitle\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', decoded)
    if m:
        data["title"] = _decode_js_string(m.group(1))
    m = re.search(r'\bcreate_time\s*:\s*"([^"]+)"', decoded)
    if m:
        data["create_time"] = m.group(1)
    content_m = re.search(r'\bcontent\s*:\s*"((?:[^"\\]|\\.)*)"', decoded, re.DOTALL)
    if content_m:
        raw_content = content_m.group(1)
        content = _decode_js_string(raw_content)
        data["content_raw"] = content
        text_only = re.sub(r"<[^>]+>", "", content)
        text_only = re.sub(r"&nbsp;", " ", text_only)
        text_only = re.sub(r"&amp;", "&", text_only)
        text_only = re.sub(r"\s+", " ", text_only).strip()
        data["content_text"] = text_only
    stock_list = []
    for sm in re.finditer(r"\bstock_list\s*:\s*\[(.*?)\]", decoded, re.DOTALL):
        stock_str = sm.group(1)
        for item_m in re.finditer(
            r"\{[^}]*?\bname\s*:\s*\"([^\"]+)\"[^}]*?\bcode\s*:\s*\"([^\"]+)\"[^}]*\}",
            stock_str,
        ):
            stock_list.append({"name": _decode_js_string(item_m.group(1)), "code": item_m.group(2).lower()})
    if stock_list:
        data["stock_list"] = stock_list
    nick_m = re.search(r"\buser\s*:\s*\{[^}]*?\bnickname\s*:\s*\"([^\"]+)\"", decoded)
    if nick_m:
        data["nickname"] = nick_m.group(1)
    for field in ["forward_count", "like_count", "comment_count", "collect_count", "step_count"]:
        m = re.search(rf"\b{field}\s*:\s*(\d+|[.\d]+)", decoded)
        if m:
            val = m.group(1)
            data[field] = float(val) if "." in val else int(val)
    if data:
        data["article_id"] = article_id
        data["url"] = url
        return data
    return None


class JiuYanCrawler:
    """韭研公社爬虫 (v3: curl_cffi impersonate=chrome)"""

    def __init__(
        self,
        config_path: Optional[str] = None,
        early_exit_threshold: int = 3,
        use_crawl4ai_fallback: bool = False,
        max_concurrency: int = _DEFAULT_MAX_CONCURRENCY,
    ):
        if config_path is None:
            config_path = os.path.join(os.path.dirname(__file__), "jiuyan_config.json")
        with open(config_path, "r", encoding="utf-8") as f:
            self.config = json.load(f)

        self.base_url = self.config["base_url"]
        raw_timeout = self.config.get("request_timeout", _REQUEST_TIMEOUT)
        self._config_timeout = tuple(raw_timeout) if isinstance(raw_timeout, (list, tuple)) else raw_timeout
        _raw_detail_pages = _ENV_DETAIL_PAGES_PER_RUN
        if _raw_detail_pages:
            try:
                self.detail_pages_per_run = int(_raw_detail_pages)
            except ValueError:
                logger.warning("JIUYAN_DETAIL_PAGES_PER_RUN=%r is not a valid integer; using config default", _raw_detail_pages)
                self.detail_pages_per_run = self.config.get("detail_pages_per_run", 15)
        else:
            self.detail_pages_per_run = self.config.get("detail_pages_per_run", 15)
        # API 403 熔断状态
        self._api_403_count = 0
        self._api_circuit_open = False
        self._use_crawl4ai_fallback = use_crawl4ai_fallback
        self._max_concurrency = max(1, max_concurrency)
        self._request_counter = 0
        self._rate_limiter = RateLimiter(max_calls=24, period_seconds=60.0)

        self.login_config = self.config.get("login") or {}
        self.login_username = os.environ.get("JIUYAN_USERNAME", "")
        self.login_password = os.environ.get("JIUYAN_PASSWORD", "")
        self.login_endpoints = self.login_config.get("endpoints") or list(_LOGIN_ENDPOINT_CANDIDATES)
        self._session_authenticated = False
        self._login_attempted = False
        self._login_last_error = ""
        self._cookies: Dict[str, str] = {}
        self._auth_headers: Dict[str, str] = {}

        self._early_exit_threshold = max(1, early_exit_threshold)
        # SSR list-page retry metrics (P0: track data loss prevention)
        self._ssr_retry_count = 0
        self._ssr_page_attempts: Dict[str, int] = {}
        self._ssr_page_failures: List[str] = []

    @staticmethod
    def _is_access_restricted(status_code: Optional[int] = None, body: str = "") -> bool:
        if status_code == 403:
            return True
        text = body or ""
        return any(marker in text for marker in _CONTENT_RESTRICTED_MARKERS)

    def _rotate_ua(self) -> str:
        return random.choice(_USER_AGENTS)

    async def _throttle(self, delay_range: tuple = _LIST_DELAY_RANGE) -> None:
        lower, upper = delay_range
        await async_random_delay(float(lower), float(upper))

    async def _maybe_cooldown(self) -> None:
        self._request_counter += 1
        if self._request_counter % _COOLDOWN_REQUESTS == 0:
            await asyncio.sleep(random.uniform(*_COOLDOWN_RANGE))

    def _public_page_proxy(self) -> str | None:
        """韭研默认直连，避免免费代理探测导致 BadStatusLine/超时失败。"""
        return None

    async def _async_request(
        self,
        method: str,
        url: str,
        client: Optional[curllib.AsyncSession] = None,
        *,
        is_detail: bool = False,
        skip_delay: bool = False,
        allow_login_fallback: bool = False,
        **kwargs,
    ) -> Optional[str]:
        """Async HTTP request with anti-blocking safeguards.

        Transient 5xx/429 responses are common on detail pages when the site is
        rate-limiting or under load. Retry them here with exponential backoff so
        callers do not multiply retry loops without knowing the HTTP status.
        """
        await self._rate_limiter.async_wait()
        delay_range = _DETAIL_DELAY_RANGE if is_detail else _LIST_DELAY_RANGE
        kwargs = self._normalize_redirect_kwargs(kwargs)
        headers = kwargs.pop("headers", {})
        merged_headers = {
            "User-Agent": self._rotate_ua(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            **dict(_HEADERS),
            **self._auth_headers,
            **headers,
        }
        timeout = self._config_timeout
        max_attempts = len(_BACKOFF_DELAYS) + 1 if is_detail else 1

        async def _do(c: curllib.AsyncSession) -> Optional[str]:
            for attempt in range(max_attempts):
                if not skip_delay or attempt > 0:
                    await self._throttle(delay_range)
                try:
                    resp = await c.request(
                        method, url, headers=merged_headers, timeout=timeout, **kwargs
                    )
                    await self._maybe_cooldown()
                    body = resp.text

                    if allow_login_fallback and self._is_access_restricted(resp.status_code, body):
                        if await self._login(client=c):
                            await self._throttle(delay_range)
                            resp2 = await c.request(
                                method, url, headers=merged_headers, timeout=timeout, **kwargs
                            )
                            body2 = resp2.text
                            if resp2.status_code == 200 or self._is_access_restricted(resp2.status_code, body2):
                                return body2

                    if resp.status_code == 200 or self._is_access_restricted(resp.status_code, body):
                        return body

                    if resp.status_code in _RETRIABLE_HTTP_STATUS and attempt < max_attempts - 1:
                        backoff_delay = _BACKOFF_DELAYS[min(attempt, len(_BACKOFF_DELAYS) - 1)]
                        jitter = random.uniform(0.0, 1.5)
                        logger.info(
                            "Fetch transient failure %s: status=%s attempt=%d/%d; retrying in %.1fs",
                            url, resp.status_code, attempt + 1, max_attempts, backoff_delay + jitter,
                        )
                        await asyncio.sleep(backoff_delay + jitter)
                        continue

                    logger.warning("Fetch failed %s: status=%s", url, resp.status_code)
                    return None
                except Exception as e:
                    if attempt < max_attempts - 1:
                        backoff_delay = _BACKOFF_DELAYS[min(attempt, len(_BACKOFF_DELAYS) - 1)]
                        jitter = random.uniform(0.0, 1.5)
                        logger.info(
                            "Request error %s attempt=%d/%d: %s; retrying in %.1fs",
                            url, attempt + 1, max_attempts, e, backoff_delay + jitter,
                        )
                        await asyncio.sleep(backoff_delay + jitter)
                        continue
                    logger.warning("Request error %s: %s", url, e)
                    return None
            return None

        if client:
            return await _do(client)
        async with curllib.AsyncSession(timeout=30, allow_redirects=True, impersonate="chrome") as c:
            c.cookies.update(self._cookies)
            result = await _do(c)
            self._cookies.update(dict(c.cookies))
            return result

    @staticmethod
    def _normalize_redirect_kwargs(kwargs: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(kwargs)
        if "follow_redirects" in normalized:
            follow_redirects = normalized.pop("follow_redirects")
            normalized.setdefault("allow_redirects", follow_redirects)
        return normalized

    @staticmethod
    def _extract_auth_token_from_login_response(
        body: str, data: Optional[Dict[str, Any]] = None
    ) -> Optional[str]:
        """Extract JWT/localStorage-style auth token from login response if present."""
        token_keys = ("accessToken", "access_token", "authToken", "sessionToken", "jwt", "token")
        stack: List[Any] = [data] if isinstance(data, dict) else []
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                for key, value in current.items():
                    if key in token_keys and isinstance(value, str) and value.strip():
                        return value.strip()
                    if isinstance(value, (dict, list)):
                        stack.append(value)
            elif isinstance(current, list):
                stack.extend(current)

        text = body or ""
        jwt_match = re.search(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", text)
        if jwt_match:
            return jwt_match.group(0)

        storage_match = re.search(
            r"(?:localStorage\.setItem\(|[\"'](?:accessToken|access_token|authToken|token)[\"']\s*[:=])"
            r"\s*[\"']([^\"']{20,})[\"']",
            text,
        )
        if storage_match:
            return storage_match.group(1).strip()
        return None

    async def _login_via_playwright(self) -> bool:
        """Login via CloakBrowser to bypass WAF/Cloudflare protection.

        curl_cffi-based login POST requests to /api/v1/user/login are blocked by WAF
        (403 or Cloudflare challenges). CloakBrowser runs a real browser with
        humanization that passes Cloudflare challenges and allows the user to
        manually perform login in a visible browser window.

        The browser pops up (headless=False), the user manually clicks login,
        fills in credentials, and completes any CAPTCHA. The crawler polls for
        the SESSION cookie and captures it on success.

        Called from _login only after curl_cffi-based attempts have failed.
        """
        if self._session_authenticated:
            return True

        try:
            from cloakbrowser import launch_async
        except ImportError:
            self._login_last_error = "cloakbrowser:not_installed"
            logger.warning("CloakBrowser not installed in venv; cannot perform browser-based login.")
            return False

        logger.info("Starting CloakBrowser-based login to 韭研公社 (manual)")
        try:
            browser = await launch_async(headless=False, humanize=True)
            try:
                context = await browser.new_context()
                page = await context.new_page()

                # 1. Navigate to homepage
                await page.goto(self.base_url, wait_until="load", timeout=30000)

                print("\n" + "=" * 60)
                print("🔐 韭研公社登录 — 请在弹出浏览器窗口中手动操作：")
                print("   1. 点击页面上的「登录注册」按钮")
                print("   2. 输入账号密码并完成登录")
                print("   3. 登录成功后爬虫会自动检测并继续")
                print("=" * 60 + "\n")

                # 2. Poll for login completion (detect SESSION cookie)
                max_wait = 300  # 5 minutes timeout for manual login
                poll_interval = 2  # seconds
                for poll_attempt in range(max_wait // poll_interval):
                    await asyncio.sleep(poll_interval)
                    cookies = await context.cookies()
                    cookie_dict = {c["name"]: c["value"] for c in cookies}
                    session_cookie = cookie_dict.get("SESSION")

                    if session_cookie:
                        # Retain auth-relevant cookies for curl_cffi session
                        self._cookies = {
                            k: v for k, v in cookie_dict.items()
                            if k in ("SESSION", "admin", "time")
                        }
                        self._session_authenticated = True
                        self._login_last_error = ""
                        _save_session(self._cookies)
                        logger.info(
                            "CloakBrowser login succeeded (SESSION=%.8s..., cookies=%d)",
                            session_cookie, len(self._cookies),
                        )
                        return True

                    # Progress indicator every 30s
                    if poll_attempt > 0 and poll_attempt % 15 == 0:
                        elapsed = poll_attempt * poll_interval
                        logger.info(
                            "Waiting for manual login... %ds elapsed (cookies so far: %s)",
                            elapsed, sorted(cookie_dict.keys()),
                        )

                # Timeout
                self._login_last_error = "cloakbrowser:login_timeout"
                logger.warning("CloakBrowser login timed out after %ds", max_wait)
                return False
            finally:
                await browser.close()
        except Exception as exc:
            self._login_last_error = f"cloakbrowser:{exc}"
            logger.warning("CloakBrowser login exception: %s", exc)
            return False

    async def _login(self, client: Optional[curllib.AsyncSession] = None) -> bool:
        if self._session_authenticated:
            return True
        if not self.login_username or not self.login_password:
            self._login_last_error = "missing_credentials"
            return False
        if self._login_attempted and not self._session_authenticated:
            return False
        self._login_attempted = True

        async def _response_json(resp: curllib.Response) -> Optional[Dict[str, Any]]:
            try:
                data = resp.json()
            except ValueError:
                return None
            return data if isinstance(data, dict) else None

        async def _inspect_login_response(c: curllib.AsyncSession, resp: curllib.Response) -> bool:
            body = resp.text or ""
            data = await _response_json(resp)
            token = self._extract_auth_token_from_login_response(body, data)

            location = resp.headers.get("location")
            if not token and location:
                try:
                    redirect_url = urljoin(self.base_url, location)
                    redirect_resp = await c.get(redirect_url, timeout=_REQUEST_TIMEOUT, allow_redirects=True)
                    redirect_data = await _response_json(redirect_resp)
                    token = self._extract_auth_token_from_login_response(redirect_resp.text, redirect_data)
                except Exception as exc:
                    logger.debug("Login redirect token probe failed: %s", exc)

            if token:
                self._auth_headers["Authorization"] = f"Bearer {token}"
                self._session_authenticated = True
                self._cookies = dict(c.cookies)
                self._login_last_error = ""
                _save_session(self._cookies)
                return True

            session_token = c.cookies.get("SESSION") or c.cookies.get("session")
            if session_token:
                self._session_authenticated = True
                self._cookies = dict(c.cookies)
                self._login_last_error = ""
                _save_session(self._cookies)
                return True

            # curl_cffi-based login returns SSR HTML with WAF cookies only;
            # the real SESSION token requires a browser with JavaScript.
            return False

        async def _do(c: curllib.AsyncSession) -> bool:
            # Warm up SSR cookies before attempting login.
            await c.get(self.base_url, allow_redirects=True)

            payload_candidates = [
                {"phone": self.login_username, "password": self.login_password},
                {"username": self.login_username, "password": self.login_password},
            ]
            login_headers = {
                "Origin": self.base_url,
                "Referer": f"{self.base_url}/",
                "X-Requested-With": "XMLHttpRequest",
            }

            for endpoint in self.login_endpoints:
                login_url = endpoint if endpoint.startswith("http") else f"{self.base_url}{endpoint}"
                for payload in payload_candidates:
                    for submit_mode in ("json", "form"):
                        try:
                            request_kwargs: Dict[str, Any] = {
                                "headers": login_headers,
                                "timeout": _REQUEST_TIMEOUT,
                                "allow_redirects": False,
                            }
                            if submit_mode == "json":
                                request_kwargs["json"] = payload
                            else:
                                request_kwargs["data"] = payload

                            resp = await c.post(login_url, **request_kwargs)
                            if await _inspect_login_response(c, resp):
                                return True

                            self._login_last_error = f"{endpoint}:{submit_mode}:{resp.status_code}"
                        except Exception as e:
                            self._login_last_error = f"{endpoint}:{submit_mode}:{e}"
            return False

        if client:
            curl_ok = await _do(client)
        else:
            async with curllib.AsyncSession(timeout=30, allow_redirects=True, impersonate="chrome") as c:
                curl_ok = await _do(c)

        if curl_ok:
            return True

        # ─── curl_cffi login failed → fallback to CloakBrowser ───
        logger.info(
            "curl_cffi login failed (%s), falling back to CloakBrowser (manual login)",
            self._login_last_error,
        )
        pw_ok = await self._login_via_playwright()
        if pw_ok:
            self._login_attempted = True  # already True, but be explicit
            return True

        logger.warning(
            "All login methods failed (curl_cffi: %s, cloakbrowser: %s)",
            "blocked" if not curl_ok else "ok",
            self._login_last_error,
        )
        return False

    async def _ensure_session(self, force: bool = False, client: Optional[curllib.AsyncSession] = None) -> bool:
        if self._session_authenticated and not force:
            return True
        if self._login_attempted and not force and not self._session_authenticated:
            return False
        if force:
            self._login_attempted = False
        return await self._login(client=client)

    async def _fetch(
        self, url: str, allow_login_fallback: bool = True, client: Optional[curllib.AsyncSession] = None
    ) -> Optional[str]:
        return await self._async_request(
            "GET", url, client=client,
            is_detail="/a/" in url,
            allow_login_fallback=allow_login_fallback,
            follow_redirects=True,
        )

    @contextmanager
    def _get_db_conn(self):
        import psycopg

        with psycopg.connect(get_db_url()) as conn:
            yield conn

    @staticmethod
    def _build_msg_id(article_id: str) -> str:
        return f"jiuyan:{article_id}"

    def _msg_id_exists_batch(self, msg_ids: List[str]) -> set[str]:
        if not msg_ids:
            return set()
        with self._get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT msg_id FROM news_data WHERE msg_id = ANY(%s)",
                    (msg_ids,),
                )
                return {row[0] for row in cur.fetchall()}

    def _filter_incremental_articles(self, articles: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], bool]:
        msg_ids = [self._build_msg_id(str(article.get("article_id") or "")) for article in articles if article.get("article_id")]
        existing_ids = self._msg_id_exists_batch(msg_ids)
        if not existing_ids:
            return articles, False

        fresh_articles: List[Dict[str, Any]] = []
        existing_count = 0
        for article in articles:
            article_id = str(article.get("article_id") or "")
            if not article_id:
                continue
            msg_id = self._build_msg_id(article_id)
            if msg_id in existing_ids:
                existing_count += 1
                if existing_count >= self._early_exit_threshold:
                    return fresh_articles, True
                continue
            existing_count = 0
            fresh_articles.append(article)
        return fresh_articles, False

    @staticmethod
    def _compute_title_hash(title: str) -> str:
        return hashlib.sha256((title or "").strip().encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _normalize_pub_date(raw_value: Any) -> str:
        if not raw_value:
            return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")
        raw = str(raw_value).strip()
        for candidate in (raw, raw.replace("Z", "+00:00")):
            try:
                dt = datetime.fromisoformat(candidate)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=CST)
                return dt.astimezone(CST).strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
        return raw

    @staticmethod
    def _is_cross_source_dup(cur, title_hash: str, pub_date: Any, current_msg_id: Optional[str] = None) -> bool:
        cur.execute(
            """
            SELECT 1
              FROM news_data
             WHERE title_hash = %s
               AND DATE(COALESCE(pub_date, created_at)) = DATE(%s::timestamp)
               AND (%s::text IS NULL OR msg_id <> %s::text)
             LIMIT 1
            """,
            (title_hash, pub_date, current_msg_id, current_msg_id),
        )
        return cur.fetchone() is not None

    def _save_news(self, article: Dict[str, Any]) -> bool:
        msg_id = self._build_msg_id(article["article_id"])
        title = article.get("title", "")
        content = article.get("content_text", "")[:_CONTENT_TEXT_LIMIT]
        pub_date = self._normalize_pub_date(article.get("create_time"))
        title_hash = self._compute_title_hash(title)
        article_url = f"{self.base_url}/a/{article['article_id']}"

        stocks: List[Dict[str, str]] = []
        for s in article.get("stock_list", []):
            code = _normalize_stock_code(s.get("code", ""))
            if code:
                stocks.append({"ts_code": code, "stock_name": s.get("name", "")})

        extra_codes = _extract_stock_codes_from_text(
            article.get("content_text", "") + " " + title
        )
        for code in extra_codes:
            normalized = _normalize_stock_code(code)
            if normalized:
                existing = next((st for st in stocks if st["ts_code"] == normalized), None)
                if not existing:
                    stocks.append({"ts_code": normalized, "stock_name": ""})

        seen = set()
        unique_stocks = []
        for s in stocks:
            if s["ts_code"] not in seen:
                seen.add(s["ts_code"])
                unique_stocks.append(s)
        stock_codes = [stock["ts_code"] for stock in unique_stocks]
        stock_names = [stock.get("stock_name", "") for stock in unique_stocks]

        try:
            with self._get_db_conn() as conn:
                return self._save_news_with_conn(conn, article)
        except Exception as e:
            code = stock_codes[0] if stock_codes else msg_id
            logger.warning("Save news failed msg_id=%s code=%s: %s", msg_id, code, e)
            return False

    def _save_news_with_conn(self, conn, article: Dict[str, Any]) -> bool:
        msg_id = self._build_msg_id(article["article_id"])
        title = remove_nul_bytes(article.get("title", ""))
        raw_content = remove_nul_bytes(article.get("content_text", ""))
        content = raw_content[:_CONTENT_TEXT_LIMIT]
        pub_date = self._normalize_pub_date(article.get("create_time"))
        title_hash = self._compute_title_hash(title)
        article_url = remove_nul_bytes(f"{self.base_url}/a/{article['article_id']}")

        stocks: List[Dict[str, str]] = []
        for s in article.get("stock_list", []):
            code = _normalize_stock_code(s.get("code", ""))
            if code:
                stocks.append({"ts_code": code, "stock_name": remove_nul_bytes(s.get("name", ""))})

        extra_codes = _extract_stock_codes_from_text(raw_content + " " + title)
        for code in extra_codes:
            normalized = _normalize_stock_code(code)
            if normalized:
                existing = next((st for st in stocks if st["ts_code"] == normalized), None)
                if not existing:
                    stocks.append({"ts_code": normalized, "stock_name": ""})

        seen = set()
        unique_stocks = []
        for s in stocks:
            if s["ts_code"] not in seen:
                seen.add(s["ts_code"])
                unique_stocks.append(s)
        stock_codes = [stock["ts_code"] for stock in unique_stocks]
        stock_names = [stock.get("stock_name", "") for stock in unique_stocks]
        item = NewsItem(
            msg_id=msg_id,
            title=title,
            content=content,
            pub_date=pub_date,
            source="韭研公社",
            category="韭研公社",
            url=article_url,
            stock_codes=stock_codes,
            title_hash=title_hash,
            extra={"stock_names": stock_names},
        )
        # P0-3: preprocess runs in thread pool, failure is non-fatal
        try:
            preprocess_news_item(item, source_name="jiuyan")
        except Exception as preprocess_exc:
            logger.warning("preprocess_news_item failed for %s: %s (continuing without preprocess)", msg_id, preprocess_exc)
        stock_codes = sanitize_postgres_text(item.stock_codes or stock_codes)
        stock_names = sanitize_postgres_text(stock_names)
        item.extra = sanitize_postgres_text(item.extra or {})

        from psycopg.types.json import Jsonb

        with conn.cursor() as cur:
            content_hash = hashlib.md5(f"{title}|{content}".encode("utf-8")).hexdigest()
            if self._is_cross_source_dup(cur, title_hash, pub_date, current_msg_id=msg_id):
                return False
            cur.execute("SAVEPOINT jiuyan_news_insert")
            try:
                cur.execute(
                    """
                    INSERT INTO news_data (
                        msg_id, source, title, content, pub_date, url, title_hash,
                        content_hash, stock_codes, stock_names, created_at, extended_fields
                    )
                    VALUES (%s, %s, %s::text, %s::text, %s, %s, %s, %s, %s::text[], %s::text[], %s, %s)
                    ON CONFLICT (msg_id) DO UPDATE SET
                        title = EXCLUDED.title,
                        content = EXCLUDED.content,
                        pub_date = EXCLUDED.pub_date,
                        url = EXCLUDED.url,
                        title_hash = EXCLUDED.title_hash,
                        content_hash = EXCLUDED.content_hash,
                        stock_codes = EXCLUDED.stock_codes,
                        stock_names = EXCLUDED.stock_names,
                        extended_fields = EXCLUDED.extended_fields,
                        updated_at = NOW()
                    """,
                    (
                        msg_id, "韭研公社", title, content,
                        pub_date, article_url, title_hash, content_hash,
                        stock_codes, stock_names, datetime.now(CST), Jsonb(item.extra),
                    ),
                )
            except Exception as exc:
                cur.execute("ROLLBACK TO SAVEPOINT jiuyan_news_insert")
                cur.execute("RELEASE SAVEPOINT jiuyan_news_insert")
                if CONTENT_HASH_UNIQUE_MARKER in str(exc):
                    logger.info("Skip duplicate jiuyan content_hash msg_id=%s", msg_id)
                    return False
                raise
            else:
                cur.execute("RELEASE SAVEPOINT jiuyan_news_insert")
        return True

    def _save_stocks_to_pool(self, stocks: List[Dict], reason: str, conn=None) -> int:
        if not stocks:
            return 0
        if conn is not None:
            return self._save_stocks_to_pool_with_conn(conn, stocks, reason)
        try:
            with self._get_db_conn() as own_conn:
                return self._save_stocks_to_pool_with_conn(own_conn, stocks, reason)
        except Exception as e:
            logger.warning("Save stocks failed: %s", e)
            return 0

    def _save_stocks_to_pool_with_conn(self, conn, stocks: List[Dict], reason: str) -> int:
        saved = 0
        with conn.cursor() as cur:
            for stock in stocks:
                ts_code = _normalize_stock_code(stock.get("ts_code") or stock.get("code") or "")
                if not ts_code:
                    continue
                stock_name = stock.get("stock_name") or stock.get("name") or ts_code
                try:
                    cur.execute(
                        """
                        INSERT INTO pool_candidate (ts_code, name, source, reason, active, created_at)
                        VALUES (%s, %s, '韭研公社', %s, true, %s)
                        ON CONFLICT (ts_code, active) DO NOTHING
                    """,
                        (
                            ts_code, stock_name,
                            f"{reason}: {stock.get('title', '')[:50]}",
                            datetime.now(CST),
                        ),
                    )
                    if cur.rowcount == 1:
                        saved += 1
                except Exception as e:
                    logger.warning("Save stock failed code=%s: %s", ts_code, e)
        return saved

    def _probe_login(self) -> Dict[str, Any]:
        endpoint = self.login_endpoints[0] if self.login_endpoints else _LOGIN_ENDPOINT_CANDIDATES[0]
        url = endpoint if endpoint.startswith("http") else f"{self.base_url}{endpoint}"
        credentials_configured = bool(self.login_username and self.login_password)
        return {
            "mode": "best_effort",
            "url": url,
            "required": False,
            "credentials_configured": credentials_configured,
            "username_configured": bool(self.login_username),
            "password_configured": bool(self.login_password),
            "authenticated": self._session_authenticated,
            "last_error": self._login_last_error if credentials_configured else "not_configured_public_mode",
        }

    async def _post_api(
        self, endpoint: str, payload: Dict[str, Any], *,
        referer: str = "", client: Optional[curllib.AsyncSession] = None
    ) -> Optional[Any]:
        await self._rate_limiter.async_wait()
        delay_range = _LIST_DELAY_RANGE  # 列表页统一用短延迟；详情页已走 SSR
        await async_random_delay(float(delay_range[0]), float(delay_range[1]))
        await self._maybe_cooldown()
        return await _post_jiuyan_api(endpoint, payload, referer=referer, client=client)

    async def _probe_api_detail(self, client: Optional[curllib.AsyncSession] = None) -> bool:
        """轻量 API 探针：发一次 article/detail 看是否 403。
        返回 True 表示 API 正常可用，False 表示 403 应熔断。
        """
        try:
            probe_id = "probe_0"
            url = f"{self.base_url}/a/{probe_id}"
            await self._rate_limiter.async_wait()
            headers = _jiuyan_api_headers(referer=url)
            async def _do(c: curllib.AsyncSession) -> bool:
                resp = await c.post(
                    f"{_API_BASE_URL}/api/v1/article/detail",
                    headers=headers,
                    json={"article_id": probe_id},
                    timeout=_REQUEST_TIMEOUT,
                )
                if resp.status_code == 403:
                    return False
                return True
            if client:
                return await _do(client)
            async with curllib.AsyncSession(timeout=15, impersonate="chrome") as c:
                return await _do(c)
        except Exception as exc:
            logger.warning("API_403_熔断 probe error: %s", exc)
            return False

    async def _crawl_article_detail_api(
        self, article_id: str, client: Optional[curllib.AsyncSession] = None
    ) -> Optional[Dict[str, Any]]:
        """API 详情获取。如果熔断已打开，直接跳过。"""
        if self._api_circuit_open:
            logger.debug("Detail page %s API skipped (circuit open)", article_id)
            return None
        url = f"{self.base_url}/a/{article_id}"
        data = await self._post_api(
            "/api/v1/article/detail",
            {"article_id": article_id},
            referer=url,
            client=client,
        )
        if data is None:
            # 检查是否为 403 熔断场景：data 为 None 可能是 403
            self._api_403_count += 1
            if self._api_403_count >= _API_403_CIRCUIT_BREAK_THRESHOLD:
                self._api_circuit_open = True
                logger.warning(
                    "API_403_熔断 circuit OPEN after %d consecutive API failures, switching to SSR-only",
                    self._api_403_count,
                )
        else:
            self._api_403_count = 0  # 成功则重置计数
        detail = _extract_detail_from_api_data(data, article_id, url)
        if detail:
            logger.debug("Detail page %s API fallback succeeded", article_id)
        return detail

    async def _crawl_industry_api(self, client: Optional[curllib.AsyncSession] = None) -> List[Dict[str, Any]]:
        data = await self._post_api(
            "/api/v1/industry/list",
            {"keyword": "", "start": 1, "limit": 15},
            referer=f"{self.base_url}/industryChain",
            client=client,
        )
        rows = data.get("result") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            return []
        articles = []
        seen_ids = set()
        for raw_item in rows:
            article = _map_industry_chain_article(raw_item) if isinstance(raw_item, dict) else None
            if not article or article["article_id"] in seen_ids:
                continue
            seen_ids.add(article["article_id"])
            articles.append(article)
        return articles

    async def _crawl_timeline_api(self, client: Optional[curllib.AsyncSession] = None) -> List[Dict[str, Any]]:
        data = await self._post_api(
            "/api/v1/timeline/list",
            {"start": 1, "limit": 20},
            referer=f"{self.base_url}/timeline",
            client=client,
        )
        groups = data if isinstance(data, list) else []
        articles = []
        seen_ids = set()
        for group in groups:
            if not isinstance(group, dict):
                continue
            for raw_item in group.get("list") or []:
                article = _map_timeline_article(raw_item) if isinstance(raw_item, dict) else None
                if not article or article["article_id"] in seen_ids:
                    continue
                seen_ids.add(article["article_id"])
                articles.append(article)
        return articles

    async def crawl_list_page(
        self, path: str, client: Optional[curllib.AsyncSession] = None
    ) -> List[Dict[str, Any]]:
        page_key = path.lstrip("/")
        if page_key == "industryChain":
            articles = await self._crawl_industry_api(client=client)
            if articles:
                logger.debug("List page %s API: found %d articles", path, len(articles))
                return articles
        if page_key == "timeline":
            articles = await self._crawl_timeline_api(client=client)
            if articles:
                logger.debug("List page %s API: found %d articles", path, len(articles))
                return articles

        fetch_path = "/action/all" if page_key == "action" else path
        url = f"{self.base_url}{fetch_path}"

        # ─── P0: SSR 列表页重试 ────────────────────────────────────
        # /plan, /study_hot, /study_publish, /study_action, /study_30
        # 高峰期超时直接丢弃导致 26%-42% 数据损失。指数退避重试，至少 3 次。
        is_ssr_page = path in _SSR_PAGE_PATHS
        max_attempts = _SSR_LIST_RETRY_COUNT if is_ssr_page else 1
        final_attempt = 0
        html: Optional[str] = None
        for attempt in range(max_attempts):
            html = await self._fetch(url, client=client)
            if html:
                final_attempt = attempt + 1
                if is_ssr_page:
                    self._ssr_page_attempts[path] = attempt + 1
                    if attempt > 0:
                        self._ssr_retry_count += 1
                break
            if is_ssr_page and attempt < max_attempts - 1:
                delay = min(_SSR_LIST_RETRY_MAX, _SSR_LIST_RETRY_BASE * (2 ** attempt))
                jitter = random.uniform(0.0, delay * 0.3)
                logger.warning(
                    "SSR list page %s fetch failed attempt %d/%d; retrying in %.1fs",
                    path, attempt + 1, max_attempts, delay + jitter,
                )
                await asyncio.sleep(delay + jitter)

        if not html:
            if is_ssr_page:
                self._ssr_page_failures.append(path)
                self._ssr_page_attempts[path] = max_attempts
                logger.error(
                    "SSR list page %s FAILED after %d attempts; "
                    "page data LOST — check site availability",
                    path, max_attempts,
                )
            return []
        articles = _extract_list_from_nuxt_page(html, page_key=page_key)
        logger.debug("List page %s: found %d articles", path, len(articles))
        return articles

    async def crawl_article_detail(
        self, article_id: str, client: Optional[curllib.AsyncSession] = None
    ) -> Optional[Dict[str, Any]]:
        # ─── API 探针 + 熔断 ────────────────────────────────────────
        # 先检查 API 是否可用（探针），如果 403 则本批次全部走 SSR
        if _API_PROBE_ENABLED and not self._api_circuit_open and self._api_403_count == 0:
            api_ok = await self._probe_api_detail(client=client)
            if not api_ok:
                self._api_circuit_open = True
                self._api_403_count = _API_403_CIRCUIT_BREAK_THRESHOLD
                logger.warning("API_403_熔断 probe detected 403, circuit OPEN for this batch")

        # API 优先（熔断关闭时）；已删除文章会立即抛出 JiuYanArticleNotFoundError
        if not self._api_circuit_open:
            try:
                api_detail = await self._crawl_article_detail_api(article_id, client=client)
                if api_detail:
                    return api_detail
            except JiuYanArticleNotFoundError:
                raise

        # SSR 回退：GET /a/{article_id}
        url = f"{self.base_url}/a/{article_id}"
        html = await self._fetch(url, client=client)
        if html:
            detail = _extract_nuxt_data_simple(html, article_id, url)
            if detail and detail.get("content_text"):
                logger.info("ssr_parse_ok article_id=%s content_len=%d", article_id, len(detail["content_text"]))
                return detail
            if detail and not detail.get("content_text"):
                logger.info("ssr_parse_empty article_id=%s (NUXT parsed but no content)", article_id)

        # h5 回退路径：部分文章会 302 到 m/h5 页面
        h5_url = f"{self.base_url}/m/a/{article_id}"
        h5_html = await self._fetch(h5_url, client=client)
        if h5_html:
            h5_detail = _extract_detail_from_html(h5_html, article_id, h5_url)
            if h5_detail and h5_detail.get("content_text"):
                logger.info("h5_parse_ok article_id=%s content_len=%d", article_id, len(h5_detail["content_text"]))
                return h5_detail
            logger.info("h5_shape_mismatch article_id=%s (h5 page fetched but content extraction failed)", article_id)

        return None

    async def _run_async(self) -> Dict[str, Any]:
        phase_start = time.time()
        print("🌿 韭研公社爬虫启动")
        logger.info("[STAGE] crawl_start jiuyan_crawler v3")
        all_articles = []
        saved_news = 0
        saved_stocks = 0

        # ─── P0-2: 加载持久化登录态 ──────────────────────────────
        saved_cookies = _load_saved_session()
        if saved_cookies and not self._cookies:
            self._cookies = saved_cookies
            logger.info("Loaded persisted session cookies (%d keys), will probe validity", len(saved_cookies))

        login_probe = self._probe_login()
        if login_probe["credentials_configured"]:
            print(f"  🔐 登录探测: {login_probe}")
        else:
            print("  ℹ️ 未配置韭研公社凭证 (JIUYAN_USERNAME / JIUYAN_PASSWORD)，按公开内容模式抓取")
            logger.warning(
                "JIUYAN_USERNAME / JIUYAN_PASSWORD 未在 .env 中配置或为空。"
                "公开模式下可抓取首页列表页和产业链 (industry/list) 内容，但受限访问内容（如付费文章全文、"
                "个人计划页 /plan、互动页 /action 详情等）可能无法获取完整内容。"
                "如需完整抓取，请在 .env 中填入韭研公社付费账号凭据。"
            )

        async with curllib.AsyncSession(
            timeout=30,
            allow_redirects=True,
            impersonate="chrome",
        ) as client:
            client.cookies.update(self._cookies)

            # ─── P0-2: 探测保存的 cookie 是否有效 ────────────────────
            if saved_cookies and not self._session_authenticated:
                try:
                    probe_resp = await client.get(
                        self.base_url,
                        headers={"User-Agent": self._rotate_ua(), **_HEADERS},
                        timeout=10,
                        allow_redirects=True,
                    )
                    if probe_resp.status_code == 200 and not self._is_access_restricted(probe_resp.status_code, probe_resp.text):
                        self._session_authenticated = True
                        logger.info("Persisted session cookies valid (probe 200), skipping login")
                        print("  ✅ 已保存的登录态有效，跳过登录")
                    else:
                        logger.info("Persisted session cookies stale (probe status=%s), will re-login if needed", probe_resp.status_code)
                        self._cookies = {}
                        client.cookies.clear()
                        print("  ⚠️ 已保存的登录态已失效，将按需重新登录")
                except Exception as exc:
                    logger.info("Persisted session probe failed: %s", exc)
                    self._cookies = {}
                    client.cookies.clear()

            list_phase_start = time.time()
            logger.info("[STAGE] list_pages_begin count=%d", len(self.config.get("list_pages", [])))
            for page_cfg in self.config.get("list_pages", []):
                path = page_cfg["path"]
                name = page_cfg["name"]
                print(f"  📋 抓取列表页: {name} ({path})")
                articles = await self.crawl_list_page(path, client=client)
                print(f"      获取 {len(articles)} 条文章")
                all_articles.extend(articles)
            list_phase_elapsed = round(time.time() - list_phase_start, 1)
            logger.info("[STAGE] list_pages_done total_articles=%d elapsed=%.1fs", len(all_articles), list_phase_elapsed)
            print(f"  ⏱️ 列表页阶段耗时: {list_phase_elapsed}s")

            if not all_articles:
                print("  ⚠️ 未获取到任何文章")
                return {
                    "status": "empty",
                    "items_crawled": 0,
                    "saved": 0,
                    "stocks_saved": 0,
                    "articles_processed": 0,
                    "articles_found": 0,
                    "total": 0,
                    "login_probe": login_probe,
                }

            # Deduplicate by article_id
            seen_ids = set()
            unique_articles = []
            for a in all_articles:
                if a["article_id"] not in seen_ids:
                    seen_ids.add(a["article_id"])
                    unique_articles.append(a)

            unique_articles.sort(
                key=lambda article: article.get("create_time", ""),
                reverse=True,
            )

            fresh_articles, early_exit = self._filter_incremental_articles(unique_articles)
            print(f"  📊 去重后共 {len(unique_articles)} 篇文章，新增候选 {len(fresh_articles)} 篇")
            if early_exit:
                print(f"  ⏹️ 连续 {self._early_exit_threshold} 条已存在，提前结束详情抓取")

            articles_to_detail = fresh_articles[:self.detail_pages_per_run]
            # P0: Separate articles that already have API content (e.g. industry/list)
            # from those that still need detail-page fetching.
            articles_need_detail = []
            articles_with_content = []
            for a in articles_to_detail:
                if a.pop("_has_api_content", False):
                    articles_with_content.append(a)
                else:
                    articles_need_detail.append(a)
            detail_phase_start = time.time()
            logger.info("[STAGE] detail_fetch_begin need_detail=%d has_content=%d concurrency=%d",
                        len(articles_need_detail), len(articles_with_content), self._max_concurrency)
            print(f"  🔍 并发抓取详情页 ({len(articles_need_detail)} 篇需抓取, {len(articles_with_content)} 篇已有内容, concurrency={self._max_concurrency})")

            # Concurrent detail page fetching
            sem = asyncio.Semaphore(self._max_concurrency)
            saved_news_lock = asyncio.Lock()

            async def _detail_fetch(aid: str, idx: int, total: int) -> Optional[Dict[str, Any]]:
                async with sem:
                    if idx % 5 == 0:
                        print(f"      [{idx + 1}/{total}] 进度")
                    for attempt in range(_DETAIL_MAX_RETRIES + 1):
                        try:
                            detail = await self.crawl_article_detail(aid, client=client)
                        except JiuYanArticleNotFoundError as exc:
                            logger.info(
                                "Detail fetch skipped for %s: API fallback returned %s",
                                exc.article_id,
                                exc.message,
                            )
                            return None
                        except Exception as exc:
                            detail = None
                            logger.warning(
                                "Detail fetch error for %s attempt %d/%d: %s",
                                aid, attempt + 1, _DETAIL_MAX_RETRIES + 1, exc,
                            )
                        if detail:
                            return detail
                        if attempt < _DETAIL_MAX_RETRIES:
                            retry_delay = random.uniform(*_DETAIL_RETRY_DELAY_RANGE)
                            logger.info(
                                "Detail fetch failed for %s attempt %d/%d; retrying in %.1fs",
                                aid, attempt + 1, _DETAIL_MAX_RETRIES + 1, retry_delay,
                            )
                            await asyncio.sleep(retry_delay)
                    logger.warning(
                        "Detail fetch skipped for %s after %d attempts",
                        aid, _DETAIL_MAX_RETRIES + 1,
                    )
                    return None

            all_articles_to_save = articles_need_detail + articles_with_content

            # P0-3: 先批量入库原始内容，预处理不阻塞抓取
            # 每条入库操作在线程中执行（含预处理），失败不影响后续条目
            async def _save_one(article: Dict[str, Any], detail: Optional[Dict[str, Any]]) -> tuple[bool, int]:
                """Save one article with preprocessing in thread. Returns (saved_news, saved_stocks)."""
                if detail:
                    article.update(detail)
                article["content_text"] = detail.get("content_text", "") if detail else article.get("content_text", "")
                article["stock_list"] = (detail.get("stock_list", []) if detail else []) or article.get("stock_list", [])

                news_saved = 0
                stocks_saved = 0
                try:
                    saved = await asyncio.to_thread(self._save_news, article)
                    if saved:
                        news_saved = 1
                except Exception as e:
                    code = article.get("article_id", "")
                    logger.warning("Save news failed article_id=%s: %s", code, e)

                stocks = article.get("stock_list", [])
                if stocks:
                    reason = article.get("title", "")[:50]
                    try:
                        n = await asyncio.to_thread(self._save_stocks_to_pool, stocks, reason)
                        stocks_saved = n
                    except Exception as e:
                        logger.warning("Save stocks failed: %s", e)

                return (bool(news_saved), stocks_saved)

            # 并发入库，最多 3 个并发（预处理本身也受限）
            save_sem = asyncio.Semaphore(3)
            async def _save_with_sem(article: Dict[str, Any], detail: Optional[Dict[str, Any]]) -> tuple[bool, int]:
                async with save_sem:
                    return await _save_one(article, detail)

            async def _fetch_and_save(article: Dict[str, Any], idx: int) -> tuple[bool, int]:
                try:
                    detail = await _detail_fetch(article["article_id"], idx, len(articles_need_detail))
                except Exception as exc:
                    logger.warning("Detail fetch failed for %s: %s", article["article_id"], exc)
                    detail = None
                return await _save_with_sem(article, detail)

            async def _save_existing_content(article: Dict[str, Any]) -> tuple[bool, int]:
                return await _save_with_sem(article, article)

            save_results = await asyncio.gather(
                *[
                    _fetch_and_save(article, i)
                    for i, article in enumerate(articles_need_detail)
                ],
                *[
                    _save_existing_content(article)
                    for article in articles_with_content
                ],
                return_exceptions=True,
            )
            detail_save_elapsed = round(time.time() - detail_phase_start, 1)
            logger.info("[STAGE] detail_and_save_done elapsed=%.1fs", detail_save_elapsed)
            print(f"  ⏱️ 详情+入库阶段耗时: {detail_save_elapsed}s")
            for result in save_results:
                if isinstance(result, Exception):
                    logger.warning("Save task failed: %s", result)
                elif isinstance(result, tuple):
                    if result[0]:
                        saved_news += 1
                    saved_stocks += result[1]

        articles_processed = len(all_articles_to_save)
        articles_found = len(unique_articles)
        saved_vs_found = f"{saved_news}/{articles_found}" if articles_found > 0 else "0/0"
        saved_vs_found_ratio = round(saved_news / articles_found, 2) if articles_found > 0 else 0.0

        # SSR 列表页重试摘要
        ssr_retry_summary = ""
        if self._ssr_retry_count:
            ssr_retry_summary = f", SSR重试={self._ssr_retry_count}次"
            print(f"  🔄 SSR 列表页总重试: {self._ssr_retry_count} 次")
        if self._ssr_page_failures:
            ssr_retry_summary += f", SSR完全失败={len(self._ssr_page_failures)}页"
            print(f"  ❌ SSR 列表页完全失败: {self._ssr_page_failures}")

        total_elapsed = round(time.time() - phase_start, 1)
        logger.info("[STAGE] crawl_finish total_elapsed=%.1fs saved_news=%d saved_stocks=%d", total_elapsed, saved_news, saved_stocks)
        print(f"\n  ✅ 完成: 存入 {saved_news} 条新闻, {saved_stocks} 只股票 (效率 {saved_vs_found} = {saved_vs_found_ratio}{ssr_retry_summary})")
        print(f"  ⏱️ 总耗时: {total_elapsed}s")
        if self._api_circuit_open:
            print(f"  🔒 API_403_熔断: 已触发 (API 失败 {self._api_403_count} 次, 本批次走 SSR)")
            logger.info("API_403_熔断 summary: api_failures=%d circuit_open=%s", self._api_403_count, self._api_circuit_open)
        return {
            "status": "success",
            "items_crawled": saved_news,
            "saved": saved_news,
            "stocks_saved": saved_stocks,
            "articles_processed": articles_processed,
            "articles_found": articles_found,
            "total": articles_found,
            "saved_vs_found": saved_vs_found,
            "saved_vs_found_ratio": saved_vs_found_ratio,
            "ssr_retry_count": self._ssr_retry_count,
            "ssr_page_failures": self._ssr_page_failures,
            "ssr_page_attempts": self._ssr_page_attempts,
            "api_403_count": self._api_403_count,
            "api_circuit_open": self._api_circuit_open,
            "login_probe": login_probe,
        }

    def run(self) -> Dict[str, Any]:
        """同步入口（保持接口不变）。"""
        return asyncio.run(self._run_async())


# Backward-compatible alias for older scripts/tests that imported the HTTP crawler name.
JiuyanHTTPCrawler = JiuYanCrawler


def _status_record_from_result(result: Dict[str, Any]) -> tuple[str, int, str | None, str]:
    status = str(result.get("status") or "unknown")
    items = int(result.get("items_crawled") or result.get("saved") or 0)
    articles_found = int(result.get("articles_found") or result.get("total") or 0)
    ssr_failures = result.get("ssr_page_failures") or []
    api_circuit_open = bool(result.get("api_circuit_open"))
    note = (
        f"found={articles_found} processed={result.get('articles_processed', 0)} "
        f"saved={items} ssr_failures={len(ssr_failures)} api_403={result.get('api_403_count', 0)}"
    )
    if status == "success":
        if items > 0:
            return ("degraded" if ssr_failures or api_circuit_open else "success", items, None, note)
        if articles_found > 0:
            return ("degraded" if ssr_failures or api_circuit_open else "success_no_new", 0, None, note)
        if ssr_failures or api_circuit_open:
            return "error", 0, "韭研公社列表/API 均未拿到有效数据", note
        return "empty", 0, None, note
    return "error", items, str(result.get("error") or "韭研公社抓取失败"), note


def _update_crawler_status_from_result(result: Dict[str, Any]) -> None:
    status, items, error, note = _status_record_from_result(result)
    update_crawler_status(
        "jiuyan_community",
        status,
        items_crawled=items,
        error=error,
        note=note,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    crawler = JiuYanCrawler()
    result = crawler.run()
    _update_crawler_status_from_result(result)
    print(f"\n结果: {result}")
