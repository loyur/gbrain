#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""爬虫→macraw→Wiki 自动提炼管道。

每次 crawl 完成后自动从 news_data 提炼到 macraw，然后触发 Wiki 编译。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Sequence

import psycopg
from psycopg.rows import dict_row

# ── Paths ──────────────────────────────────────────────────────────────────────

def find_workspace_root(start: Path) -> Path:
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")

WORKSPACE_ROOT = find_workspace_root(Path(__file__).resolve())

# 复用 rainevo 统一的 reasoning 模型配置（thinking 关闭的单一事实来源）。
# 避免本文件再硬编码 "glm-5"/"deepseek" 判定，与 llm_config / caller.py 保持一致。
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
from skills.rainevo.core.llm_config import apply_reasoning_payload

# GLM coding-plan 统一 endpoint（glm-5.2 / glm-5-turbo 共用同一 coding plan）。
# 所有 GLM 调用方应统一用此 base_url + .env 的 GLM_API_KEY，不再各自硬编码或读 auth.json。
_GLM_BASE_URL = os.environ.get("GLM_BASE_URL", "https://open.bigmodel.cn/api/coding/paas/v4")

MACRAW_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macraw"
MARKER_FILE = WORKSPACE_ROOT / "state" / "refine" / "marker.json"
LOCK_FILE = Path("/tmp/hermes-postcrawl-refine.lock")
LOG_DIR = WORKSPACE_ROOT / "logs" / "cron" / "no_agent"

# Ensure sys.path has workspace
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

logger = logging.getLogger("postcrawl_refine")

# ── Routing Matrix ─────────────────────────────────────────────────────────────

ROUTING_MATRIX: list[tuple[set[str], set[str], str]] = [
    # (source_set, category_set, subdir)
    # subdir 必须指向 macraw/finance/ 下已存在的子目录。
    #
    # ── zsxq/知识星球 ──
    # 精确匹配：category 决定路由
    ({"zsxq", "知识星球"}, {"AI算力", "AI板块", "算力", "芯片", "半导体", "GPU", "光模块", "光通信", "CPO", "HBM", "AI服务器"}, "ai-computing"),
    ({"zsxq", "知识星球"}, {"宏观研究", "宏观经济", "市场热点", "行业资讯", "政策宏观", "金融", "政策", "经济", "市场"}, "宏观研究"),
    ({"zsxq", "知识星球"}, {"个股分析", "股票分析", "个股", "股票"}, "个股分析"),
    ({"zsxq", "知识星球"}, {"散户情绪", "情绪", "散户"}, "retail-sentiment"),
    ({"zsxq", "知识星球"}, {"新能源", "光伏", "锂电", "储能", "风电", "电动车", "电池"}, "new-energy"),
    ({"zsxq", "知识星球"}, {"消费医药", "消费", "医药", "白酒", "食品", "CRO", "创新药"}, "consumer-healthcare"),
    ({"zsxq", "知识星球"}, {"高端制造", "机器人", "军工", "航天", "低空经济", "自动化"}, "market-hotspots"),  # 无高端制造 dir
    ({"zsxq", "知识星球"}, {"周期行业", "化工", "有色", "钢铁", "煤炭", "石油", "材料", "期货"}, "cyclical-industries"),
    ({"zsxq", "知识星球"}, {"金融地产", "银行", "券商", "保险", "地产"}, "market-hotspots"),  # 无金融地产 dir
    ({"zsxq", "知识星球"}, {"方法论", "投资体系", "框架", "策略"}, "methodology"),
    ({"zsxq", "知识星球"}, {"交易规则", "交易制度", "QMT", "实盘"}, "trading-rules"),
    ({"zsxq", "知识星球"}, set(), "每日信息汇总"),  # zsxq 兜底 → 每日信息汇总
    #
    # ── 雪球 ──
    ({"xueqiu", "雪球"}, {"宏观研究", "宏观经济", "市场热点", "行业资讯", "政策宏观", "金融", "市场"}, "宏观研究"),
    ({"xueqiu", "雪球"}, {"散户情绪", "情绪", "散户", "股民"}, "retail-sentiment"),
    ({"xueqiu", "雪球"}, set(), "个股分析"),  # 雪球默认 → 个股分析
    #
    # ── 财联社/东方财富 ──
    ({"eastmoney_news", "东方财富"}, {"AI算力", "AI板块", "算力", "芯片", "半导体"}, "ai-computing"),
    ({"eastmoney_news", "东方财富"}, {"个股分析", "个股", "股票"}, "个股分析"),
    ({"eastmoney_news", "东方财富"}, {"新能源", "光伏", "锂电", "储能", "风电", "电动车"}, "new-energy"),
    ({"eastmoney_news", "东方财富"}, {"消费医药", "消费", "医药"}, "consumer-healthcare"),
    ({"eastmoney_news", "东方财富"}, {"高端制造", "机器人", "军工"}, "market-hotspots"),
    ({"eastmoney_news", "东方财富"}, {"周期行业", "化工", "有色", "钢铁"}, "cyclical-industries"),
    ({"eastmoney_news", "东方财富"}, {"散户情绪", "情绪", "散户"}, "retail-sentiment"),
    ({"eastmoney_news", "东方财富"}, set(), "宏观研究"),  # 财联社默认 → 宏观研究
    #
    # ── 发现报告 ──
    ({"发现报告", "fxbaogao"}, set(), "宏观研究"),
    #
    # ── 韭研公社 ──
    ({"jiuyan", "韭研", "韭研公社"}, set(), "个股分析"),
]


# 通过 source 关键词的 fallback 路由（低优先级语义匹配）
FALLBACK_SUBDIRS: dict[str, str] = {
    "retail": "retail-sentiment",
    "emotion": "retail-sentiment",
}

# 无法匹配任何规则时的默认目录
DEFAULT_FALLBACK_SUBDIR = "其他新闻"


# ── Marker Helpers ─────────────────────────────────────────────────────────────

def load_marker(path: Path) -> dict:
    """Load marker; tolerate corrupt/empty/partial-write and fall back to a
    ``.bak`` snapshot when the primary file is unreadable.

    Old behaviour: ``json.load`` on a truncated file (e.g. crash mid-write,
    disk full) raised → main ``except`` swallowed it → marker frozen.  Worse,
    a zero-byte marker previously raised and the next ``marker.get(..., 0)``
    would silently resume from id 0 (re-processing everything).  Now any read
    failure falls back to the ``.bak`` written by :func:`save_marker`.
    """
    default = {"last_processed_id": 0, "last_processed_at": None}
    bak = path.with_suffix(".json.bak")
    for candidate in (path, bak):
        if not candidate.exists():
            continue
        try:
            raw = candidate.read_text(encoding="utf-8").strip()
            if not raw:
                continue
            data = json.loads(raw)
            if not isinstance(data, dict) or "last_processed_id" not in data:
                continue
            # ensure required keys / sane types
            if not isinstance(data["last_processed_id"], int):
                data["last_processed_id"] = int(data["last_processed_id"])
            data.setdefault("last_processed_at", None)
            if candidate != path:
                logger.warning("Loaded marker from %s (primary corrupt/empty)", candidate.name)
            return data
        except (json.JSONDecodeError, OSError, ValueError, TypeError):
            continue
    logger.warning("marker.json unreadable and no valid .bak — starting from id 0")
    return default


def save_marker(path: Path, marker: dict) -> None:
    """原子写入：先写 .tmp 再 rename，并保留 .bak 备份。

    先把现存主文件复制为 ``.bak``（若存在），再做 tmp→replace 原子替换。
    这样即使新文件写坏（crash / 磁盘满 / partial write），下次
    :func:`load_marker` 仍能从 ``.bak`` 恢复到上一个已知好的 checkpoint。
    """
    bak = path.with_suffix(".json.bak")
    if path.exists():
        try:
            bak.write_bytes(path.read_bytes())
        except OSError:
            pass  # best-effort; 原子替换仍执行
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(marker, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(str(tmp), str(path))


# ── Lock Helpers ───────────────────────────────────────────────────────────────

LOCK_HEARTBEAT_INTERVAL = 50  # legacy: update heartbeat every N items (backup path)
# A lock held by a *live* PID whose heartbeat hasn't advanced in this many
# seconds is treated as a zombie (进程卡在同步 LLM 调用上, 心跳饿死) and
# reclaimed. 15 min comfortably exceeds the slowest single-LLM call (deepseek
# timeout=60s × fallback chain ≈ 2-3 min) yet well under cron cadence.
LOCK_HEARTBEAT_TIMEOUT = 900  # seconds
# Daemon thread that keeps heartbeat fresh while the main loop is blocked
# inside a synchronous LLM call.  Without this, heartbeat only ticks every
# LOCK_HEARTBEAT_INTERVAL items and starves to death on slow calls.
_heartbeat_thread: threading.Thread | None = None
_heartbeat_stop = threading.Event()


def _pid_alive(pid: int) -> bool:
    """Check if a process with the given PID is running (signal-0 probe)."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ProcessLookupError):
        return False


def _heartbeat_age_seconds(owner: dict) -> float | None:
    """Return age of ``heartbeat_at`` in seconds, or None if unparseable."""
    hb = owner.get("heartbeat_at")
    if not hb:
        return None
    try:
        hb_dt = datetime.fromisoformat(hb)
        if hb_dt.tzinfo is None:
            hb_dt = hb_dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - hb_dt).total_seconds()
    except (ValueError, TypeError):
        return None


def _read_lock_owner() -> dict | None:
    """Read lock file and return parsed owner dict, or None if old/unreadable format."""
    try:
        raw = LOCK_FILE.read_text(encoding="utf-8").strip()
        return json.loads(raw)
    except (json.JSONDecodeError, OSError, ValueError):
        return None


def _write_lock(window: str) -> None:
    """Write JSON lock file with owner metadata."""
    now = datetime.now(timezone.utc).isoformat()
    owner = {
        "pid": os.getpid(),
        "started_at": now,
        "heartbeat_at": now,
        "window": window,
        "cmdline": " ".join(sys.argv[:8]),
    }
    LOCK_FILE.write_text(json.dumps(owner, ensure_ascii=False), encoding="utf-8")


def update_lock_heartbeat() -> None:
    """Update heartbeat_at in the lock file if we own it."""
    owner = _read_lock_owner()
    if owner and owner.get("pid") == os.getpid():
        owner["heartbeat_at"] = datetime.now(timezone.utc).isoformat()
        try:
            LOCK_FILE.write_text(json.dumps(owner, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def _heartbeat_loop(interval: float = 60.0) -> None:
    """Background thread: keep heartbeat fresh while main loop may be blocked."""
    while not _heartbeat_stop.wait(interval):
        update_lock_heartbeat()


def _start_heartbeat_thread() -> None:
    """Start the background heartbeat daemon if not already running."""
    global _heartbeat_thread
    if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
        return
    _heartbeat_stop.clear()
    _heartbeat_thread = threading.Thread(
        target=_heartbeat_loop, name="refine-heartbeat", daemon=True
    )
    _heartbeat_thread.start()


def _stop_heartbeat_thread() -> None:
    """Signal the background heartbeat thread to stop."""
    _heartbeat_stop.set()


def acquire_lock(window: str = "") -> tuple[bool, dict | None]:
    """Try to acquire an exclusive lock file.

    Returns ``(acquired, owner_info)``.  When *acquired* is False,
    *owner_info* carries the current holder's metadata for diagnostics.

    A lock is considered reclaimable (stale) when **any** of:
      - PID is dead, OR
      - heartbeat hasn't advanced in ``LOCK_HEARTBEAT_TIMEOUT`` seconds
        (进程卡在同步 LLM 调用上 — 旧逻辑只看 PID liveness, 导致僵尸锁
        永不释放, 卡住后续 cron 窗口), OR
      - corrupt / old text format with mtime > 2h.

    Only a *live PID with fresh heartbeat* is honored as a real owner.
    """
    try:
        fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        _write_lock(window)
        return True, None
    except FileExistsError:
        owner = _read_lock_owner()
        if owner is None:
            # Old text format or corrupt — reclaim only if mtime > 2h
            try:
                mtime = os.path.getmtime(LOCK_FILE)
                if time.time() - mtime > 7200:
                    logger.warning("Reclaiming stale old-format lock (mtime >2h)")
                    os.unlink(LOCK_FILE)
                    return acquire_lock(window)
            except OSError:
                pass
            return False, {"lock_status": "stale_unknown_format"}
        # JSON format — inspect liveness & heartbeat freshness
        pid = owner.get("pid", 0)
        hb_age = _heartbeat_age_seconds(owner)
        if not _pid_alive(pid):
            logger.warning("Lock held by dead PID %s, reclaiming", pid)
            _safe_unlink_lock()
            return acquire_lock(window)
        if hb_age is not None and hb_age > LOCK_HEARTBEAT_TIMEOUT:
            # Live PID but heartbeat starved — zombie (blocked on sync LLM call).
            logger.warning(
                "Lock held by zombie PID %s (heartbeat %ds old > %ds), reclaiming",
                pid, int(hb_age), LOCK_HEARTBEAT_TIMEOUT,
            )
            _safe_unlink_lock()
            return acquire_lock(window)
        # Live PID + fresh heartbeat — genuine owner, do NOT steal
        return False, owner


def _safe_unlink_lock() -> None:
    """Unlink lock file, tolerating races where another process reclaimed it."""
    try:
        os.unlink(LOCK_FILE)
    except FileNotFoundError:
        pass
    except OSError:
        pass


def release_lock() -> None:
    """Release lock **only** if we own it (prevents clobbering a stolen lock)."""
    _stop_heartbeat_thread()
    owner = _read_lock_owner()
    if owner and owner.get("pid") == os.getpid():
        _safe_unlink_lock()
    elif owner is None:
        _safe_unlink_lock()


# ── Database ───────────────────────────────────────────────────────────────────

def get_db_url() -> str:
    """Load DB URL from SupremeFormless settings."""
    from skills.SupremeFormless.core.settings import get_db_url as sf_get_db_url
    return sf_get_db_url()


def fetch_incremental(db_url: str, last_id: int, limit: int) -> list[dict]:
    """Fetch news_data rows with id > last_id, ordered by id ASC."""
    sql = """
    SELECT
        id, title, content, source, created_at,
        COALESCE(url, source_url, '') AS url,
        extended_fields::text AS extended_fields
    FROM news_data
    WHERE id > %s
    ORDER BY id ASC
    LIMIT %s
    """
    items: list[dict] = []
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (last_id, limit))
            for row in cur.fetchall():
                item = dict(row)
                ef_raw = item.get("extended_fields") or ""
                ef: dict = {}
                if ef_raw:
                    try:
                        ef = json.loads(ef_raw)
                    except (json.JSONDecodeError, TypeError):
                        ef = {}
                item["extended_fields"] = ef
                # Extract llm_preprocess
                lp = ef.get("llm_preprocess") or ef.get("llm_preprocess_8b") or {}
                item["_preprocess"] = lp
                items.append(item)
    return items


def max_id(db_url: str) -> int:
    """Get the maximum id in news_data."""
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT MAX(id) FROM news_data")
            result = cur.fetchone()
            return int(result[0]) if result and result[0] else 0


# ── Routing ────────────────────────────────────────────────────────────────────

def route_category(source: str | None, category: str | None) -> str:
    """Return macraw subdirectory name based on source + category.

    Priority:
    1. FALLBACK_SUBDIRS — low-priority source keyword match (retail/emotion)
    2. ROUTING_MATRIX — precise (source, category) → subdir mapping
       - Exact category match takes priority within same source
       - Empty category_set matches any category (source-level default)
    3. Source-level hardcoded rules for legacy sources not in ROUTING_MATRIX
    4. DEFAULT_FALLBACK_SUBDIR = "其他新闻"
    """
    source = (source or "").strip().lower()
    category = (category or "").strip()

    # Step 1: Check retail/emotion source routing (low-pri keyword match)
    for key, subdir in FALLBACK_SUBDIRS.items():
        if key in source:
            return subdir

    # Step 2: Check routing matrix (source + category precision)
    for src_set, cat_set, subdir in ROUTING_MATRIX:
        if any(s in source for s in src_set):
            if not cat_set:  # empty set = match any category (fallback for this source)
                return subdir
            if category in cat_set:
                return subdir
            # Category didn't match this entry; continue to next for same source
            # (which should be a broader match or the source-level fallback)
            continue

    # Step 3: Source-level hardcoded fallbacks for sources not in ROUTING_MATRIX
    # 金斧头: 统一路由到"其他新闻"
    if "jinfutou" in source or "金斧头" in source:
        return "其他新闻"

    # 发现报告变体: 路由到宏观研究
    if "发现报告" in source:
        return "宏观研究"

    # Step 4: Ultimate fallback — "其他新闻" (not "每日信息汇总")
    return DEFAULT_FALLBACK_SUBDIR


# ── Difficulty Classification ──────────────────────────────────────────────────

def classify_difficulty(item: dict) -> str:
    """Classify item difficulty by content length and pre-summary presence.

    Returns one of: "skip_llm", "easy", "medium", "hard".
    """
    lp = item.get("_preprocess") or {}
    # 已有预摘要 → 简单（跳过 LLM）
    if lp.get("summary"):
        return "skip_llm"
    content = (item.get("content") or "")
    content_len = len(content)
    if content_len < 200:
        return "easy"      # glm-5-turbo
    elif content_len < 1000:
        return "medium"    # glm-5-turbo
    else:
        return "hard"      # deepseek


def _load_env_var(name: str) -> str | None:
    """Load an environment variable from env or .env files (check multiple locations)."""
    val = os.environ.get(name)
    if val:
        return val
    # Check SupremeFormless .env first, then workspace root .env
    for candidate in [
        WORKSPACE_ROOT / "skills" / "SupremeFormless" / ".env",
        WORKSPACE_ROOT / ".env",
    ]:
        if candidate.exists():
            for line in candidate.read_text().splitlines():
                line = line.strip()
                if line.startswith(f"{name}="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def _redact_token(text: str) -> str:
    """Remove Bearer token patterns from text to prevent token leakage."""
    return re.sub(r"Bearer\s+[A-Za-z0-9_\-\.]+", "Bearer <REDACTED>", text)


def _probe_provider(
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    system_prompt: str,
    max_tokens: int = 200,
    temperature: float = 0.3,
    timeout: int = 30,
    extra_body: dict | None = None,
    extra_headers: dict | None = None,
) -> dict:
    """Low-level urllib-based chat completion call with rich diagnostics.

    Returns a dict with keys:
        ok (bool), content (str|None), reasoning_content (str|None),
        finish_reason (str|None), usage (dict|None), http_status (int),
        error (str|None), elapsed_ms (float).

    Never raises — always returns a dict.
    """
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if extra_body:
        payload.update(extra_body)
    # reasoning 模型自动关闭 thinking（通过 rainevo 统一工具，单一事实来源）
    apply_reasoning_payload(payload, model)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers: dict = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    if extra_headers:
        headers.update(extra_headers)

    t0 = time.time()
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        elapsed = (time.time() - t0) * 1000

        choices = body.get("choices", [])
        content: str | None = None
        reasoning_content: str | None = None
        finish_reason: str | None = None
        if choices:
            msg = choices[0].get("message", {})
            content = (msg.get("content") or "").strip() or None
            reasoning_content = (msg.get("reasoning_content") or "").strip() or None
            finish_reason = choices[0].get("finish_reason")
        usage = body.get("usage")
        return {
            "ok": bool(content),
            "content": content,
            "reasoning_content": reasoning_content,
            "finish_reason": finish_reason,
            "usage": usage,
            "http_status": 200,
            "error": None,
            "elapsed_ms": round(elapsed, 0),
        }
    except urllib.error.HTTPError as e:
        elapsed = (time.time() - t0) * 1000
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            err_body = "<unreadable>"
        return {
            "ok": False, "content": None, "reasoning_content": None,
            "finish_reason": None, "usage": None,
            "http_status": e.code,
            "error": _redact_token(f"HTTP {e.code}: {err_body}"),
            "elapsed_ms": round(elapsed, 0),
        }
    except urllib.error.URLError as e:
        elapsed = (time.time() - t0) * 1000
        is_timeout = "timed out" in str(e).lower()
        return {
            "ok": False, "content": None, "reasoning_content": None,
            "finish_reason": None, "usage": None,
            "http_status": 0,
            "error": "timeout" if is_timeout else _redact_token(str(e.reason)),
            "elapsed_ms": round(elapsed, 0),
        }
    except Exception as e:
        elapsed = (time.time() - t0) * 1000
        return {
            "ok": False, "content": None, "reasoning_content": None,
            "finish_reason": None, "usage": None,
            "http_status": 0,
            "error": _redact_token(str(e))[:500],
            "elapsed_ms": round(elapsed, 0),
        }


# ── Provider Credential Helpers ─────────────────────────────────────────────────

def _get_glm_credential() -> tuple[str, str] | None:
    """Get GLM coding-plan (base_url, api_key).

    所有 GLM 模型（glm-5.2 / glm-5-turbo）共用同一个 coding plan，
    因此统一用 config.yaml zai provider 的 base_url + .env 的 GLM_API_KEY，
    不再单独从 auth.json credential_pool 读取（与 cron / glm_router / zhipu_vl 等一致）。
    """
    api_key = _load_env_var("GLM_API_KEY") or ""
    if not api_key:
        return None
    return _GLM_BASE_URL, api_key


def _get_deepseek_credential() -> tuple[str, str]:
    """Get (base_url, api_key) for DeepSeek from env."""
    api_key = _load_env_var("DEEPSEEK_API_KEY") or ""
    base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    return base_url, api_key


# ── Provider Healthcheck ────────────────────────────────────────────────────────

HEALTHCHECK_TIMEOUT = 20  # GLM healthcheck > 20s → degraded

_HEALTH_SMOKE_LONG = (
    "请阅读以下内容并写一段30-60字的中文摘要："
    "国务院常务会议指出，要实施更加积极有为的宏观政策，"
    "扩大国内需求，推动科技创新和产业创新融合发展，"
    "稳住经济基本盘，防范化解重点领域风险。"
)
_HEALTH_SMOKE_SHORT = "回复OK两个字母。"


def run_provider_healthcheck() -> dict:
    """Probe all providers. Returns {provider: {status, http_status, ...}}.

    Never includes tokens or keys in the output.
    Criteria for 'ok': HTTP 2xx AND content non-empty.
    """
    health: dict[str, dict] = {}

    # ── DeepSeek (non-thinking) ──
    ds_base, ds_key = _get_deepseek_credential()
    if ds_key:
        r = _probe_provider(
            ds_base, ds_key, "deepseek-v4-flash",
            _HEALTH_SMOKE_SHORT, "助手",
            max_tokens=100, temperature=0.1, timeout=HEALTHCHECK_TIMEOUT,
        )
        if r["ok"]:
            status = "ok"
        elif r["error"] == "timeout":
            status = "timeout"
        else:
            status = "error"
        health["deepseek"] = {
            "status": status,
            "http_status": r["http_status"],
            "content_len": len(r["content"]) if r["content"] else 0,
            "elapsed_ms": r["elapsed_ms"],
            "error": r["error"],
        }
    else:
        health["deepseek"] = {"status": "no_key", "http_status": 0, "content_len": 0}

    # ── GLM/ZAI (coding endpoint, raw glm-5-turbo) ──
    glm_cred = _get_glm_credential()
    if glm_cred:
        glm_base, glm_token = glm_cred
        r = _probe_provider(
            glm_base, glm_token, "glm-5-turbo",
            _HEALTH_SMOKE_SHORT, "助手",
            max_tokens=800, temperature=0.1, timeout=HEALTHCHECK_TIMEOUT,
        )
        if r["ok"]:
            status = "degraded" if r["elapsed_ms"] > 20000 else "ok"
        elif r["error"] == "timeout":
            status = "timeout"
        else:
            status = "error"
        health["glm5turbo"] = {
            "status": status,
            "http_status": r["http_status"],
            "content_len": len(r["content"]) if r["content"] else 0,
            "elapsed_ms": r["elapsed_ms"],
            "error": r["error"],
        }
    else:
        health["glm5turbo"] = {"status": "no_credential", "http_status": 0, "content_len": 0}

    return health


# ── LLM Stats & Circuit Breaker ─────────────────────────────────────────────────

CIRCUIT_BREAKER_THRESHOLD = 20  # consecutive empty/error → disable provider


class LLMStats:
    """Track per-provider and aggregate LLM health."""

    def __init__(self) -> None:
        self.attempted: int = 0
        self.success: int = 0
        self.empty: int = 0
        self.timeout: int = 0
        self.http_error: int = 0
        self._provider_consecutive_empty: dict[str, int] = {}
        self.llm_by_provider: dict[str, dict] = {}

    def _init_provider(self, provider: str) -> None:
        if provider not in self.llm_by_provider:
            self.llm_by_provider[provider] = {
                "attempted": 0, "success": 0, "empty": 0,
                "timeout": 0, "http_error": 0, "content_lens": [],
            }

    def record_attempt(self, provider: str = "unknown") -> None:
        """Record an API attempt (call before the outcome method)."""
        self._init_provider(provider)
        self.attempted += 1
        self.llm_by_provider[provider]["attempted"] += 1

    def record_success(self, provider: str = "unknown", content_len: int = 0) -> None:
        # 重置该 provider 的连续失败计数：熔断只在持续失败时生效，
        # 一次成功即可恢复（否则熔断打开后 _try_provider 直接跳过，
        # 该 provider 永无机会被重新调用 → 本 run 内永久死锁）。
        self._init_provider(provider)
        self.success += 1
        self.llm_by_provider[provider]["success"] += 1
        self.llm_by_provider[provider]["content_lens"].append(content_len)
        self._provider_consecutive_empty.pop(provider, None)

    def record_empty(self, provider: str = "unknown") -> None:
        self._init_provider(provider)
        self.empty += 1
        self.llm_by_provider[provider]["empty"] += 1
        self._provider_consecutive_empty[provider] = self._provider_consecutive_empty.get(provider, 0) + 1

    def record_timeout(self, provider: str = "unknown") -> None:
        self._init_provider(provider)
        self.timeout += 1
        self.llm_by_provider[provider]["timeout"] += 1
        self._provider_consecutive_empty[provider] = self._provider_consecutive_empty.get(provider, 0) + 1

    def record_http_error(self, provider: str = "unknown") -> None:
        self._init_provider(provider)
        self.http_error += 1
        self.llm_by_provider[provider]["http_error"] += 1
        self._provider_consecutive_empty[provider] = self._provider_consecutive_empty.get(provider, 0) + 1

    def circuit_broken(self, provider: str) -> bool:
        """Return True if *provider* should be skipped this run."""
        return self._provider_consecutive_empty.get(provider, 0) >= CIRCUIT_BREAKER_THRESHOLD

    @property
    def all_down(self) -> bool:
        """True when every LLM attempt failed (success == 0 and attempted > 0)."""
        return self.attempted > 0 and self.success == 0

    def to_dict(self) -> dict:
        return {
            "llm_attempted": self.attempted,
            "llm_success": self.success,
            "llm_empty": self.empty,
            "llm_timeout": self.timeout,
            "llm_http_error": self.http_error,
            "llm_by_provider": dict(self.llm_by_provider),
        }


# ── LLM Summary (多模型路由) ────────────────────────────────────────────────────

_SUMMARY_PROMPT = "为以下新闻写一段20-80字的中文摘要，简洁专业，直接输出摘要文本，不要额外解释。"
_SUMMARY_SYSTEM = "你是一个金融新闻摘要助手。输出简洁、信息密集的中文摘要。"


def call_llm_summary(
    item: dict,
    difficulty: str,
    llm_stats: LLMStats | None = None,
    disabled_providers: set[str] | None = None,
) -> str | None:
    """Call LLM summary with model routing based on difficulty.

    - "skip_llm": 从 llm_preprocess 取 summary，不调 API
    - "easy":     调 glm-5-turbo（coding endpoint, max_tokens=1200）
    - "medium":   调 glm-5-turbo（coding endpoint, max_tokens=1200, 无 reasoning_effort）
    - "hard":     调 deepseek-v4-flash (thinking:disabled)
    - fallback:   任意模型失败 → deepseek non-thinking

    Providers in *disabled_providers* (from healthcheck) are skipped this run.
    Reports outcomes to *llm_stats* if provided.

    Returns summary text or None on failure.
    """
    title = item.get("title") or ""
    content = item.get("content") or ""
    text = (title + " " + content)[:2000]
    disabled = disabled_providers or set()

    # ── skip_llm: 已有预摘要，直接返回 ──
    if difficulty == "skip_llm":
        lp = item.get("_preprocess") or {}
        summary = lp.get("summary")
        if summary:
            return summary
        logger.debug("skip_llm but no summary found, falling back to easy")
        difficulty = "easy"

    prompt = f"{_SUMMARY_PROMPT}\n\n标题：{title}\n内容：{text[:1500]}"
    system_prompt = _SUMMARY_SYSTEM

    def _try_provider(
        provider: str,
        base_url: str, api_key: str, model: str,
        max_tokens: int = 1200, timeout: int = 30,
        extra_body: dict | None = None,
    ) -> str | None:
        """Attempt one provider; return content or None."""
        if provider in disabled:
            logger.info("Provider %s disabled by healthcheck, skipping", provider)
            return None
        if llm_stats and llm_stats.circuit_broken(provider):
            logger.warning("Circuit breaker open for %s, skipping", provider)
            return None
        if llm_stats:
            llm_stats.record_attempt(provider)
        r = _probe_provider(
            base_url, api_key, model,
            prompt, system_prompt,
            max_tokens=max_tokens, temperature=0.3, timeout=timeout,
            extra_body=extra_body,
        )
        content_len = len(r["content"]) if r["content"] else 0
        reasoning_len = len(r["reasoning_content"]) if r["reasoning_content"] else 0
        logger.info(
            "provider=%s model=%s ok=%s http=%s content_len=%d reasoning_len=%d "
            "finish=%s usage=%s elapsed_ms=%s",
            provider, model, r["ok"], r["http_status"], content_len, reasoning_len,
            r["finish_reason"],
            json.dumps(r["usage"], ensure_ascii=False) if r["usage"] else None,
            r["elapsed_ms"],
        )
        if r["ok"] and r["content"]:
            if llm_stats:
                llm_stats.record_success(provider, content_len)
            return r["content"]
        # ── failure: record by type ──
        if r["error"] == "timeout":
            if llm_stats:
                llm_stats.record_timeout(provider)
        elif r["http_status"] >= 400:
            if llm_stats:
                llm_stats.record_http_error(provider)
        else:
            if llm_stats:
                llm_stats.record_empty(provider)
        logger.warning(
            "provider=%s model=%s failed: http=%s error=%s content_len=%d reasoning_len=%d",
            provider, model, r["http_status"], r["error"], content_len, reasoning_len,
        )
        return None

    # ── medium: glm-5-turbo via zai coding plan ──
    if difficulty == "medium":
        glm_cred = _get_glm_credential()
        if glm_cred:
            glm_base, glm_token = glm_cred
            result = _try_provider(
                "glm5turbo", glm_base, glm_token, "glm-5-turbo",
                max_tokens=1200, timeout=60,
            )
            if result:
                return result

    # ── easy: glm-5-turbo via zai coding plan ──
    if difficulty == "easy":
        glm_cred = _get_glm_credential()
        if glm_cred:
            glm_base, glm_token = glm_cred
            result = _try_provider(
                "glm5turbo", glm_base, glm_token, "glm-5-turbo",
                max_tokens=1200, timeout=30,
            )
            if result:
                return result
        else:
            logger.warning("GLM credential not found, falling back to deepseek")

    # ── hard/fallback: deepseek-v4-flash (non-thinking) ──
    ds_base, ds_key = _get_deepseek_credential()
    if not ds_key:
        logger.error("DEEPSEEK_API_KEY not set, cannot produce summary")
        if llm_stats:
            llm_stats.record_attempt("deepseek")
            llm_stats.record_empty("deepseek")
        return None

    result = _try_provider(
        "deepseek", ds_base, ds_key, "deepseek-v4-flash",
        max_tokens=800, timeout=30,
    )
    return result


# ── Macraw Writing ─────────────────────────────────────────────────────────────

def _clean_filename(s: str, max_len: int = 60) -> str:
    """Clean string for use in filenames."""
    s = re.sub(r"[^\w\s\u4e00-\u9fff\-]", "", s)
    s = re.sub(r"\s+", "-", s).strip("-")
    return s[:max_len]


def _compute_macraw_filepath(
    item: dict, macraw_root: Path, subdir: str,
) -> Path:
    """Compute the target macraw filepath for *item* without creating it.

    Uses the exact same path rules as ``write_macraw_file`` (shared logic).
    """
    dt_str = item.get("created_at")
    if dt_str:
        try:
            dt_obj = dt_str if isinstance(dt_str, datetime) else datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
            date_str = dt_obj.strftime("%Y%m%d_%H%M%S")
        except (ValueError, TypeError):
            date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    else:
        date_str = datetime.now().strftime("%Y%m%d_%H%M%S")

    source = (item.get("source") or "unknown").strip()
    item_id = item.get("id") or 0
    title_clean = _clean_filename(item.get("title") or f"item-{item_id}", 40)
    filename = f"{date_str}-{source}-{title_clean}-{item_id}.md"
    if len(filename) > 200:
        mid = len(filename) // 2
        filename = filename[:90] + "..." + filename[-105:]

    # ⚠️ Phase 2 (2026-07-06): postcrawl_refine 输出已从 raw/ 重定向到 daily-info/
    # 注: raw/ 目录本身仍活跃 — decompose.py / generate_review.py /
    # retail_sentiment_a_share.py 会继续往 finance/raw/ 写 (历史链路保留)
    subdir_path = macraw_root / "finance" / "daily-info" / subdir
    return subdir_path / filename


def write_macraw_file(
    item: dict,
    macraw_root: Path,
    subdir: str,
    crawl_window: str,
    llm_summary: str | None,
) -> Path | None:
    """Write a single news item to macraw as a markdown file.

    Returns the Path of the written file, or None if skipped (duplicate).
    """
    filepath = _compute_macraw_filepath(item, macraw_root, subdir)

    if filepath.exists():
        return None  # Skip duplicate

    # 确保目录存在（函数自洽：调用方可能未预先创建）
    filepath.parent.mkdir(parents=True, exist_ok=True)

    # Extract llm_preprocess fields
    lp = item.get("_preprocess") or {}
    category = lp.get("category") or item.get("category") or ""
    sentiment = lp.get("sentiment") or ""
    stock_codes = lp.get("stock_codes") or []
    if isinstance(stock_codes, str):
        stock_codes = [s.strip() for s in stock_codes.split(",") if s.strip()]
    stock_codes_str = ", ".join(str(c) for c in stock_codes[:8])

    # Re-derive path display vars (also computed in _compute_macraw_filepath, needed here for markdown)
    dt_str = item.get("created_at")
    if dt_str:
        try:
            dt_obj = dt_str if isinstance(dt_str, datetime) else datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
            date_str = dt_obj.strftime("%Y%m%d_%H%M%S")
        except (ValueError, TypeError):
            date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    else:
        date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    source = (item.get("source") or "unknown").strip()
    item_id = item.get("id") or 0

    title_display = item.get("title") or "(无标题)"
    content_display = (item.get("content") or "")[:500]
    summary_display = llm_summary or lp.get("summary") or "(无摘要)"
    url = item.get("url") or ""

    # Build markdown content
    lines = [
        "---",
        f'title: "{date_str}-{source}-batch"',
        'type: "raw"',
        'domain: "finance"',
        f'source: "{source}"',
        f'category: "{category}"',
        f'crawl_window: "{crawl_window}"',
        f'crawled_at: "{dt_str}"',
        "items_count: 1",
        "llm_processed: true",
        "tags:",
        '  - "auto_ingested"',
        f'  - "{source}"',
        "---",
        "",
        f"## {date_str} {source}·{category}",
        "",
        f"### 1. {title_display}",
        f"- **来源**: {source}",
        f"- **情绪**: {sentiment}",
        f"- **股票**: {stock_codes_str}",
        f"- **URL**: {url}",
        f"- **摘要**: {summary_display}",
        f"- **内容预览**: {content_display}",
        f"- **news_data_id**: {item_id}",
        "",
    ]

    # Atomic write
    tmp_path = filepath.with_suffix(".md.tmp")
    tmp_path.write_text("\n".join(lines), encoding="utf-8")
    os.replace(str(tmp_path), str(filepath))

    return filepath


# ── Wiki Compile Trigger ──────────────────────────────────────────────────────

def trigger_compile(macraw_files: list[Path], dry_run: bool = False) -> dict:
    """写入 macraw 后触发 Wiki 增量编译。

    600s 超时后重试一次（用更短的超时 + 单域串行降级），避免大积压时
    compile 永远超时、Wiki 长期不增量编译。macraw 文件已落盘，编译失败
    不丢数据，仅影响 Wiki 索引新鲜度。
    """
    if dry_run or not macraw_files:
        return {"returncode": 0, "stdout_tail": "", "stderr_tail": "", "dry_run": dry_run}

    def _run(cmd: list[str], timeout: int) -> dict:
        try:
            proc = subprocess.run(
                cmd, cwd=str(WORKSPACE_ROOT), timeout=timeout,
                capture_output=True, text=True,
            )
            return {
                "returncode": proc.returncode,
                "stdout_tail": proc.stdout[-2000:] if proc.stdout else "",
                "stderr_tail": proc.stderr[-2000:] if proc.stderr else "",
            }
        except subprocess.TimeoutExpired:
            logger.warning("wiki compile timed out after %ds (cmd=%s)", timeout, " ".join(cmd[1:]))
            return {"returncode": -1, "stdout_tail": "", "stderr_tail": f"timeout({timeout}s)"}
        except FileNotFoundError as e:
            logger.warning("wiki compile script not found: %s", e)
            return {"returncode": -1, "stdout_tail": "", "stderr_tail": str(e)}
        except Exception as e:
            logger.warning("wiki compile trigger failed: %s", e)
            return {"returncode": -1, "stdout_tail": "", "stderr_tail": str(e)}

    full_cmd = [
        sys.executable, "skills/rainevo/scripts/wiki_compile_router.py",
        "--domains", "finance", "--tiers", "parallel", "--max-parallel", "20",
    ]
    result = _run(full_cmd, timeout=600)
    if result.get("returncode") == -1 and "timeout" in result.get("stderr_tail", ""):
        # Retry: 单域串行 + 短超时降级
        logger.warning("wiki compile timed out, retrying in degraded single-domain mode")
        degrade_cmd = [
            sys.executable, "skills/rainevo/scripts/wiki_compile_router.py",
            "--domains", "finance", "--tiers", "serial",
        ]
        retry = _run(degrade_cmd, timeout=300)
        retry["retried"] = True
        retry["first_attempt"] = result
        return retry
    return result


# ── Main Pipeline ──────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="爬虫→macraw→Wiki 自动提炼管道",
    )
    parser.add_argument("--window", default="crawl-auto", help="爬虫窗口标识，如 crawl-01-midnight")
    parser.add_argument("--limit", type=int, default=500, help="最大处理条数，默认 500")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入、不触发编译")
    parser.add_argument("--since", help="覆盖 marker，从指定时间戳开始处理 (ISO8601)")
    parser.add_argument("--fallback-summary", default=None, const="content-prefix",
                        nargs="?", metavar="MODE",
                        help="LLM 全失败时用本地摘要（如 content-prefix），可推进 marker")
    parser.add_argument("--healthcheck-only", action="store_true",
                        help="仅运行 provider healthcheck 并退出")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )

    result: dict[str, Any] = {
        "status": "ok",
        "window": args.window,
        "fetched": 0,
        "written_files": 0,
        "duplicate_skipped": 0,
        "errors": 0,
        "error_details": [],
        "compile_triggered": {},
        "dry_run": args.dry_run,
        "marker_from": 0,
        "marker_to": 0,
        "marker_stalled": False,
        "provider_health": {},
        "provider_disabled": [],
    }

    llm_stats = LLMStats()

    # ── Healthcheck-only mode: probe and exit ──
    if args.healthcheck_only:
        health = run_provider_healthcheck()
        disabled = sorted({k for k, v in health.items()
                           if v.get("status") not in ("ok",)})
        output = {
            "healthcheck": True,
            "provider_health": health,
            "provider_disabled": disabled,
            "all_providers_ok": len(disabled) == 0,
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0

    # ── Lock ──
    if not args.dry_run:
        acquired, lock_owner = acquire_lock(window=args.window)
        if not acquired:
            owner_info = lock_owner or {}
            hb_age = _heartbeat_age_seconds(owner_info)
            logger.warning(
                "Another instance is running (lock held): pid=%s window=%s started=%s"
                " heartbeat_age=%ss cmdline=%s",
                owner_info.get("pid", "?"), owner_info.get("window", "?"),
                owner_info.get("started_at", "?"),
                "?" if hb_age is None else int(hb_age),
                owner_info.get("cmdline", "?"),
            )
            result["lock_status"] = "skipped_lock_held"
            result["lock_owner"] = {
                "pid": owner_info.get("pid"),
                "window": owner_info.get("window"),
                "started_at": owner_info.get("started_at"),
                "heartbeat_at": owner_info.get("heartbeat_at"),
                "heartbeat_age_min": None if hb_age is None else round(hb_age / 60, 1),
                "cmdline": owner_info.get("cmdline"),
            }
            result["status"] = "failed" if owner_info.get("pid") else "partial"
            result["error_details"].append("lock_held")
            print(json.dumps(result, ensure_ascii=False))
            return 0
        # Acquired — start background heartbeat so it stays fresh even when the
        # main loop blocks inside a synchronous LLM call (old per-N-items tick
        # starved to death on slow calls, producing un-reclaimable zombie locks).
        _start_heartbeat_thread()
    else:
        acquired = True  # dry-run: pretend locked

    result["lock_status"] = "acquired" if acquired else "skipped_lock_held"

    try:
        # ── Provider healthcheck ──
        provider_health = run_provider_healthcheck()
        disabled_providers = {
            k for k, v in provider_health.items()
            if v.get("status") not in ("ok",)
        }
        result["provider_health"] = provider_health
        result["provider_disabled"] = sorted(disabled_providers)
        for prov, h in provider_health.items():
            lvl = logging.WARNING if h.get("status") not in ("ok",) else logging.INFO
            logger.log(lvl,
                       "Provider %s: status=%s http=%s content_len=%s elapsed=%sms",
                       prov, h.get("status"), h.get("http_status"),
                       h.get("content_len"), h.get("elapsed_ms"))

        # ── Marker ──
        marker = load_marker(MARKER_FILE)
        last_id = marker.get("last_processed_id", 0)
        result["marker_from"] = last_id

        if args.since:
            # Override: find id from timestamp
            logger.info("Overriding marker with --since %s", args.since)
            try:
                from skills.SupremeFormless.core.settings import get_db_url as sf_gdu
                db_url = sf_gdu()
                sql = "SELECT MIN(id) FROM news_data WHERE created_at >= %s"
                with psycopg.connect(db_url) as conn:
                    with conn.cursor() as cur:
                        cur.execute(sql, (args.since,))
                        r = cur.fetchone()
                        if r and r[0]:
                            last_id = int(r[0]) - 1
                            logger.info("Override last_id to %d (before first id >= %s)", last_id, args.since)
            except Exception as e:
                logger.warning("Failed to resolve --since: %s", e)

        logger.info("Starting refine. last_processed_id=%d, window=%s, limit=%d, dry_run=%s",
                     last_id, args.window, args.limit, args.dry_run)

        # ── Fetch —─
        db_url = get_db_url()
        items = fetch_incremental(db_url, last_id, args.limit)
        result["fetched"] = len(items)

        if not items:
            logger.info("No new items to process")
            result["marker_to"] = last_id
            result["compile_triggered"] = {"skipped": "no_items"}
            result.update(llm_stats.to_dict())
            result["llm_all_down"] = False
            print(json.dumps(result, ensure_ascii=False))
            return 0

        logger.info("Fetched %d new items from news_data (id > %s)", len(items), last_id)

        # ── Process each item ──
        written_files: list[Path] = []
        max_processed_id = last_id
        any_llm_failure_on_new: bool = False  # non-duplicate item where LLM failed w/o fallback

        for idx, item in enumerate(items):
            item_id = item.get("id") or 0
            if item_id > max_processed_id:
                max_processed_id = item_id

            source = item.get("source") or "unknown"
            lp = item.get("_preprocess") or {}
            category = lp.get("category") or ""

            # Route
            subdir = route_category(source, category)
            logger.debug("[%d/%d] id=%d source=%s category=%s -> %s",
                         idx + 1, len(items), item_id, source, category, subdir)

            # Classify difficulty
            difficulty = classify_difficulty(item)
            logger.debug("  difficulty=%s", difficulty)

            if args.dry_run:
                continue

            # ── Duplicate check BEFORE LLM ──
            # ⚠️ Phase 2 (2026-07-06): 输出路径从 raw/ → daily-info/
            target_dir = MACRAW_ROOT / "finance" / "daily-info" / subdir
            filepath = _compute_macraw_filepath(item, MACRAW_ROOT, subdir)

            if filepath.exists():
                logger.debug("[%d/%d] Duplicate (file exists): %s", idx + 1, len(items), filepath.name)
                result["duplicate_skipped"] += 1
                continue  # skip LLM + write, but allow marker to advance (file already exists)

            # ── LLM summary (multi-model routing with circuit breaker) ──
            llm_summary = call_llm_summary(
                item, difficulty,
                llm_stats=llm_stats,
                disabled_providers=disabled_providers,
            )
            if llm_summary:
                logger.debug("  LLM summary: %s", llm_summary[:80])
                fallback_mode = None
            else:
                logger.debug("  No LLM summary (using preprocess or empty)")

                # ── Fallback summary modes ──
                if args.fallback_summary == "content-prefix":
                    prefix = (item.get("title") or "")[:80]
                    content_prefix = (item.get("content") or "")[:120]
                    if prefix and content_prefix:
                        llm_summary = f"{prefix} {content_prefix}"
                    elif prefix:
                        llm_summary = prefix
                    elif content_prefix:
                        llm_summary = content_prefix
                    else:
                        llm_summary = "(无可用的 content-prefix 摘要)"
                    fallback_mode = "content_prefix"
                    logger.debug("  Fallback summary (content-prefix): %s", llm_summary[:80])
                else:
                    fallback_mode = None
                    any_llm_failure_on_new = True  # new item, LLM failed, no fallback

            # ── Write macraw file ──
            # 当 LLM 全失败且无 fallback 时，不写出带"(无摘要)"的文件：
            # 否则下次 run 因文件已存在被 duplicate_skipped，marker 虽能恢复推进，
            # 但该条目被永久写成无摘要、永远不会被重新摘要。stall marker + 不写入，
            # 二者语义一致，下次 run 会重新尝试 LLM。
            if llm_summary is None and any_llm_failure_on_new and not args.fallback_summary:
                logger.info("[%d/%d] id=%d LLM failed w/o fallback — skip write, stall for retry",
                            idx + 1, len(items), item_id)
                continue

            os.makedirs(str(target_dir), exist_ok=True)
            written_path = write_macraw_file(
                item=item,
                macraw_root=MACRAW_ROOT,
                subdir=subdir,
                crawl_window=args.window,
                llm_summary=llm_summary,
            )
            if written_path:
                written_files.append(written_path)
                result["written_files"] += 1
                logger.info("  Written: %s", written_path.name)
            else:
                result["duplicate_skipped"] += 1
                logger.debug("  Skipped (duplicate on race): id=%d", item_id)

            # ── Heartbeat every N items ──
            if (idx + 1) % LOCK_HEARTBEAT_INTERVAL == 0:
                update_lock_heartbeat()

        # ── Determine marker advancement ──
        # Rules:
        #  - duplicate_existing_file: ALWAYS advance (file already exists)
        #  - written with LLM success: advance
        #  - written with content-prefix fallback: advance (user opted in via --fallback-summary)
        #  - LLM all-down on new items without fallback: STALL (don't advance past those items)
        marker_all_down = llm_stats.all_down and any_llm_failure_on_new
        result["llm_all_down"] = marker_all_down

        if not args.dry_run:
            if marker_all_down and not args.fallback_summary:
                # Do NOT advance marker — stall on non-duplicate items with LLM failures
                # max_processed_id still reflects the last seen id, but we don't save it
                # Instead we keep marker where it was (last_id)
                logger.warning(
                    "All LLM providers down and no --fallback-summary — stalling marker at %d",
                    last_id,
                )
                result["marker_stalled"] = True
                result["marker_to"] = last_id
            else:
                # Advance marker normally
                marker["last_processed_id"] = max_processed_id
                marker["last_processed_at"] = datetime.now(timezone.utc).isoformat()
                save_marker(MARKER_FILE, marker)
                result["marker_to"] = max_processed_id
                logger.info("Updated marker: last_processed_id=%s", max_processed_id)

        # ── Trigger compile ──
        if not args.dry_run and written_files:
            compile_result = trigger_compile(written_files, dry_run=False)
            result["compile_triggered"] = compile_result
            logger.info("Wiki compile triggered: rc=%s", compile_result.get("returncode"))
        else:
            result["compile_triggered"] = {"skipped": "no_new_files" if not written_files else "dry_run"}

        # ── Determine status ──
        if result.get("lock_status") == "skipped_lock_held":
            result["status"] = "failed"
        elif marker_all_down and not args.fallback_summary and result["written_files"] == 0:
            result["status"] = "failed"
        elif result["errors"] > 0:
            result["status"] = "partial"
        else:
            result["status"] = "ok"

        # ── Merge LLM stats ──
        result.update(llm_stats.to_dict())

        # ── Output JSON result ──
        print(json.dumps(result, ensure_ascii=False))

    except Exception as e:
        logger.exception("Pipeline failed")
        result["status"] = "failed"
        result["errors"] += 1
        result["error_details"].append(str(e))
        result.update(llm_stats.to_dict())
        if "llm_all_down" not in result:
            result["llm_all_down"] = llm_stats.all_down
        print(json.dumps(result, ensure_ascii=False))
        return 1
    finally:
        if not args.dry_run and result.get("lock_status") == "acquired":
            release_lock()

    # Success/partial
    return 0 if result["status"] in ("ok", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
