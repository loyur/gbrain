#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GLM Router Proxy — OpenAI↔Anthropic 协议转换 + 自动 fallback.

所有模块的 GLM 调用改为指向 localhost:8888/v1/chat/completions (OpenAI 协议),
proxy 先尝试 OpenAI 端点 (open.bigmodel.cn), 若返回 HTTP 429 或超时 (>20s),
自动切换到 Anthropic 端点 (open.bigmodel.cn/api/anthropic/v1/messages) 并做协议转换.

Usage:
    python3 scripts/glm_router_proxy.py [--port 8888] [--healthz]
"""

from __future__ import annotations

import argparse
import http.server
import io
import json
import logging
import os
import socket
import socketserver
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest, urlopen

# ── Logging ──────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("glm_router")

# ── Constants ────────────────────────────────────────────────────────────────────

OPENAI_ENDPOINT = "https://open.bigmodel.cn/api/coding/paas/v4/chat/completions"
ANTHROPIC_ENDPOINT = "https://open.bigmodel.cn/api/anthropic/v1/messages"

OPENAI_TIMEOUT = 25
ANTHROPIC_TIMEOUT = 25

# Model mapping: OpenAI model name → Anthropic model name
MODEL_MAP: dict[str, str] = {
    "glm-4.7": "GLM-5.2",
    "glm-5.2": "GLM-5.2",
    "glm-5-turbo": "GLM-5-Turbo",
}

AUTH_PATH = Path(os.environ.get("HOME", "~")) / ".hermes" / "auth.json"

# ── Token Loader ─────────────────────────────────────────────────────────────────

_TOKEN_CACHE: str | None = None
_TOKEN_CACHE_AT: float = 0
_TOKEN_TTL = 60  # re-read from auth.json every 60s


def _load_token() -> str:
    """Load GLM access_token from ~/.hermes/auth.json credential_pool.zai."""
    global _TOKEN_CACHE, _TOKEN_CACHE_AT
    now = time.time()
    if _TOKEN_CACHE and now - _TOKEN_CACHE_AT < _TOKEN_TTL:
        return _TOKEN_CACHE

    auth_path = Path.home() / ".hermes" / "auth.json"
    if not auth_path.exists():
        logger.error("auth.json not found at %s", auth_path)
        return _TOKEN_CACHE or ""

    try:
        data = json.loads(auth_path.read_text(encoding="utf-8"))
        creds = data.get("credential_pool", {}).get("zai", [])
        for item in creds:
            if item.get("label") == "zcode-coding-plan":
                token = item.get("access_token", "")
                if token:
                    _TOKEN_CACHE = token
                    _TOKEN_CACHE_AT = now
                    return token
        logger.error("zcode-coding-plan credential not found in auth.json")
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Failed to read auth.json: %s", exc)

    return _TOKEN_CACHE or ""


# ── OpenAI Request Handler ────────────────────────────────────────────────────────


def _call_openai(body: dict, request_id: str) -> tuple[int, dict[str, Any]]:
    """Call OpenAI-format endpoint. Returns (http_status, response_dict)."""
    token = _load_token()
    if not token:
        return 500, {"error": "GLM token not available"}

    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }

    t0 = time.time()
    try:
        req = URLRequest(OPENAI_ENDPOINT, data=payload, headers=headers, method="POST")
        with urlopen(req, timeout=OPENAI_TIMEOUT) as resp:
            resp_body = json.loads(resp.read().decode("utf-8"))
        elapsed = time.time() - t0
        logger.info(
            "request_id=%s endpoint=openai status=%d elapsed=%.2fs model=%s",
            request_id, resp.status, elapsed, body.get("model", "?"),
        )
        return resp.status, resp_body
    except HTTPError as e:
        elapsed = time.time() - t0
        error_text = ""
        try:
            error_text = e.read().decode("utf-8")[:200]
        except Exception:
            pass
        logger.warning(
            "request_id=%s endpoint=openai http_error=%d elapsed=%.2fs body=%s",
            request_id, e.code, elapsed, error_text,
        )
        return e.code, {"error": f"HTTP {e.code}", "detail": error_text}
    except URLError as e:
        elapsed = time.time() - t0
        logger.warning(
            "request_id=%s endpoint=openai timeout/error=%s elapsed=%.2fs",
            request_id, str(e.reason or e), elapsed,
        )
        return 0, {"error": f"timeout: {e.reason}"}


# ── Anthropic Request Handler ────────────────────────────────────────────────────


def _build_anthropic_payload(openai_body: dict) -> dict[str, Any]:
    """Convert OpenAI chat completion body to Anthropic messages body."""
    openai_model = openai_body.get("model", "glm-4.7")
    anthropic_model = MODEL_MAP.get(openai_model, openai_model)

    messages: list[dict[str, Any]] = []
    system_text: str | None = None

    for msg in openai_body.get("messages", []):
        role = msg.get("role", "")
        content = msg.get("content", "")

        if role == "system":
            system_text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        elif role in ("user", "assistant"):
            messages.append({"role": role, "content": content})

    # Anthropic requires at least one user message
    if not messages:
        messages.append({"role": "user", "content": "."})

    payload: dict[str, Any] = {
        "model": anthropic_model,
        "messages": messages,
        "max_tokens": openai_body.get("max_tokens", 4096),
    }
    if system_text:
        payload["system"] = system_text
    if openai_body.get("temperature") is not None:
        payload["temperature"] = openai_body["temperature"]
    if openai_body.get("top_p") is not None:
        payload["top_p"] = openai_body["top_p"]
    if openai_body.get("stop") is not None:
        payload["stop_sequences"] = openai_body["stop"] if isinstance(openai_body["stop"], list) else [openai_body["stop"]]

    return payload


def _call_anthropic(body: dict, request_id: str) -> tuple[int, dict[str, Any]]:
    """Call Anthropic-format endpoint. Returns (http_status, openai_response_dict)."""
    token = _load_token()
    if not token:
        return 500, {"error": "GLM token not available"}

    anthropic_payload = _build_anthropic_payload(body)
    payload_bytes = json.dumps(anthropic_payload, ensure_ascii=False).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "x-api-key": token,
        "anthropic-version": "2023-06-01",
    }

    t0 = time.time()
    try:
        req = URLRequest(ANTHROPIC_ENDPOINT, data=payload_bytes, headers=headers, method="POST")
        with urlopen(req, timeout=ANTHROPIC_TIMEOUT) as resp:
            resp_body = json.loads(resp.read().decode("utf-8"))
        elapsed = time.time() - t0

        # Convert Anthropic response to OpenAI format
        openai_response = _anthropic_to_openai(resp_body, body)
        logger.info(
            "request_id=%s endpoint=anthropic status=%d elapsed=%.2fs model=%s",
            request_id, resp.status, elapsed, anthropic_payload.get("model", "?"),
        )
        return resp.status, openai_response
    except HTTPError as e:
        elapsed = time.time() - t0
        error_text = ""
        try:
            error_text = e.read().decode("utf-8")[:200]
        except Exception:
            pass
        logger.warning(
            "request_id=%s endpoint=anthropic http_error=%d elapsed=%.2fs body=%s",
            request_id, e.code, elapsed, error_text,
        )
        return e.code, {"error": f"HTTP {e.code}", "detail": error_text}
    except URLError as e:
        elapsed = time.time() - t0
        logger.warning(
            "request_id=%s endpoint=anthropic timeout/error=%s elapsed=%.2fs",
            request_id, str(e.reason or e), elapsed,
        )
        return 0, {"error": f"timeout: {e.reason}"}


def _anthropic_to_openai(anthropic_resp: dict, original_body: dict) -> dict[str, Any]:
    """Convert Anthropic response to OpenAI chat.completions format."""
    content_text = ""
    content_blocks = anthropic_resp.get("content", [])
    if content_blocks and isinstance(content_blocks, list):
        for block in content_blocks:
            if isinstance(block, dict) and block.get("type") == "text":
                content_text = block.get("text", "")
                break
        if not content_text and content_blocks:
            first = content_blocks[0]
            if isinstance(first, dict):
                content_text = first.get("text", "")

    # Extract stop_reason → finish_reason
    stop_reason = anthropic_resp.get("stop_reason", "end_turn")
    finish_reason_map = {
        "end_turn": "stop",
        "stop_sequence": "stop",
        "max_tokens": "length",
        "tool_use": "tool_calls",
    }
    finish_reason = finish_reason_map.get(stop_reason, "stop")

    # Model name — keep original requested model in response
    requested_model = original_body.get("model", "glm-4.7")

    return {
        "id": anthropic_resp.get("id", f"msg_{uuid.uuid4().hex[:12]}"),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": requested_model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": content_text,
                },
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": anthropic_resp.get("usage", {}).get("input_tokens", 0),
            "completion_tokens": anthropic_resp.get("usage", {}).get("output_tokens", 0),
            "total_tokens": (
                anthropic_resp.get("usage", {}).get("input_tokens", 0)
                + anthropic_resp.get("usage", {}).get("output_tokens", 0)
            ),
        },
    }


# ── HTTP Server ──────────────────────────────────────────────────────────────────


class GLMRouterHandler(http.server.BaseHTTPRequestHandler):
    """HTTP request handler for /v1/chat/completions with OpenAPI↔Anthropic fallback."""

    # Silence default HTTP server logs (we use our own logger)
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status: int, data: dict[str, Any]) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict[str, Any] | None:
        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length == 0:
            return None
        raw = self.rfile.read(content_length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            logger.error("Invalid JSON body: %s", e)
            return None

    def do_OPTIONS(self) -> None:
        """Handle CORS preflight."""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/healthz" and hasattr(self.server, "_healthz_enabled") and self.server._healthz_enabled:
            self._send_json(200, {"status": "ok"})
            return
        self._send_json(404, {"error": "Not Found"})

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self._send_json(404, {"error": f"Not Found: {self.path}"})
            return

        request_id = uuid.uuid4().hex[:12]
        body = self._read_body()
        if body is None:
            self._send_json(400, {"error": "Invalid JSON body"})
            return

        # Try OpenAI endpoint first
        status, resp_data = _call_openai(body, request_id)

        # If 429 or connection error/timeout (status == 0), fallback to Anthropic
        if status == 429 or status == 0:
            logger.info(
                "request_id=%s openai_fallback_reason=%s -> trying anthropic",
                request_id, "rate_limit" if status == 429 else "timeout",
            )
            status, resp_data = _call_anthropic(body, request_id)

        self._send_json(status, resp_data)


class ThreadedHTTPServer(socketserver.ThreadingTCPServer):
    """Threaded TCP server with address reuse."""
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, RequestHandlerClass, *, healthz: bool = False):
        self._healthz_enabled = healthz
        super().__init__(server_address, RequestHandlerClass)


# ── Main ─────────────────────────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(description="GLM Router Proxy — OpenAI↔Anthropic protocol fallback")
    parser.add_argument("--port", type=int, default=8888, help="Listen port (default: 8888)")
    parser.add_argument("--healthz", action="store_true", help="Enable /healthz endpoint")
    args = parser.parse_args()

    host = "127.0.0.1"
    port = args.port
    healthz = args.healthz

    server = ThreadedHTTPServer((host, port), GLMRouterHandler, healthz=healthz)
    logger.info(
        "GLM Router Proxy starting on %s:%d (healthz=%s)",
        host, port, healthz,
    )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down...")
        server.shutdown()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
