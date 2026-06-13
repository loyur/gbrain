#!/usr/bin/env python3
"""统一发帖到虎贲中郎将（基业长青+金斧头+短评&信息+韭研公社）."""

from __future__ import annotations

import argparse
import html
import json
import logging
import os
import random
import re
import hashlib
import secrets
import shutil
import sys
import time
import uuid as uuid_mod
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlencode
from urllib.request import Request, urlopen

from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.crawlers.llm_preprocess import clean_text_for_forwarding


WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
SKILL_ROOT = WORKSPACE_ROOT / "skills/SupremeFormless"
DEFAULT_STATE_PATH = WORKSPACE_ROOT / "state/supremeformless/zsxq_multi_to_huben_forward.json"

SOURCE_GROUP_IDS = ["15285211418852", "28851184124151", "48418411254128"]  # 基业长青 + 金斧头 + 短评&信息
SOURCE_GROUP_NAMES = {"15285211418852": "基业长青", "28851184124151": "金斧头", "48418411254128": "短评&信息"}
ZSXQ_SOURCE_GROUP_NAMES = ["基业长青", "金斧头", "短评&信息"]
TARGET_GROUP_ID = "48884148284128"
TARGET_GROUP_NAME = "虎贲中郎将"
ZSXQ_COOKIE_PATH = Path.home() / ".config" / "zsxq_cookies.json"

logger = logging.getLogger("zsjx_forward")


class BrowserFallbackUnavailable(RuntimeError):
    """浏览器发帖前置条件不满足（未登录/无权限/环境不可用），不应重试."""
    pass


class BrowserFallbackError(RuntimeError):
    """浏览器发帖尝试后未确认成功（编辑器异常/发布失败/限流），可重试下一帖."""
    pass


class BrowserSession:
    """可复用的浏览器发帖会话 — 一个 run 内复用同一个 browser context，减少启动开销.

    Usage::

        with BrowserSession(target_group_id=..., timeout=180) as session:
            for rec in records:
                result = session.post(text=...)
    """

    def __init__(
        self,
        *,
        target_group_id: str,
        timeout: int = 180,
        cdp_url: str | None = None,
        profile_dir: Path | None = None,
        headless: bool = True,
    ):
        self._target_group_id = target_group_id
        self._timeout = timeout
        self._cdp_url = cdp_url or os.environ.get("FORWARD_BROWSER_CDP_URL", "http://127.0.0.1:9223")
        self._profile_dir = profile_dir or _resolve_browser_profile_dir()
        self._headless = headless
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._owns_context: bool = False
        self._connected_cdp: bool = False
        self._post_count: int = 0

    # -- context manager ---------------------------------------------------

    def __enter__(self) -> "BrowserSession":
        self._start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self._stop()

    # -- lifecycle ---------------------------------------------------------

    def _start(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            raise BrowserFallbackUnavailable("Playwright is not available for browser posting") from exc

        token = _load_zsxq_access_token()
        membership_ok, membership_reason = _browser_token_group_access(
            token=token,
            target_group_id=self._target_group_id,
        )
        if not membership_ok:
            raise BrowserFallbackUnavailable(
                f"browser token not authorized for target group: {membership_reason}"
            )

        self._playwright = sync_playwright().start()
        try:
            try:
                self._browser = self._playwright.chromium.connect_over_cdp(self._cdp_url)
                self._connected_cdp = True
                if self._browser.contexts:
                    self._context = self._browser.contexts[0]
                else:
                    self._context = self._browser.new_context()
            except Exception:
                if not _ensure_browser_profile_dir(self._profile_dir):
                    raise BrowserFallbackUnavailable(
                        f"browser profile unavailable: {self._profile_dir}"
                    )
                self._context = self._playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self._profile_dir),
                    headless=self._headless,
                    channel="chrome",
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                )
                self._owns_context = True

            if not _apply_zsxq_browser_cookie(self._context):
                raise BrowserFallbackUnavailable("browser token injection failed")

            logger.info(
                "浏览器会话已启动 profile=%s cdp=%s token=%s",
                self._profile_dir,
                self._connected_cdp,
                _token_hint(token),
            )
        except BrowserFallbackUnavailable:
            self._stop()
            raise
        except Exception as exc:
            self._stop()
            raise BrowserFallbackUnavailable(str(exc)) from exc

    def _stop(self) -> None:
        try:
            if self._context and self._owns_context:
                self._context.close()
        except Exception:
            pass
        try:
            if self._browser and not self._connected_cdp:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._playwright:
                self._playwright.stop()
        except Exception:
            pass
        self._context = None
        self._browser = None
        self._playwright = None

    # -- posting -----------------------------------------------------------

    def post(self, text: str) -> dict[str, Any]:
        """发布一条帖子到虎贲中郎将，复用当前浏览器会话.

        Returns ``{"topic_id": "<id>", "backend": "browser"}``.
        """
        if not text.strip():
            raise BrowserFallbackError("browser post received empty text")

        timeout_ms = max(1, self._timeout) * 1000
        group_url = f"https://wx.zsxq.com/group/{self._target_group_id}"

        page = None
        owns_page = True
        last_lookup_at: float = 0.0

        try:
            page = self._context.new_page()
            page.goto(group_url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 15_000))
            except Exception:
                logger.warning(
                    "浏览器页面 networkidle 等待超时，继续检查页面状态 url=%s",
                    _redact_sensitive(page.url),
                )
            _wait_for_browser_group_ready(page, timeout_ms=timeout_ms)

            body_text = page.inner_text("body", timeout=min(timeout_ms, 10_000)) or ""
            selector_counts = _browser_selector_counts(page)

            if "登录知识星球" in body_text and "加入星球" not in body_text:
                raise BrowserFallbackUnavailable("browser profile is not logged in to ZSXQ")

            token = _load_zsxq_access_token()
            membership_ok, _ = _browser_token_group_access(
                token=token, target_group_id=self._target_group_id,
            )
            if _is_browser_join_paywall(body_text, selector_counts, membership_ok=membership_ok):
                debug_artifacts = _save_browser_debug_artifacts(
                    page,
                    reason="join_paywall_instead_of_writable_group",
                    target_group_id=self._target_group_id,
                )
                raise BrowserFallbackUnavailable(
                    "browser page shows join/paywall instead of writable group "
                    f"({_browser_debug_summary(debug_artifacts)})"
                )

            if not _open_browser_post_editor(page, timeout_ms=timeout_ms):
                debug_artifacts = _save_browser_debug_artifacts(
                    page, reason="post_editor_not_found",
                    target_group_id=self._target_group_id,
                )
                raise BrowserFallbackError(
                    "browser post editor was not found "
                    f"({_browser_debug_summary(debug_artifacts)})"
                )

            if not _fill_browser_post_editor(page, text, timeout_ms=timeout_ms):
                raise BrowserFallbackError("browser post editor could not be filled")

            publish_started_at = time.time()
            clicked_publish = False
            publish_payload: dict[str, Any] | None = None

            try:
                with page.expect_response(
                    lambda r: r.request.method.upper() == "POST" and "/topics" in r.url,
                    timeout=min(timeout_ms, 15_000),
                ) as response_info:
                    clicked_publish = _click_browser_publish(page, timeout_ms=timeout_ms)
                    if not clicked_publish:
                        raise BrowserFallbackError("browser publish button was not found")
                try:
                    payload = response_info.value.json()
                    if isinstance(payload, dict):
                        publish_payload = payload
                except Exception as exc:
                    logger.warning("浏览器发帖响应 JSON 解析失败: %s", _redact_sensitive(exc))
            except Exception:
                if not clicked_publish:
                    raise BrowserFallbackError("browser publish button was not found")

            if clicked_publish:
                try:
                    post_click_body = page.inner_text("body", timeout=1000) or ""
                    post_click_rate_limited = any(
                        marker in post_click_body
                        for marker in ("操作太频繁", "请求太频繁", "Too Many", "429")
                    )
                    logger.info(
                        "浏览器发帖点击后诊断 url=%s body_prefix=%s rate_limited=%s",
                        _redact_sensitive(page.url),
                        _redact_sensitive(post_click_body[:300]),
                        post_click_rate_limited,
                    )
                except Exception as exc:
                    logger.warning("浏览器发帖点击后诊断读取页面失败: %s", _redact_sensitive(exc))

            if publish_payload:
                topic_id = _extract_topic_id(publish_payload)
                logger.info(
                    "浏览器发帖 POST 响应诊断 payload=%s extracted_topic_id=%s",
                    _diagnostic_json(publish_payload),
                    topic_id or "",
                )
                if topic_id:
                    self._post_count += 1
                    return {"topic_id": topic_id, "backend": "browser"}
                if publish_payload.get("success") is False:
                    raise BrowserFallbackError(
                        _redact_sensitive(publish_payload.get("error") or publish_payload)
                    )

            # Fallback: poll page URL and re-check latest topics
            deadline = time.monotonic() + max(5, self._timeout)
            last_error = ""
            while time.monotonic() < deadline:
                try:
                    if re.search(r"/topic/[A-Za-z0-9_-]+", page.url):
                        topic_id = page.url.rstrip("/").rsplit("/", 1)[-1]
                        self._post_count += 1
                        return {"topic_id": topic_id, "backend": "browser"}
                    now = time.monotonic()
                    if now - last_lookup_at >= 3:
                        last_lookup_at = now
                        lookup_diagnostics: dict[str, Any] = {}
                        topic_id = _lookup_latest_huben_topic_id(
                            text,
                            target_group_id=self._target_group_id,
                            timeout=10,
                            created_after_ts=publish_started_at - 20,
                            diagnostics=lookup_diagnostics,
                        )
                        logger.info(
                            "浏览器发帖回查诊断 topic_count=%s topics=%s",
                            lookup_diagnostics.get("topic_count", 0),
                            json.dumps(
                                lookup_diagnostics.get("topics", []),
                                ensure_ascii=False, sort_keys=True,
                            ),
                        )
                        if topic_id:
                            self._post_count += 1
                            return {"topic_id": topic_id, "backend": "browser"}
                    visible_text = page.inner_text("body", timeout=1000) or ""
                    if any(marker in visible_text for marker in ("操作太频繁", "请求太频繁", "Too Many", "429")):
                        raise BrowserFallbackError("browser page reported rate limit")
                except BrowserFallbackError:
                    raise
                except Exception:
                    pass
                time.sleep(0.5)

            raise BrowserFallbackError(last_error or "browser publish did not confirm a topic_id")

        finally:
            try:
                if page is not None and owns_page:
                    page.close()
            except Exception:
                pass

    @property
    def post_count(self) -> int:
        return self._post_count

HUBEN_RATE_STATE_PATH = WORKSPACE_ROOT / "state/supremeformless/huben_forward_rate_state.json"

BROWSER_MIN_INTERVAL_SECONDS = 5


class HubenRateLimiter:
    """Global persistent rate limiter for browser posting to Huben.

    Maintains a state file for:
    - Minimum 5-second interval between posts
    - Daily post counter reset
    """

    def __init__(self, state_path: Path | None = None):
        self._state_path = state_path or HUBEN_RATE_STATE_PATH
        self._state = self._load_state()

    # -- persistence --------------------------------------------------------

    def _load_state(self) -> dict:
        defaults = self._default_state()
        try:
            if self._state_path.exists():
                raw = json.loads(self._state_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    logger.warning("Rate state is not a dict, resetting")
                    return defaults
                # Merge with defaults for any missing keys
                for key, default_val in defaults.items():
                    if key not in raw:
                        raw[key] = default_val
                # Type normalization
                if raw.get("last_success_at") is not None:
                    try:
                        raw["last_success_at"] = float(raw["last_success_at"])
                    except (ValueError, TypeError):
                        raw["last_success_at"] = None
                if not isinstance(raw.get("total_posts_today"), int):
                    raw["total_posts_today"] = 0
                return raw
        except Exception as exc:
            logger.warning("Failed to load rate state, resetting: %s", exc)
        return defaults

    def _default_state(self) -> dict:
        today = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
        return {
            "last_success_at": None,
            "total_posts_today": 0,
            "total_posts_date": today,
        }

    def _save(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._state_path.with_suffix(self._state_path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(self._state, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            tmp.replace(self._state_path)
        except Exception as exc:
            logger.warning("Failed to save rate state: %s", exc)

    def _now_ts(self) -> float:
        return time.time()

    def _today_str(self) -> str:
        return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")

    # -- public API ---------------------------------------------------------

    def can_post(self, source: str = "unknown") -> tuple[bool, str | None]:
        """Check if a post is allowed from the given source.

        Returns (allowed, reason_if_blocked).
        """
        now = self._now_ts()

        # Daily reset
        today = self._today_str()
        if self._state.get("total_posts_date") != today:
            self._state["total_posts_today"] = 0
            self._state["total_posts_date"] = today
            self._save()

        # Browser interval check (5s)
        last = self._state.get("last_success_at")
        if last is not None:
            last_ts = last if isinstance(last, (int, float)) else float(last)
            elapsed = now - last_ts
            if elapsed < BROWSER_MIN_INTERVAL_SECONDS:
                wait = int(BROWSER_MIN_INTERVAL_SECONDS - elapsed)
                return False, f"browser_interval: {wait}s remaining"
        return True, None

    def record_post(self, source: str = "unknown") -> None:
        """Record a successful post."""
        now = self._now_ts()
        self._state["last_success_at"] = now
        today = self._today_str()
        if self._state.get("total_posts_date") != today:
            self._state["total_posts_today"] = 0
            self._state["total_posts_date"] = today
        self._state["total_posts_today"] += 1
        self._save()
        logger.info(
            "Rate limiter: recorded post source=%s total_today=%d",
            source, self._state["total_posts_today"],
        )

    def state_summary(self) -> dict:
        """Return a readable summary for logging."""
        return {
            "total_posts_today": self._state.get("total_posts_today", 0),
            "last_success_at": self._state.get("last_success_at"),
        }

# Global singleton — created once per process
_rate_limiter: HubenRateLimiter | None = None


def get_rate_limiter() -> HubenRateLimiter:
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = HubenRateLimiter()
    return _rate_limiter


def reset_rate_limiter() -> HubenRateLimiter:
    """Reset the global rate limiter: clear persisted state to defaults, then create fresh instance."""
    global _rate_limiter
    rl = HubenRateLimiter()
    rl._state = rl._default_state()
    rl._save()
    _rate_limiter = rl
    return _rate_limiter




@dataclass(frozen=True)
class ForwardTopic:
    topic_id: str
    content: str
    title: str
    topic_type: str
    create_time: str
    owner_name: str
    image_urls: tuple[str, ...]
    has_files: bool
    has_audio: bool


@dataclass(frozen=True)
class JiuyanPost:
    msg_id: str
    title: str
    content: str
    url: str
    pub_date: str


@dataclass(frozen=True)
class ZsxqForwardRecord:
    """A news_data row selected for ZSXQ-to-Huben forwarding."""
    db_id: int
    msg_id: str
    group_name: str
    title: str
    content: str
    images: str          # JSON string (may be empty)
    stock_codes: str     # JSON string
    stock_names: str     # JSON string
    extended_fields: str # JSON string
    pub_date: str


def _load_local_env() -> None:
    env_path = SKILL_ROOT / ".env"
    if not env_path.exists():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key:
                os.environ.setdefault(key, value.strip().strip('"').strip("'"))
    except Exception as exc:
        logger.warning("load local env failed path=%s error=%s", env_path, exc)


_load_local_env()

_BROWSER_GROUP_ACCESS_CACHE: dict[str, tuple[bool, str | None]] = {}
_DEFAULT_FORWARD_BROWSER_PROFILE = (
    WORKSPACE_ROOT / "state" / "supremeformless" / "browser_profiles" / "zsxq_forward"
)
_BROWSER_EDITOR_SELECTORS = [
    ".post-topic-head",
    "textarea",
    ".ql-editor",
    "[contenteditable='true']",
    "[placeholder*='说点什么']",
    "text=点击发表主题",
    "text=说点什么",
    "text=发表主题",
    "text=写主题",
    "button:has-text('写')",
    "[role='button']:has-text('发表')",
    "[role='button']:has-text('发布')",
    "[class*='post']:has-text('发表')",
    "[class*='topic']:has-text('发表')",
]
_BROWSER_WRITABLE_SELECTORS = [
    ".post-topic-head",
    "textarea",
    ".ql-editor",
    "[contenteditable='true']",
    "[placeholder*='说点什么']",
    "text=点击发表主题",
    "text=说点什么",
    "text=发表主题",
    "text=写主题",
    "button:has-text('写')",
    "[role='button']:has-text('发表')",
    "[role='button']:has-text('发布')",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _redact_api_key(value: str) -> str:
    if len(value) <= 10:
        return "***"
    return f"{value[:6]}...{value[-4:]}"


def _redact_sensitive(value: Any) -> str:
    text = str(value)
    text = re.sub(r"([?&]token=)[^&\s]+", r"\1***", text, flags=re.IGNORECASE)
    text = re.sub(r"(zsxq_access_token=)[^;&\s]+", r"\1***", text, flags=re.IGNORECASE)
    return re.sub(
        r"([?&]api_key=)([^&\s]+)",
        lambda match: f"{match.group(1)}{_redact_api_key(match.group(2))}",
        text,
        flags=re.IGNORECASE,
    )


def _sanitize_sensitive_json(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[Any, Any] = {}
        for key, item in value.items():
            key_text = str(key).lower()
            if key_text in {"access_token", "zsxq_access_token", "token", "api_key", "key", "cookie", "authorization"}:
                sanitized[key] = "***"
            elif any(marker in key_text for marker in ("secret", "password")):
                sanitized[key] = "***"
            else:
                sanitized[key] = _sanitize_sensitive_json(item)
        return sanitized
    if isinstance(value, list):
        return [_sanitize_sensitive_json(item) for item in value]
    if isinstance(value, str):
        return _redact_sensitive(value)
    return value


def _diagnostic_json(value: Any) -> str:
    try:
        return json.dumps(_sanitize_sensitive_json(value), ensure_ascii=False, sort_keys=True)
    except Exception:
        return _redact_sensitive(value)


def _token_hint(token: str) -> str:
    token = (token or "").strip()
    if not token:
        return "empty"
    if len(token) <= 10:
        return "***"
    return f"{token[:4]}...{token[-4:]}"


def _resolve_browser_profile_dir() -> Path:
    configured = os.environ.get("FORWARD_BROWSER_PROFILE", "").strip()
    if configured:
        return Path(configured).expanduser()
    return _DEFAULT_FORWARD_BROWSER_PROFILE


def _ensure_browser_profile_dir(profile_dir: Path) -> bool:
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
        return True
    except Exception as exc:
        logger.warning("浏览器 profile 目录创建失败 path=%s error=%s", profile_dir, _redact_sensitive(exc))
        return False


def _browser_group_access_cache_key(token: str, target_group_id: str) -> str:
    token_sha1 = hashlib.sha1((token or "").encode("utf-8")).hexdigest()[:12]
    return f"{target_group_id}:{token_sha1}"


def _browser_token_group_access(
    *,
    token: str,
    target_group_id: str,
) -> tuple[bool, str | None]:
    cache_key = _browser_group_access_cache_key(token, target_group_id)
    if cache_key in _BROWSER_GROUP_ACCESS_CACHE:
        return _BROWSER_GROUP_ACCESS_CACHE[cache_key]

    if not token:
        result: tuple[bool, str | None] = (False, "zsxq_access_token missing")
        _BROWSER_GROUP_ACCESS_CACHE[cache_key] = result
        return result

    request = Request(
        f"https://api.zsxq.com/v2/groups/{target_group_id}/topics?count=1&scope=all",
        headers={
            "Cookie": f"zsxq_access_token={token}",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0",
            "Referer": f"https://wx.zsxq.com/group/{target_group_id}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        logger.warning(
            "zsxq API 校验群组访问失败 token=%s group=%s error=%s",
            _token_hint(token),
            target_group_id,
            _redact_sensitive(exc),
        )
        result = (True, None)
        _BROWSER_GROUP_ACCESS_CACHE[cache_key] = result
        return result

    if not isinstance(payload, dict):
        logger.warning("zsxq API 返回格式异常 token=%s group=%s payload=%s", _token_hint(token), target_group_id, type(payload))
        result = (True, None)
        _BROWSER_GROUP_ACCESS_CACHE[cache_key] = result
        return result

    succeeded = bool(payload.get("succeeded"))
    if not succeeded:
        error = payload.get("error") or payload.get("msg")
        error_text = str(error or "").lower()
        unauthorized_markers = (
            "not member",
            "not in",
            "no permission",
            "permission denied",
            "forbidden",
            "未加入",
            "无权限",
        )
        if any(marker in error_text for marker in unauthorized_markers):
            result = (
                False,
                f"API says not authorized: {_redact_sensitive(error or 'unknown')}",
            )
            _BROWSER_GROUP_ACCESS_CACHE[cache_key] = result
            return result

        logger.warning(
            "zsxq API access check返回异常但不明原因，允许继续兜底 token=%s group=%s error=%s",
            _token_hint(token),
            target_group_id,
            _redact_sensitive(error or "unknown"),
        )
        result = (True, None)
        _BROWSER_GROUP_ACCESS_CACHE[cache_key] = result
        return result

    result = (True, None)
    _BROWSER_GROUP_ACCESS_CACHE[cache_key] = result
    return result





def _extract_topic_id(result: dict[str, Any]) -> str | None:
    """从浏览器发帖 POST 响应中提取 topic_id."""
    payload = result
    if isinstance(payload.get("text_result"), dict):
        payload = payload["text_result"]
    if isinstance(payload.get("result"), dict):
        payload = payload["result"]
    if isinstance(payload.get("resp_data"), dict):
        payload = payload["resp_data"]
    nested_topic = payload.get("topic") if isinstance(payload.get("topic"), dict) else {}
    return (
        payload.get("topic_id")
        or payload.get("topicId")
        or payload.get("id")
        or nested_topic.get("topic_id")
        or nested_topic.get("topicId")
        or nested_topic.get("id")
        or None
    )








def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "source_group_ids": list(SOURCE_GROUP_IDS),
            "target_group_id": TARGET_GROUP_ID,
            "seen_topic_ids": [],
            "forwarded": {},
        }
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def mark_seen(state: dict[str, Any], topic_id: str) -> None:
    seen = state.setdefault("seen_topic_ids", [])
    if topic_id not in seen:
        seen.append(topic_id)


def _decode_e_tag(match: re.Match[str]) -> str:
    return html.unescape(unquote(match.group(1))).strip()


def clean_zsxq_text(value: str) -> str:
    text = value or ""
    text = re.sub(r"<e\b[^>]*\btitle=[\"']([^\"']+)[\"'][^>]*/?>", _decode_e_tag, text)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # 保持原始空行，不压缩
    return text.strip()


def clean_zsxq_db_text(value: str) -> str:
    return clean_zsxq_text(unquote(value or ""))


def _topic_body(raw: dict[str, Any]) -> dict[str, Any]:
    talk = raw.get("talk")
    raw_body = raw.get("body")
    if isinstance(talk, dict) and talk:
        return talk
    if isinstance(raw_body, dict) and raw_body:
        return raw_body
    topic_type = raw.get("type") or raw.get("topic_type")
    typed = raw.get(str(topic_type)) if topic_type else None
    return typed if isinstance(typed, dict) else raw


def _topic_image_urls(topic: dict[str, Any], *, max_files: int) -> tuple[str, ...]:
    urls: list[str] = []
    images = topic.get("images") or []
    if not isinstance(images, list):
        return tuple()
    for item in images:
        if not isinstance(item, dict):
            continue
        for key in ("original", "large", "thumbnail", "url"):
            candidate = item.get(key)
            if isinstance(candidate, dict):
                candidate = candidate.get("url")
            if isinstance(candidate, list) and candidate:
                candidate = candidate[0]
            if isinstance(candidate, str) and candidate:
                urls.append(candidate)
                break
        if len(urls) >= max_files:
            break
    return tuple(urls)


def _topic_files(*containers: dict[str, Any]) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for container in containers:
        raw_files = container.get("files") or []
        if not isinstance(raw_files, list):
            continue
        for raw_file in raw_files:
            if isinstance(raw_file, dict):
                files.append(raw_file)
    return files


def _is_audio_file(file_meta: dict[str, Any]) -> bool:
    audio_exts = {".mp3", ".wav", ".m4a", ".wma", ".aac", ".flac", ".ogg", ".opus", ".aiff"}
    name = str(file_meta.get("name") or file_meta.get("filename") or "")
    ext = str(file_meta.get("ext") or Path(name).suffix).lower()
    mime = str(file_meta.get("mime") or file_meta.get("mime_type") or "").lower()
    file_type = str(file_meta.get("type") or "").lower()
    return ext in audio_exts or mime.startswith("audio/") or file_type == "audio"


def parse_topic(raw: dict[str, Any], *, max_files: int) -> ForwardTopic | None:
    topic_id = str(raw.get("topic_id") or raw.get("topicId") or raw.get("id") or "").strip()
    if not topic_id:
        return None
    body = _topic_body(raw)
    owner = raw.get("owner") if isinstance(raw.get("owner"), dict) else body.get("owner", {})
    owner = owner if isinstance(owner, dict) else {}
    content = raw.get("content") or raw.get("text") or body.get("content") or body.get("text") or ""
    title = raw.get("title") or body.get("title") or ""
    topic_type = raw.get("type") or raw.get("topic_type") or body.get("type") or body.get("topic_type") or ""
    create_time = raw.get("create_time") or raw.get("created_at") or body.get("create_time") or body.get("created_at") or ""
    files = _topic_files(body, raw)
    return ForwardTopic(
        topic_id=topic_id,
        content=clean_zsxq_text(str(content)),
        title=clean_zsxq_text(str(title)),
        topic_type=str(topic_type),
        create_time=str(create_time),
        owner_name=str(owner.get("name") or owner.get("alias") or "").strip(),
        image_urls=_topic_image_urls(body, max_files=max_files) or _topic_image_urls(raw, max_files=max_files),
        has_files=bool(files),
        has_audio=any(_is_audio_file(file_meta) for file_meta in files),
    )



def _browser_selector_counts(page: Any, selectors: list[str] | None = None) -> dict[str, int | str]:
    counts: dict[str, int | str] = {}
    for selector in selectors or _BROWSER_EDITOR_SELECTORS:
        try:
            counts[selector] = int(page.locator(selector).count())
        except Exception as exc:
            counts[selector] = f"error:{type(exc).__name__}"
    return counts


def _has_browser_writable_entry(selector_counts: dict[str, int | str]) -> bool:
    for selector in _BROWSER_WRITABLE_SELECTORS:
        count = selector_counts.get(selector)
        if isinstance(count, int) and count > 0:
            return True
    return False


def _is_browser_join_paywall(
    body_text: str,
    selector_counts: dict[str, int | str] | None = None,
    *,
    membership_ok: bool = False,
) -> bool:
    text = body_text or ""
    has_strong_paywall = "加入星球后可查看" in text or bool(re.search(r"￥\s*\d+(?:\.\d+)?\s*加入星球", text))
    has_join_text = has_strong_paywall or "加入星球" in text
    if membership_ok:
        if not has_strong_paywall:
            return False
    elif not has_join_text:
        return False
    if selector_counts is None:
        return True
    return not _has_browser_writable_entry(selector_counts)


def _wait_for_browser_group_ready(page: Any, *, timeout_ms: int) -> None:
    wait_ms = min(timeout_ms, 20_000)
    try:
        page.wait_for_function(
            """() => {
                const bodyText = (document.body && document.body.innerText || '').trim();
                if (bodyText.length > 0) return true;
                return Boolean(
                    document.querySelector('#app, #app-root, app-root, app-index, [class*="group"]')
                );
            }""",
            timeout=wait_ms,
        )
    except Exception as exc:
        logger.warning("浏览器页面 SPA readiness 等待超时或失败，继续诊断: %s", _redact_sensitive(exc))


def _cleanup_browser_debug_artifacts(root: Path) -> None:
    try:
        retention_days = int(os.environ.get("FORWARD_BROWSER_DEBUG_RETENTION_DAYS", "7"))
    except ValueError:
        retention_days = 7
    if retention_days <= 0 or not root.exists():
        return

    cutoff = time.time() - retention_days * 86_400
    for item in root.iterdir():
        try:
            if item.is_dir() and item.stat().st_mtime < cutoff:
                shutil.rmtree(item)
        except Exception as exc:
            logger.warning("浏览器 debug 旧目录清理失败 path=%s error=%s", item, _redact_sensitive(exc))


def _save_browser_debug_artifacts(
    page: Any,
    *,
    reason: str,
    target_group_id: str,
) -> dict[str, Any]:
    safe_reason = re.sub(r"[^A-Za-z0-9_.-]+", "_", reason).strip("_")[:80] or "browser_debug"
    safe_group_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", target_group_id).strip("_")[:64] or "unknown_group"
    timestamp = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d_%H%M%S")
    artifact_root = WORKSPACE_ROOT / "logs" / "zsxq_browser_fallback"
    _cleanup_browser_debug_artifacts(artifact_root)
    artifact_dir = artifact_root / f"{timestamp}_{safe_group_id}_{safe_reason}"
    artifact_dir.mkdir(parents=True, exist_ok=True)

    body_text = ""
    try:
        body_text = page.inner_text("body", timeout=3_000) or ""
    except Exception as exc:
        body_text = f"<failed to read body text: {_redact_sensitive(exc)}>"
    body_text = _redact_sensitive(body_text)

    selector_counts = _browser_selector_counts(page)
    paths: dict[str, str] = {}

    body_path = artifact_dir / "body_text.txt"
    body_path.write_text(body_text, encoding="utf-8")
    paths["body_text"] = str(body_path)

    counts_path = artifact_dir / "selector_counts.json"
    counts_path.write_text(
        json.dumps(selector_counts, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    paths["selector_counts"] = str(counts_path)

    screenshot_path = artifact_dir / "screenshot.png"
    try:
        page.screenshot(path=str(screenshot_path), full_page=True)
        paths["screenshot"] = str(screenshot_path)
    except Exception as exc:
        logger.warning("浏览器 debug 截图保存失败: %s", _redact_sensitive(exc))

    logger.warning(
        "浏览器兜底保存 debug artifacts reason=%s dir=%s selector_counts=%s",
        reason,
        artifact_dir,
        selector_counts,
    )
    return {
        "dir": str(artifact_dir),
        "paths": paths,
        "selector_counts": selector_counts,
        "body_text_chars": len(body_text),
    }


def _browser_debug_summary(debug_artifacts: dict[str, Any]) -> str:
    selector_counts = debug_artifacts.get("selector_counts")
    return f"debug_dir={debug_artifacts.get('dir')} selector_counts={selector_counts}"


def post_topic_browser_huben(
    *,
    text: str,
    target_group_id: str,
    timeout: int,
) -> dict[str, Any]:
    """Publish to Huben through a logged-in browser, failing closed on uncertainty."""
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise BrowserFallbackUnavailable("Playwright is not available for browser fallback") from exc

    if not text.strip():
        raise BrowserFallbackError("browser fallback received empty post text")

    timeout_ms = max(1, timeout) * 1000
    cdp_url = os.environ.get("FORWARD_BROWSER_CDP_URL", "http://127.0.0.1:9223")
    profile_dir = _resolve_browser_profile_dir()
    group_url = f"https://wx.zsxq.com/group/{target_group_id}"
    token = _load_zsxq_access_token()
    membership_ok, membership_reason = _browser_token_group_access(
        token=token,
        target_group_id=target_group_id,
    )
    if not membership_ok:
        raise BrowserFallbackUnavailable(f"browser token not authorized for target group: {membership_reason}")

    browser = None
    context = None
    page = None
    owns_context = False
    owns_page = False
    connected_cdp = False
    with sync_playwright() as playwright:
        try:
            try:
                browser = playwright.chromium.connect_over_cdp(cdp_url)
                connected_cdp = True
                if browser.contexts:
                    context = browser.contexts[0]
                else:
                    context = browser.new_context()
            except Exception:
                if not _ensure_browser_profile_dir(profile_dir):
                    raise BrowserFallbackUnavailable(f"browser profile unavailable: {profile_dir}")
                context = playwright.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    headless=True,
                    channel="chrome",
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                )
                owns_context = True
            if not _apply_zsxq_browser_cookie(context):
                raise BrowserFallbackUnavailable("browser token injection failed")
            if connected_cdp:
                for candidate_page in context.pages:
                    try:
                        if "wx.zsxq.com/group/" in candidate_page.url:
                            page = candidate_page
                            break
                    except Exception:
                        continue
            if page is None:
                page = context.new_page()
                owns_page = True
            logger.info("使用浏览器兜底 profile=%s token=%s", profile_dir, _token_hint(token))
            last_lookup_at = 0.0
            page.goto(group_url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 15_000))
            except PlaywrightTimeoutError:
                logger.warning("浏览器页面 networkidle 等待超时，继续检查页面状态 url=%s", _redact_sensitive(page.url))
            _wait_for_browser_group_ready(page, timeout_ms=timeout_ms)

            body_text = page.inner_text("body", timeout=min(timeout_ms, 10_000)) or ""
            selector_counts = _browser_selector_counts(page)
            if "登录知识星球" in body_text and "加入星球" not in body_text:
                raise BrowserFallbackUnavailable("browser profile is not logged in to ZSXQ")
            if _is_browser_join_paywall(body_text, selector_counts, membership_ok=membership_ok):
                debug_artifacts = _save_browser_debug_artifacts(
                    page,
                    reason="join_paywall_instead_of_writable_group",
                    target_group_id=target_group_id,
                )
                raise BrowserFallbackUnavailable(
                    "browser page shows join/paywall instead of writable group "
                    f"({_browser_debug_summary(debug_artifacts)})"
                )

            if not _open_browser_post_editor(page, timeout_ms=timeout_ms):
                debug_artifacts = _save_browser_debug_artifacts(
                    page,
                    reason="post_editor_not_found",
                    target_group_id=target_group_id,
                )
                raise BrowserFallbackError(
                    "browser post editor was not found "
                    f"({_browser_debug_summary(debug_artifacts)})"
                )
            if not _fill_browser_post_editor(page, text, timeout_ms=timeout_ms):
                raise BrowserFallbackError("browser post editor could not be filled")
            publish_started_at = time.time()
            clicked_publish = False
            publish_payload: dict[str, Any] | None = None
            try:
                with page.expect_response(
                    lambda response: response.request.method.upper() == "POST" and "/topics" in response.url,
                    timeout=min(timeout_ms, 15_000),
                ) as response_info:
                    clicked_publish = _click_browser_publish(page, timeout_ms=timeout_ms)
                    if not clicked_publish:
                        raise BrowserFallbackError("browser publish button was not found")
                try:
                    payload = response_info.value.json()
                    if isinstance(payload, dict):
                        publish_payload = payload
                except Exception as exc:
                    logger.warning("浏览器发帖响应 JSON 解析失败: %s", _redact_sensitive(exc))
            except PlaywrightTimeoutError:
                if not clicked_publish:
                    raise BrowserFallbackError("browser publish button was not found")

            if clicked_publish:
                try:
                    post_click_body = page.inner_text("body", timeout=1000) or ""
                    post_click_rate_limited = any(
                        marker in post_click_body for marker in ("操作太频繁", "请求太频繁", "Too Many", "429")
                    )
                    logger.info(
                        "浏览器发帖点击后诊断 url=%s body_prefix=%s rate_limited=%s",
                        _redact_sensitive(page.url),
                        _redact_sensitive(post_click_body[:300]),
                        post_click_rate_limited,
                    )
                except Exception as exc:
                    logger.warning("浏览器发帖点击后诊断读取页面失败: %s", _redact_sensitive(exc))

            if publish_payload:
                topic_id = _extract_topic_id(publish_payload)
                logger.info(
                    "浏览器发帖 POST 响应诊断 payload=%s extracted_topic_id=%s",
                    _diagnostic_json(publish_payload),
                    topic_id or "",
                )
                if topic_id:
                    return {"topic_id": topic_id, "backend": "browser"}
                if publish_payload.get("success") is False:
                    raise BrowserFallbackError(_redact_sensitive(publish_payload.get("error") or publish_payload))

            deadline = time.monotonic() + max(5, timeout)
            last_error = ""
            while time.monotonic() < deadline:
                try:
                    if re.search(r"/topic/[A-Za-z0-9_-]+", page.url):
                        topic_id = page.url.rstrip("/").rsplit("/", 1)[-1]
                        return {"topic_id": topic_id, "backend": "browser"}
                    now = time.monotonic()
                    if now - last_lookup_at >= 3:
                        last_lookup_at = now
                        lookup_diagnostics: dict[str, Any] = {}
                        topic_id = _lookup_latest_huben_topic_id(
                            text,
                            target_group_id=target_group_id,
                            timeout=10,
                            created_after_ts=publish_started_at - 20,
                            diagnostics=lookup_diagnostics,
                        )
                        logger.info(
                            "浏览器发帖回查诊断 topic_count=%s topics=%s",
                            lookup_diagnostics.get("topic_count", 0),
                            json.dumps(lookup_diagnostics.get("topics", []), ensure_ascii=False, sort_keys=True),
                        )
                        if topic_id:
                            return {"topic_id": topic_id, "backend": "browser"}
                    visible_text = page.inner_text("body", timeout=1000) or ""
                    if any(marker in visible_text for marker in ("操作太频繁", "请求太频繁", "Too Many", "429")):
                        raise BrowserFallbackError("browser page reported rate limit")
                except PlaywrightTimeoutError:
                    pass
                time.sleep(0.5)
            raise BrowserFallbackError(last_error or "browser publish did not confirm a topic_id")
        except BrowserFallbackUnavailable:
            raise
        except BrowserFallbackError:
            raise
        except Exception as exc:
            raise BrowserFallbackError(_redact_sensitive(exc)) from exc
        finally:
            try:
                if page and owns_page:
                    page.close()
                if context and owns_context:
                    context.close()
                if browser and not connected_cdp:
                    browser.close()
            except Exception:
                pass


def _open_browser_post_editor(page: Any, *, timeout_ms: int) -> bool:
    for selector in _BROWSER_EDITOR_SELECTORS:
        try:
            locator = page.locator(selector).first
            if locator.count() > 0:
                locator.click(timeout=min(timeout_ms, 5_000))
                return True
        except Exception:
            continue
    return False


def _fill_browser_post_editor(page: Any, text: str, *, timeout_ms: int) -> bool:
    selectors = ["textarea", ".ql-editor", "[contenteditable='true']", ".ProseMirror", "[role='textbox']"]
    for selector in selectors:
        try:
            locator = page.locator(selector).last
            if locator.count() <= 0:
                continue
            locator.click(timeout=min(timeout_ms, 5_000))
            if selector == "textarea":
                locator.fill(text, timeout=min(timeout_ms, 10_000))
            else:
                try:
                    locator.fill(text, timeout=min(timeout_ms, 10_000))
                except Exception:
                    page.keyboard.press("Meta+A")
                    page.keyboard.insert_text(text)
            filled_text = locator.evaluate("(node) => node.value || node.innerText || node.textContent || ''")
            if text.strip() and str(filled_text or "").strip():
                return True
        except Exception:
            continue
    return False


def _click_browser_publish(page: Any, *, timeout_ms: int) -> bool:
    selectors = [
        ".submit-btn:has-text('发布')",
        ".submit-btn:has-text('发表')",
        ".submit-btn:has-text('发送')",
        "div.submit-btn",
        ".right:has-text('发布')",
        ".right:has-text('发表')",
        ".right:has-text('发送')",
        "button:has-text('发布')",
        "button:has-text('发表')",
        "button:has-text('发送')",
        "[role='button']:has-text('发布')",
        "[role='button']:has-text('发表')",
        "[role='button']:has-text('发送')",
    ]
    for selector in selectors:
        try:
            locator = page.locator(selector).last
            if locator.count() > 0:
                locator.click(timeout=min(timeout_ms, 10_000))
                return True
        except Exception:
            continue
    return False


def _topic_match_key(value: str, *, max_chars: int = 160) -> str:
    text = value or ""
    # 兜底 strip HTML tags（如 <e type="hashtag"...> 等可能未被 clean_zsxq_text 处理的标签）
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    return re.sub(r"\s+", "", text)[:max_chars]


def _topic_keys_match(source_key: str, candidate_key: str) -> bool:
    if not source_key or not candidate_key:
        return False
    min_len = min(len(source_key), len(candidate_key))
    if min_len < 12:
        return source_key == candidate_key
    prefix_len = min(80, min_len)
    if source_key[:prefix_len] == candidate_key[:prefix_len]:
        return True
    probe_len = min(48, min_len)
    return source_key[:probe_len] in candidate_key or candidate_key[:probe_len] in source_key


def _topic_created_timestamp(topic: dict[str, Any]) -> float | None:
    raw = str(topic.get("create_time") or "").strip()
    if not raw:
        return None
    try:
        if re.search(r"[+-]\d{4}$", raw):
            raw = f"{raw[:-5]}{raw[-5:-2]}:{raw[-2:]}"
        return datetime.fromisoformat(raw).timestamp()
    except Exception:
        return None


def _lookup_latest_huben_topic_id(
    text: str,
    *,
    target_group_id: str,
    timeout: int,
    created_after_ts: float,
    diagnostics: dict[str, Any] | None = None,
) -> str:
    token = _load_zsxq_access_token()
    key = _topic_match_key(text)
    if diagnostics is not None:
        diagnostics["key"] = key
        diagnostics["topic_count"] = 0
        diagnostics["topics"] = []
    if not token or len(key) < 4:
        return ""
    params = urlencode({"scope": "all", "count": 10})
    url = f"https://api.zsxq.com/v2/groups/{target_group_id}/topics?{params}"
    request = Request(
        url,
        headers={
            "Cookie": f"zsxq_access_token={token}",
            "Referer": f"https://wx.zsxq.com/group/{target_group_id}",
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=max(1, timeout)) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        logger.warning("浏览器发帖后读取虎贲最新 topic_id 失败: %s", _redact_sensitive(exc))
        return ""
    topics = (payload.get("resp_data") or {}).get("topics") if isinstance(payload, dict) else []
    if not isinstance(topics, list):
        return ""
    if diagnostics is not None:
        diagnostics["topic_count"] = len(topics)
    for topic in topics:
        if not isinstance(topic, dict):
            continue
        created_ts = _topic_created_timestamp(topic)
        body = topic.get("talk") or topic.get("question") or topic.get("solution") or {}
        candidate = body.get("text") or topic.get("title") or ""
        candidate_key = _topic_match_key(str(candidate))
        if diagnostics is not None:
            diagnostics["topics"].append(
                {
                    "created_ts": created_ts,
                    "text_prefix": str(candidate)[:80],
                    "key": key,
                    "candidate_key": candidate_key,
                }
            )
        if created_ts is None or created_ts < created_after_ts:
            continue
        if _topic_keys_match(key, candidate_key):
            topic_id = topic.get("topic_id") or topic.get("topic_uid")
            if topic_id:
                return str(topic_id)

    # fallback: 取时间窗口内最新一条帖子，做宽松文本匹配
    best = None
    for topic in topics:
        if not isinstance(topic, dict):
            continue
        created_ts = _topic_created_timestamp(topic)
        if created_ts is None or created_ts < created_after_ts:
            continue
        body = topic.get("talk") or topic.get("question") or topic.get("solution") or {}
        candidate = body.get("text") or topic.get("title") or ""
        if best is None or created_ts > best[1]:
            best = (topic, created_ts, str(candidate))
    if best is not None:
        topic_id = best[0].get("topic_id") or best[0].get("topic_uid")
        if topic_id:
            bk = _topic_match_key(best[2])
            if key and bk:
                key_clean = re.sub(r'\d+️⃣', '', key)
                bk_clean = re.sub(r'\d+️⃣', '', bk)
                # 计算最长公共前缀长度
                lcp = 0
                for _a, _b in zip(key_clean, bk_clean):
                    if _a != _b:
                        break
                    lcp += 1
                matched = lcp >= 16
                if matched:
                    logger.info(
                        "fallback 宽松匹配命中: topic_id=%s lcp=%d key[:60]=%s bk[:60]=%s",
                        topic_id, lcp, key[:60], bk[:60],
                    )
                    if diagnostics is not None:
                        diagnostics["fallback_match"] = {
                            "topic_id": str(topic_id),
                            "lcp": lcp,
                            "key_prefix": key[:60],
                            "candidate_prefix": bk[:60],
                        }
                    return str(topic_id)
                else:
                    logger.info(
                        "fallback 宽松匹配未通过: lcp=%d key[:60]=%s bk[:60]=%s",
                        lcp, key[:60], bk[:60],
                    )
    return ""


def _load_zsxq_cookie_value(name: str) -> str:
    """从 zsxq_cookies.json 读取指定 cookie 的值。"""
    try:
        if not ZSXQ_COOKIE_PATH.exists():
            return ""
        data = json.loads(ZSXQ_COOKIE_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("读取 ZSXQ cookie 文件失败 path=%s error=%s", ZSXQ_COOKIE_PATH, _redact_sensitive(exc))
        return ""
    val = data.get(name) if isinstance(data, dict) else ""
    return str(val or "").strip()


def _set_localstorage(page: Any, key: str, value: str) -> None:
    """在 Playwright 页面上设置 localStorage 项。"""
    page.evaluate(
        "(args) => { localStorage.setItem(args[0], args[1]); }",
        [key, value],
    )


def _load_zsxq_access_token() -> str:
    try:
        if not ZSXQ_COOKIE_PATH.exists():
            return ""
        data = json.loads(ZSXQ_COOKIE_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("读取 ZSXQ cookie 文件失败 path=%s error=%s", ZSXQ_COOKIE_PATH, _redact_sensitive(exc))
        return ""
    token = data.get("zsxq_access_token") if isinstance(data, dict) else ""
    return str(token or "").strip()


def _apply_zsxq_browser_cookie(context: Any) -> bool:
    token = _load_zsxq_access_token()
    if not token:
        return False
    cookies = [
        {
            "name": "zsxq_access_token",
            "value": token,
            "domain": domain,
            "path": "/",
            "httpOnly": False,
            "secure": True,
            "sameSite": "Lax",
        }
        for domain in (".zsxq.com", "wx.zsxq.com", "api.zsxq.com")
    ]
    # 也注入 _c_WBKFRo，wx.zsxq.com 的会话维持所需
    wbkfro_value = _load_zsxq_cookie_value("_c_WBKFRo")
    if wbkfro_value:
        cookies.append({
            "name": "_c_WBKFRo",
            "value": wbkfro_value,
            "domain": ".zsxq.com",
            "path": "/",
            "httpOnly": False,
            "secure": False,
            "sameSite": "Lax",
        })
    context.add_cookies(cookies)
    logger.info(
        "已注入 ZSXQ access_token 到浏览器上下文 path=%s token=%s",
        ZSXQ_COOKIE_PATH,
        _token_hint(token),
    )
    # wx.zsxq.com 的 SPA 从 localStorage 读取 access_token 判断登录态
    # 使用 add_init_script 确保每张新页加载前都已设好 localStorage
    try:
        escaped_token = token.replace("\\", "\\\\").replace("'", "\\'")
        escaped_wbkfro = (wbkfro_value or "").replace("\\", "\\\\").replace("'", "\\'")
        init_js = (
            "(() => {"
            f"  try {{ localStorage.setItem('zsxq_access_token', '{escaped_token}'); }} catch(e) {{}}"
        )
        if wbkfro_value:
            init_js += f"  try {{ localStorage.setItem('_c_WBKFRo', '{escaped_wbkfro}'); }} catch(e) {{}}"
        init_js += "})();"
        context.add_init_script(init_js)
        logger.info("已通过 add_init_script 注入 ZSXQ 登录态到每页 token=%s", _token_hint(token))
    except Exception as exc:
        logger.warning("add_init_script 注入失败，仅靠 Cookie 兜底 error=%s", _redact_sensitive(exc))
    return True








def sleep_between_posts(base_seconds: float, jitter_seconds: float, *, label: str) -> None:
    delay = max(0.0, base_seconds)
    jitter = max(0.0, jitter_seconds)
    if jitter > 0:
        delay += random.uniform(0, jitter)
    if delay <= 0:
        return
    logger.info("%s等待 %.1fs ...", label, delay)
    time.sleep(delay)


def _interval_wait_seconds(reason: str | None) -> int | None:
    match = re.fullmatch(r"(?:browser_)?interval:\s*(\d+)s remaining", reason or "")
    if not match:
        return None
    return max(0, int(match.group(1)))







def build_zsxq_forward_text(topic: ForwardTopic, *, max_chars: int | None = None) -> str:
    return build_plain_forward_text(topic.title, topic.content, max_chars=max_chars)


def build_plain_forward_text(title: str, content: str, *, max_chars: int | None = None) -> str:
    """Build the Huben post body from content only."""
    text = content.strip() if content else ""
    if max_chars is not None and max_chars > 0 and len(text) > max_chars:
        return text[:max_chars].rstrip()
    return text


def _json_string_list(value: str) -> list[str]:
    try:
        parsed = json.loads(value) if value else []
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()]


def _env_flag(name: str, *, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", ""}


def strip_stock_tags(text: str, *, stock_codes: list[str], stock_names: list[str]) -> str:
    if not text:
        return ""
    stock_tokens = {item.strip() for item in [*stock_codes, *stock_names] if item.strip()}
    stock_tokens.update(code.split(".", 1)[0] for code in stock_codes if code.strip())
    if not stock_tokens:
        return text

    def replace_hash_tag(match: re.Match[str]) -> str:
        label = match.group(1).strip()
        return "" if label in stock_tokens else match.group(0)

    text = re.sub(r"#([^#\n]{1,30})#", replace_hash_tag, text)
    for token in sorted(stock_tokens, key=len, reverse=True):
        escaped = re.escape(token)
        text = re.sub(rf"\${escaped}(?:\([A-Z0-9.]+\))?\$", "", text)
        text = re.sub(rf"\${escaped}\$", "", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def build_zsxq_db_forward_text(
    rec: ZsxqForwardRecord,
    *,
    max_chars: int | None = None,
    enable_27b_cleanup: bool = False,
) -> str:
    stock_codes = _json_string_list(rec.stock_codes)
    stock_names = _json_string_list(rec.stock_names)
    title = strip_stock_tags(
        clean_zsxq_db_text(rec.title),
        stock_codes=stock_codes,
        stock_names=stock_names,
    )
    content = strip_stock_tags(
        clean_zsxq_db_text(rec.content),
        stock_codes=stock_codes,
        stock_names=stock_names,
    )
    text = build_plain_forward_text(title, content, max_chars=None)
    text, cleanup_meta = clean_text_for_forwarding(
        text,
        source_name=f"zsxq_forward:{rec.msg_id}",
        enable_27b=enable_27b_cleanup,
    )
    if cleanup_meta.get("backend") == "27b":
        logger.info(
            "27B 发帖清洗完成 db_id=%s msg_id=%s chars=%s->%s",
            rec.db_id,
            rec.msg_id,
            cleanup_meta.get("input_chars"),
            cleanup_meta.get("output_chars"),
        )
    if max_chars is not None and max_chars > 0 and len(text) > max_chars:
        return text[:max_chars].rstrip()
    return text



# ============================================================
# ZSXQ HTTP API posting (primary) with browser fallback
# ============================================================

ZSXQ_API_VERSION = "2.89.0"
ZSXQ_API_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"


def _zsxq_token_file_valid(token: str) -> bool:
    """Minimal sanity check on token format."""
    if not token or len(token) < 16:
        return False
    return True


def _zsxq_api_headers(token: str, body_json: str, timestamp: str | None = None) -> dict[str, str]:
    """Build the full set of headers for a ZSXQ API POST request.

    Signature algorithm (from open-source reference ``xfg-zsxq-skills``)::

        sign = SHA1( timestamp + MD5(body_json_string) )
    """
    ts = timestamp or str(int(time.time()))
    body_md5 = hashlib.md5(body_json.encode("utf-8")).hexdigest()
    sig = hashlib.sha1(f"{ts}{body_md5}".encode("utf-8")).hexdigest()
    return {
        "Content-Type": "application/json; charset=UTF-8",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://wx.zsxq.com",
        "Referer": "https://wx.zsxq.com/",
        "User-Agent": ZSXQ_API_UA,
        "x-request-id": str(uuid_mod.uuid4()),
        "x-timestamp": ts,
        "x-signature": sig,
        "x-version": ZSXQ_API_VERSION,
        "Cookie": f"zsxq_access_token={token}",
    }


def _zsxq_api_post(
    token: str,
    url: str,
    body: dict[str, Any],
    *,
    timeout: int = 30,
) -> tuple[int, dict[str, Any] | None, str | None]:
    """Low-level ZSXQ HTTP API POST.

    Returns ``(http_status_code, parsed_json_or_None, error_message_or_None)``.
    Token is NOT logged.
    """
    body_json = json.dumps(body, ensure_ascii=False)
    headers = _zsxq_api_headers(token, body_json)
    req = Request(
        url,
        data=body_json.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            status = resp.status
            raw = resp.read().decode("utf-8")
    except urllib.request.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            raw = ""
    except urllib.request.URLError as exc:
        return 0, None, f"network_error: {exc.reason}"
    except (OSError, EOFError, ConnectionError) as exc:
        return 0, None, f"connection_error: {exc}"
    except TimeoutError:
        return 0, None, "timeout"

    try:
        parsed: dict[str, Any] = json.loads(raw) if raw else {}
    except (json.JSONDecodeError, TypeError):
        return status, None, f"invalid_json: {_redact_sensitive(raw[:500])}" if raw else "empty_response"

    return status, parsed, None


def publish_zsxq_record_api(
    conn: Any,
    rec: ZsxqForwardRecord,
    text: str,
    *,
    target_group_id: str,
    rl: HubenRateLimiter,
) -> str:
    """Publish a ZSXQ post via HTTP API.

    Returns the ``topic_id`` on success.

    Raises:
        BrowserFallbackUnavailable: token expired/unauthorized — caller should
            NOT fallback to browser (user must refresh token).
        BrowserFallbackError: transient API failure — caller MAY fallback to
            browser.
    """
    token = _load_zsxq_access_token()
    if not _zsxq_token_file_valid(token):
        logger.error(
            "ZSXQ API token missing or too short — user must refresh token at %s",
            ZSXQ_COOKIE_PATH,
        )
        raise BrowserFallbackUnavailable("zsxq_access_token missing or invalid in token file")

    url = f"https://api.zsxq.com/v2/groups/{target_group_id}/topics"
    body: dict[str, Any] = {
        "req_data": {
            "type": "topic",
            "text": text,
            "image_ids": [],
            "file_ids": [],
        }
    }

    status, parsed, err = _zsxq_api_post(token, url, body, timeout=30)

    if err:
        logger.error(
            "ZSXQ HTTP API 发帖网络错误 db_id=%s msg_id=%s error=%s",
            rec.db_id, rec.msg_id, err,
        )
        raise BrowserFallbackError(f"api_network_error: {err}")

    # --- Handle non-200 status codes ---
    if status == 401:
        logger.error(
            "ZSXQ HTTP API 返回 401 — token 过期，需手动刷新 %s "
            "db_id=%s msg_id=%s",
            ZSXQ_COOKIE_PATH, rec.db_id, rec.msg_id,
        )
        raise BrowserFallbackUnavailable(
            "zsxq API 401 — token expired; refresh token file and retry"
        )
    if status == 403:
        logger.error(
            "ZSXQ HTTP API 返回 403 — token 无权限或账号受限 "
            "db_id=%s msg_id=%s",
            rec.db_id, rec.msg_id,
        )
        raise BrowserFallbackUnavailable(
            "zsxq API 403 — token unauthorized; refresh token file and retry"
        )
    if status == 429:
        logger.warning(
            "ZSXQ HTTP API 限流 429 db_id=%s msg_id=%s",
            rec.db_id, rec.msg_id,
        )
        raise BrowserFallbackError("api_rate_limited_429")

    if status not in (200, 201):
        response_preview = _redact_sensitive(json.dumps(parsed, ensure_ascii=False)[:500]) if parsed else ""
        logger.warning(
            "ZSXQ HTTP API 返回非预期 status=%s db_id=%s msg_id=%s response=%s",
            status, rec.db_id, rec.msg_id, response_preview,
        )
        raise BrowserFallbackError(f"api_unexpected_status_{status}")

    # --- Parse response ---
    parsed_data: dict[str, Any] = parsed if isinstance(parsed, dict) else {}
    succeeded = bool(parsed_data.get("succeeded"))
    if not succeeded:
        api_error = ""
        err_obj = parsed_data.get("error") or parsed_data.get("msg") or {}
        if isinstance(err_obj, dict):
            api_error = str(err_obj.get("message", err_obj))
        elif isinstance(err_obj, str):
            api_error = err_obj
        else:
            api_error = str(err_obj)
        api_code = 0
        err_dict = parsed_data.get("error")
        if isinstance(err_dict, dict):
            api_code = err_dict.get("code", 0) or 0

        # code 1004 = token expired, code 1059 = permission/restriction
        if api_code in (1004,):
            raise BrowserFallbackUnavailable(
                f"zsxq API returned code={api_code} — token expired; refresh token file"
            )
        if api_code in (1059,):
            raise BrowserFallbackUnavailable(
                f"zsxq API returned code={api_code} — account restricted; refresh token file"
            )

        logger.warning(
            "ZSXQ HTTP API 返回 succeeded=false db_id=%s msg_id=%s code=%s error=%s",
            rec.db_id, rec.msg_id, api_code, _redact_sensitive(api_error),
        )
        raise BrowserFallbackError(
            f"api_succeeded_false code={api_code} error={_redact_sensitive(api_error)}"
        )

    # --- Extract topic_id ---
    topic_id = _extract_topic_id(parsed_data)
    if not topic_id:
        resp_data = parsed_data.get("resp_data") or parsed_data.get("data") or {}
        topic_obj = resp_data.get("topic") if isinstance(resp_data, dict) else {}
        if isinstance(topic_obj, dict):
            topic_id = topic_obj.get("topic_id") or topic_obj.get("id")
        if not topic_id:
            logger.warning(
                "ZSXQ HTTP API 响应中未提取到 topic_id db_id=%s msg_id=%s payload=%s",
                rec.db_id, rec.msg_id, _diagnostic_json(parsed),
            )
            raise BrowserFallbackError("api_response_missing_topic_id")

    # --- Mark forwarded ---
    mark_zsxq_forwarded(conn, rec.db_id, topic_id, target_group_id=target_group_id)
    conn.commit()
    rl.record_post(source="zsxq")
    logger.info(
        "ZSXQ API 转发成功 db_id=%s msg_id=%s topic_id=%s group=%s",
        rec.db_id, rec.msg_id, topic_id, rec.group_name,
    )
    return topic_id


def publish_zsxq_record_browser(
    conn: Any,
    rec: ZsxqForwardRecord,
    text: str,
    *,
    session: BrowserSession,
    rl: HubenRateLimiter,
) -> str:
    """使用共享 BrowserSession 发帖，不复用则每帖重建浏览器."""
    result = session.post(text=text)
    topic_id = _extract_topic_id(result)
    if not topic_id:
        raise BrowserFallbackError(f"browser returned no topic_id: {_redact_sensitive(result)}")
    mark_zsxq_forwarded(conn, rec.db_id, topic_id, target_group_id=session._target_group_id)
    conn.commit()
    rl.record_post(source="zsxq")
    logger.info(
        "ZSXQ 浏览器转发成功 db_id=%s msg_id=%s topic_id=%s group=%s",
        rec.db_id,
        rec.msg_id,
        topic_id,
        rec.group_name,
    )
    return topic_id


def publish_jiuyan_post_browser(
    post: JiuyanPost,
    text: str,
    *,
    session: BrowserSession,
    rl: HubenRateLimiter,
) -> str:
    """使用共享 BrowserSession 发帖."""
    result = session.post(text=text)
    topic_id = _extract_topic_id(result)
    if not topic_id:
        raise BrowserFallbackError(f"browser returned no topic_id: {_redact_sensitive(result)}")
    mark_jiuyan_forwarded(post.msg_id)
    rl.record_post(source="jiuyan")
    logger.info("韭研公社浏览器转发成功 msg_id=%s topic_id=%s", post.msg_id, topic_id)
    return topic_id


def forward_zsxq(args: argparse.Namespace) -> dict[str, Any]:
    """发帖任务：优先 HTTP API 直发，API 失败后 fallback 到浏览器模式。

    API 发帖不依赖 Playwright/browser profile，不需要 CDP 连接。
    仅当 API 返回 transient 错误（网络/限流/解析）时才 fallback 到浏览器。
    当 API 返回 401/403 或明确的 token 过期码时，记录日志并停止，不 fallback。
    """
    import psycopg

    max_forward = args.max_forward_per_run
    post_delay = args.post_delay_seconds
    api_only = _env_flag("ZSXQ_API_ONLY", default=False)

    # Derive group name filter from --source-group-id if provided
    if args.source_group_id:
        group_names = [SOURCE_GROUP_NAMES.get(gid, gid) for gid in args.source_group_id]
    else:
        group_names = ZSXQ_SOURCE_GROUP_NAMES

    records = fetch_new_zsxq_forwards(
        limit=max_forward,
        group_names=group_names,
        created_since_date=args.created_since_date,
        use_pub_date_window=args.use_pub_date_window,
    )

    summary: dict[str, Any] = {
        "status": "success",
        "source_groups": ZSXQ_SOURCE_GROUP_NAMES,
        "target_group_id": args.target_group_id,
        "queued": len(records),
        "forwarded": 0,
        "skipped_audio": 0,
        "skipped_file": 0,
        "api_posted": 0,
        "browser_fallback": 0,
        "browser_session_reused": True,
        "api_only": api_only,
        "dry_run": bool(args.dry_run),
        "errors": [],
    }

    if args.dry_run:
        summary["records"] = [
            {
                "db_id": r.db_id,
                "msg_id": r.msg_id,
                "group_name": r.group_name,
                "title": clean_zsxq_db_text(r.title)[:60],
                "pub_date": r.pub_date,
            }
            for r in records
        ]
        return summary

    with psycopg.connect(get_db_url()) as conn:
        # --- Try API first ---
        api_available = True
        api_fatal = False  # True means token needs refresh, stop entirely
        consecutive_api_errors = 0
        # Browser session is only created lazily when we first need fallback
        browser_session: BrowserSession | None = None
        browser_session_created = False
        consecutive_browser_errors = 0

        def _ensure_browser_session() -> BrowserSession:
            nonlocal browser_session, browser_session_created
            if browser_session is None:
                browser_session = BrowserSession(
                    target_group_id=args.target_group_id,
                    timeout=args.browser_timeout,
                )
                browser_session.__enter__()
                browser_session_created = True
            return browser_session

        def _close_browser_session() -> None:
            nonlocal browser_session, browser_session_created
            if browser_session is not None and browser_session_created:
                try:
                    browser_session.__exit__(None, None, None)
                except Exception:
                    pass
            browser_session = None
            browser_session_created = False

        try:
            for idx, rec in enumerate(records, start=1):
                # Determine skip reasons from DB content
                ext = json.loads(rec.extended_fields) if rec.extended_fields else {}
                media_type = ext.get("zsxq", {}).get("media_type", "")
                has_audio = media_type == "audio"
                # Parse images properly — treat empty list / empty string as no images
                try:
                    parsed_images = json.loads(rec.images) if rec.images else []
                except (json.JSONDecodeError, TypeError):
                    parsed_images = []
                if not isinstance(parsed_images, list):
                    parsed_images = []
                has_files_only = bool(ext.get("zsxq", {}).get("attachments")) and len(parsed_images) == 0

                if has_audio:
                    logger.info("音频帖跳过 db_id=%s msg_id=%s", rec.db_id, rec.msg_id)
                    mark_zsxq_forward_skipped(conn, rec.db_id, "audio: not supported for forwarding")
                    conn.commit()
                    summary["skipped_audio"] += 1
                    continue
                if has_files_only:
                    logger.info("纯文件帖跳过 db_id=%s msg_id=%s", rec.db_id, rec.msg_id)
                    mark_zsxq_forward_skipped(conn, rec.db_id, "file-only: not supported for forwarding")
                    conn.commit()
                    summary["skipped_file"] += 1
                    continue

                # Build text from DB title + content only.
                text = build_zsxq_db_forward_text(
                    rec,
                    max_chars=args.max_text_chars,
                    enable_27b_cleanup=args.enable_27b_cleanup,
                )
                if not text:
                    logger.info("空内容帖跳过 db_id=%s msg_id=%s", rec.db_id, rec.msg_id)
                    mark_zsxq_forward_skipped(conn, rec.db_id, "empty title and content")
                    conn.commit()
                    continue

                # Global rate limiter check
                rl = get_rate_limiter()
                allowed, reason = rl.can_post(source="zsxq")
                if not allowed:
                    wait_seconds = _interval_wait_seconds(reason)
                    if wait_seconds is not None and wait_seconds < 30:
                        sleep_between_posts(wait_seconds + 1, 0, label="ZSXQ 全局间隔冷却")
                    else:
                        summary["errors"].append(
                            {"db_id": rec.db_id, "msg_id": rec.msg_id, "error": f"rate limited: {reason}"}
                        )
                        break

                # ---- Priority 1: HTTP API posting ----
                if api_available and not api_fatal:
                    try:
                        publish_zsxq_record_api(
                            conn, rec, text,
                            target_group_id=args.target_group_id,
                            rl=rl,
                        )
                        summary["forwarded"] += 1
                        summary["api_posted"] += 1
                        consecutive_api_errors = 0
                        consecutive_browser_errors = 0
                        if post_delay > 0 and idx < len(records):
                            sleep_between_posts(post_delay, args.post_delay_jitter_seconds, label="转发间隔")
                        continue
                    except BrowserFallbackUnavailable as exc:
                        # Token expired / unauthorized / restricted
                        api_fatal = True  # Don't retry API for rest of run
                        error_str = _redact_sensitive(exc)
                        logger.error(
                            "ZSXQ API 不可恢复错误，停止尝试API发帖 db_id=%s msg_id=%s error=%s",
                            rec.db_id, rec.msg_id, error_str,
                        )
                        if api_only:
                            # For api_only mode, record failure and stop entirely
                            mark_zsxq_forward_failed(conn, rec.db_id, f"api fatal: {exc}")
                            conn.commit()
                            summary["errors"].append({
                                "db_id": rec.db_id, "msg_id": rec.msg_id,
                                "backend": "api", "error": error_str,
                            })
                            break
                        # Fall through to browser fallback below
                    except BrowserFallbackError as exc:
                        error_str = _redact_sensitive(exc)
                        logger.warning(
                            "ZSXQ API 临时错误 db_id=%s msg_id=%s error=%s — 尝试浏览器兜底",
                            rec.db_id, rec.msg_id, error_str,
                        )
                        consecutive_api_errors += 1
                        if consecutive_api_errors >= 3:
                            logger.error(
                                "ZSXQ API 连续 %d 次临时错误，暂停API尝试",
                                consecutive_api_errors,
                            )
                            api_available = False
                        # Fall through to browser fallback

                # ---- Priority 2: browser fallback ----
                if api_only:
                    # api_only mode: don't use browser at all
                    mark_zsxq_forward_failed(
                        conn, rec.db_id,
                        "api_only mode — skipped, no browser fallback",
                    )
                    conn.commit()
                    summary["errors"].append({
                        "db_id": rec.db_id, "msg_id": rec.msg_id,
                        "backend": "api", "error": "api_only mode — skipped",
                    })
                    continue

                try:
                    browser_sesh = _ensure_browser_session()
                except BrowserFallbackUnavailable as exc:
                    logger.error(
                        "ZSXQ 浏览器 fallback 会话不可用，停止本轮 db_id=%s error=%s",
                        rec.db_id, _redact_sensitive(exc),
                    )
                    summary["errors"].append({
                        "db_id": rec.db_id, "msg_id": rec.msg_id,
                        "backend": "browser", "error": _redact_sensitive(exc),
                    })
                    break

                try:
                    publish_zsxq_record_browser(conn, rec, text, session=browser_sesh, rl=rl)
                    summary["forwarded"] += 1
                    summary["browser_fallback"] += 1
                    consecutive_browser_errors = 0

                except BrowserFallbackUnavailable as exc:
                    # 浏览器会话级故障，整个 run 不可继续
                    mark_zsxq_forward_failed(conn, rec.db_id, f"browser unavailable: {exc}")
                    conn.commit()
                    error = {"db_id": rec.db_id, "msg_id": rec.msg_id, "backend": "browser", "error": _redact_sensitive(exc)}
                    summary["errors"].append(error)
                    logger.error("ZSXQ 浏览器会话不可用，停止本轮 db_id=%s error=%s", rec.db_id, _redact_sensitive(exc))
                    break
                except BrowserFallbackError as exc:
                    # 通用幂等确认：先查近窗口内是否已有相同内容
                    lookup_window = max(60, int(args.browser_timeout))
                    diag: dict[str, Any] = {}
                    idempotent_topic_id = _lookup_latest_huben_topic_id(
                        text,
                        target_group_id=args.target_group_id,
                        timeout=10,
                        created_after_ts=time.time() - lookup_window,
                        diagnostics=diag,
                    )
                    if idempotent_topic_id:
                        logger.info(
                            "ZSXQ 浏览器发帖幂等命中（帖子已发但确认超时） db_id=%s msg_id=%s topic_id=%s",
                            rec.db_id, rec.msg_id, idempotent_topic_id,
                        )
                        mark_zsxq_forwarded(
                            conn, rec.db_id, idempotent_topic_id,
                            target_group_id=args.target_group_id,
                        )
                        conn.commit()
                        rl.record_post(source="zsxq")
                        summary["forwarded"] += 1
                        consecutive_browser_errors = 0
                        if post_delay > 0 and idx < len(records):
                            sleep_between_posts(post_delay, args.post_delay_jitter_seconds, label="转发间隔")
                        continue

                    # 非幂等命中且帖子含 #，尝试去掉 # 重试一次
                    stripped_text = re.sub(r'#', '', text)
                    if '#' in text and stripped_text.strip():
                        logger.warning(
                            "ZSXQ 浏览器发帖失败，去掉#号后重试 db_id=%s msg_id=%s error=%s",
                            rec.db_id, rec.msg_id, _redact_sensitive(exc),
                        )
                        try:
                            publish_zsxq_record_browser(conn, rec, stripped_text, session=browser_sesh, rl=rl)
                            summary["forwarded"] += 1
                            consecutive_browser_errors = 0
                            logger.info(
                                "ZSXQ 浏览器发帖去掉#号后重试成功 db_id=%s msg_id=%s",
                                rec.db_id, rec.msg_id,
                            )
                            if post_delay > 0 and idx < len(records):
                                sleep_between_posts(post_delay, args.post_delay_jitter_seconds, label="转发间隔")
                            continue
                        except (BrowserFallbackError, BrowserFallbackUnavailable):
                            logger.warning(
                                "ZSXQ 浏览器发帖去掉#号重试仍然失败 db_id=%s msg_id=%s",
                                rec.db_id, rec.msg_id,
                            )

                    consecutive_browser_errors += 1
                    mark_zsxq_forward_failed(conn, rec.db_id, f"browser failed: {exc}")
                    conn.commit()
                    error = {"db_id": rec.db_id, "msg_id": rec.msg_id, "backend": "browser", "error": _redact_sensitive(exc)}
                    summary["errors"].append(error)
                    if consecutive_browser_errors >= 3:
                        logger.error(
                            "ZSXQ 浏览器连续 %d 次失败，停止本轮 db_id=%s error=%s",
                            consecutive_browser_errors, rec.db_id, _redact_sensitive(exc),
                        )
                        break
                    logger.warning(
                        "ZSXQ 浏览器转发失败，继续下一条 db_id=%s consecutive=%d error=%s",
                        rec.db_id, consecutive_browser_errors, _redact_sensitive(exc),
                    )
                    continue
                except Exception as exc:
                    mark_zsxq_forward_failed(conn, rec.db_id, str(exc))
                    conn.commit()
                    summary["errors"].append(
                        {"db_id": rec.db_id, "msg_id": rec.msg_id, "error": _redact_sensitive(exc)}
                    )

                if post_delay > 0 and idx < len(records):
                    sleep_between_posts(post_delay, args.post_delay_jitter_seconds, label="转发间隔")

            if browser_session is not None:
                summary["browser_posts_in_session"] = browser_session.post_count

        finally:
            _close_browser_session()

    if summary["errors"]:
        summary["status"] = "partial_failure" if summary["forwarded"] else "failure"
    return summary


def fetch_new_jiuyan(
    limit: int | None,
    *,
    created_since_date: str | None = None,
    use_pub_date_window: bool = True,
) -> list[JiuyanPost]:
    import psycopg

    limit_clause = "" if limit is None else "LIMIT %s"
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            params: list = ["韭研公社", use_pub_date_window, created_since_date, use_pub_date_window]
            if limit is not None:
                params.append(limit)
            cur.execute(
                f"""
                SELECT msg_id, title, content, url, COALESCE(pub_date, created_at)::text AS pub_date
                 FROM news_data
                 WHERE source = %s
                   AND COALESCE(extended_fields->>'forwarded_to_huben', 'false') <> 'true'
                   AND (
                       CASE WHEN %s
                            THEN COALESCE(pub_date, created_at)
                            ELSE created_at
                       END
                   ) >= COALESCE(%s::date, CURRENT_DATE)
                 ORDER BY (
                       CASE WHEN %s
                            THEN COALESCE(pub_date, created_at)
                            ELSE created_at
                       END
                   ) DESC
                 {limit_clause}
                """,
                tuple(params),
            )
            rows = cur.fetchall()
    return [
        JiuyanPost(
            msg_id=str(row["msg_id"]),
            title=str(row["title"] or ""),
            content=str(row["content"] or ""),
            url=str(row["url"] or ""),
            pub_date=str(row["pub_date"] or ""),
        )
        for row in rows
    ]


def fetch_new_zsxq_forwards(
    *,
    limit: int | None,
    group_names: list[str] | None = None,
    created_since_date: str | None = None,
    use_pub_date_window: bool = True,
) -> list[ZsxqForwardRecord]:
    """Query news_data for ZSXQ records not yet forwarded to Huben."""
    import psycopg

    names = group_names or ZSXQ_SOURCE_GROUP_NAMES
    limit_clause = "" if limit is None else "LIMIT %s"
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            params: list = [names, use_pub_date_window, created_since_date, use_pub_date_window]
            if limit is not None:
                params.append(limit)
            cur.execute(
                f"""
                SELECT id, msg_id, group_name, title, content,
                       COALESCE(images::text, '')  AS images,
                       COALESCE(stock_codes::text, '[]')  AS stock_codes,
                       COALESCE(stock_names::text, '[]')  AS stock_names,
                       COALESCE(extended_fields::text, '{{}}') AS extended_fields,
                       COALESCE(pub_date, created_at)::text AS pub_date
                  FROM news_data
                 WHERE source = '知识星球'
                   AND group_name = ANY(%s)
                   AND COALESCE(extended_fields->>'forwarded_to_huben', 'false') <> 'true'
                   AND COALESCE(extended_fields->>'forward_skip_reason', '') = ''
                   AND (
                       CASE WHEN %s
                            THEN COALESCE(pub_date, created_at)
                            ELSE created_at
                       END
                   ) >= COALESCE(%s::date, CURRENT_DATE)
                 ORDER BY (
                       CASE WHEN %s
                            THEN COALESCE(pub_date, created_at)
                            ELSE created_at
                       END
                   ) ASC, id ASC
                 {limit_clause}
                """,
                tuple(params),
            )
            rows = cur.fetchall()
    return [
        ZsxqForwardRecord(
            db_id=int(row["id"]),
            msg_id=str(row["msg_id"]),
            group_name=str(row["group_name"] or ""),
            title=str(row["title"] or ""),
            content=str(row["content"] or ""),
            images=str(row["images"]),
            stock_codes=str(row["stock_codes"]),
            stock_names=str(row["stock_names"]),
            extended_fields=str(row["extended_fields"]),
            pub_date=str(row["pub_date"] or ""),
        )
        for row in rows
    ]


def mark_zsxq_forwarded(conn: Any, record_id: int, topic_id: str, *, target_group_id: str) -> None:
    """Mark a news_data record as successfully forwarded to Huben."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE news_data
               SET extended_fields = COALESCE(extended_fields, '{}'::jsonb)
                   || jsonb_build_object(
                       'forwarded_to_huben', true,
                       'forwarded_to_huben_at', %s::text,
                       'forwarded_to_huben_topic_id', %s::text,
                       'forwarded_to_huben_target_group_id', %s::text
                     ),
                   updated_at = NOW()
             WHERE id = %s
            """,
            (_now_iso(), topic_id, target_group_id, record_id),
        )


def mark_zsxq_forward_failed(conn: Any, record_id: int, error: str) -> None:
    """Record a forwarding failure, incrementing the attempt counter."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE news_data
               SET extended_fields = COALESCE(extended_fields, '{}'::jsonb)
                   || jsonb_build_object(
                       'forward_last_error', %s::text,
                       'forward_attempts', COALESCE(
                           (extended_fields->>'forward_attempts')::int, 0
                       ) + 1
                     ),
                   updated_at = NOW()
             WHERE id = %s
            """,
            (error[:500], record_id),
        )


def mark_zsxq_forward_skipped(conn: Any, record_id: int, reason: str) -> None:
    """Permanently skip a record so it won't be retried."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE news_data
               SET extended_fields = COALESCE(extended_fields, '{}'::jsonb)
                   || jsonb_build_object(
                       'forward_skip_reason', %s::text
                     ),
                   updated_at = NOW()
             WHERE id = %s
            """,
            (reason[:500], record_id),
        )


def build_jiuyan_forward_text(post: JiuyanPost, *, max_chars: int) -> str:
    return build_plain_forward_text(post.title, post.content, max_chars=max_chars)


def mark_jiuyan_forwarded(msg_id: str) -> None:
    import psycopg

    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE news_data
                   SET extended_fields = COALESCE(extended_fields, '{}'::jsonb)
                       || jsonb_build_object(
                           'forwarded_to_huben', true,
                           'forwarded_to_huben_at', %s::text
                       ),
                       updated_at = NOW()
                 WHERE msg_id = %s::text
                """,
                (_now_iso(), msg_id),
            )


def forward_jiuyan(args: argparse.Namespace) -> dict[str, Any]:
    """韭研公社纯浏览器发帖，复用 BrowserSession."""
    posts = fetch_new_jiuyan(
        args.jiuyan_limit,
        created_since_date=args.created_since_date,
        use_pub_date_window=args.use_pub_date_window,
    )
    ordered_posts = list(reversed(posts))
    summary: dict[str, Any] = {
        "status": "success",
        "fetched": len(posts),
        "new": len(posts),
        "forwarded": 0,
        "browser_session_reused": True,
        "dry_run": bool(args.dry_run),
        "errors": [],
    }

    if args.dry_run:
        summary["posts"] = [
            {"msg_id": post.msg_id, "title": post.title, "pub_date": post.pub_date}
            for post in ordered_posts
        ]
        return summary

    with BrowserSession(
        target_group_id=args.target_group_id,
        timeout=args.browser_timeout,
    ) as session:
        consecutive_browser_errors = 0
        for index, post in enumerate(ordered_posts, start=1):
            # Browser posting: 5s interval
            rl = get_rate_limiter()
            allowed, reason = rl.can_post(source="jiuyan")
            if not allowed:
                wait_seconds = _interval_wait_seconds(reason)
                if wait_seconds is not None and wait_seconds < 30:
                    sleep_between_posts(wait_seconds + 1, 0, label="韭研全局间隔冷却")
                else:
                    summary["errors"].append({"msg_id": post.msg_id, "error": f"rate limited: {reason}"})
                    break

            try:
                text = build_jiuyan_forward_text(post, max_chars=args.max_text_chars)
                publish_jiuyan_post_browser(post, text, session=session, rl=rl)
                summary["forwarded"] += 1
                consecutive_browser_errors = 0
            except BrowserFallbackUnavailable as exc:
                error = {"msg_id": post.msg_id, "backend": "browser", "error": _redact_sensitive(exc)}
                summary["errors"].append(error)
                logger.error("韭研公社浏览器会话不可用，停止本轮 msg_id=%s error=%s", post.msg_id, _redact_sensitive(exc))
                break
            except BrowserFallbackError as exc:
                # 如果帖子包含#号导致发帖失败，去掉#号重试一次
                if '#' in text:
                    stripped_text = re.sub(r'#', '', text)
                    if stripped_text.strip():
                        # 幂等确认：先查近 60s 内是否已有相同内容
                        diag: dict[str, Any] = {}
                        idempotent_topic_id = _lookup_latest_huben_topic_id(
                            stripped_text,
                            target_group_id=session._target_group_id,
                            timeout=10,
                            created_after_ts=time.time() - 60,
                            diagnostics=diag,
                        )
                        if idempotent_topic_id:
                            logger.info(
                                "韭研浏览器发帖幂等命中（帖子已发但确认超时） msg_id=%s topic_id=%s",
                                post.msg_id, idempotent_topic_id,
                            )
                            mark_jiuyan_forwarded(post.msg_id)
                            summary["forwarded"] += 1
                            consecutive_browser_errors = 0
                            if args.jiuyan_delay_seconds > 0 and index < len(ordered_posts):
                                sleep_between_posts(
                                    args.jiuyan_delay_seconds, args.jiuyan_delay_jitter_seconds,
                                    label="韭研转发间隔",
                                )
                            continue

                        # 没查到已有重复，去掉#号重试一次
                        logger.warning(
                            "韭研浏览器发帖失败，去掉#号后重试 msg_id=%s error=%s",
                            post.msg_id, _redact_sensitive(exc),
                        )
                        try:
                            publish_jiuyan_post_browser(post, stripped_text, session=session, rl=rl)
                            summary["forwarded"] += 1
                            consecutive_browser_errors = 0
                            logger.info(
                                "韭研浏览器发帖去掉#号后重试成功 msg_id=%s",
                                post.msg_id,
                            )
                            if args.jiuyan_delay_seconds > 0 and index < len(ordered_posts):
                                sleep_between_posts(
                                    args.jiuyan_delay_seconds, args.jiuyan_delay_jitter_seconds,
                                    label="韭研转发间隔",
                                )
                            continue
                        except (BrowserFallbackError, BrowserFallbackUnavailable):
                            logger.warning(
                                "韭研浏览器发帖去掉#号重试仍然失败 msg_id=%s",
                                post.msg_id,
                            )

                consecutive_browser_errors += 1
                error = {"msg_id": post.msg_id, "backend": "browser", "error": _redact_sensitive(exc)}
                summary["errors"].append(error)
                if consecutive_browser_errors >= 3:
                    logger.error(
                        "韭研公社浏览器连续 %d 次失败，停止本轮 msg_id=%s error=%s",
                        consecutive_browser_errors, post.msg_id, _redact_sensitive(exc),
                    )
                    break
                logger.warning(
                    "韭研公社浏览器转发失败，继续下一条 msg_id=%s consecutive=%d error=%s",
                    post.msg_id, consecutive_browser_errors, _redact_sensitive(exc),
                )
                continue
            except Exception as exc:
                summary["errors"].append({"msg_id": post.msg_id, "error": _redact_sensitive(exc)})
            if args.jiuyan_delay_seconds > 0 and index < len(ordered_posts):
                sleep_between_posts(args.jiuyan_delay_seconds, args.jiuyan_delay_jitter_seconds, label="韭研转发间隔")

        summary["browser_posts_in_session"] = session.post_count

    if summary["errors"]:
        summary["status"] = "partial_failure" if summary["forwarded"] else "failure"
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="统一发帖到虎贲中郎将（基业长青+金斧头+短评&信息+韭研公社）")
    parser.add_argument("--source-group-id", action="append", default=None,
                        help="Source group ID(s); can be repeated. Default: 基业长青 + 金斧头")
    parser.add_argument("--target-group-id", default=TARGET_GROUP_ID)
    parser.add_argument("--limit", type=int, default=None,
                        help="Legacy limit arg. Default: None (no limit, drain all).")
    parser.add_argument("--max-forward-per-run", type=int, default=None,
                        help="Max ZSXQ records to forward per run (default: None = all)")
    parser.add_argument("--created-since-date", default=None,
                        help="Replay records crawled on or after this local date (YYYY-MM-DD). Default: today only.")
    parser.add_argument("--use-pub-date-window", action=argparse.BooleanOptionalAction, default=True,
                        help="Use COALESCE(pub_date, created_at) window. Use --no-use-pub-date-window for created_at-only crawled-today mode.")
    parser.add_argument("--post-delay-seconds", type=float, default=5.0,
                        help="Base delay in seconds between posts (default: 5 for browser)")
    parser.add_argument("--post-delay-jitter-seconds", type=float, default=0.0,
                        help="Random extra delay in seconds between posts (default: 0 for browser)")
    parser.add_argument("--jiuyan-limit", type=int, default=None)
    parser.add_argument("--jiuyan-delay-seconds", type=float, default=5.0)
    parser.add_argument("--jiuyan-delay-jitter-seconds", type=float, default=0.0)
    parser.add_argument("--state-path", default=str(DEFAULT_STATE_PATH),
                        help="Legacy JSON state path (kept for compatibility, no longer primary)")
    parser.add_argument(
        "--browser-timeout",
        type=int,
        default=int(os.environ.get("FORWARD_BROWSER_TIMEOUT", "180")),
        help="Browser publish timeout in seconds.",
    )
    parser.add_argument("--max-text-chars", type=int, default=6000)
    parser.add_argument(
        "--enable-27b-cleanup",
        action=argparse.BooleanOptionalAction,
        default=os.environ.get("FORWARD_ENABLE_27B_CLEANUP", "0").strip().lower() not in {"0", "false", "no"},
        help="Use local 27B as a best-effort pre-posting cleanup pass for ZSXQ text.",
    )
    parser.add_argument("--reset-rate-state", action="store_true",
                        help="Reset the global rate limiter state (clear cooldown/budgets)")
    parser.add_argument("--skip-zsxq", action="store_true")
    parser.add_argument("--skip-jiuyan", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--seed-only", action="store_true",
                        help="Legacy seed-only mode (no longer used by ZSXQ DB queue mode)")
    parser.add_argument("--pretty", action="store_true")
    return parser


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    args = build_parser().parse_args()
    if args.source_group_id is None:
        args.source_group_id = list(SOURCE_GROUP_IDS)
    if args.jiuyan_limit is None:
        args.jiuyan_limit = args.limit  # None → drain all
    if args.max_forward_per_run is None:
        args.max_forward_per_run = args.limit  # None → drain all

    rl = get_rate_limiter()

    # Handle --reset-rate-state
    if getattr(args, "reset_rate_state", False):
        rl = reset_rate_limiter()
        logger.info("Rate state reset by --reset-rate-state")
        summary: dict[str, Any] = {
            "status": "success",
            "target_group_id": args.target_group_id,
            "rate_state": rl.state_summary(),
            "note": "rate state reset",
        }
        summary["zsxq"] = {"status": "skipped", "reason": "reset"}
        summary["jiuyan"] = {"status": "skipped", "reason": "reset"}
        print(json.dumps(summary, ensure_ascii=False, indent=2 if args.pretty else None))
        return 0

    summary: dict[str, Any] = {"status": "success", "target_group_id": args.target_group_id}

    # 韭研优先（量少，确保先发），后发 ZSXQ
    if args.skip_jiuyan or args.seed_only:
        summary["jiuyan"] = {"status": "skipped"}
    else:
        summary["jiuyan"] = forward_jiuyan(args)

    if args.skip_zsxq:
        summary["zsxq"] = {"status": "skipped"}
    else:
        summary["zsxq"] = forward_zsxq(args)

    statuses = [
        item.get("status")
        for item in (summary["zsxq"], summary["jiuyan"])
        if isinstance(item, dict) and item.get("status") != "skipped"
    ]
    if any(status == "failure" for status in statuses):
        summary["status"] = "failure"
    elif any(status == "partial_failure" for status in statuses):
        summary["status"] = "partial_failure"

    # Attach rate limiter summary
    summary["rate_state"] = get_rate_limiter().state_summary()

    print(json.dumps(summary, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0 if summary["status"] in {"success", "partial_failure"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
