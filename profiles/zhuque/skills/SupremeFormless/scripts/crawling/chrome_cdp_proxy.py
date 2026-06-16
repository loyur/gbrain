#!/usr/bin/env python3
"""Tiny HTTP proxy for xueqiu_sentiment.py's CDP helper API.

The crawler expects a small local API on port 3456:
  GET  /new?url=...
  GET  /close?target=...
  GET  /navigate?target=...&url=...
  GET  /scroll?target=...&y=...
  GET  /wait?target=...&selector=...
  GET  /html?target=...
  POST /eval?target=...

This proxy translates those calls to a Chrome DevTools endpoint.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import websocket


def _json_get(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _chrome_json_base(host: str, port: int) -> str:
    return f"http://{host}:{port}/json"


def _target_ws(host: str, port: int, target_id: str) -> str:
    for item in _json_get(f"{_chrome_json_base(host, port)}/list"):
        if item.get("id") == target_id:
            ws_url = item.get("webSocketDebuggerUrl")
            if ws_url:
                return str(ws_url)
    raise RuntimeError(f"target not found: {target_id}")


def _cdp_call(host: str, port: int, target_id: str, method: str, params: dict | None = None) -> dict:
    ws_url = _target_ws(host, port, target_id)
    payload = {"id": 1, "method": method, "params": params or {}}
    conn = websocket.create_connection(ws_url, timeout=20)
    try:
        conn.send(json.dumps(payload))
        while True:
            message = json.loads(conn.recv())
            if message.get("id") == 1:
                if "error" in message:
                    raise RuntimeError(message["error"])
                return dict(message.get("result") or {})
    finally:
        conn.close()


def _runtime_eval(host: str, port: int, target_id: str, expression: str) -> Any:
    result = _cdp_call(
        host,
        port,
        target_id,
        "Runtime.evaluate",
        {
            "expression": expression,
            "awaitPromise": True,
            "returnByValue": True,
        },
    )
    value = result.get("result", {})
    if "value" in value:
        return value["value"]
    return value.get("description", "")


def _wait_until(condition: Any, *, timeout_seconds: float, interval_seconds: float) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while True:
        if condition():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval_seconds)


class ProxyHandler(BaseHTTPRequestHandler):
    server: "CDPProxyServer"

    def log_message(self, fmt: str, *args: object) -> None:
        if self.server.verbose:
            super().log_message(fmt, *args)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _params(self) -> dict[str, list[str]]:
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)

    def _param(self, name: str, default: str = "") -> str:
        return self._params().get(name, [default])[0]

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/new":
                return self._new()
            if path == "/close":
                return self._close()
            if path == "/navigate":
                return self._navigate()
            if path == "/scroll":
                return self._scroll()
            if path == "/wait":
                return self._wait()
            if path == "/html":
                return self._html()
            if path in ("/health", "/json/version"):
                return self._send_json({"ok": True})
            return self._send_json({"error": f"unknown path: {path}"}, status=404)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, status=500)

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/eval":
                length = int(self.headers.get("Content-Length", "0") or "0")
                js = self.rfile.read(length).decode("utf-8")
                value = _runtime_eval(self.server.chrome_host, self.server.chrome_port, self._param("target"), js)
                return self._send_json({"value": value})
            return self._send_json({"error": f"unknown path: {path}"}, status=404)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, status=500)

    def _new(self) -> None:
        url = self._param("url", "about:blank")
        encoded_url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%")
        req = urllib.request.Request(
            f"{_chrome_json_base(self.server.chrome_host, self.server.chrome_port)}/new?{encoded_url}",
            method="PUT",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if "id" in payload and "targetId" not in payload:
            payload["targetId"] = payload["id"]
        return self._send_json(payload)

    def _close(self) -> None:
        target = self._param("target")
        with urllib.request.urlopen(
            f"{_chrome_json_base(self.server.chrome_host, self.server.chrome_port)}/close/{target}",
            timeout=10,
        ) as resp:
            text = resp.read().decode("utf-8")
        return self._send_json({"ok": True, "result": text})

    def _navigate(self) -> None:
        _cdp_call(
            self.server.chrome_host,
            self.server.chrome_port,
            self._param("target"),
            "Page.navigate",
            {"url": self._param("url")},
        )
        return self._send_json({"ok": True})

    def _scroll(self) -> None:
        y = int(self._param("y", "1000") or "1000")
        _runtime_eval(
            self.server.chrome_host,
            self.server.chrome_port,
            self._param("target"),
            f"window.scrollBy(0, {y}); 'ok'",
        )
        return self._send_json({"ok": True})

    def _wait(self) -> None:
        selector = self._param("selector")
        timeout_ms = int(self._param("timeout_ms", "8000") or "8000")
        interval_ms = int(self._param("interval_ms", "250") or "250")
        expression = f"document.querySelector({json.dumps(selector)}) !== null"

        ok = _wait_until(
            lambda: bool(_runtime_eval(self.server.chrome_host, self.server.chrome_port, self._param("target"), expression)),
            timeout_seconds=max(0.1, timeout_ms / 1000),
            interval_seconds=max(0.05, interval_ms / 1000),
        )
        return self._send_json({"ok": ok, "selector": selector})

    def _html(self) -> None:
        value = _runtime_eval(
            self.server.chrome_host,
            self.server.chrome_port,
            self._param("target"),
            """JSON.stringify({
                title: document.title || '',
                url: location.href || '',
                html: document.documentElement ? document.documentElement.outerHTML : ''
            })""",
        )
        if isinstance(value, str):
            try:
                return self._send_json(json.loads(value))
            except json.JSONDecodeError:
                return self._send_json({"html": value})
        return self._send_json(value)


class CDPProxyServer(ThreadingHTTPServer):
    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[BaseHTTPRequestHandler],
        *,
        chrome_host: str,
        chrome_port: int,
        verbose: bool,
    ) -> None:
        super().__init__(server_address, handler_class)
        self.chrome_host = chrome_host
        self.chrome_port = chrome_port
        self.verbose = verbose


def main() -> int:
    parser = argparse.ArgumentParser(description="Chrome CDP helper proxy for xueqiu crawler")
    parser.add_argument("--listen-host", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=3456)
    parser.add_argument("--chrome-host", default="127.0.0.1")
    parser.add_argument("--chrome-port", type=int, default=9222)
    parser.add_argument("--daemon", action="store_true", help="fork into background before serving")
    parser.add_argument("--pid-file", default="")
    parser.add_argument("--log-file", default="/tmp/xueqiu_cdp_proxy_3456.log")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    if args.daemon:
        cmd = [
            sys.executable,
            __file__,
            "--listen-host",
            args.listen_host,
            "--listen-port",
            str(args.listen_port),
            "--chrome-host",
            args.chrome_host,
            "--chrome-port",
            str(args.chrome_port),
        ]
        if args.verbose:
            cmd.append("--verbose")
        with open(args.log_file, "a", encoding="utf-8") as log_fh:
            proc = subprocess.Popen(cmd, stdout=log_fh, stderr=log_fh, start_new_session=True)
        if args.pid_file:
            with open(args.pid_file, "w", encoding="utf-8") as fh:
                fh.write(f"{proc.pid}\n")
        return 0

    _json_get(f"{_chrome_json_base(args.chrome_host, args.chrome_port)}/version")
    server = CDPProxyServer(
        (args.listen_host, args.listen_port),
        ProxyHandler,
        chrome_host=args.chrome_host,
        chrome_port=args.chrome_port,
        verbose=args.verbose,
    )
    print(
        f"CDP proxy listening on http://{args.listen_host}:{args.listen_port} "
        f"-> Chrome {args.chrome_host}:{args.chrome_port}",
        flush=True,
    )
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
