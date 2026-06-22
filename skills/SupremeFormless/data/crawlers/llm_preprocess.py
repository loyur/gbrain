"""8B crawler preprocessor for news_data rows before persistence.

This module is intentionally conservative: it does not rewrite title/content.
It only adds structured metadata into NewsItem.extra so downstream jobs can
inspect the 8B output without treating it as a final business LLM result.
"""

from __future__ import annotations

import fcntl
import html
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Iterable
from urllib.parse import unquote

from skills.SupremeFormless.core.framework.models import NewsItem

logger = logging.getLogger(__name__)

CATEGORY_ENUM = (
    "市场热点",
    "行业资讯",
    "政策宏观",
    "公司公告",
    "科技",
    "金融",
    "研报摘要",
    "宏观经济",
    "个股分析",
    "交易策略",
    "其他",
)
CATEGORY_CANDIDATES = set(CATEGORY_ENUM)
SENTIMENT_ENUM = ("positive", "neutral_positive", "neutral", "neutral_negative", "negative")
_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {
            "type": "string",
            "enum": list(CATEGORY_ENUM),
            "description": "新闻分类",
        },
        "summary": {
            "type": "string",
            "minLength": 20,
            "maxLength": 120,
            "description": "20-120字摘要",
        },
        "keywords": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 2,
            "maxItems": 6,
            "description": "2-6个简洁去重关键词",
        },
        "relevance": {
            "type": "integer",
            "enum": [1, 2, 3, 4, 5],
            "description": "相关度：1无关/2低/3中/4高/5核心",
        },
        "sentiment": {
            "type": "string",
            "enum": list(SENTIMENT_ENUM),
            "description": "情绪方向",
        },
        "stock_codes": {
            "type": "array",
            "items": {"type": "string", "pattern": "^\\d{6}$"},
            "maxItems": 8,
            "description": "最多8个6位纯数字股票代码",
        },
    },
    "required": ["category", "summary", "keywords", "relevance", "sentiment", "stock_codes"],
    "additionalProperties": False,
}
DEFAULT_KEYWORDS = ["无特定关键词"]
DEFAULT_SUMMARY = "内容信息不足，无法提炼更具体的核心摘要。"
RELEVANCE_SCALE = {1: 20, 2: 40, 3: 60, 4: 80, 5: 100}
RELEVANCE_LABELS = {
    "核心": 5,
    "核心相关": 5,
    "高": 4,
    "高相关": 4,
    "中": 3,
    "中等": 3,
    "中等相关": 3,
    "低": 2,
    "低相关": 2,
    "无关": 1,
    "不相关": 1,
    "high": 4,
    "medium": 3,
    "low": 2,
    "very_high": 5,
    "very low": 1,
}
SENTIMENT_ALIASES = {
    "利好": "positive",
    "看多": "positive",
    "积极": "positive",
    "偏多": "neutral_positive",
    "中性偏积极": "neutral_positive",
    "neutral_positive": "neutral_positive",
    "中性": "neutral",
    "neutral": "neutral",
    "偏空": "neutral_negative",
    "中性偏消极": "neutral_negative",
    "neutral_negative": "neutral_negative",
    "利空": "negative",
    "看空": "negative",
    "消极": "negative",
}

BACKEND = os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", "llama").strip().lower()
MODEL_NAME = os.environ.get("SF_CRAWLER_PREPROCESS_MODEL_NAME", "Hermes llama.cpp Gemma 4 12B MTP")
ENABLED = os.environ.get(
    "SF_CRAWLER_PREPROCESS_ENABLED",
    os.environ.get("SF_8B_PREPROCESS_ENABLED", "1"),
).strip().lower() not in {"0", "false", "no"}
# BATCH_MODE=1 makes preprocess functions no-ops; used by batch preprocess cron
# to avoid in-crawler preprocessing while still allowing standalone batch runs.
BATCH_MODE = os.environ.get("SF_CRAWLER_PREPROCESS_BATCH_MODE", "0").strip().lower() in {"1", "true", "yes"}
TIMEOUT_SECONDS = int(os.environ.get("SF_CRAWLER_PREPROCESS_TIMEOUT", os.environ.get("SF_8B_PREPROCESS_TIMEOUT", "75")))
MAX_CHARS = int(os.environ.get("SF_CRAWLER_PREPROCESS_MAX_CHARS", os.environ.get("SF_8B_PREPROCESS_MAX_CHARS", "1600")))
MAX_TOKENS = int(os.environ.get("SF_CRAWLER_PREPROCESS_MAX_TOKENS", os.environ.get("SF_8B_PREPROCESS_MAX_TOKENS", "600")))
LOCK_PATH = os.environ.get(
    "SF_CRAWLER_PREPROCESS_LOCK_PATH",
    os.environ.get("SF_8B_PREPROCESS_LOCK_PATH", "/tmp/hermes-crawler-8b-preprocess.lock"),
)

# ─── 远程 LLM 后端配置 ────────────────────────────────────────────
REMOTE_BASE_URL = os.environ.get(
    "SF_CRAWLER_PREPROCESS_REMOTE_BASE_URL",
    os.environ.get("DEEPSEEK_BASE_URL", ""),
).rstrip("/")
REMOTE_API_KEY = os.environ.get(
    "SF_CRAWLER_PREPROCESS_REMOTE_API_KEY",
    os.environ.get("DEEPSEEK_API_KEY", ""),
)
REMOTE_MODEL = os.environ.get(
    "SF_CRAWLER_PREPROCESS_REMOTE_MODEL",
    os.environ.get("DEEPSEEK_MODEL", ""),
)
REMOTE_TIMEOUT = int(os.environ.get("SF_CRAWLER_PREPROCESS_REMOTE_TIMEOUT", "15"))
REMOTE_MAX_RETRIES = int(os.environ.get("SF_CRAWLER_PREPROCESS_REMOTE_MAX_RETRIES", "1"))
REMOTE_CONCURRENCY = int(os.environ.get("SF_CRAWLER_PREPROCESS_REMOTE_CONCURRENCY", "3"))
LLAMA_BASE_URL = os.environ.get("SF_CRAWLER_PREPROCESS_LLAMA_BASE_URL", "http://127.0.0.1:18085/v1").rstrip("/")
LLAMA_API_KEY = os.environ.get("SF_CRAWLER_PREPROCESS_LLAMA_API_KEY", "local")
LLAMA_MODEL = os.environ.get("SF_CRAWLER_PREPROCESS_LLAMA_MODEL", "qwen27b")
LLAMA_TIMEOUT = int(os.environ.get("SF_CRAWLER_PREPROCESS_LLAMA_TIMEOUT", str(TIMEOUT_SECONDS)))

CLEANUP_27B_BASE_URL = os.environ.get("SF_CRAWLER_CLEANUP_27B_BASE_URL", "http://127.0.0.1:18085/v1").rstrip("/")
CLEANUP_27B_API_KEY = os.environ.get("SF_CRAWLER_CLEANUP_27B_API_KEY", "local")
CLEANUP_27B_MODEL = os.environ.get("SF_CRAWLER_CLEANUP_27B_MODEL", "hermes-smallcode-qwen36-27b-mtp")
CLEANUP_27B_TIMEOUT = int(os.environ.get("SF_CRAWLER_CLEANUP_27B_TIMEOUT", "45"))
CLEANUP_27B_MAX_CHARS = int(os.environ.get("SF_CRAWLER_CLEANUP_27B_MAX_CHARS", "3500"))
CLEANUP_27B_MAX_TOKENS = int(os.environ.get("SF_CRAWLER_CLEANUP_27B_MAX_TOKENS", "1200"))

MINIMAX_BASE_URL = os.environ.get(
    "SF_CRAWLER_PREPROCESS_MINIMAX_BASE_URL",
    "https://api.minimaxi.com/v1",
).rstrip("/")
MINIMAX_API_KEY = os.environ.get("SF_CRAWLER_PREPROCESS_MINIMAX_API_KEY", "") or os.environ.get("MINIMAX_API_KEY", "")
MINIMAX_MODEL = os.environ.get(
    "SF_CRAWLER_PREPROCESS_MINIMAX_MODEL",
    os.environ.get("MINIMAX_MODEL", "MiniMax-M3"),
)
MINIMAX_TIMEOUT = int(os.environ.get("SF_CRAWLER_PREPROCESS_MINIMAX_TIMEOUT", "30"))
LLAMA_FALLBACK_TO_MINIMAX = os.environ.get(
    "SF_CRAWLER_PREPROCESS_LLAMA_FALLBACK_TO_MINIMAX",
    "0",
).strip().lower() not in {"0", "false", "no"}
WARMUP_ENABLED = os.environ.get("SF_CRAWLER_PREPROCESS_WARMUP", "0").strip().lower() not in {"0", "false", "no"}

# ─── 讯飞后端配置 ──────────────────────────────────────────────
XUNFEI_BASE_URL = os.environ.get("XUNFEI_PREPROCESS_BASE_URL", "https://maas-coding-api.cn-huabei-1.xf-yun.com/v2").rstrip("/")
XUNFEI_API_KEY = os.environ.get("XUNFEI_API_KEY", "")
XUNFEI_MODEL = os.environ.get("XUNFEI_PREPROCESS_MODEL", "astron-code-latest")
XUNFEI_TIMEOUT = int(os.environ.get("XUNFEI_PREPROCESS_TIMEOUT", "60"))


# ── 以下常量和函数曾用于 MLX 8B 模型，清理 8B 后保留为删减安全锚 ──


def preprocess_news_items(items: list[NewsItem], *, source_name: str = "") -> list[NewsItem]:
    """Run 8B preprocessing for items before they are inserted into news_data."""
    if not ENABLED or BATCH_MODE or not items:
        return items

    succeeded = 0
    failed = 0
    retries = 0
    for item in items:
        _, success, attempted_retry = _preprocess_news_item(item, source_name=source_name)
        retries += attempted_retry
        if success is True:
            succeeded += 1
        elif success is False:
            failed += 1
    logger.info(
        "8B crawler preprocess batch finished source=%s total=%d success=%d failed=%d retries=%d",
        source_name,
        len(items),
        succeeded,
        failed,
        retries,
    )
    return items


_WARMUP_DONE = False


def _maybe_warmup_local_model(*, force: bool = False) -> None:
    """启动后探测一次本地 OpenAI-compatible 模型是否存在，提前发现 model_missing。

    - 默认不启用（不影响在途调用）。
    - 通过环境变量 SF_CRAWLER_PREPROCESS_WARMUP=1 开启。
    - 仅探测，不发起实际推理请求。
    """
    global _WARMUP_DONE
    if _WARMUP_DONE and not force:
        return
    if BACKEND != "llama":
        _WARMUP_DONE = True
        return
    if not WARMUP_ENABLED and not force:
        _WARMUP_DONE = True
        return
    started = time.monotonic()
    ok = _openai_compatible_model_exists(LLAMA_BASE_URL, LLAMA_MODEL)
    elapsed = time.monotonic() - started
    if ok:
        logger.info(
            "local model warmup ok backend=%s base=%s model=%s elapsed=%.2fs",
            BACKEND, LLAMA_BASE_URL, LLAMA_MODEL, elapsed,
        )
    else:
        logger.error(
            "local model warmup FAILED backend=%s base=%s model=%s elapsed=%.2fs reason=model_missing",
            BACKEND, LLAMA_BASE_URL, LLAMA_MODEL, elapsed,
        )
    _WARMUP_DONE = True


def preprocess_news_item(item: NewsItem, *, source_name: str = "") -> NewsItem:
    if BATCH_MODE or not ENABLED:
        return item
    processed_item, _, _ = _preprocess_news_item(item, source_name=source_name)
    return processed_item


def _preprocess_news_item(item: NewsItem, *, source_name: str = "") -> tuple[NewsItem, bool | None, int]:
    if not ENABLED:
        return item, None, 0

    # 默认后台 warmup；可通过 SF_CRAWLER_PREPROCESS_WARMUP=1 同步预热
    if WARMUP_ENABLED or BACKEND == "llama":
        _maybe_warmup_local_model()

    source = item.source or source_name
    raw_text = item.content or item.title
    text = _compact_text(raw_text, source_name=source)
    input_profile = _build_preprocess_input_profile(item, raw_text=raw_text, compact_text=text, source_name=source)
    item.extra = dict(item.extra or {})
    item.extra["llm_preprocess_input_profile"] = input_profile
    if not text:
        return item, None, 0

    result, retries = _call_model(item.title, text, source)
    if not result:
        return item, False, retries
    result = _merge_explicit_source_codes(result, item.title, text)

    item.extra["llm_preprocess"] = result
    item.extra["llm_preprocess_8b"] = result  # Backward-compatible key for existing readers.
    item.extra["llm_preprocess_model"] = MODEL_NAME
    item.extra["llm_preprocess_model_name"] = MODEL_NAME
    item.extra["llm_preprocess_backend"] = BACKEND
    if BACKEND == "remote":
        item.extra["llm_preprocess_remote_base_url"] = REMOTE_BASE_URL
        item.extra["llm_preprocess_remote_model"] = REMOTE_MODEL
    elif BACKEND == "llama":
        item.extra["llm_preprocess_llama_base_url"] = LLAMA_BASE_URL
        item.extra["llm_preprocess_llama_model"] = LLAMA_MODEL
    elif BACKEND == "xunfei":
        item.extra["llm_preprocess_xunfei_base_url"] = XUNFEI_BASE_URL
        item.extra["llm_preprocess_xunfei_model"] = XUNFEI_MODEL

    if not item.category and isinstance(result.get("category"), str):
        item.category = result["category"].strip()[:80]

    if not item.stock_codes:
        codes = result.get("stock_codes")
        if isinstance(codes, list):
            item.stock_codes = [str(code) for code in codes]

    return item, True, retries


def _compact_text(text: str, *, source_name: str = "") -> str:
    compacted = _source_specific_preclean(text or "", source_name=source_name)
    return re.sub(r"\s+", " ", compacted).strip()[:MAX_CHARS]


def _source_specific_preclean(text: str, *, source_name: str = "") -> str:
    cleaned = str(text or "").replace("\x00", "")
    source = (source_name or "").lower()
    if "eastmoney" not in source and "东方财富" not in source:
        return cleaned

    # Eastmoney pages often include navigation/pagination/roadshow boilerplate
    # around the actual article. Keep this conservative: remove short exact
    # fragments that are known crawler noise, not financial facts.
    boilerplate_patterns = (
        r"北交所顶格打新居然只能中碎股",
        r"鸿蒙智行技术焕新发布会",
        r"文心Moment大会[·・]上海站",
        r"财经早知道[:：][^。]{0,80}",
        r"午间论市",
        r"首席连线丨[^。]{0,80}",
        r"债券知识通识[:：][^。]{0,80}",
        r"了解北交所知识 做理性投资者",
        r"市价委托那么多种，究竟怎么用[？?]",
        r"(?:^|\s)(?:1\s+2\s+3\s+4\s+5\s+6\s+7\s+8\s+9\s+10\s+11\s+12)(?:\s|$)",
    )
    for pattern in boilerplate_patterns:
        cleaned = re.sub(pattern, " ", cleaned)
    cleaned = re.sub(r"【全景路演】", " ", cleaned)
    return cleaned


def _build_preprocess_input_profile(
    item: NewsItem,
    *,
    raw_text: str,
    compact_text: str,
    source_name: str,
) -> dict[str, Any]:
    content = item.content or ""
    title = item.title or ""
    flags: list[str] = []
    if not content.strip() and title.strip():
        flags.append("title_only")
    if not compact_text.strip():
        flags.append("empty")
    if len(content.strip()) < 40 and title.strip():
        flags.append("short_content")
    if _looks_like_navigation_noise(raw_text):
        flags.append("navigation_noise")
    if len(raw_text or "") > MAX_CHARS:
        flags.append("truncated")

    if "empty" in flags:
        quality = "empty"
    elif "title_only" in flags:
        quality = "title_only"
    elif "navigation_noise" in flags:
        quality = "noisy"
    elif "short_content" in flags:
        quality = "short"
    else:
        quality = "normal"

    return {
        "source": source_name,
        "quality": quality,
        "flags": flags,
        "title_chars": len(title),
        "content_chars": len(content),
        "raw_chars": len(raw_text or ""),
        "compact_chars": len(compact_text or ""),
    }


def _looks_like_navigation_noise(text: str) -> bool:
    value = text or ""
    if re.search(r"(?:^|\s)1\s+2\s+3\s+4\s+5\s+6\s+7\s+8\s+9\s+10(?:\s|$)", value):
        return True
    noise_hits = sum(
        1
        for pattern in (
            r"全景路演",
            r"财经早知道",
            r"午间论市",
            r"首席连线",
            r"查看原文",
            r"展开全文",
        )
        if re.search(pattern, value)
    )
    return noise_hits >= 2


def clean_text_for_forwarding(text: str, *, source_name: str = "", enable_27b: bool = False) -> tuple[str, dict[str, Any]]:
    """Clean crawler text before reposting.

    The 27B pass is intentionally narrow: it may remove markup, mojibake-like
    noise, repeated boilerplate, and broken formatting, but it must not
    summarize or rewrite the investment substance.
    """
    original = text or ""
    deterministic = _deterministic_cleanup_text(original)
    metadata: dict[str, Any] = {
        "backend": "deterministic",
        "model": "",
        "changed": deterministic != original,
        "input_chars": len(original),
        "output_chars": len(deterministic),
    }
    if not enable_27b or not deterministic:
        return deterministic, metadata
    if not _needs_27b_cleanup(original, deterministic):
        metadata["skipped_27b"] = "clean_enough"
        return deterministic, metadata

    cleaned, model_meta = _call_27b_cleanup(deterministic[:CLEANUP_27B_MAX_CHARS], source_name)
    metadata.update(model_meta)
    if not cleaned:
        metadata["backend"] = "deterministic_fallback"
        return deterministic, metadata
    cleaned = _deterministic_cleanup_text(cleaned)
    if not _accept_27b_cleaned_text(deterministic, cleaned):
        metadata["backend"] = "deterministic_fallback"
        metadata["rejected_27b"] = True
        return deterministic, metadata
    metadata["backend"] = "27b"
    metadata["model"] = CLEANUP_27B_MODEL
    metadata["changed"] = cleaned != original
    metadata["output_chars"] = len(cleaned)
    return cleaned, metadata


def _deterministic_cleanup_text(text: str) -> str:
    cleaned = str(text or "").replace("\x00", "").replace("\ufffd", "")
    if re.search(r"%[0-9A-Fa-f]{2}", cleaned):
        cleaned = unquote(cleaned)
    cleaned = html.unescape(cleaned)

    def zsxq_entity(match: re.Match[str]) -> str:
        attrs = match.group(0)
        title_match = re.search(r'title=["\']([^"\']+)["\']', attrs)
        return html.unescape(unquote(title_match.group(1))) if title_match else ""

    cleaned = re.sub(r"<e\b[^>]*/>", zsxq_entity, cleaned, flags=re.I)
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"</p\s*>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    cleaned = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"\[(?:图片|图|查看原文|网页链接)\]\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"(?im)^\s*(?:展开全文|收起全文|查看原文|网页链接)\s*$", "", cleaned)
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    cleaned = re.sub(r" *\n *", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _needs_27b_cleanup(original: str, deterministic: str) -> bool:
    if deterministic != original:
        return True
    noise_patterns = (
        r"<[^>]+>",
        r"%[0-9A-Fa-f]{2}",
        r"&(?:nbsp|amp|lt|gt|quot);",
        r"\ufffd",
        r"(?m)^\s*(?:展开全文|收起全文|查看原文|网页链接)\s*$",
        r"\n{3,}",
    )
    if any(re.search(pattern, original) for pattern in noise_patterns):
        return True
    return any(len(line) > 600 for line in original.splitlines())


def _accept_27b_cleaned_text(original: str, cleaned: str) -> bool:
    if not cleaned:
        return False
    original_len = len(original.strip())
    cleaned_len = len(cleaned.strip())
    if original_len >= 200 and cleaned_len < max(80, int(original_len * 0.35)):
        return False
    return True


def _call_27b_cleanup(text: str, source_name: str) -> tuple[str | None, dict[str, Any]]:
    prompt = _build_27b_cleanup_prompt(text, source_name)
    payload = {
        "model": CLEANUP_27B_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": CLEANUP_27B_MAX_TOKENS,
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{CLEANUP_27B_BASE_URL}/chat/completions",
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {CLEANUP_27B_API_KEY}",
        },
        method="POST",
    )
    started = time.monotonic()
    response_text = ""
    try:
        with _preprocess_lock():
            with urllib.request.urlopen(req, timeout=CLEANUP_27B_TIMEOUT) as resp:
                response_text = resp.read().decode("utf-8")
        body = json.loads(response_text)
        choices = body.get("choices") or []
        content_text = choices[0].get("message", {}).get("content", "") if choices else ""
        parsed = _parse_json_object(content_text)
    except Exception as exc:
        logger.warning("27B crawler cleanup failed for %s: %s", source_name, exc)
        return None, {"cleanup_27b_error": type(exc).__name__}
    elapsed = time.monotonic() - started
    if not parsed:
        return None, {"cleanup_27b_error": "non_json", "elapsed": elapsed}
    cleaned = str(parsed.get("cleaned_text") or "").strip()
    if not cleaned:
        return None, {"cleanup_27b_error": "empty", "elapsed": elapsed}
    return cleaned, {
        "cleanup_27b_quality": parsed.get("quality", ""),
        "cleanup_27b_removed_noise": parsed.get("removed_noise", []),
        "elapsed": elapsed,
    }


def _build_27b_cleanup_prompt(text: str, source_name: str) -> str:
    return f"""/no_think
你是 Hermes 的 27B 发帖前文本清洗器，只做格式清洗，不做摘要、不做投资建议、不新增事实。
只输出 JSON 对象，禁止 markdown、代码块、解释文字。
字段：
cleaned_text：清洗后的完整原文。保留标题、正文、数字、股票代码、公司名、观点、时间和因果关系。
removed_noise：数组，列出删除的噪声类型，例如 html_tag、percent_encoding、duplicate_blank_line、boilerplate。
quality：ok、changed 或 low_confidence。

允许：
- 删除 HTML/XML/知识星球残留标签、百分号编码残留、乱码替换符、重复空行、展开全文/查看原文等无意义按钮文案。
- 修复段落换行和明显格式塌陷。

禁止：
- 概括、压缩、改写观点、改动股票代码、删除有效正文、增加结论。

<<<SOURCE>>>
{source_name}
<<<TEXT>>>
{text}
"""


def _call_model(title: str, content: str, source: str) -> tuple[dict[str, Any] | None, int]:
    if BACKEND == "remote":
        return _call_remote(title, content, source)
    if BACKEND == "xunfei":
        return _call_xunfei_preprocess(title, content, source)
    if BACKEND == "llama":
        return _call_llama(title, content, source)
    logger.warning("unknown preprocess backend=%s; using llama", BACKEND)
    return _call_llama(title, content, source)


def _call_xunfei_preprocess(title: str, content: str, source: str) -> tuple[dict[str, Any] | None, int]:
    """讯飞 Astron Code 后端 — OpenAI 兼容 API，失败时 raise 由上层 fallback 处理。"""
    if not XUNFEI_API_KEY:
        logger.warning("xunfei backend skipped: XUNFEI_API_KEY not configured")
        return None, 0

    system_prompt = "You are a JSON output engine. Output ONLY valid JSON. No thinking, no reasoning, no markdown. Reply with the JSON object only."
    user_prompt = _build_preprocess_prompt(title, content, source)

    payload = {
        "model": XUNFEI_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": 4096,
        "temperature": 0,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{XUNFEI_BASE_URL}/chat/completions",
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {XUNFEI_API_KEY}",
        },
        method="POST",
    )

    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=XUNFEI_TIMEOUT) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        logger.warning("xunfei backend failed for %s: %s", source, exc)
        raise  # raise 让上层 fallback 处理

    choices = body.get("choices") or []
    if not choices:
        raise RuntimeError(f"xunfei backend returned no choices for {source}")
    content_text = choices[0].get("message", {}).get("content", "")
    if not content_text:
        raise RuntimeError(f"xunfei backend returned empty content for {source}")

    parsed = json.loads(content_text)
    if not isinstance(parsed, dict):
        raise RuntimeError(f"xunfei backend returned non-dict for {source}: {type(parsed).__name__}")

    elapsed = time.monotonic() - started
    logger.debug(
        "xunfei preprocess succeeded elapsed=%.3fs source=%s content_len=%d",
        elapsed, source, len(content),
    )
    return _normalize_result(parsed), 0


def _call_openai_compatible_json(
    *,
    base_url: str,
    api_key: str,
    model: str,
    timeout: int,
    title: str,
    content: str,
    source: str,
    max_model_missing_retries: int = 2,
    response_format: str | None = "json",
) -> tuple[dict[str, Any] | None, str | None, str, float]:
    prompt = _build_preprocess_prompt(title, content, source)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a JSON output engine. Output ONLY valid JSON. No thinking, no reasoning, no markdown. Reply with the JSON object only."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
    }
    if response_format == "json":
        payload["response_format"] = {"type": "json_object"}
    elif response_format == "schema":
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "crawler_preprocess",
                "strict": True,
                "schema": _JSON_SCHEMA,
            },
        }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    response_text = ""
    started = time.monotonic()
    attempt = 0
    last_reason: str | None = None
    last_summary = ""
    backoff_plan = (2.0, 6.0)
    while True:
        attempt += 1
        response_text = ""
        attempt_started = time.monotonic()
        try:
            with _preprocess_lock():
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    response_text = resp.read().decode("utf-8")
            body = json.loads(response_text)
        except TimeoutError:
            last_reason = "timeout"
            last_summary = ""
        except urllib.error.HTTPError as exc:
            summary = ""
            try:
                summary = _summarize_model_output(exc.read().decode("utf-8", errors="replace"))
            except Exception:
                pass
            last_summary = summary
            # 明确识别模型缺失：HTTP 404 + body 提示模型问题
            if exc.code == 404 and _model_missing_signal(summary, model):
                last_reason = "model_missing"
            elif exc.code == 404:
                last_reason = "request_404"
            else:
                last_reason = "request"
        except urllib.error.URLError as exc:
            last_reason = "timeout" if _is_timeout_error(exc) else "request"
            last_summary = str(exc)
        except json.JSONDecodeError as exc:
            last_reason = "non_json"
            last_summary = _summarize_model_output(response_text or str(exc))
        else:
            choices = body.get("choices") or []
            if not choices:
                last_reason = "no_choices"
                last_summary = _summarize_model_output(response_text)
            else:
                content_text = choices[0].get("message", {}).get("content", "")
                parsed = _parse_json_object(content_text or "")
                if not parsed:
                    last_reason = "non_json"
                    last_summary = _summarize_model_output(content_text or "")
                else:
                    return parsed, None, "", time.monotonic() - started

        # 仅对 model_missing 走指数退避重试，重试前确认模型是否存在
        if last_reason == "model_missing" and attempt <= max_model_missing_retries:
            wait_seconds = backoff_plan[attempt - 1] if attempt - 1 < len(backoff_plan) else 6.0
            logger.warning(
                "model_missing retrying base=%s model=%s attempt=%d/%d wait=%.1fs summary=%r",
                base_url, model, attempt, max_model_missing_retries, wait_seconds, last_summary,
            )
            # 重试前先探测一次，模型若仍不在则提前返回 fail-fast
            if not _openai_compatible_model_exists(base_url, model):
                logger.error(
                    "model_missing giveup base=%s model=%s attempts=%d after=%.2fs",
                    base_url, model, attempt, time.monotonic() - started,
                )
                return None, "model_missing", last_summary, time.monotonic() - started
            time.sleep(wait_seconds)
            continue

        return None, last_reason, last_summary, time.monotonic() - started


def _call_llama(title: str, content: str, source: str) -> tuple[dict[str, Any] | None, int]:
    parsed, failure_reason, output_summary, elapsed = _call_openai_compatible_json(
        base_url=LLAMA_BASE_URL,
        api_key=LLAMA_API_KEY,
        model=LLAMA_MODEL,
        timeout=LLAMA_TIMEOUT,
        title=title,
        content=content,
        source=source,
        response_format="json",
    )
    if parsed:
        logger.debug(
            "crawler preprocess llama succeeded elapsed=%.3fs source=%s content_len=%d",
            elapsed,
            source,
            len(content),
        )
        return _normalize_result(parsed), 0
    logger.warning(
        "crawler preprocess llama failed for %s reason=%s elapsed=%.2fs output=%r",
        source,
        failure_reason,
        elapsed,
        output_summary,
    )
    if LLAMA_FALLBACK_TO_MINIMAX and failure_reason != "model_missing":
        logger.warning("llama backend failed for %s; falling back to minimax", source)
        fallback_result, fallback_retries = _call_minimax(title, content, source)
        if fallback_result:
            return fallback_result, 1 + fallback_retries
    elif failure_reason == "model_missing":
        logger.error(
            "local_model_missing skip-fallback source=%s model=%s base=%s",
            source, LLAMA_MODEL, LLAMA_BASE_URL,
        )
    return None, 1


def _call_minimax(title: str, content: str, source: str) -> tuple[dict[str, Any] | None, int]:
    if not MINIMAX_API_KEY:
        logger.warning("minimax fallback skipped: MINIMAX_API_KEY not configured")
        return None, 0
    parsed, failure_reason, output_summary, elapsed = _call_openai_compatible_json(
        base_url=MINIMAX_BASE_URL,
        api_key=MINIMAX_API_KEY,
        model=MINIMAX_MODEL,
        timeout=MINIMAX_TIMEOUT,
        title=title,
        content=content,
        source=source,
    )
    if parsed:
        logger.debug(
            "minimax fallback succeeded elapsed=%.3fs source=%s content_len=%d",
            elapsed, source, len(content),
        )
        return _normalize_result(parsed), 0
    logger.warning(
        "minimax fallback failed for %s reason=%s output=%r",
        source, failure_reason, output_summary,
    )
    return None, 1


def _call_remote(title: str, content: str, source: str) -> tuple[dict[str, Any] | None, int]:
    """远程 LLM API 后端：使用 OpenAI-compatible API（如 DeepSeek）。
    超时 10-15s、重试 1 次；失败直接返回 None，不阻塞入库。
    """
    if not REMOTE_BASE_URL or not REMOTE_API_KEY or not REMOTE_MODEL:
        logger.warning("remote backend missing config: base_url=%s model=%s has_key=%s", bool(REMOTE_BASE_URL), REMOTE_MODEL, bool(REMOTE_API_KEY))
        return None, 0

    prompt = _build_preprocess_prompt(title, content, source)
    url = f"{REMOTE_BASE_URL}/chat/completions"
    payload = {
        "model": REMOTE_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "response_format": {"type": "json_object"},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {REMOTE_API_KEY}",
        },
        method="POST",
    )

    retries = 0
    started = time.monotonic()
    for attempt in range(REMOTE_MAX_RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=REMOTE_TIMEOUT) as resp:
                response_text = resp.read().decode("utf-8")
            body = json.loads(response_text)
            choices = body.get("choices") or []
            if not choices:
                logger.warning("remote backend returned no choices for %s", source)
                continue
            message = choices[0].get("message", {})
            content_text = message.get("content", "")
            parsed = _parse_json_object(content_text)
            if not parsed:
                logger.warning("remote backend returned non-json for %s output=%r", source, _summarize_model_output(content_text))
                continue
            elapsed = time.monotonic() - started
            logger.debug(
                "remote preprocess succeeded elapsed=%.3fs source=%s content_len=%d",
                elapsed, source, len(content),
            )
            return _normalize_result(parsed), retries
        except TimeoutError:
            retries += 1
            logger.warning("remote backend timeout for %s attempt=%d/%d", source, attempt + 1, REMOTE_MAX_RETRIES + 1)
        except urllib.error.HTTPError as exc:
            retries += 1
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            logger.warning("remote backend HTTP error for %s status=%s body=%r", source, exc.code, err_body)
            if exc.code >= 500 and attempt < REMOTE_MAX_RETRIES:
                continue
            break
        except Exception as exc:
            retries += 1
            logger.warning("remote backend request failed for %s: %s", source, exc)
            if attempt < REMOTE_MAX_RETRIES:
                continue
            break

    logger.warning("remote backend failed for %s after %d attempts", source, retries)
    return None, retries


def _build_preprocess_prompt(title: str, content: str, source: str) -> str:
    return f"""/no_think
你是 Hermes 的 8B 爬虫入库前预处理器，只做结构化，不做投资建议。
只输出一个 JSON 对象；禁止 markdown、代码块、解释文字。
必须包含以下字段：
category：必填字符串，禁止为空；只能从 ["市场热点","行业资讯","政策宏观","公司公告","科技","金融","研报摘要","宏观经济","个股分析","交易策略","其他"] 中选择最匹配的一项。
summary：必填字符串，20-120 个中文字符；提炼核心信息，不要重复标题；若内容不足 20 字则如实概括。
stock_codes：字符串数组，只输出纯数字 A 股代码（如 "600519"），不含 .SZ/.SH/.BJ 后缀；去重，最多 8 个，只输出最相关的股票代码；无代码则输出空数组 []；禁止输出公司名称。
keywords：必填字符串数组，2-6 个；必须简洁、去重；禁止重复同义词；若无法提取则输出 ["无特定关键词"]。
relevance：必填整数 1-5；1=无关，2=低相关，3=中等，4=高相关，5=核心相关；不要输出 0-100 分。
sentiment：必填字符串；只能是 positive、neutral_positive、neutral、neutral_negative、negative 之一。

示例1：
输入标题：农业农村部修订生猪产能调控方案
输出：{{"category":"政策宏观","summary":"农业农村部修订生猪产能调控方案，明确规模猪场保有量等目标，用于稳定生猪供给和价格预期。","stock_codes":[],"keywords":["农业农村部","生猪产能","政策调控"],"relevance":3,"sentiment":"neutral"}}

示例2：
输入标题：某公司一季报利润大增
输出：{{"category":"公司公告","summary":"公司披露一季报，利润同比大幅增长，业绩改善信号明确，但仍需结合估值和后续订单验证。","stock_codes":["600000"],"keywords":["一季报","利润增长","公司公告"],"relevance":4,"sentiment":"positive"}}

<<<SOURCE>>>
{source}
<<<TITLE>>>
{title}
<<<CONTENT>>>
{content}
"""




def _is_timeout_error(exc: urllib.error.URLError) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, TimeoutError) or "timed out" in str(reason).lower()


def _openai_compatible_model_exists(base_url: str, model: str, *, probe_timeout: int = 5) -> bool:
    """Probe OpenAI-compatible /v1/models."""
    if not model:
        return False
    url = f"{(base_url or '').rstrip('/')}/models"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=probe_timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(body)
        names = set()
        for item in parsed.get("data", []) or []:
            if isinstance(item, dict):
                name = item.get("id") or item.get("model") or item.get("name")
                if name:
                    names.add(name)
        if model in names:
            return True
        logger.warning("local_model_missing probe base=%s model=%s available=%s", base_url, model, sorted(names))
        return False
    except Exception as exc:
        logger.warning("local_model_missing probe failed base=%s model=%s err=%s", base_url, model, exc)
        return False


def _model_missing_signal(body_text: str, model: str) -> bool:
    """判断 HTTP 错误体是否指向模型不存在。"""
    lowered = (body_text or "").lower()
    if not lowered:
        return False
    model_lc = (model or "").lower()
    needles = (
        "model not found",
        "model '" + model_lc + "'",
        'model "' + model_lc + '"',
        "model not exist",
        "no such model",
        "model does not exist",
        "unknown model",
    )
    return any(needle in lowered for needle in needles)


def _summarize_model_output(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:200]


@contextmanager
def _preprocess_lock():
    """全局文件锁 + 持有者 PID/路径日志，便于排查僵死/卡锁。

    当 SF_CRAWLER_PREPROCESS_ENABLED=0 时跳过 flock，作为兜底闸门防止任
    何调用方绕过模块级 ENABLED 检查后仍串行等锁拖垮 wrapper（cron 420s
    超时根因）。调用点（preprocess_news_items / _preprocess_news_item）
    本应在上游短路；这里是最后一道防线。
    """
    pid = os.getpid()
    if not ENABLED:
        logger.debug("preprocess_lock skipped pid=%s reason=disabled", pid)
        yield
        return
    wait_started = time.monotonic()
    try:
        lock_file = open(LOCK_PATH, "w", encoding="utf-8")
    except FileNotFoundError:
        # 确保父目录存在
        parent = os.path.dirname(LOCK_PATH) or "/tmp"
        try:
            os.makedirs(parent, exist_ok=True)
        except Exception:
            pass
        lock_file = open(LOCK_PATH, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        wait_ms = (time.monotonic() - wait_started) * 1000.0
        # 写入持有者 PID，便于互查
        try:
            lock_file.seek(0)
            lock_file.truncate()
            lock_file.write(f"pid={pid}\nacquired_at={time.time():.3f}\n")
            lock_file.flush()
        except Exception:
            pass
        if wait_ms >= 1000:
            logger.info(
                "preprocess_lock acquired after wait pid=%s path=%s wait_ms=%.1f",
                pid, LOCK_PATH, wait_ms,
            )
        else:
            logger.debug(
                "preprocess_lock acquired pid=%s path=%s wait_ms=%.1f",
                pid, LOCK_PATH, wait_ms,
            )
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    finally:
        try:
            lock_file.close()
        except Exception:
            pass


def _parse_json_object(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()
    match = re.search(r"\{.*\}", cleaned, re.S)
    if match:
        cleaned = match.group(0)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        code_repaired = _quote_unquoted_stock_code_numbers(cleaned)
        if code_repaired != cleaned:
            try:
                parsed = json.loads(code_repaired)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                return parsed
        return _repair_truncated_json(cleaned)
    return parsed if isinstance(parsed, dict) else None


def _quote_unquoted_stock_code_numbers(text: str) -> str:
    """Repair model outputs that place bare six-digit codes inside stock_codes."""

    def repair_array(match: re.Match[str]) -> str:
        prefix = match.group(1)
        body = match.group(2)
        items = []
        for raw_item in body.split(","):
            item = raw_item.strip()
            if re.fullmatch(r"\d{6}", item):
                items.append(f'"{item}"')
            else:
                items.append(raw_item.strip())
        return f"{prefix}[{','.join(items)}]"

    return re.sub(r'("stock_codes"\s*:\s*)\[(.*?)\]', repair_array, text, flags=re.S)


def _repair_truncated_json(text: str) -> dict[str, Any] | None:
    """Conservatively repair JSON truncated at the tail."""
    candidate = text.strip()
    if not candidate:
        return None

    start = candidate.find("{")
    if start < 0:
        return None
    candidate = candidate[start:].strip()

    stack: list[str] = []
    in_string = False
    escaped = False
    for char in candidate:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char in "{[":
            stack.append(char)
        elif char in "}]":
            if not stack:
                return None
            opener = stack.pop()
            if (opener, char) not in (("{", "}"), ("[", "]")):
                return None

    if not stack and not in_string:
        return None

    if candidate.rstrip().endswith(":"):
        return None

    if in_string:
        if escaped:
            candidate = candidate.rstrip("\\")
        candidate += '"'

    candidate = candidate.rstrip()
    if candidate.endswith(","):
        candidate = candidate.rstrip(", \t\r\n")

    closers = {"{": "}", "[": "]"}
    candidate += "".join(closers[opener] for opener in reversed(stack))
    candidate = _quote_unquoted_stock_code_numbers(candidate)

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _normalize_result(result: dict[str, Any]) -> dict[str, Any]:
    stock_codes = result.get("stock_codes")
    keywords = result.get("keywords")
    category = str(result.get("category") or "").strip()
    if category not in CATEGORY_CANDIDATES:
        category = "其他"
    summary = str(result.get("summary") or "").strip()[:120] or DEFAULT_SUMMARY
    normalized_stock_codes = list(dict.fromkeys(_normalize_stock_codes(stock_codes)))[:8]
    normalized_keywords = list(dict.fromkeys(_normalize_string_list(keywords)))[:6] or DEFAULT_KEYWORDS
    relevance = _normalize_relevance(result.get("relevance"))
    return {
        "category": category,
        "summary": summary,
        "stock_codes": normalized_stock_codes,
        "keywords": normalized_keywords,
        "relevance": relevance,
        "relevance_score": RELEVANCE_SCALE[relevance],
        "sentiment": _normalize_sentiment(result.get("sentiment")),
    }


def _normalize_string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [part.strip() for part in re.split(r"[,，、\\s]+", value) if part.strip()]
    if not isinstance(value, Iterable):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _normalize_relevance(value: Any) -> int:
    if isinstance(value, str):
        text = value.strip()
        if text in RELEVANCE_LABELS:
            return RELEVANCE_LABELS[text]
        lowered = text.lower().replace("-", "_")
        if lowered in RELEVANCE_LABELS:
            return RELEVANCE_LABELS[lowered]
    try:
        score = int(float(value))
    except (TypeError, ValueError):
        return 3
    if score <= 5:
        return max(1, min(5, score))
    if score >= 90:
        return 5
    if score >= 70:
        return 4
    if score >= 45:
        return 3
    if score >= 20:
        return 2
    return 1


def _normalize_sentiment(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "neutral"
    lowered = raw.lower().replace("-", "_").replace(" ", "_")
    if lowered in SENTIMENT_ENUM:
        return lowered
    if raw in SENTIMENT_ALIASES:
        return SENTIMENT_ALIASES[raw]
    if lowered in SENTIMENT_ALIASES:
        return SENTIMENT_ALIASES[lowered]
    if any(term in raw for term in ("利好", "看多", "积极", "超预期", "增长")):
        return "positive"
    if any(term in raw for term in ("利空", "看空", "消极", "下滑", "风险")):
        return "negative"
    if "偏多" in raw:
        return "neutral_positive"
    if "偏空" in raw:
        return "neutral_negative"
    return "neutral"


def _normalize_stock_codes(value: Any) -> list[str]:
    name_to_code, valid_codes = _load_stock_basic_code_cache()
    normalized: list[str] = []
    seen: set[str] = set()
    for item in _normalize_string_list(value):
        code = _extract_six_digit_code(item)
        if code:
            if valid_codes and code not in valid_codes:
                continue
        else:
            code = _lookup_stock_name_code(item, name_to_code)
            if not code:
                continue
        if code not in seen:
            seen.add(code)
            normalized.append(code)
    return normalized


def _merge_explicit_source_codes(result: dict[str, Any], title: str, content: str) -> dict[str, Any]:
    explicit_codes = _extract_explicit_a_share_codes(f"{title}\n{content}")
    if not explicit_codes:
        return result
    merged = dict(result)
    model_codes = _normalize_stock_codes(merged.get("stock_codes"))
    merged["stock_codes"] = list(dict.fromkeys(explicit_codes + model_codes))[:8]
    return merged


def _extract_explicit_a_share_codes(text: str) -> list[str]:
    codes: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"\b(?:(?:SH|SZ|BJ)(\d{6})|(\d{6})\.(?:SH|SZ|BJ))\b", str(text or "").upper()):
        code = match.group(1) or match.group(2)
        if code and code not in seen:
            seen.add(code)
            codes.append(code)
    return codes


def _extract_six_digit_code(value: Any) -> str:
    text = str(value or "").strip().upper()
    match = re.fullmatch(r"(?:SH|SZ|BJ)?(\d{6})(?:\.(?:SH|SZ|BJ))?", text)
    return match.group(1) if match else ""


def _lookup_stock_name_code(value: Any, name_to_code: dict[str, str]) -> str:
    text = _normalize_stock_name(value)
    if not text:
        return ""
    code = name_to_code.get(text)
    if code:
        return code
    return name_to_code.get(_strip_company_suffix(text), "")


def _normalize_stock_name(value: Any) -> str:
    return re.sub(r"[\s　()（）【】\\[\\]{}<>《》]+", "", str(value or "").strip())


def _strip_company_suffix(value: str) -> str:
    suffixes = (
        "集团股份有限公司",
        "股份有限公司",
        "集团有限公司",
        "控股有限公司",
        "有限公司",
        "集团",
        "控股",
    )
    for suffix in suffixes:
        if value.endswith(suffix) and len(value) > len(suffix):
            return value[: -len(suffix)]
    return value


@lru_cache(maxsize=1)
def _load_stock_basic_code_cache() -> tuple[dict[str, str], set[str]]:
    name_to_code: dict[str, str] = {}
    valid_codes: set[str] = set()
    try:
        import psycopg

        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT ts_code, symbol, name
                    FROM public.stock_basic
                    WHERE name IS NOT NULL AND name <> ''
                    """
                )
                for ts_code, symbol, name in cur.fetchall():
                    code = _extract_six_digit_code(symbol) or _extract_six_digit_code(ts_code)
                    stock_name = _normalize_stock_name(name)
                    if not code:
                        continue
                    valid_codes.add(code)
                    if stock_name:
                        name_to_code[stock_name] = code
                        stripped_name = _strip_company_suffix(stock_name)
                        if stripped_name:
                            name_to_code[stripped_name] = code
    except Exception as exc:
        logger.warning("failed to load public.stock_basic code cache: %s", exc)
    return name_to_code, valid_codes
