#!/usr/bin/env python3
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Any, Iterable

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    import psycopg
    _USE_PSYCOPG3 = True
except ModuleNotFoundError:  # pragma: no cover
    import psycopg2 as psycopg
    _USE_PSYCOPG3 = False

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.llm.caller import call_llm

try:
    from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score
except ModuleNotFoundError:
    from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score

from skills.SupremeFormless.core.settings import get_db_url

LOGGER = logging.getLogger("xingxuan")


def read_env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        LOGGER.warning("环境变量 %s=%r 非法，回退默认值 %s", name, raw, default)
        return default
    return max(minimum, value)


def read_env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        LOGGER.warning("环境变量 %s=%r 非法，回退默认值 %s", name, raw, default)
        return default
    return max(minimum, value)


# Removed hard-coded DB_DSN; use get_db_url() from core.settings
SOURCE_NAMES = ("知识星球", "韭研公社")
SOURCE_NAME = " + ".join(SOURCE_NAMES)
# LLM via skills.SupremeFormless.core.llm.caller (fallback chain + retry built in)
LLM_MAX_CONCURRENCY = read_env_int("LLM_MAX_CONCURRENCY", 8, minimum=1)
LLM_CIRCUIT_RETRY_LIMIT = read_env_int("XINGXUAN_LLM_CIRCUIT_RETRIES", 2, minimum=0)
LLM_CIRCUIT_RETRY_PADDING_SECONDS = read_env_float(
    "XINGXUAN_LLM_CIRCUIT_RETRY_PADDING_SECONDS",
    1.0,
    minimum=0.0,
)
DRY_RUN_MAX_RECORDS = read_env_int("XINGXUAN_DRY_RUN_MAX_RECORDS", 20, minimum=1)
# ── P0-2：冷缓存大批量保护 ──
XINGXUAN_LLM_LARGE_BATCH_THRESHOLD = read_env_int("XINGXUAN_LLM_LARGE_BATCH_THRESHOLD", 100, minimum=10)
XINGXUAN_LLM_LARGE_BATCH_CONCURRENCY = read_env_int("XINGXUAN_LLM_LARGE_BATCH_CONCURRENCY", 4, minimum=1)
XINGXUAN_LLM_BATCH_SIZE = read_env_int("XINGXUAN_LLM_BATCH_SIZE", 80, minimum=10)
XINGXUAN_LLM_BATCH_TIMEOUT_SEC = read_env_int("XINGXUAN_LLM_BATCH_TIMEOUT_SEC", 600, minimum=30)
XINGXUAN_LLM_TOTAL_DEADLINE_SEC = read_env_int("XINGXUAN_LLM_TOTAL_DEADLINE_SEC", 1200, minimum=60)
# ── P1-1：跨日语义缓存 ──
XINGXUAN_SEMANTIC_CACHE_DAYS = read_env_int("XINGXUAN_SEMANTIC_CACHE_DAYS", 5, minimum=0)
# ── P1-3：heartbeat 间隔 ──
XINGXUAN_HEARTBEAT_INTERVAL_SEC = read_env_int("XINGXUAN_HEARTBEAT_INTERVAL_SEC", 30, minimum=5)
# ── P2-3: LLM 前 topN 预选截断（朱雀星选优化方案落地） ──
# 设计说明:
#   - 默认开启 50 条预选截断,目标是把 LLM 调用量从 ~500 降到 ~50,
#     规避 1200s/1800s LLM 超时风险(参见朱雀方案 zhuque-xingxuan-optimize-plan)。
#   - 排序为快速规则打分,不调 LLM、不查额外 DB,仅丢弃 50 名之后的低分记录。
#   - 截断动作在 main() 中会输出 INFO 日志(top50 预选截断: N -> M),
#     便于运维侧审计。
#   - 通过环境变量 XINGXUAN_TOP_INFO_LIMIT 可调阈值,设 0 关闭截断回退全量。
XINGXUAN_TOP_INFO_LIMIT = read_env_int("XINGXUAN_TOP_INFO_LIMIT", 50, minimum=0)
WORKSPACE_DIR = Path(os.environ.get("OPENCLAW_WORKSPACE", "/Users/loyuruan/.hermes/workspace"))
REPORT_DIR = WORKSPACE_DIR / "logs" / "supremeformless" / "xingxuan"
ANALYSIS_CACHE_DIR = REPORT_DIR / "cache"
ANALYSIS_CACHE_VERSION = 1
ANALYSIS_CACHE_LOCK = threading.Lock()
# TODO(P2-2)：缓存治理工具 — cache_inspect.py
# 提供查看某日期 cache 行数、坏行、fallback 行、首末写入时间、重复 news_id
# 提供从部分 cache 续跑的 dry-run 检查
HIGH_VALUE_THRESHOLD = 70
MIN_LISTING_DAYS = 60
DRY_RUN_MODE = False


@dataclass
class NewsRecord:
    news_id: int
    title: str
    content: str
    stock_codes: list[str]
    stock_names: list[str]
    author: str
    pub_date: date
    source: str = ""


@dataclass
class InfoAnalysis:
    news: NewsRecord
    summary: str
    logic: str
    score: float
    evidence: str
    timeliness: str
    rationale: str
    llm_fallback: bool = False
    fallback_reason: str = ""
    # P1-1：跨日语义缓存标记
    cache_reuse: str = ""  # "" | "exact" | "semantic_cross_day"


@dataclass
class StockCandidate:
    ts_code: str
    name: str
    info_scores: list[float] = field(default_factory=list)
    info_reasons: list[str] = field(default_factory=list)
    pnl_score: float = 0.0
    pnl_level: str = ""
    composite_score: float = 0.0

    @property
    def info_score(self) -> float:
        return round(mean(self.info_scores), 2) if self.info_scores else 0.0

    @property
    def recommendation_reason(self) -> str:
        return "；".join(reason for reason in self.info_reasons[:2] if reason)


@dataclass
class GroupBSelection:
    ts_code: str
    name: str
    pnl_score: float
    pnl_level: str
    info_score: float
    composite_score: float
    analysis: InfoAnalysis
    has_stock: bool = True


class XingxuanError(RuntimeError):
    """业务执行异常。"""


class ModelResponseError(XingxuanError):
    """模型响应异常。"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="星选分析器")
    parser.add_argument(
        "--date",
        dest="target_date",
        help="指定分析日期，格式 YYYY-MM-DD；不传则默认读取过去24小时。",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只输出报告，不写入 logs/supremeformless/xingxuan 目录。",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="日志级别，默认 INFO。",
    )
    return parser.parse_args()


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def resolve_target_date(raw: str | None) -> date:
    if not raw:
        return date.today()
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError as exc:
        raise XingxuanError(f"无效日期格式: {raw}，请使用 YYYY-MM-DD。") from exc


def coerce_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            pass
        text = text.strip("{}")
        items: list[str] = []
        for part in re.split(r"[,，;；\s]+", text):
            cleaned = part.strip().strip('"').strip("'")
            if cleaned:
                items.append(cleaned)
        return items
    return [str(value).strip()] if str(value).strip() else []


_STOCK_CODE_PATTERN = re.compile(
    r"(?i)\b(?:SH|SZ|BJ)?((?:00|30|60|68|83|87|43|92)\d{4})(?:\.(?:SH|SZ|BJ))?\b"
)


def extract_stock_codes_from_text(text: str) -> list[str]:
    """从标题/正文兜底提取 A 股代码，返回 ts_code 格式。"""
    codes: list[str] = []
    seen: set[str] = set()
    for match in _STOCK_CODE_PATTERN.finditer(text or ""):
        ts_code = normalize_ts_code(match.group(0))
        if not ts_code:
            ts_code = normalize_ts_code(match.group(1))
        if ts_code and ts_code not in seen:
            seen.add(ts_code)
            codes.append(ts_code)
    return codes


def normalize_record_stock_codes(record: NewsRecord) -> NewsRecord:
    if record.stock_codes:
        return record
    extracted = extract_stock_codes_from_text(f"{record.title} {record.content}")
    if extracted:
        record.stock_codes = extracted
    return record


def connect_db():
    dsn = get_db_url()
    if _USE_PSYCOPG3:
        return psycopg.connect(dsn)
    return psycopg.connect(dsn)


def fetch_news_records(target_date: date) -> list[NewsRecord]:
    sql = """
        SELECT
            id,
            COALESCE(source, ''),
            COALESCE(title, ''),
            COALESCE(content, ''),
            stock_codes,
            stock_names,
            COALESCE(author, ''),
            COALESCE(pub_date::date, created_at::date)
        FROM public.news_data
        WHERE source = ANY(%s)
          AND COALESCE(pub_date::date, created_at::date) = %s
        ORDER BY COALESCE(pub_date, created_at) ASC, id ASC
    """
    records: list[NewsRecord] = []
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (list(SOURCE_NAMES), target_date))
            for row in cur.fetchall():
                news_id, source, title, content, stock_codes, stock_names, author, pub_date = row
                records.append(
                    normalize_record_stock_codes(
                        NewsRecord(
                            news_id=int(news_id),
                            title=title or "",
                            content=content or "",
                            stock_codes=coerce_list(stock_codes),
                            stock_names=coerce_list(stock_names),
                            author=author or "",
                            pub_date=pub_date,
                            source=source or "",
                        )
                    )
                )
    finally:
        conn.close()
    LOGGER.info("读取到 %s 条 %s 记录，日期=%s", len(records), SOURCE_NAME, target_date)
    return records


def fetch_news_records_24h() -> list[NewsRecord]:
    """读取过去24小时 知识星球 + 韭研公社 的记录"""
    end_at = datetime.now()
    start_at = end_at - timedelta(hours=24)
    sql = """
        SELECT
            id,
            COALESCE(source, ''),
            COALESCE(title, ''),
            COALESCE(content, ''),
            stock_codes,
            stock_names,
            COALESCE(author, ''),
            COALESCE(pub_date::date, created_at::date)
        FROM public.news_data
        WHERE source = ANY(%s)
          AND COALESCE(pub_date, created_at) >= %s
          AND COALESCE(pub_date, created_at) < %s
        ORDER BY COALESCE(pub_date, created_at) ASC, id ASC
    """
    records: list[NewsRecord] = []
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (list(SOURCE_NAMES), start_at, end_at))
            for row in cur.fetchall():
                news_id, source, title, content, stock_codes, stock_names, author, pub_date = row
                records.append(
                    normalize_record_stock_codes(
                        NewsRecord(
                            news_id=int(news_id),
                            title=title or "",
                            content=content or "",
                            stock_codes=coerce_list(stock_codes),
                            stock_names=coerce_list(stock_names),
                            author=author or "",
                            pub_date=pub_date,
                            source=source or "",
                        )
                    )
                )
    finally:
        conn.close()
    LOGGER.info("读取到 %s 条过去24小时 %s 记录（%s ~ %s）", len(records), SOURCE_NAME, start_at, end_at)
    return records


_INFO_ANALYSIS_SCHEMA: dict[str, type | tuple[type, ...]] = {
    "summary": str,
    "logic": str,
    "evidence": str,
    "timeliness": str,
    "score": (int, float),
    "rationale": str,
}


def default_info_payload(record: NewsRecord, reason: str) -> dict[str, Any]:
    text = f"{record.title} {record.content}".strip()
    return {
        "summary": (record.title or text[:60] or "模型输出不可用")[:120],
        "logic": "模型输出 JSON 无效，已使用默认值，需人工复核。",
        "evidence": "未明显给出",
        "timeliness": "未校验",
        "score": 0,
        "rationale": f"模型输出解析/校验失败: {reason[:120]}",
        "_fallback_reason": str(reason)[:300],
    }


def validate_info_payload(payload: dict[str, Any]) -> tuple[bool, str]:
    missing = [key for key in _INFO_ANALYSIS_SCHEMA if key not in payload]
    if missing:
        return False, f"缺少字段: {', '.join(missing)}"
    for key, expected_type in _INFO_ANALYSIS_SCHEMA.items():
        if not isinstance(payload.get(key), expected_type):
            return False, f"字段 {key} 类型错误: {type(payload.get(key)).__name__}"
    return True, ""


def extract_json_object(text: str) -> dict[str, Any]:
    content = (text or "").strip()
    if not content:
        raise ModelResponseError("模型返回为空。")
    try:
        data = json.loads(content)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError as exc:
        LOGGER.debug("模型原始响应不是纯 JSON，将尝试抽取 JSON 片段: %s", exc)

    candidates: list[str] = []
    code_blocks = re.findall(
        r"```(?:json)?\s*(.*?)\s*```",
        content,
        re.DOTALL | re.IGNORECASE,
    )
    for block in code_blocks:
        candidates.extend(_extract_balanced_json_objects(block))
    candidates.extend(_extract_balanced_json_objects(content))

    if not candidates:
        # 尝试截断 JSON 修复：模型因 max_tokens 截断导致 JSON 不完整
        repaired = _try_repair_truncated_json(content)
        if repaired is not None:
            LOGGER.debug("截断 JSON 修复成功")
            candidates.append(repaired)

    if not candidates:
        raise ModelResponseError(f"模型返回非 JSON: {content[:200]}")

    last_error: json.JSONDecodeError | None = None
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError as exc:
            last_error = exc
            continue
        if isinstance(data, dict):
            return data
        raise ModelResponseError("模型返回 JSON 不是对象。")
    raise ModelResponseError(f"模型 JSON 解析失败: {content[:200]}") from last_error


def _extract_balanced_json_objects(content: str) -> list[str]:
    candidates: list[str] = []
    start: int | None = None
    depth = 0
    in_string = False
    escaped = False

    for index, char in enumerate(content):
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
            continue
        if char == "{":
            if depth == 0:
                start = index
            depth += 1
            continue
        if char == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                candidates.append(content[start:index + 1])
                start = None
    return candidates


def _try_repair_truncated_json(text: str) -> str | None:
    """尝试修复因 max_tokens 截断的不完整 JSON。

    策略：找到第一个 '{'，然后尝试关闭未闭合的字符串和大括号。
    只在修复后 schema 基本合法时返回结果。
    """
    content = (text or "").strip()
    start = content.find("{")
    if start < 0:
        return None
    fragment = content[start:]
    if not fragment:
        return None

    # 追踪状态
    depth = 0
    in_string = False
    escaped = False

    for i, char in enumerate(fragment):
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
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1

    # 构建修复后的 JSON
    repaired = fragment
    if in_string:
        # 关闭未闭合的字符串
        repaired += '"'
    # 可能最后一个值不完整，尝试截断到最后一个完整键值对
    # 先简单关闭所有未闭合的大括号
    for _ in range(max(0, depth)):
        repaired += '}'

    # 验证修复后的 JSON
    try:
        data = json.loads(repaired)
        if isinstance(data, dict):
            # 至少要有 summary 才算有价值
            if data.get("summary") or data.get("logic") or data.get("score") is not None:
                return repaired
    except (json.JSONDecodeError, ValueError):
        pass

    return None


_WATERMARK_PATTERNS = (
    r"免责声明[:：].*",
    r"风险提示[:：].*",
    r"本文不构成投资建议.*",
    r"仅供参考[，,、。\s]*不构成投资建议.*",
    r"以上内容仅代表作者观点.*",
    r"来自知识星球.*",
    r"韭研公社.*?免责声明.*",
)


def _clean_llm_content(text: str) -> str:
    cleaned = text or ""
    for pattern in _WATERMARK_PATTERNS:
        cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n", cleaned)
    return cleaned.strip()


def _append_unique_segment(
    segments: list[str],
    seen: set[tuple[int, int]],
    content: str,
    start: int,
    end: int,
) -> None:
    start = max(0, start)
    end = min(len(content), end)
    if start >= end:
        return
    key = (start, end)
    if key in seen:
        return
    seen.add(key)
    segment = content[start:end].strip()
    if segment and segment not in segments:
        segments.append(segment)


def build_llm_excerpt(record: NewsRecord) -> str:
    content = _clean_llm_content(record.content)
    if len(content) <= 2000:
        return content

    segments: list[str] = []
    seen: set[tuple[int, int]] = set()
    _append_unique_segment(segments, seen, content, 0, 500)

    stock_terms = list(record.stock_codes) + [
        code.split(".", 1)[0] for code in record.stock_codes
    ]
    for term in stock_terms:
        if not term:
            continue
        for match in re.finditer(re.escape(term), content, flags=re.IGNORECASE):
            _append_unique_segment(segments, seen, content, match.start() - 200, match.end() + 200)
            if sum(len(segment) for segment in segments) >= 1600:
                break
        if sum(len(segment) for segment in segments) >= 1600:
            break

    if sum(len(segment) for segment in segments) < 1200:
        _append_unique_segment(segments, seen, content, 500, 1700)

    _append_unique_segment(segments, seen, content, len(content) - 300, len(content))
    excerpt = "\n...\n".join(segments)
    if len(excerpt) > 2000:
        return excerpt[:2000].rstrip()
    return excerpt


def should_skip_llm(record: NewsRecord) -> bool:
    # TODO(P2-1)：预筛增强 — 无股票代码且正文<300 直接启发式；
    # 公告目录/链接列表/无投资逻辑关键词直接启发式；
    # 重复模板内容按内容 hash 去重。
    content_length = len(_clean_llm_content(record.content))
    if content_length < 80:
        return True
    if content_length < 160 and not record.stock_codes:
        return True
    return False


def build_information_prompt(record: NewsRecord) -> str:
    normalize_record_stock_codes(record)
    llm_excerpt = build_llm_excerpt(record)
    return (
        "直接输出 JSON 对象，不要输出任何推理过程、思考步骤、分析过程、Markdown 或解释。\n"
        "你是A股投资信息分析助手。请分析下面这条投资信息的投资价值，"
        "只在 JSON 字段值内部给出结论，重点判断逻辑清晰度、数据支撑、时效性。\n\n"
        "输出字段要求：\n"
        "summary: 核心观点摘要，1-2句话\n"
        "logic: 投资逻辑提炼\n"
        "evidence: 数据支撑情况，没有就写'未明显给出'\n"
        "timeliness: 时效性判断\n"
        "score: 信息价值评分，0-100 的整数\n"
        "rationale: 给分理由，简明扼要\n\n"
        "严格只返回一个 JSON 对象；禁止输出 JSON 之外的任何文字、推理过程、思考步骤或解释。\n\n"
        f"标题: {record.title}\n"
        f"作者: {record.author or '未知'}\n"
        f"股票: {', '.join(record.stock_codes) if record.stock_codes else '未提及'}\n"
        f"正文: {llm_excerpt}"
    )


def parse_circuit_open_wait_seconds(error: str) -> float | None:
    match = re.search(r"circuit open; skip call for (\d+(?:\.\d+)?)s", error or "")
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def call_info_analysis_payload(record: NewsRecord) -> tuple[dict[str, Any], dict[str, Any]]:
    """P1-3：返回 (payload, llm_stats)。"""
    prompt = build_information_prompt(record)
    result: dict[str, Any] = {}
    for attempt in range(LLM_CIRCUIT_RETRY_LIMIT + 1):
        result = call_llm(
            prompt,
            system_prompt=(
                "你是严谨的A股研究助理。只输出 JSON 对象，"
                "不要输出任何推理过程、思考步骤或解释。"
            ),
            max_tokens=1536,
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        if result.get("ok"):
            break
        error = str(result.get("error", "unknown"))
        wait_seconds = parse_circuit_open_wait_seconds(error)
        if wait_seconds is None or attempt >= LLM_CIRCUIT_RETRY_LIMIT:
            raise XingxuanError(f"模型调用失败: {error} (retries={result.get('retries', 0)})")
        wait_seconds += LLM_CIRCUIT_RETRY_PADDING_SECONDS + ((record.news_id % 5) * 0.2)
        LOGGER.warning(
            "LLM circuit open，news_id=%s 等待 %.1fs 后重试（%s/%s）",
            record.news_id,
            wait_seconds,
            attempt + 1,
            LLM_CIRCUIT_RETRY_LIMIT,
        )
        time.sleep(wait_seconds)

    llm_stats = {
        "model": result.get("model", ""),
        "retries": result.get("retries", 0),
        "rate_limited": result.get("rate_limited", False),
        "circuit_open": result.get("circuit_open", False),
        "ok": result.get("ok", False),
    }

    try:
        payload = extract_json_object(str(result.get("content") or ""))
    except ModelResponseError as exc:
        LOGGER.warning("模型 JSON 解析失败，news_id=%s，使用默认 payload: %s", record.news_id, exc)
        return default_info_payload(record, str(exc)), llm_stats

    ok, reason = validate_info_payload(payload)
    if not ok:
        LOGGER.warning("模型 JSON schema 校验失败，news_id=%s，使用默认 payload: %s", record.news_id, reason)
        return default_info_payload(record, reason), llm_stats
    return payload, llm_stats


def analyze_information_with_llm(record: NewsRecord) -> InfoAnalysis:
    """P1-3：返回 InfoAnalysis，内部携带 llm_stats 用于 provider 统计。"""
    payload, llm_stats = call_info_analysis_payload(record)
    score = clamp_score(payload.get("score", 0))
    fallback_reason = str(payload.get("_fallback_reason", "")).strip()
    analysis = InfoAnalysis(
        news=record,
        summary=str(payload.get("summary", "")).strip(),
        logic=str(payload.get("logic", "")).strip(),
        score=score,
        evidence=str(payload.get("evidence", "")).strip(),
        timeliness=str(payload.get("timeliness", "")).strip(),
        rationale=str(payload.get("rationale", "")).strip(),
        llm_fallback=bool(fallback_reason),
        fallback_reason=fallback_reason,
    )
    # P1-3：通过 _llm_stats 属性透传（dataclass 动态扩容）
    object.__setattr__(analysis, '_llm_stats', llm_stats)
    return analysis


def analysis_cache_path(target_date: date) -> Path:
    return ANALYSIS_CACHE_DIR / f"xingxuan_analysis_{target_date.isoformat()}.jsonl"


def record_cache_hash(record: NewsRecord) -> str:
    normalize_record_stock_codes(record)
    payload = {
        "version": ANALYSIS_CACHE_VERSION,
        "news_id": record.news_id,
        "source": record.source,
        "title": record.title,
        "content": record.content,
        "stock_codes": record.stock_codes,
        "stock_names": record.stock_names,
        "author": record.author,
        "pub_date": record.pub_date.isoformat(),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def semantic_cache_hash(record: NewsRecord) -> str:
    """P1-1：不含 news_id/pub_date 的语义 hash，用于跨日复用。"""
    normalize_record_stock_codes(record)
    payload = {
        "version": ANALYSIS_CACHE_VERSION,
        "source": record.source,
        "title": record.title,
        "content": record.content,
        "stock_codes": record.stock_codes,
        "stock_names": record.stock_names,
        "author": record.author,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def info_analysis_to_cache_payload(analysis: InfoAnalysis, target_date: date) -> dict[str, Any]:
    return {
        "version": ANALYSIS_CACHE_VERSION,
        "target_date": target_date.isoformat(),
        "cached_at": datetime.now().isoformat(timespec="seconds"),
        "news_id": analysis.news.news_id,
        "record_hash": record_cache_hash(analysis.news),
        "semantic_hash": semantic_cache_hash(analysis.news),  # P1-1
        "summary": analysis.summary,
        "logic": analysis.logic,
        "score": analysis.score,
        "evidence": analysis.evidence,
        "timeliness": analysis.timeliness,
        "rationale": analysis.rationale,
        "llm_fallback": analysis.llm_fallback,
        "fallback_reason": analysis.fallback_reason,
    }


def info_analysis_from_cache_payload(
    record: NewsRecord,
    payload: dict[str, Any],
    *,
    check_exact_hash: bool = True,
) -> InfoAnalysis | None:
    if payload.get("version") != ANALYSIS_CACHE_VERSION:
        return None
    if bool(payload.get("llm_fallback")):
        return None
    if check_exact_hash and str(payload.get("record_hash") or "") != record_cache_hash(record):
        return None

    # P1-1：跨日语义命中检查（不校验 exact hash，只校验 semantic hash + schema）
    if not check_exact_hash:
        if str(payload.get("semantic_hash") or "") != semantic_cache_hash(record):
            return None

    info_payload = {
        "summary": payload.get("summary"),
        "logic": payload.get("logic"),
        "evidence": payload.get("evidence"),
        "timeliness": payload.get("timeliness"),
        "score": payload.get("score"),
        "rationale": payload.get("rationale"),
    }
    ok, reason = validate_info_payload(info_payload)
    if not ok:
        LOGGER.debug("忽略无效分析缓存，news_id=%s: %s", record.news_id, reason)
        return None
    return InfoAnalysis(
        news=record,
        summary=str(payload.get("summary", "")).strip(),
        logic=str(payload.get("logic", "")).strip(),
        score=clamp_score(payload.get("score", 0)),
        evidence=str(payload.get("evidence", "")).strip(),
        timeliness=str(payload.get("timeliness", "")).strip(),
        rationale=str(payload.get("rationale", "")).strip(),
        llm_fallback=False,
        fallback_reason="",
        cache_reuse="exact" if check_exact_hash else "semantic_cross_day",
    )


def _read_cache_file(path: Path) -> list[dict[str, Any]]:
    """读取缓存文件，返回有效 payload 列表。"""
    payloads: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                LOGGER.debug("忽略损坏的分析缓存行 %s:%s: %s", path, line_number, exc)
                continue
            if payload.get("version") != ANALYSIS_CACHE_VERSION:
                continue
            if bool(payload.get("llm_fallback")):
                continue
            payloads.append(payload)
    return payloads


def load_analysis_cache(
    target_date: date | None,
    records: list[NewsRecord],
) -> tuple[dict[int, InfoAnalysis], int, int]:
    """P1-1：加载分析缓存，返回 (analyses_by_index, exact_hits, semantic_hits)。

    1. 先读目标日期 exact cache（按 news_id + record_hash 精确匹配）
    2. miss 时读最近 XINGXUAN_SEMANTIC_CACHE_DAYS 天 cache，按 semantic hash 跨日命中
    3. 只复用非 fallback、schema 合法的缓存条目
    """
    if target_date is None:
        return {}, 0, 0

    analyses_by_index: dict[int, InfoAnalysis] = {}
    exact_hits = 0
    semantic_hits = 0

    # Step 1: 目标日期 exact cache
    path = analysis_cache_path(target_date)
    if path.exists():
        payload_by_news_id: dict[int, dict[str, Any]] = {}
        for payload in _read_cache_file(path):
            try:
                news_id = int(payload.get("news_id"))
            except (TypeError, ValueError):
                continue
            payload_by_news_id[news_id] = payload

        for idx, record in enumerate(records):
            payload = payload_by_news_id.get(record.news_id)
            if not payload:
                continue
            analysis = info_analysis_from_cache_payload(record, payload, check_exact_hash=True)
            if analysis is not None:
                analyses_by_index[idx] = analysis
                exact_hits += 1

        if exact_hits:
            LOGGER.info("分析缓存 exact 命中 %s 条: %s", exact_hits, path)

    # Step 2：跨日语义缓存（仅对 exact miss 的记录）
    semantic_days = XINGXUAN_SEMANTIC_CACHE_DAYS
    if semantic_days <= 0:
        return analyses_by_index, exact_hits, semantic_hits

    # 收集未命中的记录及其 semantic hash
    remaining: dict[str, list[tuple[int, NewsRecord]]] = {}
    for idx, record in enumerate(records):
        if idx in analyses_by_index:
            continue
        sh = semantic_cache_hash(record)
        remaining.setdefault(sh, []).append((idx, record))

    if not remaining:
        return analyses_by_index, exact_hits, semantic_hits

    # 读取最近 N 天缓存，构建 semantic_hash → payload 索引
    semantic_index: dict[str, dict[str, Any]] = {}
    for day_offset in range(1, semantic_days + 1):
        past_date = target_date - timedelta(days=day_offset)
        past_path = analysis_cache_path(past_date)
        if not past_path.exists():
            continue
        for payload in _read_cache_file(past_path):
            sh = str(payload.get("semantic_hash") or "")
            if sh and sh not in semantic_index:
                semantic_index[sh] = payload

    # 跨日命中
    for sh, candidates in remaining.items():
        payload = semantic_index.get(sh)
        if payload is None:
            continue
        # schema 验证
        info_payload = {
            "summary": payload.get("summary"),
            "logic": payload.get("logic"),
            "evidence": payload.get("evidence"),
            "timeliness": payload.get("timeliness"),
            "score": payload.get("score"),
            "rationale": payload.get("rationale"),
        }
        ok, _ = validate_info_payload(info_payload)
        if not ok:
            continue
        for idx, record in candidates:
            analysis = info_analysis_from_cache_payload(record, payload, check_exact_hash=False)
            if analysis is not None:
                analyses_by_index[idx] = analysis
                semantic_hits += 1

    if semantic_hits:
        LOGGER.info(
            "跨日语义缓存命中 %s 条（近 %s 天）",
            semantic_hits,
            semantic_days,
        )

    return analyses_by_index, exact_hits, semantic_hits


def append_analysis_cache(target_date: date | None, analysis: InfoAnalysis) -> None:
    if target_date is None or DRY_RUN_MODE or analysis.llm_fallback:
        return
    payload = info_analysis_to_cache_payload(analysis, target_date)
    path = analysis_cache_path(target_date)
    ANALYSIS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    line = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    with ANALYSIS_CACHE_LOCK:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def heuristic_info_analysis(record: NewsRecord, reason: str) -> InfoAnalysis:
    text = f"{record.title} {record.content}".strip()
    text_length = len(text)
    score = 35
    if text_length > 60:
        score += 10
    if text_length > 180:
        score += 10
    if record.stock_codes:
        score += 10
    if any(keyword in text for keyword in ("业绩", "订单", "招标", "预期", "催化", "增速", "利润", "数据")):
        score += 10
    return InfoAnalysis(
        news=record,
        summary=(record.title or text[:60] or "信息提炼失败")[:120],
        logic="模型调用失败后使用启发式摘要，需人工复核。",
        score=clamp_score(score),
        evidence="未明显给出",
        timeliness="未校验",
        rationale=f"模型调用失败，已回退启发式评分: {reason[:120]}",
        llm_fallback=True,
        fallback_reason=str(reason)[:300],
    )



# ── P2-3: LLM 前 topN 快速预打分截断 ──
_INVEST_VALUE_KEYWORDS = (
    '业绩', '增长', '拐点', '突破', '超预期', '受益', '高景气',
    '市占率', '放量', '送转', '获批', '新药',
)


def _top_n_info_filter(records: list[NewsRecord], limit: int = 50) -> list[NewsRecord]:
    """LLM 前快速预打分，返回排序后前 limit 条。limit=0 时关闭截断。"""
    if limit <= 0 or len(records) <= limit:
        return records

    def _score(record: NewsRecord) -> tuple:
        text = f'{record.title} {record.content}'.strip()
        text_len = len(text)
        skip = should_skip_llm(record)
        kw_hits = sum(1 for kw in _INVEST_VALUE_KEYWORDS if kw in text)
        codes = record.stock_codes or []
        code_count = len(codes)
        code_bonus = min(code_count, 3) if 1 <= code_count <= 3 else (0 if code_count == 0 else -1)
        length_bonus = 0
        if text_len < 160:
            length_bonus = -2
        elif text_len >= 160:
            length_bonus = 1
        primary = 0 if skip else 1
        return (primary, kw_hits + code_bonus + length_bonus, record.news_id)

    records_sorted = sorted(records, key=_score, reverse=True)
    return records_sorted[:limit]


def analyze_news_batch(
    records: list[NewsRecord],
    target_date: date | None = None,
) -> list[InfoAnalysis]:
    """P0-2：冷缓存保护 + P1-3：heartbeat。

    大批量自动降并发分批、batch timeout、整体 deadline。
    deadline 到达时停止提交新批次，已完成结果照常缓存，未完成走启发式降级。
    """
    if not records:
        return []

    overall_start = time.monotonic()
    total_deadline = XINGXUAN_LLM_TOTAL_DEADLINE_SEC
    batch_timeout = XINGXUAN_LLM_BATCH_TIMEOUT_SEC

    analyses_by_index, exact_hits, semantic_hits = load_analysis_cache(target_date, records)
    cache_hit_count = len(analyses_by_index)

    llm_records: list[tuple[int, NewsRecord]] = []
    pre_filter_count = 0
    for idx, record in enumerate(records):
        if idx in analyses_by_index:
            continue
        normalize_record_stock_codes(record)
        if should_skip_llm(record):
            analyses_by_index[idx] = heuristic_info_analysis(record, "pre_filter")
            pre_filter_count += 1
        else:
            llm_records.append((idx, record))

    if not llm_records:
        return [analyses_by_index[idx] for idx in range(len(records))]

    # P0-2：大批量自动降并发并分批
    large_batch = len(llm_records) > XINGXUAN_LLM_LARGE_BATCH_THRESHOLD
    concurrency = XINGXUAN_LLM_LARGE_BATCH_CONCURRENCY if large_batch else LLM_MAX_CONCURRENCY
    batch_size = XINGXUAN_LLM_BATCH_SIZE if large_batch else len(llm_records)
    if large_batch:
        LOGGER.info(
            "触发大批量保护：%s 条 > %s 阈值，降并发 %s→%s，分批大小=%s",
            len(llm_records),
            XINGXUAN_LLM_LARGE_BATCH_THRESHOLD,
            LLM_MAX_CONCURRENCY,
            concurrency,
            batch_size,
        )

    LOGGER.info(
        "缓存跳过 %s 条（exact=%s semantic=%s），预筛跳过 %s 条，进入 LLM %s 条，并发=%s",
        cache_hit_count,
        exact_hits,
        semantic_hits,
        pre_filter_count,
        len(llm_records),
        concurrency,
    )

    # ── P1-3：heartbeat 跟踪 ──
    total_llm = len(llm_records)
    completed_count = 0
    cache_write_count = 0
    fallback_count = 0
    deadline_degrade_count = 0
    timeout_degrade_count = 0
    last_success_time: float | None = None
    heartbeat_lock = threading.Lock()
    heartbeat_stop = threading.Event()
    provider_stats: dict[str, dict[str, int]] = {}  # provider → {success, rate_limited, circuit_open, retries}
    current_batch_label = "1/1"

    def _heartbeat_loop() -> None:
        while not heartbeat_stop.wait(XINGXUAN_HEARTBEAT_INTERVAL_SEC):
            elapsed = time.monotonic() - overall_start
            with heartbeat_lock:
                last_ok = f"{time.monotonic() - last_success_time:.0f}s ago" if last_success_time else "N/A"
                LOGGER.info(
                    "[HEARTBEAT] 已完成=%s/%s 缓存写=%s fallback=%s 降级(deadline=%s timeout=%s) "
                    "batch=%s 最近成功=%s elapsed=%.0fs",
                    completed_count,
                    total_llm,
                    cache_write_count,
                    fallback_count,
                    deadline_degrade_count,
                    timeout_degrade_count,
                    current_batch_label,
                    last_ok,
                    elapsed,
                )

    heartbeat_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
    heartbeat_thread.start()

    try:
        _run_llm_batches(
            llm_records=llm_records,
            analyses_by_index=analyses_by_index,
            target_date=target_date,
            concurrency=concurrency,
            batch_size=batch_size,
            batch_timeout=batch_timeout,
            total_deadline=total_deadline,
            overall_start=overall_start,
            callback=_make_batch_callback(
                heartbeat_lock=heartbeat_lock,
                completed_count_ref=[completed_count],
                cache_write_count_ref=[cache_write_count],
                fallback_count_ref=[fallback_count],
                deadline_degrade_count_ref=[deadline_degrade_count],
                timeout_degrade_count_ref=[timeout_degrade_count],
                last_success_time_ref=[last_success_time],
                provider_stats=provider_stats,
                current_batch_label_ref=[current_batch_label],
            ),
        )
    finally:
        heartbeat_stop.set()

    with heartbeat_lock:
        fallback_total = fallback_count + deadline_degrade_count + timeout_degrade_count
        LOGGER.info(
            "信息提炼完成：%s 条 LLM 成功、%s fallback、%s deadline 降级、%s batch-timeout 降级",
            completed_count - fallback_count,
            fallback_count,
            deadline_degrade_count,
            timeout_degrade_count,
        )
        # P1-3：汇总 provider 统计
        for prov, stats in sorted(provider_stats.items()):
            LOGGER.info(
                "Provider %s: success=%s rate_limited=%s circuit_open=%s retries=%s",
                prov,
                stats.get("success", 0),
                stats.get("rate_limited", 0),
                stats.get("circuit_open", 0),
                stats.get("retries", 0),
            )

    return [analyses_by_index[idx] for idx in range(len(records))] + _build_quality_appendix(
        cache_hit_count, exact_hits, semantic_hits, pre_filter_count,
        completed_count, fallback_count, deadline_degrade_count, timeout_degrade_count,
        provider_stats,
    )




def _make_batch_callback(
    heartbeat_lock: threading.Lock,
    completed_count_ref: list[int],
    cache_write_count_ref: list[int],
    fallback_count_ref: list[int],
    deadline_degrade_count_ref: list[int],
    timeout_degrade_count_ref: list[int],
    last_success_time_ref: list[float | None],
    provider_stats: dict[str, dict[str, int]],
    current_batch_label_ref: list[str],
) -> object:
    """Factory for batch callback — avoids inner-class type errors with list refs."""

    class BatchCallback:
        @staticmethod
        def on_item_completed(completed: int, success: bool, fallback: bool) -> None:
            with heartbeat_lock:
                completed_count_ref[0] = completed
                if success:
                    last_success_time_ref[0] = time.monotonic()
                if fallback:
                    fallback_count_ref[0] += 1

        @staticmethod
        def on_cache_write() -> None:
            with heartbeat_lock:
                cache_write_count_ref[0] += 1

        @staticmethod
        def on_deadline_degrade(count: int) -> None:
            with heartbeat_lock:
                deadline_degrade_count_ref[0] += count

        @staticmethod
        def on_timeout_degrade(count: int) -> None:
            with heartbeat_lock:
                timeout_degrade_count_ref[0] += count

        @staticmethod
        def set_batch_label(label: str) -> None:
            with heartbeat_lock:
                current_batch_label_ref[0] = label

        @staticmethod
        def record_provider_stats(result: dict[str, Any]) -> None:
            """P1-3: 按 provider 累计调用统计。防御性处理，不抛异常。"""
            try:
                model = str(result.get("model", "")).strip()
                if not model:
                    return
                # partition 返回 (before, sep, after) 三元组
                prov, _sep, _after = model.partition("/")
                prov = prov.strip()
                if not prov:
                    return
                with heartbeat_lock:
                    stats = provider_stats.setdefault(prov, {
                        "success": 0, "rate_limited": 0, "circuit_open": 0, "retries": 0,
                    })
                    if result.get("ok"):
                        stats["success"] += 1
                    if result.get("rate_limited"):
                        stats["rate_limited"] += 1
                    if result.get("circuit_open"):
                        stats["circuit_open"] += 1
                    stats["retries"] += result.get("retries", 0)
            except Exception:
                LOGGER.debug("provider stats 记录异常，已跳过", exc_info=True)

        @staticmethod
        def set_last_success() -> None:
            with heartbeat_lock:
                last_success_time_ref[0] = time.monotonic()

    return BatchCallback


def _run_llm_batches(
    *,
    llm_records: list[tuple[int, NewsRecord]],
    analyses_by_index: dict[int, InfoAnalysis],
    target_date: date | None,
    concurrency: int,
    batch_size: int,
    batch_timeout: int,
    total_deadline: int,
    overall_start: float,
    callback: type,
) -> None:
    """P0-2：分批提交 LLM 任务，支持 batch timeout 和整体 deadline。"""
    total_batches = (len(llm_records) + batch_size - 1) // batch_size
    completed = 0

    for batch_idx in range(total_batches):
        elapsed = time.monotonic() - overall_start
        if elapsed >= total_deadline:
            remaining = len(llm_records) - completed
            LOGGER.warning(
                "[DEADLINE] 整体 deadline %.0fs 到达（elapsed=%.0fs），%s 条未处理走降级",
                total_deadline,
                elapsed,
                remaining,
            )
            for i in range(batch_idx * batch_size, len(llm_records)):
                idx, record = llm_records[i]
                if idx not in analyses_by_index:
                    analyses_by_index[idx] = heuristic_info_analysis(record, "deadline")
            callback.on_deadline_degrade(remaining)
            return

        batch_start = batch_idx * batch_size
        batch_end = min(batch_start + batch_size, len(llm_records))
        batch_records = llm_records[batch_start:batch_end]
        batch_label = f"{batch_idx + 1}/{total_batches}"
        callback.set_batch_label(batch_label)

        batch_workers = min(concurrency, len(batch_records))
        LOGGER.info(
            "批次 %s 开始，%s 条，并发=%s，batch_timeout=%ss",
            batch_label,
            len(batch_records),
            batch_workers,
            batch_timeout,
        )

        batch_completed = 0
        batch_total = len(batch_records)

        with ThreadPoolExecutor(max_workers=batch_workers) as executor:
            future_to_meta = {
                executor.submit(analyze_information_with_llm, record): (idx, record)
                for idx, record in batch_records
            }

            try:
                for future in as_completed(future_to_meta, timeout=batch_timeout):
                    batch_completed += 1
                    completed += 1
                    idx, record = future_to_meta[future]
                    try:
                        result = future.result()
                        analyses_by_index[idx] = result
                        append_analysis_cache(target_date, result)
                        if not result.llm_fallback:
                            callback.on_cache_write()
                        callback.on_item_completed(completed, True, result.llm_fallback)
                        # P1-3：提取 provider stats
                        llm_stats = getattr(result, '_llm_stats', None)
                        if llm_stats and isinstance(llm_stats, dict):
                            callback.record_provider_stats(llm_stats)
                    except XingxuanError as exc:
                        LOGGER.warning("信息提炼失败，news_id=%s: %s", record.news_id, exc)
                        analyses_by_index[idx] = heuristic_info_analysis(record, str(exc))
                        callback.on_item_completed(completed, False, True)
                    except Exception as exc:
                        LOGGER.exception("信息提炼出现未分类异常，news_id=%s", record.news_id)
                        analyses_by_index[idx] = heuristic_info_analysis(record, str(exc))
                        callback.on_item_completed(completed, False, True)

            except TimeoutError:
                # batch timeout — 未完成的条目降级
                awaiting = batch_total - batch_completed
                LOGGER.warning(
                    "[TIMEOUT] 批次 %s batch timeout %ss 到达，%s/%s 条未完成走降级",
                    batch_label,
                    batch_timeout,
                    awaiting,
                    batch_total,
                )
                for future_key in list(future_to_meta.keys()):
                    idx, record = future_to_meta[future_key]
                    if idx not in analyses_by_index:
                        analyses_by_index[idx] = heuristic_info_analysis(record, "batch_timeout")
                        completed += 1
                        callback.on_item_completed(completed, False, True)
                callback.on_timeout_degrade(awaiting)


# ── P1-3 运行质量报告辅助 ──

_QUALITY_APPENDIX_SENTINEL = object()


def _build_quality_appendix(
    cache_hit_count: int,
    exact_hits: int,
    semantic_hits: int,
    pre_filter_count: int,
    llm_success: int,
    fallback_count: int,
    deadline_degrade: int,
    timeout_degrade: int,
    provider_stats: dict[str, dict[str, int]],
) -> list:
    """P1-3：将运行质量数据作为 sentinel 对象追加到列表末尾，
    报告生成时从 analyses 末尾取出。不用伪 InfoAnalysis。"""
    stats = {
        "quality_report": True,
        "cache_hit": cache_hit_count,
        "exact_hits": exact_hits,
        "semantic_hits": semantic_hits,
        "pre_filter": pre_filter_count,
        "llm_success": llm_success,
        "llm_fallback": fallback_count,
        "deadline_degrade": deadline_degrade,
        "timeout_degrade": timeout_degrade,
        "provider_stats": provider_stats,
    }
    return [stats]  # 追加到返回列表末尾


def _fetch_stock_names_from_db(ts_codes: list[str]) -> dict[str, str]:
    """从 stock_basic 表查询股票名称，作为 news_data.stock_names 的兜底。"""
    if not ts_codes:
        return {}
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT ts_code, name FROM public.stock_basic WHERE ts_code = ANY(%s)",
                (ts_codes,),
            )
            return {str(row[0]): str(row[1]) for row in cur.fetchall() if row[1]}
    finally:
        conn.close()


def build_stock_name_map(records: Iterable[NewsRecord]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    all_codes: set[str] = set()
    for record in records:
        for idx, raw_code in enumerate(record.stock_codes):
            ts_code = normalize_ts_code(raw_code)
            if not ts_code:
                continue
            all_codes.add(ts_code)
            name = record.stock_names[idx].strip() if idx < len(record.stock_names) else ""
            if name and ts_code not in mapping:
                mapping[ts_code] = name
    missing = [code for code in all_codes if code not in mapping]
    if missing:
        try:
            db_names = _fetch_stock_names_from_db(missing)
            mapping.update(db_names)
        except Exception as exc:
            LOGGER.warning("从 stock_basic 查询股票名称失败: %s", exc)
    return mapping


def _is_duplicate_reason(new_reason: str, existing_reasons: list[str]) -> bool:
    """检查新 reason 是否与已有 reason 过于相似，避免重复资讯污染。"""
    if not new_reason:
        return True
    new_lower = new_reason.lower().strip()
    for existing in existing_reasons:
        existing_lower = existing.lower().strip()
        if new_lower == existing_lower:
            return True
        if new_lower in existing_lower or existing_lower in new_lower:
            return True
        # 高词重叠检测
        new_words = set(new_lower.split())
        existing_words = set(existing_lower.split())
        if new_words and existing_words:
            overlap = len(new_words & existing_words) / min(len(new_words), len(existing_words))
            if overlap > 0.7:
                return True
    return False


def aggregate_candidates(analyses: list[InfoAnalysis]) -> list[StockCandidate]:
    name_map = build_stock_name_map([item.news for item in analyses])
    candidates: dict[str, StockCandidate] = {}
    for analysis in analyses:
        if analysis.score < HIGH_VALUE_THRESHOLD:
            continue
        reasons = [piece for piece in [analysis.summary, analysis.logic, analysis.rationale] if piece]
        reason = "；".join(reasons[:2])
        for raw_code in analysis.news.stock_codes:
            ts_code = normalize_ts_code(raw_code)
            if not ts_code:
                LOGGER.debug("跳过无法标准化的股票代码: %s", raw_code)
                continue
            stock_name = name_map.get(ts_code, ts_code)
            candidate = candidates.setdefault(
                ts_code,
                StockCandidate(ts_code=ts_code, name=stock_name),
            )
            candidate.info_scores.append(float(analysis.score))
            stock_reason = f"{candidate.name}：{reason}" if len(analysis.news.stock_codes) > 1 else reason
            if stock_reason and not _is_duplicate_reason(stock_reason, candidate.info_reasons):
                candidate.info_reasons.append(stock_reason)
    LOGGER.info("筛出 %s 只候选股票", len(candidates))
    return list(candidates.values())


def normalize_trade_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def fetch_first_trade_dates(ts_codes: list[str]) -> dict[str, date]:
    if not ts_codes:
        return {}
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ts_code, MIN(trade_date) AS first_trade_date
                FROM public.stock_daily
                WHERE ts_code = ANY(%s)
                GROUP BY ts_code
                """,
                (ts_codes,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    first_trade_dates: dict[str, date] = {}
    for ts_code, first_trade_date in rows:
        parsed = normalize_trade_date(first_trade_date)
        if parsed is not None:
            first_trade_dates[str(ts_code)] = parsed
    return first_trade_dates


def filter_candidates_before_scoring(
    candidates: list[StockCandidate],
    current_date: date | None = None,
) -> list[StockCandidate]:
    """过滤北交所、ST股、上市不足60天的新股。"""
    if not candidates:
        return []
    current_date = current_date or date.today()
    basic_filtered: list[StockCandidate] = []
    for candidate in candidates:
        ts_code = candidate.ts_code.upper()
        stock_name = candidate.name or ""
        if ts_code.endswith(".BJ"):
            LOGGER.info("过滤北交所股票 %s %s", candidate.ts_code, stock_name)
            continue
        if "ST" in stock_name.upper():
            LOGGER.info("过滤ST股 %s %s", candidate.ts_code, stock_name)
            continue
        basic_filtered.append(candidate)

    try:
        first_trade_dates = fetch_first_trade_dates([item.ts_code for item in basic_filtered])
    except Exception as exc:  # pragma: no cover
        LOGGER.error("查询上市首个交易日失败: %s", exc, exc_info=True)
        return basic_filtered

    filtered: list[StockCandidate] = []
    for candidate in basic_filtered:
        first_trade_date = first_trade_dates.get(candidate.ts_code)
        if first_trade_date is None:
            LOGGER.info("过滤缺少上市交易记录的股票 %s %s", candidate.ts_code, candidate.name)
            continue
        listing_days = (current_date - first_trade_date).days
        if listing_days < MIN_LISTING_DAYS:
            LOGGER.info(
                "过滤上市不足%s天的新股 %s %s，上市天数=%s",
                MIN_LISTING_DAYS,
                candidate.ts_code,
                candidate.name,
                listing_days,
            )
            continue
        filtered.append(candidate)
    LOGGER.info("候选过滤后剩余 %s/%s 只股票", len(filtered), len(candidates))
    return filtered


def derive_pnl_fallback_score(candidate: StockCandidate, base_score: float) -> float:
    """Fallback PnL score with stable differentiation when historical data is missing."""
    info_adjust = (candidate.info_score - HIGH_VALUE_THRESHOLD) * 0.15
    mention_adjust = min(len(candidate.info_scores), 5) * 0.4
    code_adjust = ((sum(ord(ch) for ch in candidate.ts_code) % 21) - 10) / 10
    return clamp_score(base_score + info_adjust + mention_adjust + code_adjust)


def _fetch_existing_pnl_score(cur: Any, ts_code: str) -> tuple[float, str] | None:
    """Best-effort lookup for already materialized PnL scores."""
    lookups = [
        (
            """
            SELECT score, COALESCE(level, '')
            FROM public.pnl_scores
            WHERE ts_code = %s
            ORDER BY COALESCE(trade_date, created_at::date) DESC NULLS LAST, created_at DESC NULLS LAST
            LIMIT 1
            """,
            "public.pnl_scores",
        ),
        (
            """
            SELECT score, COALESCE(level, '')
            FROM public.stock_pnl_score_daily
            WHERE ts_code = %s
            ORDER BY trade_date DESC NULLS LAST, created_at DESC NULLS LAST
            LIMIT 1
            """,
            "public.stock_pnl_score_daily",
        ),
    ]
    for sql, table_name in lookups:
        try:
            cur.execute(sql, (ts_code,))
            row = cur.fetchone()
        except Exception as exc:
            if getattr(cur.connection, "rollback", None):
                cur.connection.rollback()
            LOGGER.debug("查询 %s 盈亏评分失败，%s: %s", table_name, ts_code, exc)
            continue
        if row and row[0] is not None:
            return clamp_score(row[0]), str(row[1] or "")
    return None


def get_or_calc_pnl_score(ts_code: str, stock_name: str) -> tuple[float, str]:
    """查询已有 pnl_score，没有则计算，返回 (score, level)"""
    normalized_code = normalize_ts_code(ts_code) or ts_code
    if DRY_RUN_MODE:
        LOGGER.info("dry-run 跳过 calc_pnl_score: %s %s", normalized_code, stock_name)
        return 0.0, "dry-run未计算"

    conn = connect_db()
    try:
        with conn.cursor() as cur:
            existing = _fetch_existing_pnl_score(cur, normalized_code)
            if existing is not None:
                return existing
    finally:
        conn.close()

    score, level, _detail = calc_pnl_score(normalized_code)
    if score is None:
        raise XingxuanError(f"盈亏评分缺少必要数据: {normalized_code} {stock_name}")
    return clamp_score(score), str(level or "")


def clamp_score(value: Any) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    return round(max(0.0, min(100.0, score)), 2)


def score_candidates(
    candidates: list[StockCandidate],
    target_date: date,
) -> list[StockCandidate]:
    if not candidates:
        return []
    scored: list[StockCandidate] = []
    for candidate in filter_candidates_before_scoring(candidates, target_date):
        try:
            candidate.pnl_score, candidate.pnl_level = get_or_calc_pnl_score(
                candidate.ts_code,
                candidate.name,
            )
        except Exception as exc:
            LOGGER.warning("盈亏评分失败，%s: %s", candidate.ts_code, exc)
            candidate.pnl_score = derive_pnl_fallback_score(candidate, 50.0)
            candidate.pnl_level = "数据不足(信息分兜底)"
        candidate.composite_score = round(
            candidate.pnl_score * 0.7 + candidate.info_score * 0.3,
            2,
        )
        scored.append(candidate)

    scored.sort(key=lambda item: (item.pnl_score, item.info_score), reverse=True)
    return scored


def escape_markdown(text: str) -> str:
    return str(text or "").replace("|", "\\|").strip()


def clip_text(text: str, limit: int = 50) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return value[: max(limit - 1, 0)].rstrip() + "…"


def format_table_cell(text: str, limit: int = 50) -> str:
    normalized = escape_markdown(text).replace("\n", "；")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return clip_text(normalized, limit)


def format_detail_text(text: str) -> str:
    cleaned = escape_markdown(text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip() or "暂无补充"


def grade_pnl_score(score: float) -> str:
    if score >= 85:
        return "S"
    if score >= 70:
        return "A"
    if score >= 55:
        return "B"
    return "C"


def build_info_summary(item: InfoAnalysis) -> str:
    pieces = [
        item.news.title,
        item.summary or item.logic or item.rationale or item.news.content,
    ]
    return "：".join(piece.strip() for piece in pieces if piece and piece.strip()) or "暂无摘要"


def build_best_analysis_by_stock(high_value_infos: list[InfoAnalysis]) -> dict[str, InfoAnalysis]:
    best_analysis: dict[str, InfoAnalysis] = {}
    for item in high_value_infos:
        for raw_code in item.news.stock_codes:
            ts_code = normalize_ts_code(raw_code)
            if not ts_code:
                LOGGER.debug("组合B跳过无法标准化的股票代码: %s", raw_code)
                continue
            current = best_analysis.get(ts_code)
            if current is None or item.score > current.score:
                best_analysis[ts_code] = item
    return best_analysis


def select_group_b_top10(
    scored_candidates: list[StockCandidate],
    high_value_infos: list[InfoAnalysis],
    excluded_ts_codes: set[str],
) -> list[GroupBSelection]:
    """按 PnL 评分从组合A后续候选中递补组合B Top 10。"""
    best_analysis = build_best_analysis_by_stock(high_value_infos)
    selections: list[GroupBSelection] = []
    for candidate in scored_candidates:
        if candidate.ts_code in excluded_ts_codes:
            continue
        analysis = best_analysis.get(candidate.ts_code)
        if analysis is None:
            LOGGER.debug("组合B候选缺少对应高价值资讯: %s", candidate.ts_code)
            continue
        selections.append(
            GroupBSelection(
                ts_code=candidate.ts_code,
                name=candidate.name,
                pnl_score=candidate.pnl_score,
                pnl_level=candidate.pnl_level,
                info_score=candidate.info_score,
                composite_score=candidate.composite_score,
                analysis=analysis,
            )
        )
        if len(selections) >= 10:
            break
    return selections


def build_recommendation_sql() -> str:
    """CREATE TABLE IF NOT EXISTS 的 DDL"""
    return """
        CREATE TABLE IF NOT EXISTS public.xingxuan_recommendations (
            id SERIAL PRIMARY KEY,
            ts_code VARCHAR(20) NOT NULL,
            name TEXT,
            pnl_score NUMERIC,
            pnl_level VARCHAR(50),
            rank INTEGER NOT NULL,
            source_date DATE NOT NULL,
            recommendation_date TIMESTAMP NOT NULL DEFAULT NOW(),
            composite_score NUMERIC,
            info_score NUMERIC,
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            UNIQUE (ts_code, source_date, rank)
        )
    """


def save_recommendations_to_db(top10: list[StockCandidate], source_date: date):
    """将推荐结果写入回望的推荐记录表"""
    if DRY_RUN_MODE:
        LOGGER.info("dry-run 模式，不写入 public.xingxuan_recommendations。")
        return
    if not top10:
        return
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(build_recommendation_sql())
            for rank, item in enumerate(top10, start=1):
                cur.execute(
                    """
                    INSERT INTO public.xingxuan_recommendations (
                        ts_code, name, pnl_score, pnl_level, rank, source_date,
                        recommendation_date, composite_score, info_score
                    ) VALUES (%s, %s, %s, %s, %s, %s, NOW(), %s, %s)
                    ON CONFLICT (ts_code, source_date, rank) DO UPDATE SET
                        name = EXCLUDED.name,
                        pnl_score = EXCLUDED.pnl_score,
                        pnl_level = EXCLUDED.pnl_level,
                        recommendation_date = EXCLUDED.recommendation_date,
                        composite_score = EXCLUDED.composite_score,
                        info_score = EXCLUDED.info_score
                    """,
                    (
                        item.ts_code,
                        item.name,
                        item.pnl_score,
                        item.pnl_level,
                        rank,
                        source_date,
                        item.composite_score,
                        item.info_score,
                    ),
                )
        conn.commit()
    finally:
        conn.close()


def build_report(
    target_date: date,
    total_records: int,
    analyses: list[InfoAnalysis],
    top10: list[StockCandidate],
    scored_candidates: list[StockCandidate],
    high_value_infos: list[InfoAnalysis],
    *,
    llm_all_failed: bool = False,
    llm_fallback_count: int = 0,
    quality_stats: dict[str, Any] | None = None,
) -> str:
    high_value_count = sum(1 for item in analyses if item.score >= HIGH_VALUE_THRESHOLD)
    lines = [
        f"# 🌟 星选推荐报告 | {target_date.isoformat()}",
        f"> 数据来源：{SOURCE_NAME} | 研判资讯：{total_records} 条 | 筛选高价值(≥{HIGH_VALUE_THRESHOLD}分)：{high_value_count} 条",
    ]
    if llm_all_failed:
        lines.append("> ⚠️ LLM 全部失败，当前为启发式模式；报告质量显著下降，请人工复核。")
    elif llm_fallback_count:
        lines.append(f"> ⚠️ LLM 部分失败：{llm_fallback_count}/{total_records} 条资讯已回退启发式评分。")
    lines.extend([
        "",
        "## 🏆 组合A：PnL 评分 Top 10 个股",
        "*策略：从高价值资讯关联个股中提取候选，按 PnL 评分从高到低排序*",
        "",
    ])

    if top10:
        lines.extend(
            [
                "| 排名 | 代码 | 名称 | PnL分 | PnL评级 | 信息分 | 信息面摘要 |",
                "|:---:|:---|:---|:---:|:---:|:---:|:---|",
            ]
        )
        for idx, item in enumerate(top10, start=1):
            info_summary = "；".join(reason for reason in item.info_reasons[:2] if reason) or "信息面暂无补充"
            lines.append(
                "| {rank} | {code} | {name} | **{pnl_score:.2f}** | {pnl_level} | {info_score:.2f} | {summary} |".format(
                    rank=idx,
                    code=format_table_cell(item.ts_code),
                    name=format_table_cell(item.name),
                    pnl_score=item.pnl_score,
                    pnl_level=format_table_cell(item.pnl_level or grade_pnl_score(item.pnl_score), 16),
                    info_score=item.info_score,
                    summary=format_table_cell(info_summary, 80),
                )
            )
        lines.extend(["", "**【Top 10 - 入选逻辑详解】**"])
        for item in top10:
            info_summary = format_detail_text("；".join(reason for reason in item.info_reasons[:2] if reason) or "信息面暂无补充")
            lines.extend(
                [
                    f"- **[{escape_markdown(item.ts_code)} {escape_markdown(item.name)}]**",
                    f"  - **PnL**：{item.pnl_score:.2f} / {escape_markdown(item.pnl_level or grade_pnl_score(item.pnl_score))}",
                    f"  - **综合分**：{item.composite_score:.2f}",
                    f"  - **信息面**：{info_summary}（信息分: {item.info_score:.2f}）",
                ]
            )
    else:
        lines.append("> 当日未筛出满足条件的 PnL Top 10 标的，可能因高价值资讯不足或候选过滤后剩余不够。")

    lines.extend([
        "",
        "---",
        "",
        "## 💡 组合B：PnL 评分递补 Top 10",
        "*策略：从高价值资讯关联候选中排除组合A，按 PnL 评分从高到低递补*",
        "",
    ])

    group_a_codes = {item.ts_code for item in top10}
    group_b_top10 = select_group_b_top10(scored_candidates, high_value_infos, group_a_codes)
    if group_b_top10:
        lines.extend(
            [
                "| 排名 | 代码 | 名称 | PnL分 | 信息分 | 相关资讯摘要 |",
                "|:---:|:---|:---|:---:|:---:|:---|",
            ]
        )
        for idx, item in enumerate(group_b_top10, start=1):
            lines.append(
                "| {rank} | {code} | {name} | **{pnl_score:.2f}** | {info_score:.2f} | {summary} |".format(
                    rank=idx,
                    code=format_table_cell(item.ts_code),
                    name=format_table_cell(item.name),
                    pnl_score=item.pnl_score,
                    info_score=item.info_score,
                    summary=format_table_cell(build_info_summary(item.analysis), 120),
                )
            )

        lines.extend(["", "**【Top 10 - 精选逻辑详解】**"])
        for item in group_b_top10:
            related_info = format_detail_text(clip_text(build_info_summary(item.analysis), 200))
            source = item.analysis.news.source or "未知来源"
            title = f"{item.ts_code} {item.name}" if item.has_stock else "未提及个股"
            lines.extend(
                [
                    f"- **[{escape_markdown(title)}]**",
                    f"  - **PnL**：{item.pnl_score:.2f} / {escape_markdown(item.pnl_level or grade_pnl_score(item.pnl_score))}",
                    f"  - **综合分**：{item.composite_score:.2f}",
                    f"  - **信息分**：{item.info_score:.2f}",
                    f"  - **相关资讯**：{related_info}",
                    f"  - **来源**：{escape_markdown(source)}",
                ]
            )
    else:
        lines.append("> 当日无可递补的高价值资讯关联候选，或候选已全部进入组合A。")

    # ── P1-3：运行质量区 ──
    if quality_stats:
        lines.extend([
            "",
            "---",
            "",
            "## 📊 运行质量",
            "",
            "| 指标 | 数值 |",
            "|:---|---:|",
            f"| 缓存命中 | {quality_stats.get('cache_hit', 0)} |",
            f"| └ exact 命中 | {quality_stats.get('exact_hits', 0)} |",
            f"| └ semantic 跨日命中 | {quality_stats.get('semantic_hits', 0)} |",
            f"| 预筛跳过 | {quality_stats.get('pre_filter', 0)} |",
            f"| LLM 成功 | {quality_stats.get('llm_success', 0)} |",
            f"| LLM fallback | {quality_stats.get('llm_fallback', 0)} |",
            f"| deadline 降级 | {quality_stats.get('deadline_degrade', 0)} |",
            f"| timeout 降级 | {quality_stats.get('timeout_degrade', 0)} |",
        ])
        provider_stats = quality_stats.get('provider_stats', {})
        if provider_stats:
            lines.append("")
            lines.append("### Provider 统计")
            lines.append("")
            lines.append("| Provider | 成功 | 限流 | 熔断 | 重试 |")
            lines.append("|:---|---:|---:|---:|---:|")
            for prov, stats in sorted(provider_stats.items()):
                try:
                    lines.append(
                        f"| {prov} | {stats.get('success', 0)} | "
                        f"{stats.get('rate_limited', 0)} | {stats.get('circuit_open', 0)} | "
                        f"{stats.get('retries', 0)} |"
                    )
                except Exception:
                    pass

    return "\n".join(lines).strip() + "\n"


def save_report(report: str, target_date: date) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"xingxuan_{target_date.isoformat()}.md"
    path.write_text(report, encoding="utf-8")
    return path


def main() -> int:
    global DRY_RUN_MODE
    args = parse_args()
    DRY_RUN_MODE = bool(args.dry_run)
    configure_logging(args.log_level)
    target_date = resolve_target_date(args.target_date)
    use_24h_window = not args.target_date
    LOGGER.info(
        "开始执行星选分析，目标日期=%s，窗口=%s",
        target_date.isoformat(),
        "过去24小时" if use_24h_window else "指定日期",
    )

    records = fetch_news_records_24h() if use_24h_window else fetch_news_records(target_date)
    # ── P2-3: top50 预选截断 ──
    if XINGXUAN_TOP_INFO_LIMIT > 0:
        before_count = len(records)
        records = _top_n_info_filter(records, XINGXUAN_TOP_INFO_LIMIT)
        after_count = len(records)
        if after_count < before_count:
            LOGGER.info(
                'top50 预选截断: %s -> %s 条（XINGXUAN_TOP_INFO_LIMIT=%s）',
                before_count, after_count, XINGXUAN_TOP_INFO_LIMIT,
            )


    if args.dry_run and len(records) > DRY_RUN_MAX_RECORDS:
        LOGGER.info(
            "dry-run 模式限制分析记录数：%s -> %s（可通过 XINGXUAN_DRY_RUN_MAX_RECORDS 调整）",
            len(records),
            DRY_RUN_MAX_RECORDS,
        )
        records = records[:DRY_RUN_MAX_RECORDS]
    if not records:
        report = build_report(target_date, 0, [], [], [], [])
        print(report)
        if not args.dry_run:
            path = save_report(report, target_date)
            LOGGER.info("无数据报告已保存: %s", path)
        return 0

    analyses = analyze_news_batch(records, target_date)
    # P1-3：提取运行质量数据（append 在列表末尾的 dict）
    quality_stats = {}
    pure_analyses = analyses
    if analyses and isinstance(analyses[-1], dict) and analyses[-1].get("quality_report"):
        quality_stats = analyses[-1]
        pure_analyses = analyses[:-1]
    llm_fallback_count = sum(1 for item in pure_analyses if isinstance(item, InfoAnalysis) and item.llm_fallback)
    llm_all_failed = bool(records) and llm_fallback_count == len(records)
    if llm_all_failed:
        LOGGER.error("LLM 全部失败，已生成启发式降级报告并返回非 0 退出码。")

    candidates = aggregate_candidates(pure_analyses)
    scored_candidates = score_candidates(candidates, target_date)
    top10 = scored_candidates[:10]
    high_value_infos = sorted(
        [item for item in pure_analyses if isinstance(item, InfoAnalysis) and item.score >= HIGH_VALUE_THRESHOLD],
        key=lambda item: item.score,
        reverse=True,
    )
    report = build_report(
        target_date,
        len(records),
        pure_analyses,
        top10,
        scored_candidates,
        high_value_infos,
        llm_all_failed=llm_all_failed,
        llm_fallback_count=llm_fallback_count,
        quality_stats=quality_stats,
    )
    print(report)

    exit_code = 1 if llm_all_failed else 0
    if args.dry_run:
        LOGGER.info("dry-run 模式，不保存报告、不写推荐记录。")
        return exit_code

    save_recommendations_to_db(top10, target_date)
    saved_path = save_report(report, target_date)
    LOGGER.info("报告已保存: %s", saved_path)
    return exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except XingxuanError as exc:
        LOGGER.error("执行失败: %s", exc)
        raise SystemExit(1)
    except KeyboardInterrupt:
        LOGGER.error("执行被中断。")
        raise SystemExit(130)
