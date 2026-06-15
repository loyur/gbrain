#!/usr/bin/env python3
"""Lightweight Hermes profile configuration preflight."""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def provider_names(root_config: dict[str, Any]) -> set[str]:
    providers = root_config.get("providers")
    return set(providers) if isinstance(providers, dict) else set()


def probe_base_url(base_url: str, timeout: float) -> dict[str, Any]:
    url = base_url.rstrip("/") + "/models"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 local/operator URL
            return {"ok": 200 <= response.status < 500, "url": url, "status": response.status}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "url": url, "error": str(exc)}


def check_profile(path: Path, root_providers: set[str], *, probe_http: bool, timeout: float) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    warnings: list[dict[str, Any]] = []
    data = load_yaml(path)
    model = data.get("model") if isinstance(data.get("model"), dict) else {}
    provider = model.get("provider") or data.get("provider")
    default_model = model.get("default")
    base_url = data.get("base_url") or model.get("base_url")

    if not default_model:
        issues.append({"field": "model.default", "message": "missing default model"})
    if not provider:
        issues.append({"field": "model.provider", "message": "missing provider"})
    elif provider not in root_providers and not base_url:
        issues.append({"field": "model.provider", "message": f"unknown provider: {provider}"})

    probe = None
    if probe_http and isinstance(base_url, str) and base_url.startswith(("http://127.0.0.1", "http://localhost")):
        probe = probe_base_url(base_url, timeout)
        if not probe["ok"]:
            warnings.append({"field": "base_url", "message": "local model endpoint unavailable", "probe": probe})

    return {
        "profile": path.parent.name,
        "path": str(path),
        "ok": not issues,
        "provider": provider or "",
        "model": default_model or "",
        "issues": issues,
        "warnings": warnings,
        "probe": probe,
    }


def build_report(root: Path, *, probe_http: bool = False, timeout: float = 1.0) -> dict[str, Any]:
    root_config = load_yaml(root / "config.yaml")
    root_providers = provider_names(root_config)
    profile_paths = sorted((root / "profiles").glob("*/config.yaml"))
    profiles = [
        check_profile(path, root_providers, probe_http=probe_http, timeout=timeout)
        for path in profile_paths
    ]
    issue_count = sum(len(profile["issues"]) for profile in profiles)
    warning_count = sum(len(profile["warnings"]) for profile in profiles)
    return {
        "ok": issue_count == 0,
        "profile_count": len(profiles),
        "issue_count": issue_count,
        "warning_count": warning_count,
        "profiles": profiles,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check Hermes profile config wiring.")
    parser.add_argument("--root", type=Path, default=Path.home() / ".hermes")
    parser.add_argument("--probe-http", action="store_true")
    parser.add_argument("--timeout", type=float, default=1.0)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = build_report(args.root.expanduser(), probe_http=args.probe_http, timeout=args.timeout)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"profiles={report['profile_count']} issues={report['issue_count']} warnings={report['warning_count']}")
        for profile in report["profiles"]:
            if profile["issues"] or profile["warnings"]:
                print(f"- {profile['profile']}: issues={len(profile['issues'])} warnings={len(profile['warnings'])}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
