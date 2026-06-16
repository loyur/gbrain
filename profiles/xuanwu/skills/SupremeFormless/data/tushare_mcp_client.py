#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tushare MCP 优先客户端。

封装 Tushare Streamable HTTP MCP ``tools/call``，统一返回 ``list[dict]``。
当 MCP 不可用、超时、限流/服务异常或返回不可解析数据时，自动降级到
原 Tushare HTTP/SDK 调用，保留既有任务可用性。
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping

from skills.SupremeFormless.core.settings import TUSHARE_URL, get_setting, get_tushare_token

logger = logging.getLogger(__name__)

DEFAULT_MCP_URL_TEMPLATE = "https://api.tushare.pro/mcp/?token={token}"
DEFAULT_TIMEOUT_SECONDS = float(os.environ.get("TUSHARE_MCP_TIMEOUT_SECONDS", "30"))
DEFAULT_MAX_RETRIES = max(0, int(os.environ.get("TUSHARE_MCP_MAX_RETRIES", "2")))
DEFAULT_BACKOFFS = (1.0, 2.0, 4.0)
DEFAULT_PER_API_RETRY_CONFIG: dict[str, dict[str, float | int]] = {
    "ths_member": {"timeout": 10.0, "max_retries": 1},
}

_PERMISSION_KEYWORDS = ("permission", "权限", "积分", "没有访问", "not allowed", "credits")
_RETRYABLE_KEYWORDS = (
    "429",
    "limit",
    "timed out",
    "timeout",
    "temporarily unavailable",
    "connection reset",
    "connection aborted",
    "remote end closed",
    "service unavailable",
    "bad gateway",
    "gateway timeout",
)


class TushareMCPError(RuntimeError):
    """Tushare MCP 调用失败。"""


class TushareMCPPermissionError(TushareMCPError):
    """Tushare MCP 权限/积分不足。"""


def _mask_token(text: str, token: str | None = None) -> str:
    """避免 token 进入日志。"""
    result = str(text)
    candidates = [token, os.environ.get("TUSHARE_TOKEN", "")]
    for candidate in candidates:
        if candidate:
            result = result.replace(candidate, "***")
    return result


def _mcp_url(token: str) -> str:
    configured = get_setting("TUSHARE_MCP_URL", "").strip() or os.environ.get("TUSHARE_MCP_URL", "").strip()
    if configured:
        if "{token}" in configured:
            return configured.format(token=token)
        return configured
    return DEFAULT_MCP_URL_TEMPLATE.format(token=urllib.parse.quote(token, safe=''))


def _summarize_params(params: Mapping[str, Any], max_items: int = 4) -> str:
    if not params:
        return "-"
    parts: list[str] = []
    for index, (key, value) in enumerate(params.items()):
        if index >= max_items:
            parts.append("...")
            break
        text = str(value)
        if len(text) > 48:
            text = text[:45] + "..."
        parts.append(f"{key}={text}")
    return ", ".join(parts)


def _normalize_mcp_arguments(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Adapt local call shape to Tushare MCP schema."""
    normalized = dict(arguments)
    fields = normalized.get("fields")
    if isinstance(fields, str):
        normalized["fields"] = [field.strip() for field in fields.split(",") if field.strip()]
    ts_code = normalized.get("ts_code")
    if ts_code is None:
        return normalized
    if isinstance(ts_code, (list, tuple, set)):
        normalized["ts_code"] = ",".join(str(item).strip() for item in ts_code if str(item).strip())
    else:
        normalized["ts_code"] = str(ts_code).strip()
    return normalized


def _load_per_api_retry_config() -> dict[str, dict[str, float | int]]:
    """Load MCP retry overrides keyed by Tushare api name.

    ``TUSHARE_MCP_PER_API_RETRY_CONFIG`` may contain JSON like:
    ``{"ths_member": {"timeout": 10, "max_retries": 1}}``.
    """
    config = {api: dict(values) for api, values in DEFAULT_PER_API_RETRY_CONFIG.items()}
    raw_config = os.environ.get("TUSHARE_MCP_PER_API_RETRY_CONFIG", "").strip()
    if not raw_config:
        return config
    try:
        parsed = json.loads(raw_config)
    except json.JSONDecodeError as exc:
        logger.warning("忽略无效 TUSHARE_MCP_PER_API_RETRY_CONFIG: %s", exc)
        return config
    if not isinstance(parsed, dict):
        logger.warning("忽略无效 TUSHARE_MCP_PER_API_RETRY_CONFIG: root 不是 object")
        return config
    for api_name, values in parsed.items():
        if not isinstance(api_name, str) or not isinstance(values, dict):
            continue
        current = dict(config.get(api_name, {}))
        if "timeout" in values:
            try:
                current["timeout"] = float(values["timeout"])
            except (TypeError, ValueError):
                logger.warning("忽略无效 MCP timeout override api=%s value=%r", api_name, values["timeout"])
        if "max_retries" in values:
            try:
                current["max_retries"] = max(0, int(values["max_retries"]))
            except (TypeError, ValueError):
                logger.warning("忽略无效 MCP max_retries override api=%s value=%r", api_name, values["max_retries"])
        if current:
            config[api_name] = current
    return config


def _retry_config_for_api(api_name: str, timeout: float | None, max_retries: int | None) -> tuple[float, int]:
    api_config = _load_per_api_retry_config().get(api_name, {})
    resolved_timeout = timeout
    if resolved_timeout is None:
        resolved_timeout = float(api_config.get("timeout", DEFAULT_TIMEOUT_SECONDS))
    resolved_retries = max_retries
    if resolved_retries is None:
        resolved_retries = int(api_config.get("max_retries", DEFAULT_MAX_RETRIES))
    return float(resolved_timeout), max(0, int(resolved_retries))


def _is_permission_error(message: str) -> bool:
    lowered = message.lower()
    return any(keyword in lowered for keyword in _PERMISSION_KEYWORDS)


def _is_retryable_error(exc: Exception) -> bool:
    lowered = str(exc).lower()
    return any(keyword in lowered for keyword in _RETRYABLE_KEYWORDS)


def _rows_from_tushare_payload(payload: Any) -> list[dict[str, Any]]:
    """兼容 MCP JSON 文本、Tushare HTTP dict、list[dict] 等返回格式。"""
    if payload is None or payload == "":
        return []

    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return []
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise TushareMCPError(f"MCP 返回非 JSON 文本: {text[:120]}") from exc

    if isinstance(payload, list):
        if not payload:
            return []
        if all(isinstance(item, dict) for item in payload):
            return [dict(item) for item in payload]
        raise TushareMCPError("MCP 返回 list 但元素不是 dict")

    if not isinstance(payload, dict):
        raise TushareMCPError(f"MCP 返回未知类型: {type(payload).__name__}")

    # JSON-RPC error 或 Tushare code/msg 错误。
    if payload.get("error"):
        message = str(payload.get("error"))
        if _is_permission_error(message):
            raise TushareMCPPermissionError(message)
        raise TushareMCPError(message)

    if "code" in payload and payload.get("code") not in (0, "0", None):
        message = str(payload.get("msg") or payload.get("message") or payload.get("code"))
        if _is_permission_error(message):
            raise TushareMCPPermissionError(message)
        raise TushareMCPError(message)

    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if isinstance(data, dict) and "fields" in data and "items" in data:
        fields = data.get("fields") or []
        items = data.get("items") or []
        return [dict(zip(fields, item)) for item in items]

    for key in ("items", "rows", "result"):
        value = payload.get(key)
        if isinstance(value, list):
            return _rows_from_tushare_payload(value)
        if isinstance(value, dict):
            return _rows_from_tushare_payload(value)

    return []


def _decode_mcp_response_text(text: str) -> dict[str, Any]:
    """兼容 Streamable HTTP 返回的 JSON 或 text/event-stream。"""
    stripped = text.strip()
    if not stripped:
        raise TushareMCPError("MCP 返回空响应")
    if stripped.startswith("event:") or "\ndata:" in stripped or stripped.startswith("data:"):
        data_lines = []
        for line in stripped.splitlines():
            if line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        if not data_lines:
            raise TushareMCPError(f"MCP SSE 响应缺少 data: {stripped[:120]}")
        stripped = "\n".join(data_lines)
    return json.loads(stripped)


def _rows_from_mcp_response(response_obj: dict[str, Any]) -> list[dict[str, Any]]:
    if response_obj.get("error"):
        message = str(response_obj.get("error"))
        if _is_permission_error(message):
            raise TushareMCPPermissionError(message)
        raise TushareMCPError(message)

    result = response_obj.get("result", response_obj)
    content = result.get("content") if isinstance(result, dict) else None
    if content is None and isinstance(response_obj.get("content"), list):
        content = response_obj.get("content")

    if isinstance(content, list):
        rows: list[dict[str, Any]] = []
        saw_text = False
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") != "text" and "text" not in item:
                continue
            saw_text = True
            rows.extend(_rows_from_tushare_payload(item.get("text", "")))
        if saw_text:
            return rows

    return _rows_from_tushare_payload(result)


def call_tushare_mcp(
    api_name: str,
    *,
    timeout: float | None = None,
    max_retries: int | None = None,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    """仅调用 MCP；失败抛异常，供上层 fallback。"""
    timeout, max_retries = _retry_config_for_api(api_name, timeout, max_retries)
    token = get_tushare_token()
    fields = kwargs.pop("fields", None)
    arguments = dict(kwargs)
    if fields:
        arguments["fields"] = fields
    arguments = _normalize_mcp_arguments(arguments)

    request_body = {
        "jsonrpc": "2.0",
        "id": int(time.time() * 1000),
        "method": "tools/call",
        "params": {"name": api_name, "arguments": arguments},
    }
    encoded = json.dumps(request_body, ensure_ascii=False).encode("utf-8")
    url = _mcp_url(token)

    for attempt in range(max_retries + 1):
        try:
            req = urllib.request.Request(
                url,
                data=encoded,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                    "MCP-Protocol-Version": "2025-06-18",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as response:
                response_obj = _decode_mcp_response_text(response.read().decode("utf-8"))
            rows = _rows_from_mcp_response(response_obj)
            if attempt > 0:
                logger.info("Tushare MCP 重试成功 api=%s rows=%s", api_name, len(rows))
            return rows
        except Exception as exc:
            retryable = _is_retryable_error(exc)
            if retryable and attempt < max_retries:
                wait_seconds = DEFAULT_BACKOFFS[min(attempt, len(DEFAULT_BACKOFFS) - 1)]
                logger.warning(
                    "Tushare MCP 重试 api=%s attempt=%s/%s wait=%.1fs params=%s error=%s",
                    api_name,
                    attempt + 1,
                    max_retries,
                    wait_seconds,
                    _summarize_params(arguments),
                    _mask_token(str(exc), token),
                )
                time.sleep(wait_seconds)
                continue
            raise


def call_tushare_python_sdk(api_name: str, **kwargs: Any) -> list[dict[str, Any]]:
    """Python SDK fallback：兼容 ``ts.pro_api().daily(...)`` 等原调用方式。"""
    token = get_tushare_token()
    try:
        import tushare as ts  # type: ignore
    except Exception as exc:  # pragma: no cover - 取决于运行环境是否安装 SDK
        raise TushareMCPError("tushare Python SDK 未安装") from exc

    fields = kwargs.pop("fields", None)
    pro = ts.pro_api(token)
    api_func = getattr(pro, api_name, None)
    if api_func is None:
        raise TushareMCPError(f"tushare Python SDK 不支持接口: {api_name}")

    if fields:
        kwargs["fields"] = fields
    frame = api_func(**kwargs)
    if frame is None:
        return []
    if hasattr(frame, "empty") and frame.empty:
        return []
    if hasattr(frame, "to_dict"):
        return [dict(row) for row in frame.to_dict("records")]
    return _rows_from_tushare_payload(frame)


def call_tushare_sdk_http(api_name: str, **kwargs: Any) -> list[dict[str, Any]]:
    """HTTP fallback：按 Tushare 原 HTTP 协议直接调用。"""
    token = get_tushare_token()
    fields = kwargs.pop("fields", None)
    data: dict[str, Any] = {"api_name": api_name, "token": token}
    if kwargs:
        data["params"] = dict(kwargs)
    if fields:
        data["fields"] = fields

    req = urllib.request.Request(
        TUSHARE_URL,
        data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT_SECONDS) as response:
        result = json.loads(response.read().decode("utf-8"))
    return _rows_from_tushare_payload(result)


def call_tushare_default_fallback(api_name: str, **kwargs: Any) -> list[dict[str, Any]]:
    """默认 fallback：先 Python SDK，SDK 不可用再走 HTTP 协议。"""
    token = ""
    try:
        token = get_tushare_token()
        return call_tushare_python_sdk(api_name, **dict(kwargs))
    except Exception as exc:
        logger.warning(
            "Tushare Python SDK fallback 失败，继续 HTTP fallback api=%s params=%s error=%s",
            api_name,
            _summarize_params(kwargs),
            _mask_token(str(exc), token),
        )
    return call_tushare_sdk_http(api_name, **kwargs)


def call_tushare(
    api_name: str,
    *,
    fallback: Callable[..., list[dict[str, Any]]] | None = None,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    """MCP 优先、SDK/HTTP 自动降级的统一入口。"""
    params = dict(kwargs)
    token = ""
    try:
        token = get_tushare_token()
        return call_tushare_mcp(api_name, **params)
    except Exception as exc:
        logger.warning(
            "Tushare MCP 调用失败，降级 SDK/HTTP api=%s params=%s error=%s",
            api_name,
            _summarize_params(params),
            _mask_token(str(exc), token),
        )

    try:
        fallback_func = fallback or call_tushare_default_fallback
        fallback_rows = fallback_func(api_name, **params)
        if fallback_rows:
            logger.info("Tushare fallback 成功 api=%s rows=%s", api_name, len(fallback_rows))
        return fallback_rows
    except Exception as exc:
        logger.error(
            "Tushare fallback 调用失败 api=%s params=%s error=%s",
            api_name,
            _summarize_params(params),
            _mask_token(str(exc), token),
        )
        return []


class TushareMCPClient:
    """轻量客户端，便于以 ``client.daily(...)`` 形式兼容 pro 对象调用习惯。"""

    def call(self, api_name: str, **kwargs: Any) -> list[dict[str, Any]]:
        return call_tushare(api_name, **kwargs)

    def __getattr__(self, api_name: str) -> Callable[..., list[dict[str, Any]]]:
        if api_name.startswith("_"):
            raise AttributeError(api_name)

        def caller(**kwargs: Any) -> list[dict[str, Any]]:
            return self.call(api_name, **kwargs)

        return caller
