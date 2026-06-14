from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from skills.rainevo.core.llm_config import (
    _PER_CALL_TIMEOUT,
    _split_model_endpoint,
    _try_single_model,
    call_llm_str,
    get_llm_route_chain,
)

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class LLMAttempt:
    model: str
    ok: bool
    content: str
    error: str = ""
    retries: int = 0


@dataclass
class FallbackRecord:
    raw_path: str
    provider: str
    model: str
    success: bool
    latency_ms: float
    tokens_in: int = 0
    tokens_out: int = 0
    error: str = ""


class FallbackStats:
    """累积 fallback 统计"""

    def __init__(self) -> None:
        self.records: list[FallbackRecord] = []
        self._paths: list[list[FallbackRecord]] = []
        self._lock = threading.Lock()

    def add(self, record: FallbackRecord) -> None:
        with self._lock:
            self.records.append(record)
            self._paths.append([record])

    def add_path(self, records: list[FallbackRecord]) -> None:
        if not records:
            return
        with self._lock:
            path_records = list(records)
            self.records.extend(path_records)
            self._paths.append(path_records)

    def reset(self) -> None:
        with self._lock:
            self.records.clear()
            self._paths.clear()

    def summary(self) -> dict[str, Any]:
        """返回 {total, primary_hits, fallback_hits, by_provider, avg_latency_ms}"""
        with self._lock:
            paths = [list(path) for path in self._paths]
            records = list(self.records)

        total = len(paths)
        primary_hits = 0
        fallback_hits = 0
        failed = 0

        for path in paths:
            if not path:
                continue
            if path[0].success:
                primary_hits += 1
            elif any(record.success for record in path[1:]):
                fallback_hits += 1
            else:
                failed += 1

        by_provider: dict[str, dict[str, Any]] = {}
        for record in records:
            provider_stats = by_provider.setdefault(
                record.provider,
                {
                    "attempts": 0,
                    "successes": 0,
                    "failures": 0,
                    "latency_ms": 0.0,
                    "tokens_in": 0,
                    "tokens_out": 0,
                },
            )
            provider_stats["attempts"] += 1
            provider_stats["successes"] += int(record.success)
            provider_stats["failures"] += int(not record.success)
            provider_stats["latency_ms"] += record.latency_ms
            provider_stats["tokens_in"] += record.tokens_in
            provider_stats["tokens_out"] += record.tokens_out

        for provider_stats in by_provider.values():
            attempts = provider_stats["attempts"]
            provider_stats["avg_latency_ms"] = (
                round(provider_stats["latency_ms"] / attempts, 2)
                if attempts
                else 0.0
            )
            provider_stats["success_rate"] = (
                round(provider_stats["successes"] / attempts, 4)
                if attempts
                else 0.0
            )
            provider_stats["failure_rate"] = (
                round(provider_stats["failures"] / attempts, 4)
                if attempts
                else 0.0
            )
            provider_stats["latency_ms"] = round(provider_stats["latency_ms"], 2)

        avg_latency_ms = (
            round(sum(record.latency_ms for record in records) / len(records), 2)
            if records
            else 0.0
        )
        return {
            "total": total,
            "primary_hits": primary_hits,
            "fallback_hits": fallback_hits,
            "failed": failed,
            "by_provider": by_provider,
            "avg_latency_ms": avg_latency_ms,
        }

    def records_for_path(self, raw_path: str) -> list[FallbackRecord]:
        with self._lock:
            for path in reversed(self._paths):
                if path and path[0].raw_path == raw_path:
                    return list(path)
        return []

    def save(self, path: Path) -> None:
        """持久化到 JSON"""
        with self._lock:
            records = list(self.records)
        payload = {
            "summary": self.summary(),
            "records": [asdict(record) for record in records],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


fallback_stats = FallbackStats()


# Fallback chain is defined in llm_config.py; this adapter records per-provider stats.
# System prompt 完整规范见 rules/wiki/compile_prompts.md
# 此处只保留运行时内嵌的简称版本
_SYSTEM_PROMPT = (
    "你是 Wiki 编译器。输出必须以中文为主，强调人机共读、结构清晰、可追溯，"
    "只基于输入素材总结，不得编造事实。\n\n"
    "⚠️ 重要：直接输出最终结果。禁止输出思考过程、推理步骤、自我分析、或任何元描述（如'我被要求...'、'好的，我作为...'）。只输出编译后的结构化内容。\n\n"
    "## 页面类型（type）\n"
    "根据素材推断并标注页面类型：\n"
    "- concept：概念/方法论（如\"均线策略\"、\"风险平价\"）\n"
    "- entity：实体/个股/板块（如\"贵州茅台\"、\"AI板块\"）\n"
    "- analysis：分析报告（宏观分析、行业研究、复盘）\n"
    "- procedure：流程/规则（交易规则、操作流程、配置步骤）\n"
    "- source-summary：素材摘要（研报、新闻、政策文件摘要）\n\n"
    "## 知识质量标记（Obsidian callout）\n"
    "在正文中如实标记：\n"
    "- 信息不足时：> [!gap] 此处缺少XX证据，待补充\n"
    "- 发现矛盾时：> [!contradiction] 素材A提到X，但素材B显示Y\n"
    "- 信息可能过时时：> [!stale] 最后更新于YYYY-MM，可能需要刷新\n"
    "没有问题时不要强行标记。"
)


def _build_system_prompt(system_context: str | None = None) -> str:
    context = (system_context or "").strip()
    if not context:
        return _SYSTEM_PROMPT
    return f"{_SYSTEM_PROMPT}\n\n以下是本次 Wiki 编译必须遵守的稳定规范（system context）：\n{context}"

# ── Circuit Breaker State ──────────────────────────────────────────────────

_CIRCUIT_BREAKER_THRESHOLD = 3
_CIRCUIT_BREAKER_WINDOW = 300  # seconds

_model_failures: dict[str, dict[str, Any]] = {}
_circuit_lock = threading.Lock()


def _track_model_success(model: str) -> None:
    """Reset failure count for a model — it succeeded."""
    with _circuit_lock:
        _model_failures.pop(model, None)


def _track_model_failure(model: str) -> bool:
    """Track a failure; return True if circuit breaker is now tripped."""
    with _circuit_lock:
        now = time.time()
        entry = _model_failures.get(model)
        if entry is None or (now - entry.get("first_failure", 0)) > _CIRCUIT_BREAKER_WINDOW:
            _model_failures[model] = {"count": 1, "first_failure": now}
            return False
        entry["count"] += 1
        tripped = entry["count"] >= _CIRCUIT_BREAKER_THRESHOLD
        return tripped


def _is_model_tripped(model: str) -> bool:
    """Return True if the model is in circuit-breaker open state."""
    with _circuit_lock:
        entry = _model_failures.get(model)
        if entry is None:
            return False
        now = time.time()
        if (now - entry.get("first_failure", 0)) > _CIRCUIT_BREAKER_WINDOW:
            _model_failures.pop(model, None)
            return False
        return entry.get("count", 0) >= _CIRCUIT_BREAKER_THRESHOLD


def _circuit_breaker_status() -> list[dict[str, Any]]:
    """Return current circuit breaker state for observability."""
    with _circuit_lock:
        now = time.time()
        return [
            {
                "model": model,
                "failure_count": entry["count"],
                "first_failure_ago_s": int(now - entry["first_failure"]),
                "tripped": entry["count"] >= _CIRCUIT_BREAKER_THRESHOLD,
            }
            for model, entry in sorted(_model_failures.items())
        ]


# ── Core Helpers ───────────────────────────────────────────────────────────

def _normalize_result(result: dict[str, Any] | None, model: str) -> LLMAttempt:
    if not isinstance(result, dict):
        return LLMAttempt(model=model, ok=False, content="", error="invalid result")
    ok = bool(result.get("ok"))
    content = str(result.get("content") or "")
    error = str(result.get("error") or "")
    retries = int(result.get("retries") or 0)
    return LLMAttempt(model=model, ok=ok and bool(content.strip()), content=content, error=error, retries=retries)


def _usage_tokens(result: dict[str, Any], key: str) -> int:
    usage = result.get("usage")
    if not isinstance(usage, dict):
        return 0
    value = usage.get(key)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def call_with_fallback(
    prompt: str,
    *,
    max_tokens: int = 2400,
    temperature: float = 0.2,
    system_context: str | None = None,
    raw_path: str = "",
    stats: FallbackStats | None = None,
    route: str | None = None,
) -> tuple[str, str]:
    """Call LLM through the fallback chain and return content plus provider used."""
    active_stats = stats or fallback_stats
    records: list[FallbackRecord] = []
    system_prompt = _build_system_prompt(system_context)

    for resolved_model in get_llm_route_chain(route):
        provider, model_id = _split_model_endpoint(resolved_model)
        started = time.perf_counter()
        result = _try_single_model(
            prompt,
            system_prompt,
            max_tokens,
            temperature,
            resolved_model,
            _PER_CALL_TIMEOUT,
        )
        latency_ms = (time.perf_counter() - started) * 1000
        attempt = _normalize_result(result, resolved_model)
        records.append(
            FallbackRecord(
                raw_path=raw_path,
                provider=provider or "unknown",
                model=model_id or resolved_model,
                success=attempt.ok,
                latency_ms=latency_ms,
                tokens_in=_usage_tokens(result, "prompt_tokens"),
                tokens_out=_usage_tokens(result, "completion_tokens"),
                error=attempt.error,
            )
        )

        if attempt.ok:
            _track_model_success(resolved_model)
            active_stats.add_path(records)
            return attempt.content, provider or "unknown"

        _track_model_failure(resolved_model)

    active_stats.add_path(records)
    return "", ""


def call_parallel(
    prompt: str,
    *,
    models: list[str] | None = None,
    max_tokens: int = 2400,
    temperature: float = 0.2,
    system_context: str | None = None,
    raw_path: str = "",
    timeout: int = 300,
    route: str | None = None,
) -> tuple[str, str, list[FallbackRecord]]:
    from concurrent import futures

    target_models = models or get_llm_route_chain(route)
    system_prompt = _build_system_prompt(system_context)
    records: list[FallbackRecord] = []
    record_lock = threading.Lock()

    def _call_one(model: str) -> tuple[str, str, FallbackRecord]:
        provider, model_id = _split_model_endpoint(model)
        started = time.perf_counter()
        result = _try_single_model(
            prompt, system_prompt, max_tokens, temperature, model, timeout,
        )
        latency_ms = (time.perf_counter() - started) * 1000
        attempt = _normalize_result(result, model)
        record = FallbackRecord(
            raw_path=raw_path,
            provider=provider or "unknown",
            model=model_id or model,
            success=attempt.ok,
            latency_ms=latency_ms,
            tokens_in=_usage_tokens(result, "prompt_tokens"),
            tokens_out=_usage_tokens(result, "completion_tokens"),
            error=attempt.error,
        )
        with record_lock:
            records.append(record)
        if attempt.ok:
            _track_model_success(model)
            return attempt.content, f"{provider}/{model_id}" if provider else model_id, record
        _track_model_failure(model)
        return "", f"{provider}/{model_id}" if provider else model_id, record

    with futures.ThreadPoolExecutor(max_workers=len(target_models)) as executor:
        future_map = {
            executor.submit(_call_one, m): m for m in target_models
        }
        for future in futures.as_completed(future_map):
            try:
                content, provider_model, _record = future.result()
                if content:
                    fallback_stats.add_path(list(records))
                    return content, provider_model, list(records)
            except Exception as exc:
                model = future_map[future]
                LOGGER.warning("parallel call %s crashed: %s", model, exc)

    fallback_stats.add_path(list(records))
    return "", "", list(records)


def circuit_breaker_status() -> list[dict[str, Any]]:
    """Return current circuit breaker state (for diagnostic/logging)."""
    return _circuit_breaker_status()


def call_text(
    prompt: str,
    *,
    model: str | None = None,
    max_tokens: int = 2400,
    temperature: float = 0.2,
    system_context: str | None = None,
    route: str | None = None,
) -> str:
    if model:
        return call_llm_str(
            prompt,
            system_prompt=_build_system_prompt(system_context),
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
        )
    text, _ = call_with_fallback(
        prompt,
        max_tokens=max_tokens,
        temperature=temperature,
        system_context=system_context,
        route=route,
    )
    return text
