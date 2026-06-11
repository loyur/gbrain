#!/usr/bin/env python3
"""OpenAI-compatible embedding proxy backed by local llama.cpp."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18088
DEFAULT_UPSTREAM = "http://127.0.0.1:18086/v1"
DEFAULT_MODEL = "hermes-embedding-gte-qwen2-1.5b-1536"
DEFAULT_UPSTREAM_MODEL = "gte-Qwen2-1.5B-instruct-Q4_K_M.gguf"
DEFAULT_DIMENSIONS = 1536


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _trim_and_normalize(values: list[Any], dimensions: int) -> list[float]:
    trimmed = [float(value) for value in values[:dimensions]]
    norm = math.sqrt(sum(value * value for value in trimmed))
    if norm > 0:
        return [value / norm for value in trimmed]
    return trimmed


class EmbeddingProxyHandler(BaseHTTPRequestHandler):
    server: "EmbeddingProxyServer"

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/v1/models":
            _json_response(
                self,
                200,
                {
                    "object": "list",
                    "data": [
                        {
                            "id": self.server.model,
                            "object": "model",
                            "owned_by": "llamacpp-proxy",
                            "meta": {
                                "upstream": self.server.upstream,
                                "upstream_model": self.server.upstream_model,
                                "dimensions": self.server.dimensions,
                            },
                        }
                    ],
                },
            )
            return
        if self.path.rstrip("/") in {"", "/health", "/v1/health"}:
            _json_response(self, 200, {"ok": True})
            return
        _json_response(self, 404, {"error": {"message": f"unsupported path: {self.path}"}})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") != "/v1/embeddings":
            _json_response(self, 404, {"error": {"message": f"unsupported path: {self.path}"}})
            return

        try:
            length = int(self.headers.get("Content-Length") or "0")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("request body must be a JSON object")
        except Exception as exc:
            _json_response(self, 400, {"error": {"message": str(exc)}})
            return

        payload["model"] = self.server.upstream_model
        payload.pop("dimensions", None)
        try:
            upstream = self._post_upstream(payload)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError:
                parsed = {"error": {"message": body}}
            _json_response(self, exc.code, parsed)
            return
        except Exception as exc:
            _json_response(self, 502, {"error": {"message": f"upstream embedding failed: {exc}"}})
            return

        for item in upstream.get("data") or []:
            if not isinstance(item, dict):
                continue
            embedding = item.get("embedding")
            if isinstance(embedding, list):
                item["embedding"] = _trim_and_normalize(embedding, self.server.dimensions)
        upstream["model"] = self.server.model
        _json_response(self, 200, upstream)

    def _post_upstream(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.server.upstream.rstrip('/')}/embeddings",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": self.headers.get("Authorization") or "Bearer local",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.server.timeout) as response:
            return json.loads(response.read().decode("utf-8"))


class EmbeddingProxyServer(ThreadingHTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        *,
        upstream: str,
        upstream_model: str,
        model: str,
        dimensions: int,
        timeout: float,
    ) -> None:
        super().__init__(address, EmbeddingProxyHandler)
        self.upstream = upstream
        self.upstream_model = upstream_model
        self.model = model
        self.dimensions = dimensions
        self.timeout = timeout


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Serve a local embedding proxy for llama.cpp.")
    parser.add_argument("--host", default=os.environ.get("HERMES_EMBEDDING_PROXY_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=int(os.environ.get("HERMES_EMBEDDING_PROXY_PORT", DEFAULT_PORT)))
    parser.add_argument("--upstream", default=os.environ.get("HERMES_EMBEDDING_UPSTREAM", DEFAULT_UPSTREAM))
    parser.add_argument("--upstream-model", default=os.environ.get("HERMES_EMBEDDING_UPSTREAM_MODEL", DEFAULT_UPSTREAM_MODEL))
    parser.add_argument("--model", default=os.environ.get("HERMES_EMBEDDING_MODEL", DEFAULT_MODEL))
    parser.add_argument(
        "--dimensions",
        type=int,
        default=int(os.environ.get("HERMES_EMBEDDING_DIMENSIONS", DEFAULT_DIMENSIONS)),
    )
    parser.add_argument("--timeout", type=float, default=float(os.environ.get("HERMES_EMBEDDING_TIMEOUT", "60")))
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server = EmbeddingProxyServer(
        (args.host, args.port),
        upstream=args.upstream,
        upstream_model=args.upstream_model,
        model=args.model,
        dimensions=args.dimensions,
        timeout=args.timeout,
    )
    print(
        f"embedding proxy listening on http://{args.host}:{args.port}/v1 "
        f"upstream={args.upstream} model={args.model} dimensions={args.dimensions}",
        flush=True,
    )
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
