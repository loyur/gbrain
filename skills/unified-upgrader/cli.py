#!/usr/bin/env python3
"""unified-upgrader cli.py — single entry point for check/apply/rollback/report.

Current (Phase 0/1): only supports `dry-run` subcommand.

Usage:
    python3 -m skills.unified_upgrader.cli dry-run [--registry path]
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

import yaml

# ── paths ──────────────────────────────────────────────────────────────────────
SKILL_DIR = Path(__file__).resolve().parent
WORKSPACE = Path.home() / ".hermes"
DEFAULT_REGISTRY = SKILL_DIR / "registry.yaml"
LOG_DIR = WORKSPACE / "logs" / "unified-upgrader"
REPORT_DIR = WORKSPACE / "reports" / "unified-upgrader"
STATE_DIR = WORKSPACE / "state" / "unified-upgrader"

# ── redaction ──────────────────────────────────────────────────────────────────
# Patterns are case-insensitive so that lower/mixed-case variants (e.g. "bearer",
# "AUTHORIZATION", "API_KEY", "Password") are redacted alongside the canonical forms.
REDACT_PATTERNS = [
    (re.compile(r'(Bearer\s+)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(Authorization[:\s]+)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(token[=:]\s*)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(api[_-]?key[=:]\s*)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'((?:password|passwd|secret)[=:]\s*)\S+', re.IGNORECASE), r'\1[REDACTED]'),
]


def redact(text: str) -> str:
    """Remove sensitive patterns from command output.

    Applied to every command's stdout/stderr before the value is stored, so
    anything written to logs or reports downstream stays masked.
    """
    result = text
    for pattern, repl in REDACT_PATTERNS:
        result = pattern.sub(repl, result)
    return result


def run_cmd(cmd: str, timeout: int = 30) -> tuple[str, int]:
    """Run a shell command, return (output, returncode). Output is redacted.

    The environment is passed explicitly (a copy of the current process env) so
    that the subprocess surface is controlled and auditable instead of relying on
    implicit inheritance.
    """
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout,
            env=os.environ.copy(),
        )
        return redact(result.stdout.strip()), result.returncode
    except subprocess.TimeoutExpired:
        return "timeout", -1
    except Exception as e:
        return f"error: {redact(str(e))}", -2


def detect_version(version_cmd: str) -> str:
    """Extract current version from a command."""
    if not version_cmd or version_cmd.startswith("not "):
        return "n/a"
    out, rc = run_cmd(version_cmd)
    if out and out not in ("timeout", ""):
        return out
    return "unknown"


def detect_latest(latest_cmd: str) -> str:
    """Extract latest version from a command."""
    if not latest_cmd or latest_cmd in ("n/a", ""):
        return "n/a"
    if latest_cmd.startswith("not ") or latest_cmd.startswith("via "):
        return "n/a"
    out, rc = run_cmd(latest_cmd)
    if out and out not in ("timeout", "error: ", ""):
        return out
    return "unknown"


def classify_status(current: str, latest: str, comp: dict) -> str:
    """Classify component status."""
    typ = comp.get("type", "")
    
    # credential / saas / launchd types are always health-check only
    if typ in ("credential", "mcp-saas", "launchd"):
        return "health-only"
    
    # bundled follows hermes core
    if typ == "bundled":
        return "bundled-follows-core"
    
    if current == "unknown" or current == "n/a":
        if latest == "unknown" or latest == "n/a":
            return "unknown"
        return "skipped"
    
    if latest == "unknown" or latest == "n/a":
        return "dry-run-report"
    
    return "dry-run-report"


def dry_run(registry_path: Path) -> dict:
    """Run dry-run: detect all component versions without updating."""
    with open(registry_path) as f:
        registry = yaml.safe_load(f)
    
    components = registry.get("components", [])
    tz_cst = datetime.timezone(datetime.timedelta(hours=8))
    now = datetime.datetime.now(tz_cst)
    run_id = now.strftime("%Y%m%d_%H%M%S")
    date_str = now.strftime("%Y-%m-%d")
    
    results = []
    summary = {
        "total": len(components),
        "up_to_date": 0,
        "update_available": 0,
        "unknown": 0,
        "skipped": 0,
        "health_only": 0,
        "bundled_follows_core": 0,
        "high_risk": 0,
    }
    
    for comp in components:
        name = comp.get("name", "unknown")
        typ = comp.get("type", "unknown")
        source = comp.get("source", "unknown")
        risk = comp.get("risk", "unknown")
        auto = comp.get("auto_update", False)
        notes = comp.get("notes", "")
        
        current = detect_version(comp.get("version_cmd", ""))
        latest = detect_latest(comp.get("latest_cmd", ""))
        status = classify_status(current, latest, comp)
        
        result = {
            "name": name,
            "type": typ,
            "source": source,
            "risk_level": risk,
            "auto_update": auto,
            "current_version": current,
            "latest_version": latest,
            "status": status,
            "notes": notes,
        }
        results.append(result)
        
        # Count for summary
        if status == "health-only":
            summary["health_only"] += 1
        elif status == "bundled-follows-core":
            summary["bundled_follows_core"] += 1
        elif status in ("unknown", "skipped"):
            summary["unknown"] += 1
        else:
            summary["up_to_date"] += 1
        
        if risk == "high":
            summary["high_risk"] += 1
    
    return {
        "run_id": run_id,
        "timestamp": now.isoformat(),
        "date": date_str,
        "summary": summary,
        "results": results,
    }


def render_report(data: dict) -> str:
    """Render dry-run report as markdown."""
    lines = []
    lines.append(f"# Unified Upgrader Dry-Run Report")
    lines.append(f"")
    lines.append(f"**Run ID**: {data['run_id']}")
    lines.append(f"**Timestamp**: {data['timestamp']}")
    lines.append(f"**Mode**: dry-run (no updates applied)")
    lines.append(f"")
    
    s = data["summary"]
    lines.append("## Summary")
    lines.append(f"")
    lines.append(f"| Metric | Count |")
    lines.append(f"|---|---|")
    lines.append(f"| Total components | {s['total']} |")
    lines.append(f"| Reported (dry-run) | {s['up_to_date']} |")
    lines.append(f"| Health-check only | {s['health_only']} |")
    lines.append(f"| Bundled (follows core) | {s['bundled_follows_core']} |")
    lines.append(f"| Unknown / skipped | {s['unknown']} |")
    lines.append(f"| High-risk components | {s['high_risk']} |")
    lines.append(f"")
    
    lines.append("## Component Details")
    lines.append(f"")
    lines.append("| # | Name | Type | Source | Risk | Auto | Current | Latest | Status |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    
    for i, r in enumerate(data["results"], 1):
        auto_str = "true" if r["auto_update"] else "false"
        cur = r['current_version'][:40]
        lat = r['latest_version'][:40]
        lines.append(
            f"| {i} | {r['name']} | {r['type']} | {r['source']} "
            f"| {r['risk_level']} | {auto_str} "
            f"| {cur} | {lat} "
            f"| {r['status']} |"
        )
    
    lines.append(f"")
    lines.append("## High-Risk Components (auto_update: false)")
    lines.append(f"")
    high_risk = [r for r in data["results"] if r["risk_level"] == "high"]
    if high_risk:
        for r in high_risk:
            lines.append(f"- **{r['name']}** ({r['type']}/{r['source']}): "
                        f"current={r['current_version'][:50]}, "
                        f"status={r['status']}")
            if r.get("notes"):
                lines.append(f"  - Note: {r['notes']}")
    else:
        lines.append("(none)")
    
    lines.append(f"")
    lines.append("---")
    lines.append(f"*Generated by unified-upgrader dry-run. No updates were applied.*")
    
    return "\n".join(lines)


def save_report(data: dict) -> tuple[Path, Path]:
    """Save report and state files."""
    date_str = data["date"]
    run_id = data["run_id"]
    
    # Report
    report_path = REPORT_DIR / date_str / "dry-run.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_md = render_report(data)
    report_path.write_text(report_md, encoding="utf-8")
    
    # Log
    log_path = LOG_DIR / f"{run_id}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(report_md, encoding="utf-8")
    
    # State
    state_path = STATE_DIR / "last-run.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_data = {
        "run_id": run_id,
        "timestamp": data["timestamp"],
        "mode": "dry-run",
        "summary": data["summary"],
        "report": str(report_path),
    }
    state_path.write_text(json.dumps(state_data, indent=2), encoding="utf-8")
    
    return report_path, log_path


def main():
    parser = argparse.ArgumentParser(description="Unified Upgrader CLI")
    # Backward-compatible alias for the legacy `--run-mode` interface. The old CLI
    # accepted `--run-mode check|dry-run|auto-update` plus `--output`/`--component`;
    # Phase 0/1 collapses these into a single `dry-run` subcommand. We keep
    # `--run-mode` as an alias (routes to dry-run) so existing cron wrappers
    # (scripts/cron/unified-upgrader-weekly.sh) don't break.
    parser.add_argument(
        "--run-mode", dest="run_mode", default=None, metavar="MODE",
        help="[deprecated] alias for the 'dry-run' subcommand (e.g. --run-mode check)",
    )
    # Legacy flags from the old --run-mode interface. Defining them at the top
    # level (rather than relying on parse_known_args) is required so argparse
    # consumes their *value* instead of leaking it into the `command` positional
    # (which would hard-error on subparser validation). In Phase 0/1 (dry-run
    # only) they are tolerated but not honoured: reports auto-save under
    # reports/unified-upgrader/ regardless of --output.
    parser.add_argument(
        "--output", dest="output", default=None,
        help="[deprecated] ignored in Phase 0/1; reports auto-save to reports/unified-upgrader/",
    )
    parser.add_argument(
        "--component", dest="component", default=None,
        help="[deprecated] ignored in Phase 0/1",
    )
    subparsers = parser.add_subparsers(dest="command")

    # dry-run subcommand
    dry_parser = subparsers.add_parser("dry-run", help="Detect versions without updating")
    dry_parser.add_argument(
        "--registry", type=str, default=str(DEFAULT_REGISTRY),
        help="Path to registry.yaml"
    )

    # parse_known_args so legacy flags (--output, --component) are tolerated
    # rather than crashing existing callers in Phase 0/1.
    args, _unknown = parser.parse_known_args()

    # Legacy `--run-mode` alias -> route to dry-run with a deprecation warning.
    if args.run_mode is not None:
        warnings.warn(
            "--run-mode is deprecated; use the 'dry-run' subcommand instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        print(
            "WARNING: --run-mode is deprecated; "
            "use the 'dry-run' subcommand instead.",
            file=sys.stderr,
        )
        args.command = "dry-run"
        if not hasattr(args, "registry") or args.registry is None:
            args.registry = str(DEFAULT_REGISTRY)

    if args.command == "dry-run":
        registry_path = Path(args.registry)
        if not registry_path.exists():
            print(f"ERROR: registry not found at {registry_path}", file=sys.stderr)
            sys.exit(1)
        
        print(f"unified-upgrader dry-run: reading {registry_path}")
        data = dry_run(registry_path)
        
        report_path, log_path = save_report(data)
        
        # Print summary to stdout
        s = data["summary"]
        print(f"")
        print(f"=== Dry-Run Summary ===")
        print(f"Total components: {s['total']}")
        print(f"Reported: {s['up_to_date']}")
        print(f"Health-check only: {s['health_only']}")
        print(f"Bundled (follows core): {s['bundled_follows_core']}")
        print(f"Unknown/skipped: {s['unknown']}")
        print(f"High-risk: {s['high_risk']}")
        print(f"")
        print(f"Report: {report_path}")
        print(f"Log: {log_path}")
        
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
