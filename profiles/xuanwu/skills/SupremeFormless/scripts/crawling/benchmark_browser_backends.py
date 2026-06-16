#!/usr/bin/env python3
"""Benchmark Chrome CDP proxy vs Camofox Browser vs CloakBrowser for crawler checks.

The script is intentionally read-only for target sites: it opens a URL, waits
for ``body``, captures a small page/snapshot signal, closes the tab, and reports
elapsed time plus RSS before/after. Camofox and CloakBrowser are optional; when
a backend is not available, the benchmark records a skipped entry.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any


DEFAULT_URLS = ["https://example.com", "https://xueqiu.com"]


@dataclass
class BrowserBenchResult:
    backend: str
    url: str
    status: str
    elapsed_ms: int
    rss_before_mb: float
    rss_after_mb: float
    rss_delta_mb: float
    signal: str = ""
    error: str = ""


def _json_request(method: str, url: str, payload: dict[str, Any] | None = None, timeout: int = 30) -> Any:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body) if body else {}


def _get_json(url: str, timeout: int = 30) -> Any:
    return _json_request("GET", url, timeout=timeout)


def _post_json(url: str, payload: dict[str, Any], timeout: int = 30) -> Any:
    return _json_request("POST", url, payload=payload, timeout=timeout)


def _delete_json(url: str, timeout: int = 30) -> Any:
    return _json_request("DELETE", url, timeout=timeout)


def _service_available(url: str) -> bool:
    try:
        _get_json(url, timeout=3)
        return True
    except Exception:
        return False


def _listening_pids(port: int) -> list[int]:
    try:
        proc = subprocess.run(
            ["lsof", "-tiTCP:%d" % port, "-sTCP:LISTEN"],
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
    except Exception:
        return []
    pids = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(int(line))
    return pids


def _process_table() -> dict[int, tuple[int, int]]:
    proc = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,rss="],
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )
    table: dict[int, tuple[int, int]] = {}
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        pid, ppid, rss = (int(part) for part in parts)
        table[pid] = (ppid, rss)
    return table


def _descendants(root_pids: list[int]) -> set[int]:
    table = _process_table()
    children: dict[int, list[int]] = {}
    for pid, (ppid, _rss) in table.items():
        children.setdefault(ppid, []).append(pid)
    seen = set(root_pids)
    stack = list(root_pids)
    while stack:
        pid = stack.pop()
        for child in children.get(pid, []):
            if child not in seen:
                seen.add(child)
                stack.append(child)
    return seen


def _rss_mb_for_roots(root_pids: list[int]) -> float:
    if not root_pids:
        return 0.0
    table = _process_table()
    pids = _descendants(root_pids)
    rss_kb = sum(table.get(pid, (0, 0))[1] for pid in pids)
    return round(rss_kb / 1024, 1)


def _tab_id(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    for key in ("tabId", "id"):
        value = payload.get(key)
        if value:
            return str(value)
    tab = payload.get("tab")
    if isinstance(tab, dict):
        return str(tab.get("tabId") or tab.get("id") or "")
    return ""


def benchmark_chrome(url: str, base: str, chrome_port: int, proxy_port: int) -> BrowserBenchResult:
    roots = _listening_pids(chrome_port) + _listening_pids(proxy_port)
    rss_before = _rss_mb_for_roots(roots)
    started = time.time()
    target = ""
    try:
        encoded_url = urllib.parse.quote(url, safe="")
        payload = _get_json(f"{base}/new?url={encoded_url}")
        target = str(payload.get("targetId") or payload.get("id") or "")
        if not target:
            raise RuntimeError(f"missing target id: {payload}")
        quoted_target = urllib.parse.quote(target, safe="")
        _get_json(f"{base}/navigate?target={quoted_target}&url={encoded_url}")
        _get_json(f"{base}/wait?target={quoted_target}&selector=body&timeout_ms=8000")
        html = _get_json(f"{base}/html?target={quoted_target}")
        signal = str(html.get("title") or html.get("url") or "")[:80]
        status = "ok"
        error = ""
    except Exception as exc:
        signal = ""
        status = "error"
        error = str(exc)
    finally:
        if target:
            try:
                _get_json(f"{base}/close?target={urllib.parse.quote(target, safe='')}", timeout=5)
            except Exception:
                pass
    elapsed_ms = int((time.time() - started) * 1000)
    rss_after = _rss_mb_for_roots(roots)
    return BrowserBenchResult(
        "chrome_cdp",
        url,
        status,
        elapsed_ms,
        rss_before,
        rss_after,
        round(rss_after - rss_before, 1),
        signal,
        error,
    )


def benchmark_camofox(url: str, base: str, camofox_port: int, user_id: str) -> BrowserBenchResult:
    roots = _listening_pids(camofox_port)
    rss_before = _rss_mb_for_roots(roots)
    started = time.time()
    tab_id = ""
    try:
        payload = _post_json(f"{base}/tabs", {"userId": user_id, "sessionKey": "browser-memory-bench", "url": url})
        tab_id = _tab_id(payload)
        if not tab_id:
            raise RuntimeError(f"missing tab id: {payload}")
        _post_json(f"{base}/tabs/{urllib.parse.quote(tab_id, safe='')}/wait", {"userId": user_id, "selector": "body", "timeout": 8000})
        snapshot = _get_json(f"{base}/tabs/{urllib.parse.quote(tab_id, safe='')}/snapshot?userId={urllib.parse.quote(user_id, safe='')}")
        signal = str(snapshot.get("snapshot") or snapshot.get("text") or "")[:80]
        status = "ok"
        error = ""
    except Exception as exc:
        signal = ""
        status = "error"
        error = str(exc)
    finally:
        if tab_id:
            try:
                _delete_json(f"{base}/tabs/{urllib.parse.quote(tab_id, safe='')}?userId={urllib.parse.quote(user_id, safe='')}", timeout=5)
            except Exception:
                pass
    elapsed_ms = int((time.time() - started) * 1000)
    rss_after = _rss_mb_for_roots(roots)
    return BrowserBenchResult(
        "camofox",
        url,
        status,
        elapsed_ms,
        rss_before,
        rss_after,
        round(rss_after - rss_before, 1),
        signal,
        error,
    )


def _all_pids() -> set[int]:
    """Return the set of all PIDs currently running on the system."""
    try:
        proc = subprocess.run(
            ["ps", "-axo", "pid="],
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
    except Exception:
        return set()
    pids: set[int] = set()
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            pids.add(int(line))
    return pids


def benchmark_cloakbrowser(url: str, headless: bool = True, humanize: bool = False) -> BrowserBenchResult:
    from cloakbrowser import launch as cloak_launch

    pre_pids = _all_pids()
    started = time.time()
    browser = None
    cloak_pids: list[int] = []
    try:
        browser = cloak_launch(headless=headless, humanize=humanize)
        post_launch_pids = _all_pids()
        cloak_pids = list(post_launch_pids - pre_pids)
        rss_before = _rss_mb_for_roots(cloak_pids)

        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=15000)
        page.wait_for_selector("body", timeout=8000)
        signal = page.title()[:80]
        status = "ok"
        error = ""
        page.close()
    except Exception as exc:
        signal = ""
        status = "error"
        error = str(exc)
        post_launch_pids = _all_pids()
        cloak_pids = list(post_launch_pids - pre_pids)
        rss_before = _rss_mb_for_roots(cloak_pids)
    finally:
        if browser:
            try:
                browser.close()
            except Exception:
                pass
    elapsed_ms = int((time.time() - started) * 1000)
    rss_after = _rss_mb_for_roots(cloak_pids)
    return BrowserBenchResult(
        "cloakbrowser",
        url,
        status,
        elapsed_ms,
        rss_before,
        rss_after,
        round(rss_after - rss_before, 1),
        signal,
        error,
    )


def print_table(results: list[BrowserBenchResult]) -> None:
    print("backend      status  elapsed_ms  rss_before  rss_after  delta  url")
    print("-" * 86)
    for row in results:
        print(
            f"{row.backend:12s} {row.status:6s} {row.elapsed_ms:10d} "
            f"{row.rss_before_mb:10.1f} {row.rss_after_mb:9.1f} {row.rss_delta_mb:6.1f}  {row.url}"
        )
        if row.error:
            print(f"  error: {row.error[:220]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark browser backend memory for SupremeFormless crawlers")
    parser.add_argument("--url", action="append", dest="urls", help="URL to benchmark; repeatable")
    parser.add_argument("--chrome-proxy", default="http://127.0.0.1:3456")
    parser.add_argument("--chrome-port", type=int, default=9223)
    parser.add_argument("--chrome-proxy-port", type=int, default=3456)
    parser.add_argument("--camofox", default="http://127.0.0.1:9377")
    parser.add_argument("--camofox-port", type=int, default=9377)
    parser.add_argument("--camofox-user", default="supremeformless-bench")
    parser.add_argument("--cloakbrowser", action="store_true", help="Include CloakBrowser in the benchmark")
    parser.add_argument("--cloakbrowser-humanize", action="store_true", help="Enable CloakBrowser humanize mode")
    parser.add_argument("--json", action="store_true", help="Print JSON result after the table")
    args = parser.parse_args()

    urls = args.urls or DEFAULT_URLS
    results: list[BrowserBenchResult] = []

    if _service_available(f"{args.chrome_proxy}/health"):
        for url in urls:
            results.append(benchmark_chrome(url, args.chrome_proxy.rstrip("/"), args.chrome_port, args.chrome_proxy_port))
    else:
        for url in urls:
            results.append(BrowserBenchResult("chrome_cdp", url, "skipped", 0, 0, 0, 0, error="chrome CDP proxy unavailable"))

    if _service_available(f"{args.camofox.rstrip('/')}/health"):
        for url in urls:
            results.append(benchmark_camofox(url, args.camofox.rstrip("/"), args.camofox_port, args.camofox_user))
    else:
        for url in urls:
            results.append(BrowserBenchResult("camofox", url, "skipped", 0, 0, 0, 0, error="camofox server unavailable"))

    if args.cloakbrowser:
        for url in urls:
            results.append(benchmark_cloakbrowser(url, humanize=args.cloakbrowser_humanize))

    print_table(results)
    if args.json:
        print(json.dumps([asdict(row) for row in results], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
