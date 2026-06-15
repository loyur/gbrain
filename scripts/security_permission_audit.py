#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


SECRET_NAME_PATTERNS = (
    ".env",
    ".pem",
    "key",
    "token",
    "secret",
    "credential",
)

BASE_IGNORED_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
}

NOISY_IGNORED_DIRS = {
    ".chrome-profile-zsxq",
    ".opencode",
    "_forks",
    "venvs",
    "logs",
    "models",
    "reports",
    "tmp",
}

TEXT_SUFFIXES = {
    ".py",
    ".sh",
    ".bash",
    ".zsh",
    ".json",
    ".md",
    ".yaml",
    ".yml",
    ".toml",
}

OUTBOUND_TERMS = (
    ("outbound-send", "http-post", ("requests.post", "httpx.post", "urllib.request")),
    ("outbound-send", "mail-send", ("smtplib", "sendmail", "send_message")),
    ("outbound-send", "webhook", ("webhook", "incoming_hook")),
    ("outbound-send", "curl", ("curl ",)),
    ("outbound-send", "lark-message", ("lark-cli im", "message.create", "im.v1.message")),
)

LIVE_MUTATION_TERMS = (
    ("live-parameter-mutation", "order-surface", ("place_order", "order_stock", "buy(", "sell(")),
    ("live-parameter-mutation", "parameter-write", ("risk_limit", "position_size", "stop_loss", "take_profit")),
)

LIVE_SYSTEM_TERMS = ("qmt", "xtquant", "live_trading")
MUTATION_CONTEXT_TERMS = (
    "set",
    "write",
    "update",
    "mutate",
    "order",
    "buy",
    "sell",
    "risk_limit",
    "position_size",
    "stop_loss",
    "take_profit",
)


def _display_path(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _is_secret_like(path: Path) -> bool:
    name = path.name.lower()
    return any(pattern in name for pattern in SECRET_NAME_PATTERNS)


def _secret_risk(path: Path) -> str:
    name = path.name.lower()
    if name == ".env" or name.endswith((".pem", ".key")):
        return "high"
    if "token" in name or "secret" in name or "credential" in name:
        return "high"
    return "medium"


def _git_list_audit_files(root: Path) -> list[Path] | None:
    if not (root / ".git").exists():
        return None
    proc = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return [root / item for item in proc.stdout.split("\0") if item]


def _iter_workspace_files(root: Path, *, include_noisy: bool = False) -> Iterable[Path]:
    ignored_dirs = set(BASE_IGNORED_DIRS)
    if not include_noisy:
        ignored_dirs.update(NOISY_IGNORED_DIRS)
        git_files = _git_list_audit_files(root)
        if git_files is not None:
            for path in git_files:
                try:
                    rel_parts = path.relative_to(root).parts
                except ValueError:
                    continue
                if any(part in ignored_dirs for part in rel_parts[:-1]):
                    continue
                if path.is_file() and not path.is_symlink():
                    yield path
            return

    for current_root, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in ignored_dirs]
        current = Path(current_root)
        for filename in filenames:
            path = current / filename
            if path.is_symlink():
                continue
            if path.is_file():
                yield path


def _scan_secret_filenames(root: Path, files: Iterable[Path]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in files:
        if not _is_secret_like(path):
            continue
        findings.append(
            {
                "severity": _secret_risk(path),
                "category": "secret-like filename",
                "path": _display_path(path, root),
                "risk_class": "secret_material_candidate",
            }
        )
    return findings


def _scan_permissions(root: Path, files: Iterable[Path]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in files:
        if path.is_symlink():
            continue
        try:
            mode = stat.S_IMODE(path.lstat().st_mode)
        except OSError:
            continue
        if mode & 0o022:
            findings.append(
                {
                    "severity": "high" if mode & 0o002 else "medium",
                    "category": "permission",
                    "path": _display_path(path, root),
                    "mode": oct(mode),
                    "risk_class": "group_or_world_writable",
                }
            )
    return findings


def _load_hermes_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {
            "exists": False,
            "provider_count": 0,
            "enabled_plugin_count": 0,
            "plugin_path_count": 0,
            "redaction": "config values omitted; only structure counts are reported",
        }

    try:
        raw = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        return {
            "exists": True,
            "error": type(exc).__name__,
            "provider_count": 0,
            "enabled_plugin_count": 0,
            "plugin_path_count": 0,
            "redaction": "config values omitted; only structure counts are reported",
        }

    try:
        if config_path.suffix.lower() in {".yaml", ".yml"}:
            import yaml  # type: ignore

            data = yaml.safe_load(raw) or {}
        else:
            data = json.loads(raw)
    except (ImportError, json.JSONDecodeError) as exc:
        return {
            "exists": True,
            "error": type(exc).__name__,
            "provider_count": 0,
            "enabled_plugin_count": 0,
            "plugin_path_count": 0,
            "redaction": "config values omitted; only structure counts are reported",
        }

    if not isinstance(data, dict):
        data = {}

    providers = data.get("providers", {})
    if isinstance(providers, dict):
        provider_names = sorted(str(name) for name in providers.keys())
    elif isinstance(providers, list):
        provider_names = sorted(
            str(item.get("name"))
            for item in providers
            if isinstance(item, dict) and item.get("name")
        )
    else:
        provider_names = []

    plugins = data.get("plugins", {})
    enabled: list[str] = []
    paths: list[str] = []
    if isinstance(plugins, dict):
        raw_enabled = plugins.get("enabled", [])
        if isinstance(raw_enabled, list):
            enabled.extend(str(item) for item in raw_enabled)
        raw_load = plugins.get("load", {})
        if isinstance(raw_load, dict):
            raw_paths = raw_load.get("paths", [])
            if isinstance(raw_paths, list):
                paths.extend(str(item) for item in raw_paths)
        raw_paths = plugins.get("paths", [])
        if isinstance(raw_paths, list):
            paths.extend(str(item) for item in raw_paths)

    return {
        "exists": True,
        "provider_count": len(provider_names),
        "enabled_plugin_count": len(set(enabled)),
        "plugin_path_count": len(set(paths)),
        "redaction": "config values omitted; only structure counts are reported",
    }


def _scan_surfaces(root: Path, files: Iterable[Path]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in files:
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            with path.open("r", encoding="utf-8", errors="ignore") as handle:
                for line_number, raw_line in enumerate(handle, start=1):
                    line = raw_line.lower()
                    for category, label, terms in OUTBOUND_TERMS:
                        if any(term in line for term in terms):
                            findings.append(
                                {
                                    "severity": "medium",
                                    "category": category,
                                    "path": _display_path(path, root),
                                    "line": line_number,
                                    "label": label,
                                }
                            )
                    for category, label, terms in LIVE_MUTATION_TERMS:
                        if any(term in line for term in terms):
                            findings.append(
                                {
                                    "severity": "medium",
                                    "category": category,
                                    "path": _display_path(path, root),
                                    "line": line_number,
                                    "label": label,
                                }
                            )
                    if any(term in line for term in LIVE_SYSTEM_TERMS) and any(
                        term in line for term in MUTATION_CONTEXT_TERMS
                    ):
                        findings.append(
                            {
                                "severity": "medium",
                                "category": "live-parameter-mutation",
                                "path": _display_path(path, root),
                                "line": line_number,
                                "label": "live-system-mutation",
                            }
                        )
        except OSError:
            continue
    return findings


def run_audit(
    root: Path | str,
    config_path: Path | str | None = None,
    *,
    include_noisy: bool = False,
) -> dict[str, Any]:
    root_path = Path(root).expanduser().resolve()
    config = Path(config_path).expanduser() if config_path is not None else Path.home() / ".hermes" / "config.yaml"
    files = list(_iter_workspace_files(root_path, include_noisy=include_noisy))
    findings = []
    findings.extend(_scan_secret_filenames(root_path, files))
    findings.extend(_scan_permissions(root_path, files))
    findings.extend(_scan_surfaces(root_path, files))

    severity_counts: dict[str, int] = {}
    for finding in findings:
        severity = str(finding.get("severity", "info"))
        severity_counts[severity] = severity_counts.get(severity, 0) + 1

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "root": str(root_path),
        "excluded_dirs": [] if include_noisy else sorted(NOISY_IGNORED_DIRS),
        "config": _load_hermes_config(config),
        "summary": {
            "files_scanned": len(files),
            "finding_count": len(findings),
            "severity_counts": severity_counts,
        },
        "findings": findings,
    }


def render_markdown(result: dict[str, Any]) -> str:
    lines = [
        "# Security and Permission Audit",
        "",
        f"- Generated: {result['generated_at']}",
        f"- Root: `{result['root']}`",
        f"- Files scanned: {result['summary']['files_scanned']}",
        f"- Findings: {result['summary']['finding_count']}",
        f"- Excluded noisy dirs: {', '.join(result.get('excluded_dirs') or []) or 'none'}",
        "",
        "## Hermes Config Structure",
        "",
    ]
    config = result["config"]
    lines.append(f"- Exists: `{config['exists']}`")
    if config.get("error"):
        lines.append(f"- Read status: `{config['error']}`")
    lines.append(f"- Provider count: {config.get('provider_count', 0)}")
    lines.append(f"- Enabled plugin count: {config.get('enabled_plugin_count', 0)}")
    lines.append(f"- Plugin path count: {config.get('plugin_path_count', 0)}")
    lines.append(f"- Redaction: {config.get('redaction', 'config values omitted')}")
    lines.extend(["", "## Findings", ""])

    if not result["findings"]:
        lines.append("No findings.")
        return "\n".join(lines) + "\n"

    for finding in result["findings"]:
        parts = [
            f"- `{finding['severity']}`",
            finding["category"],
            f"`{finding['path']}`",
        ]
        if "line" in finding:
            parts.append(f"line {finding['line']}")
        if "label" in finding:
            parts.append(f"label `{finding['label']}`")
        if "mode" in finding:
            parts.append(f"mode `{finding['mode']}`")
        if "risk_class" in finding:
            parts.append(f"risk `{finding['risk_class']}`")
        lines.append(" - ".join(parts))
    return "\n".join(lines) + "\n"


def _write_report(root: Path, markdown: str) -> Path:
    report_dir = root / "reports" / "security"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report_path = report_dir / f"security-permission-audit-{stamp}.md"
    counter = 1
    while report_path.exists():
        report_path = report_dir / f"security-permission-audit-{stamp}-{counter}.md"
        counter += 1
    report_path.write_text(markdown, encoding="utf-8")
    return report_path


def _has_fail_severity(result: dict[str, Any], threshold: str | None) -> bool:
    if threshold != "high":
        return False
    return any(finding.get("severity") == "high" for finding in result["findings"])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read-only security and permission audit.")
    parser.add_argument("--root", default=".", help="Workspace root to scan.")
    parser.add_argument("--config", default=str(Path.home() / ".hermes" / "config.yaml"), help="Hermes config path.")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown.")
    parser.add_argument("--write-report", action="store_true", help="Write a new Markdown report under reports/security/.")
    parser.add_argument("--fail-on", choices=["high"], help="Return non-zero when findings at this severity exist.")
    parser.add_argument("--include-noisy", action="store_true", help="Also scan generated/runtime/archive directories.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    result = run_audit(root, config_path=args.config, include_noisy=args.include_noisy)
    markdown = render_markdown(result)

    if args.write_report:
        report_path = _write_report(root, markdown)
        result["report_path"] = str(report_path)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(markdown, end="")
        if args.write_report:
            print(f"\nReport written: {result['report_path']}")

    return 1 if _has_fail_severity(result, args.fail_on) else 0


if __name__ == "__main__":
    sys.exit(main())
