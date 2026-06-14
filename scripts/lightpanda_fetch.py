from __future__ import annotations

import argparse
import json
import os
import ipaddress
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence


DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_USER_AGENT = "HermesLightpandaCrawler/1.0"
VALID_DUMPS = {"html", "markdown"}
REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 10


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler)


@dataclass(frozen=True)
class FetchResult:
    ok: bool
    backend: str
    url: str
    final_url: str | None
    status_code: int | None
    dump: str
    content: str
    error: str | None = None
    command: list[str] | None = None
    elapsed_ms: int | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, sort_keys=True)


def resolve_lightpanda_bin(explicit_bin: str | None = None) -> str | None:
    candidate = explicit_bin or os.environ.get("LIGHTPANDA_BIN")
    if candidate:
        expanded = str(Path(candidate).expanduser())
        return expanded if os.access(expanded, os.X_OK) else None
    discovered = shutil.which("lightpanda")
    if discovered:
        return discovered
    workspace_bin = Path(__file__).resolve().parents[1] / "bin" / "lightpanda"
    return str(workspace_bin) if os.access(workspace_bin, os.X_OK) else None


def _validate_url(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("only absolute http/https URLs are supported")
    return parsed


def _is_allowed_domain(hostname: str, allowed_domains: Sequence[str] | None) -> bool:
    if not allowed_domains:
        return True
    host = hostname.lower().rstrip(".")
    for domain in allowed_domains:
        domain = domain.lower().strip().rstrip(".")
        if not domain:
            continue
        if host == domain or host.endswith(f".{domain}"):
            return True
    return False


def _is_allowed_url(url: str, allowed_domains: Sequence[str] | None) -> bool:
    if not allowed_domains:
        return True
    parsed = _validate_url(url)
    return _is_allowed_domain(parsed.hostname or "", allowed_domains)


def _policy_error(url: str, message: str, *, dump: str = "html") -> FetchResult:
    return FetchResult(
        ok=False,
        backend="policy",
        url=url,
        final_url=None,
        status_code=None,
        dump=dump,
        content="",
        error=message,
    )


def _allowlist_error(url: str, *, dump: str = "html") -> FetchResult:
    return _policy_error(url, "domain is not allowlisted", dump=dump)


def _is_private_network_url(url: str) -> bool:
    parsed = _validate_url(url)
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast


def _private_network_error(url: str, *, dump: str = "html") -> FetchResult:
    return _policy_error(url, "private network targets are blocked", dump=dump)


def _redirect_target(exc: urllib.error.HTTPError, current_url: str) -> str | None:
    if exc.code not in REDIRECT_STATUS_CODES:
        return None
    location = exc.headers.get("Location")
    if not location:
        return None
    return urllib.parse.urljoin(current_url, location)


def _ensure_navigation_allowed(url: str, allowed_domains: Sequence[str] | None, *, dump: str) -> FetchResult | None:
    if _is_private_network_url(url):
        return _private_network_error(url, dump=dump)
    if not _is_allowed_url(url, allowed_domains):
        return _allowlist_error(url, dump=dump)
    return None


def _resolve_final_http_url(
    url: str,
    timeout: float,
    user_agent: str,
    allowed_domains: Sequence[str] | None,
) -> tuple[str | None, str | None]:
    current_url = url
    method = "HEAD"
    for _ in range(MAX_REDIRECTS + 1):
        policy_error = _ensure_navigation_allowed(current_url, allowed_domains, dump="html")
        if policy_error:
            return None, policy_error.error
        final_url, error, status_code = _request_no_redirect(current_url, method, timeout, user_agent, read_body=False)
        if final_url:
            return final_url, None
        if isinstance(error, urllib.error.HTTPError):
            redirect_url = _redirect_target(error, current_url)
            if redirect_url:
                current_url = redirect_url
                continue
            if method == "HEAD" and error.code == 405:
                method = "GET"
                continue
            return None, f"HTTP {error.code}"
        return None, str(error)
    return None, "too many redirects"


def _request_no_redirect(
    url: str,
    method: str,
    timeout: float,
    user_agent: str,
    *,
    read_body: bool,
) -> tuple[str | None, object | None, int | None] | tuple[str, str, int | None, bytes, str]:
    request = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": user_agent, "Accept": "*/*"},
    )
    if method == "GET":
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        )
    try:
        with _NO_REDIRECT_OPENER.open(request, timeout=min(timeout, 10.0)) as response:
            status_code = getattr(response, "status", None)
            final_url = response.geturl()
            if not read_body:
                return final_url, None, status_code
            body = response.read()
            charset = response.headers.get_content_charset() or "utf-8"
            return final_url, None, status_code, body, charset
    except urllib.error.HTTPError as exc:
        return None, exc, exc.code
    except Exception as exc:
        return None, exc, None


def _robots_allowed(url: str, user_agent: str, timeout: float) -> tuple[bool, str | None]:
    parsed = _validate_url(url)
    robots_url = urllib.parse.urlunparse((parsed.scheme, parsed.netloc, "/robots.txt", "", "", ""))
    parser = urllib.robotparser.RobotFileParser()
    parser.set_url(robots_url)
    try:
        with urllib.request.urlopen(robots_url, timeout=min(timeout, 10.0)) as response:
            body = response.read(512_000).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            return False, f"robots.txt denied by HTTP {exc.code}"
        parser.parse([])
    except Exception:
        parser.parse([])
    else:
        parser.parse(body.splitlines())
    return parser.can_fetch(user_agent, url), None


def _static_fetch(
    url: str,
    timeout: float,
    obey_robots: bool,
    user_agent: str,
    dump: str,
    allowed_domains: Sequence[str] | None = None,
) -> FetchResult:
    start = time.monotonic()
    if dump != "html":
        return FetchResult(
            ok=False,
            backend="urllib",
            url=url,
            final_url=None,
            status_code=None,
            dump=dump,
            content="",
            error="static fallback supports dump=html only",
            elapsed_ms=int((time.monotonic() - start) * 1000),
        )
    if obey_robots:
        allowed, reason = _robots_allowed(url, user_agent, timeout)
        if not allowed:
            return FetchResult(
                ok=False,
                backend="urllib",
                url=url,
                final_url=None,
                status_code=None,
                dump="html",
                content="",
                error=reason or "robots.txt disallows fetch",
                elapsed_ms=int((time.monotonic() - start) * 1000),
            )

    current_url = url
    for _ in range(MAX_REDIRECTS + 1):
        policy_error = _ensure_navigation_allowed(current_url, allowed_domains, dump="html")
        if policy_error:
            return FetchResult(
                ok=False,
                backend=policy_error.backend,
                url=url,
                final_url=current_url,
                status_code=None,
                dump=policy_error.dump,
                content="",
                error=policy_error.error,
                elapsed_ms=int((time.monotonic() - start) * 1000),
            )
        response = _request_no_redirect(current_url, "GET", timeout, user_agent, read_body=True)
        final_url = response[0]
        error = response[1]
        status_code = response[2]
        if final_url:
            policy_error = _ensure_navigation_allowed(final_url, allowed_domains, dump="html")
            if policy_error:
                return FetchResult(
                    ok=False,
                    backend=policy_error.backend,
                    url=url,
                    final_url=final_url,
                    status_code=status_code,
                    dump=policy_error.dump,
                    content="",
                    error=policy_error.error,
                    elapsed_ms=int((time.monotonic() - start) * 1000),
                )
            raw = response[3]
            content_type = response[4]
            content = raw.decode(content_type, errors="replace")
            break
        if isinstance(error, urllib.error.HTTPError):
            redirect_url = _redirect_target(error, current_url)
            if redirect_url:
                current_url = redirect_url
                continue
            error_text = f"HTTP {error.code}"
        else:
            error_text = str(error)
        return FetchResult(
            ok=False,
            backend="urllib",
            url=url,
            final_url=None,
            status_code=status_code,
            dump="html",
            content="",
            error=error_text,
            elapsed_ms=int((time.monotonic() - start) * 1000),
        )
    else:
        return FetchResult(
            ok=False,
            backend="urllib",
            url=url,
            final_url=None,
            status_code=None,
            dump="html",
            content="",
            error="too many redirects",
            elapsed_ms=int((time.monotonic() - start) * 1000),
        )

    return FetchResult(
        ok=True,
        backend="urllib",
        url=url,
        final_url=final_url,
        status_code=status_code,
        dump="html",
        content=content,
        elapsed_ms=int((time.monotonic() - start) * 1000),
    )


def fetch_url(
    url: str,
    *,
    dump: str = "markdown",
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    obey_robots: bool = True,
    allowed_domains: Sequence[str] | None = None,
    lightpanda_bin: str | None = None,
    allow_static_fallback: bool = True,
    wait_until: str | None = None,
    wait_ms: int | None = None,
    extra_args: Sequence[str] | None = None,
) -> FetchResult:
    parsed = _validate_url(url)
    if dump not in VALID_DUMPS:
        raise ValueError(f"dump must be one of {sorted(VALID_DUMPS)}")
    if _is_private_network_url(url):
        return _private_network_error(url, dump=dump)
    if not _is_allowed_domain(parsed.hostname or "", allowed_domains):
        return _allowlist_error(url, dump=dump)

    binary = resolve_lightpanda_bin(lightpanda_bin)
    if not binary:
        if allow_static_fallback:
            return _static_fetch(url, timeout, obey_robots, DEFAULT_USER_AGENT, dump, allowed_domains)
        return FetchResult(
            ok=False,
            backend="lightpanda",
            url=url,
            final_url=None,
            status_code=None,
            dump=dump,
            content="",
            error="lightpanda binary not found",
        )

    if allowed_domains:
        final_url, error = _resolve_final_http_url(url, timeout, DEFAULT_USER_AGENT, allowed_domains)
        if error:
            return FetchResult(
                ok=False,
                backend="policy",
                url=url,
                final_url=None,
                status_code=None,
                dump=dump,
                content="",
                error=f"allowlist redirect preflight failed: {error}",
            )
        if final_url and not _is_allowed_url(final_url, allowed_domains):
            return _allowlist_error(final_url, dump=dump)

    command = [binary, "fetch", url, "--dump", dump, "--block-private-networks"]
    if obey_robots:
        command.append("--obey-robots")
    if wait_until:
        command.extend(["--wait-until", wait_until])
    if wait_ms is not None:
        command.extend(["--wait-ms", str(wait_ms)])
    if extra_args:
        command.extend(extra_args)

    env = os.environ.copy()
    env.setdefault("LIGHTPANDA_DISABLE_TELEMETRY", "true")

    start = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        error = f"lightpanda timed out after {timeout:g}s"
    except OSError as exc:
        error = str(exc)
    else:
        elapsed_ms = int((time.monotonic() - start) * 1000)
        if completed.returncode == 0:
            return FetchResult(
                ok=True,
                backend="lightpanda",
                url=url,
                final_url=url,
                status_code=None,
                dump=dump,
                content=completed.stdout,
                command=command,
                elapsed_ms=elapsed_ms,
            )
        error = (completed.stderr or completed.stdout or f"exit code {completed.returncode}").strip()

    if allow_static_fallback:
        return _static_fetch(url, timeout, obey_robots, DEFAULT_USER_AGENT, dump, allowed_domains)
    return FetchResult(
        ok=False,
        backend="lightpanda",
        url=url,
        final_url=None,
        status_code=None,
        dump=dump,
        content="",
        error=error,
        command=command,
        elapsed_ms=int((time.monotonic() - start) * 1000),
    )


def _parse_allowed_domains(value: str | None) -> list[str] | None:
    if not value:
        return None
    domains = [item.strip() for item in value.split(",") if item.strip()]
    return domains or None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch a public URL with Lightpanda and optional static fallback.")
    parser.add_argument("url")
    parser.add_argument("--dump", choices=sorted(VALID_DUMPS), default="markdown")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--bin", dest="lightpanda_bin", default=None)
    parser.add_argument("--allowed-domains", default=None, help="Comma-separated hostname allowlist.")
    parser.add_argument("--no-obey-robots", action="store_true", help="Do not pass --obey-robots or check robots fallback.")
    parser.add_argument("--no-fallback", action="store_true", help="Fail if Lightpanda is unavailable or exits non-zero.")
    parser.add_argument("--wait-until", default=None)
    parser.add_argument("--wait-ms", type=int, default=None)
    parser.add_argument("--json", action="store_true", help="Emit a JSON FetchResult instead of content only.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = fetch_url(
            args.url,
            dump=args.dump,
            timeout=args.timeout,
            obey_robots=not args.no_obey_robots,
            allowed_domains=_parse_allowed_domains(args.allowed_domains),
            lightpanda_bin=args.lightpanda_bin,
            allow_static_fallback=not args.no_fallback,
            wait_until=args.wait_until,
            wait_ms=args.wait_ms,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.json:
        print(result.to_json())
    elif result.ok:
        print(result.content, end="" if result.content.endswith("\n") else "\n")
    else:
        print(result.error or "fetch failed", file=sys.stderr)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
