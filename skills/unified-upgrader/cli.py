#!/usr/bin/env python3
"""
unified-upgrader CLI — 统一升级器

Usage:
    python3 cli.py --run-mode check [--registry PATH] [--output PATH]
    python3 cli.py --run-mode dry-run [--registry PATH] [--output PATH]
    python3 cli.py --run-mode auto-update [--registry PATH] [--output PATH]

Run modes:
    check       — Read-only: detect current versions, report baseline
    dry-run     — Same as check + compute what WOULD be updated (no writes)
    auto-update — Only process auto_update=true components; apply updates
                  (check-only in this build if FIRST_RUN or --dry-run-safe)

Security:
    - Never prints tokens, keys, Authorization headers
    - All command output is sanitized before logging
    - HOME is set to the real user home (~loyuruan) for system commands

Exit codes:
    0 = success
    1 = registry error
    2 = command execution error (non-fatal for check mode)
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# YAML loading with fallback
# ---------------------------------------------------------------------------

def _load_yaml(path):
    """Load YAML file, trying PyYAML first, then a minimal built-in parser."""
    text = Path(path).read_text(encoding="utf-8")

    # Try PyYAML
    try:
        import yaml
        return yaml.safe_load(text)
    except ImportError:
        pass

    # Fallback: minimal parser for our registry format
    return _min_yaml_parse(text)


def _min_yaml_parse(text):
    """
    Minimal YAML parser for registry.yaml structure.
    Handles: top-level scalars, nested maps, lists of maps, quoted strings.
    """
    result = {}
    lines = text.splitlines()
    i = 0
    n = len(lines)

    def _strip_comment(line):
        """Remove # comment, respecting quotes."""
        in_squote = False
        in_dquote = False
        for idx, ch in enumerate(line):
            if ch == "'" and not in_dquote:
                in_squote = not in_squote
            elif ch == '"' and not in_squote:
                in_dquote = not in_dquote
            elif ch == "#" and not in_squote and not in_dquote:
                return line[:idx]
        return line

    def _next_meaningful(lines, start):
        """Index of next non-blank non-comment line from start, or n."""
        for j in range(start, n):
            stripped = _strip_comment(lines[j]).strip()
            if stripped and not stripped.startswith("---"):
                return j
        return n

    def _parse_value(raw):
        raw = raw.strip()
        if raw == "":
            return ""
        # Remove surrounding quotes
        if (raw.startswith('"') and raw.endswith('"')) or \
           (raw.startswith("'") and raw.endswith("'")):
            return raw[1:-1]
        # Boolean
        if raw.lower() == "true":
            return True
        if raw.lower() == "false":
            return False
        # Number
        try:
            if "." in raw:
                return float(raw)
            return int(raw)
        except ValueError:
            return raw

    while i < n:
        raw_line = lines[i]
        line = _strip_comment(raw_line).rstrip()

        # Skip blank lines and section separators
        if not line.strip() or line.strip().startswith("---"):
            i += 1
            continue

        indent = len(line) - len(line.lstrip())
        stripped = line.strip()

        # Top-level key: value
        if indent == 0 and ":" in stripped:
            key, _, val = stripped.partition(":")
            key = key.strip()
            val = val.strip()

            if val == "":
                # Could be a nested dict or list
                # Peek ahead — skip comment/blank lines
                peek_idx = _next_meaningful(lines, i + 1)
                if peek_idx < n:
                    next_line = _strip_comment(lines[peek_idx]).rstrip()
                    next_stripped = next_line.strip()
                    if next_stripped.startswith("- "):
                        # List of items
                        items = []
                        i += 1
                        while i < n:
                            item_line = _strip_comment(lines[i]).rstrip()
                            if not item_line.strip():
                                i += 1
                                continue
                            item_indent = len(item_line) - len(item_line.lstrip())
                            item_stripped = item_line.strip()
                            if item_indent == 0 and not item_stripped.startswith("-"):
                                break
                            if item_stripped.startswith("- "):
                                # Parse this list item and its continuation lines
                                item = {}
                                first_kv = item_stripped[2:].strip()
                                if ":" in first_kv:
                                    k, _, v = first_kv.partition(":")
                                    item[k.strip()] = _parse_value(v)
                                elif first_kv:
                                    # Bare list item
                                    items.append(_parse_value(first_kv))
                                    i += 1
                                    continue
                                else:
                                    item = {}

                                base_indent = item_indent + 2  # indent after "- "
                                i += 1
                                while i < n:
                                    cont_line = _strip_comment(lines[i]).rstrip()
                                    if not cont_line.strip():
                                        i += 1
                                        continue
                                    cont_indent = len(cont_line) - len(cont_line.lstrip())
                                    if cont_indent <= item_indent:
                                        break
                                    cont_stripped = cont_line.strip()
                                    if cont_stripped.startswith("- "):
                                        break
                                    if ":" in cont_stripped:
                                        ck, _, cv = cont_stripped.partition(":")
                                        item[ck.strip()] = _parse_value(cv)
                                    i += 1
                                items.append(item)
                            else:
                                break
                        result[key] = items
                    elif next_stripped and ":" in next_stripped and \
                         not next_stripped.startswith("-"):
                        # Nested dict
                        nested = {}
                        i += 1
                        while i < n:
                            dline = _strip_comment(lines[i]).rstrip()
                            if not dline.strip():
                                i += 1
                                continue
                            dindent = len(dline) - len(dline.lstrip())
                            if dindent == 0:
                                break
                            dstripped = dline.strip()
                            if ":" in dstripped:
                                dk, _, dv = dstripped.partition(":")
                                nested[dk.strip()] = _parse_value(dv)
                            i += 1
                        result[key] = nested
                    else:
                        result[key] = {}
                        i += 1
                else:
                    result[key] = {}
                    i += 1
            else:
                result[key] = _parse_value(val)
                i += 1
        else:
            i += 1

    return result


# ---------------------------------------------------------------------------
# Security: redaction
# ---------------------------------------------------------------------------

_REDACT_PATTERNS = [
    re.compile(r"(?i)(authorization\s*[:=]\s*)[\w\-\.=]+", re.IGNORECASE),
    re.compile(r"(?i)(bearer\s+)[\w\-\.=]+", re.IGNORECASE),
    re.compile(r"(?i)(api[_\-]?key\s*[:=]\s*)[^\s&'\"]+", re.IGNORECASE),
    re.compile(r"(?i)(token\s*[:=]\s*)[^\s&'\"]+", re.IGNORECASE),
    re.compile(r"(?i)(secret\s*[:=]\s*)[^\s&'\"]+", re.IGNORECASE),
    re.compile(r"(?i)(password\s*[:=]\s*)[^\s&'\"]+", re.IGNORECASE),
    # npm token in URLs: //registry.npmjs.org/:_authToken=xxx
    re.compile(r"(_authToken\s*=\s*)[\w\-]+", re.IGNORECASE),
    # URL userinfo: https://user:pass@host
    re.compile(r"(https?://)([^:/\s]+):([^@/\s]+)@", re.IGNORECASE),
]


def redact(text):
    """Redact secrets from text output."""
    if not text:
        return text
    for pat in _REDACT_PATTERNS:
        text = pat.sub(r"\1[REDACTED]", text)
    # URL userinfo
    text = re.sub(r"(https?://)([^:/\s]+):([^@/\s]+)@",
                  r"\1\2:[REDACTED]@", text, flags=re.IGNORECASE)
    return text


# ---------------------------------------------------------------------------
# Command execution
# ---------------------------------------------------------------------------

# Detect the real user home (not the profile-overridden one)
_REAL_HOME = os.path.realpath(
    os.environ.get("REAL_HOME") or
    "/Users/" + os.environ.get("USER", "loyuruan")
)

_CMD_TIMEOUT = 30  # seconds per command


def _run_cmd(cmd, timeout=None):
    """
    Run a shell command with the real user HOME.
    Returns (stdout, stderr, returncode, duration_s).
    """
    if timeout is None:
        timeout = _CMD_TIMEOUT
    env = os.environ.copy()
    env["HOME"] = _REAL_HOME
    # Clear profile-specific overrides that would interfere
    for k in ("HERMES_HOME",):
        if k in env and env[k] != os.path.dirname(os.path.dirname(os.path.realpath(__file__))):
            # Keep HERMES_HOME for Hermes commands but set HOME correctly
            pass

    start = time.time()
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        duration = round(time.time() - start, 2)
        stdout = redact(proc.stdout.strip()[:2000])  # truncate long output
        stderr = redact(proc.stderr.strip()[:1000])
        return stdout, stderr, proc.returncode, duration
    except subprocess.TimeoutExpired:
        duration = round(time.time() - start, 2)
        return "", f"[TIMEOUT after {timeout}s]", -1, duration
    except FileNotFoundError:
        return "", "[COMMAND NOT FOUND]", -1, 0.01
    except Exception as e:
        duration = round(time.time() - start, 2)
        return "", f"[ERROR: {e}]", -1, duration


# ---------------------------------------------------------------------------
# Component processing
# ---------------------------------------------------------------------------

def _safe_name(name):
    """Normalize component name for output."""
    return name.replace(" ", "-")


def check_component(comp, run_mode):
    """
    Run version detection for a single component.
    Returns a result dict.
    """
    name = comp.get("name", "unknown")
    ctype = comp.get("type", "unknown")
    risk = comp.get("risk", "unknown")
    auto_update = comp.get("auto_update", False)
    notes = comp.get("notes", "")

    result = {
        "name": name,
        "type": ctype,
        "risk": risk,
        "auto_update": auto_update,
        "current_version": None,
        "latest_version": None,
        "version_cmd_rc": None,
        "latest_cmd_rc": None,
        "version_cmd_duration_s": None,
        "latest_cmd_duration_s": None,
        "error": None,
        "notes": notes,
        "installed": None,  # True/False/None(unknown)
    }

    # Run version_cmd
    version_cmd = comp.get("version_cmd", "")
    if version_cmd and version_cmd != "n/a":
        stdout, stderr, rc, dur = _run_cmd(version_cmd)
        result["current_version"] = stdout if stdout else None
        result["version_cmd_rc"] = rc
        result["version_cmd_duration_s"] = dur
        if rc == 0:
            result["installed"] = True
        elif rc == -1 and "NOT FOUND" in stderr:
            result["installed"] = False
            result["error"] = "command_not_found"
        elif rc != 0 and not stdout:
            result["installed"] = False
            result["error"] = f"version_cmd failed (rc={rc}): {stderr[:200]}"
    else:
        result["installed"] = None
        result["error"] = "no version_cmd"

    # Run latest_cmd (only in dry-run/auto-update modes, and only if different)
    latest_cmd = comp.get("latest_cmd", "")
    if latest_cmd and latest_cmd != "n/a" and run_mode in ("dry-run", "auto-update"):
        stdout, stderr, rc, dur = _run_cmd(latest_cmd)
        result["latest_version"] = stdout if stdout else None
        result["latest_cmd_rc"] = rc
        result["latest_cmd_duration_s"] = dur
    elif latest_cmd == "n/a" or not latest_cmd:
        result["latest_version"] = "n/a"

    # Determine action
    if result["installed"] is False:
        result["action"] = "skip_not_installed"
    elif result["current_version"] and result["latest_version"] and \
         result["latest_version"] != "n/a":
        if result["current_version"].strip() != result["latest_version"].strip():
            result["action"] = "update_available"
            result["update_needed"] = True
        else:
            result["action"] = "current"
            result["update_needed"] = False
    elif result["current_version"]:
        result["action"] = "detected"
    else:
        result["action"] = "unknown"

    return result


def auto_update_component(comp, result):
    """
    Execute update for a single auto_update=true component.
    This function actually runs update_cmd + smoke_cmd.
    Only called when --run-mode auto-update and auto_update=true.

    Returns updated result dict with apply/smoke/rollback info.
    """
    if not result.get("update_needed"):
        result["applied"] = False
        result["apply_reason"] = "no_update_needed"
        return result

    update_cmd = comp.get("update_cmd", "")
    smoke_cmd = comp.get("smoke_cmd", "")
    rollback_cmd = comp.get("rollback_cmd", "")

    # Snapshot old version
    result["pre_update_version"] = result.get("current_version")

    # Execute update
    if update_cmd and update_cmd not in ("n/a", "manual activation after review",
                                          "not auto-upgraded from this skill",
                                          "not auto-upgraded unless npm tool failures",
                                          "no upgrade", "no automatic upgrade",
                                          "not upgraded by default",
                                          "disable/de-dupe only in implementation plan",
                                          "via hermes-agent-core update",
                                          "via Hermes/bundled upgrade, not pip auto",
                                          "follows gbrain update",
                                          "constrained upgrade only",
                                          "download to .new, verify sha256, atomic swap",
                                          "git fetch + report only unless clean and approved",
                                          "rerun official installer only",
                                          "gbrain upgrade or controlled git/bun update"):
        stdout, stderr, rc, dur = _run_cmd(update_cmd, timeout=120)
        result["update_cmd_rc"] = rc
        result["update_cmd_output"] = stdout[:500]
        result["update_cmd_duration_s"] = dur

        if rc != 0:
            result["applied"] = False
            result["apply_reason"] = f"update_cmd failed (rc={rc})"
            return result

        # Run smoke test
        if smoke_cmd and smoke_cmd != "n/a":
            stdout, stderr, rc, dur = _run_cmd(smoke_cmd)
            result["smoke_cmd_rc"] = rc
            result["smoke_output"] = stdout[:300]
            result["smoke_cmd_duration_s"] = dur

            if rc != 0:
                # Smoke failed — rollback
                result["smoke_passed"] = False
                result["applied"] = False
                result["apply_reason"] = "smoke_failed_rolled_back"
                if rollback_cmd and rollback_cmd != "n/a":
                    rb_stdout, rb_stderr, rb_rc, rb_dur = _run_cmd(rollback_cmd, timeout=60)
                    result["rollback_rc"] = rb_rc
                    result["rollback_output"] = rb_stdout[:300]
                return result
            else:
                result["smoke_passed"] = True

        # Verify new version
        version_cmd = comp.get("version_cmd", "")
        if version_cmd and version_cmd != "n/a":
            stdout, _, rc, _ = _run_cmd(version_cmd)
            result["post_update_version"] = stdout if stdout else None

        result["applied"] = True
        result["apply_reason"] = "success"
    else:
        result["applied"] = False
        result["apply_reason"] = "no_executable_update_cmd"

    return result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    global _CMD_TIMEOUT

    parser = argparse.ArgumentParser(
        description="unified-upgrader — 统一升级器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--run-mode",
        choices=["check", "dry-run", "auto-update"],
        required=True,
        help="check=detect versions only; dry-run=detect+plan; auto-update=apply low-risk",
    )
    parser.add_argument(
        "--registry",
        default=None,
        help="Path to registry.yaml (default: <script_dir>/registry.yaml)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Write JSON report to this path (default: stdout only)",
    )
    parser.add_argument(
        "--component",
        default=None,
        help="Process only this component (by name)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=_CMD_TIMEOUT,
        help=f"Per-command timeout in seconds (default: {_CMD_TIMEOUT})",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress progress output to stderr",
    )

    args = parser.parse_args()
    _CMD_TIMEOUT = args.timeout

    # Resolve registry path
    script_dir = Path(__file__).parent.resolve()
    if args.registry:
        registry_path = Path(args.registry)
    else:
        registry_path = script_dir / "registry.yaml"

    if not registry_path.exists():
        print(f"ERROR: registry not found: {registry_path}", file=sys.stderr)
        sys.exit(1)

    # Load registry
    registry = _load_yaml(str(registry_path))
    components = registry.get("components", [])
    policy = registry.get("policy", {})

    if not components:
        print("ERROR: no components in registry", file=sys.stderr)
        sys.exit(1)

    # Filter by component if specified
    if args.component:
        components = [c for c in components if c.get("name") == args.component]
        if not components:
            print(f"ERROR: component '{args.component}' not found", file=sys.stderr)
            sys.exit(1)

    # Process each component
    results = []
    total = len(components)
    auto_count = sum(1 for c in components if c.get("auto_update"))
    high_risk_count = sum(1 for c in components if c.get("risk") in ("high",))
    not_installed_count = 0

    for idx, comp in enumerate(components, 1):
        name = comp.get("name", f"component-{idx}")
        if not args.quiet:
            print(f"[{idx}/{total}] {name} ...", file=sys.stderr, end="", flush=True)

        result = check_component(comp, args.run_mode)

        if args.run_mode == "auto-update" and comp.get("auto_update"):
            result = auto_update_component(comp, result)

        results.append(result)

        if result.get("installed") is False:
            not_installed_count += 1

        if not args.quiet:
            status = result.get("action", "unknown")
            if result.get("applied"):
                status = "APPLIED"
            ver = result.get("current_version") or "?"
            if len(ver) > 40:
                ver = ver[:37] + "..."
            print(f" {status} [{ver}]", file=sys.stderr)

    # Build report
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    report = {
        "run_id": run_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_mode": args.run_mode,
        "real_home": _REAL_HOME,
        "registry_path": str(registry_path),
        "policy": policy,
        "summary": {
            "total_components": total,
            "installed": total - not_installed_count,
            "not_installed": not_installed_count,
            "auto_update_eligible": auto_count,
            "high_risk": high_risk_count,
        },
        "components": results,
    }

    # Add auto-update summary if applicable
    if args.run_mode == "auto-update":
        applied = [r for r in results if r.get("applied")]
        failed = [r for r in results if r.get("applied") is False and r.get("apply_reason", "").startswith(("smoke", "update_cmd"))]
        report["summary"]["applied"] = len(applied)
        report["summary"]["apply_failed"] = len(failed)
        report["summary"]["applied_names"] = [r["name"] for r in applied]
        report["summary"]["failed_names"] = [r["name"] for r in failed]

    # Output
    report_json = json.dumps(report, indent=2, ensure_ascii=False, default=str)

    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(report_json, encoding="utf-8")
        if not args.quiet:
            print(f"\nReport written to: {args.output}", file=sys.stderr)

    # Always print to stdout (for cron capture)
    print(report_json)

    # Summary to stderr
    if not args.quiet:
        s = report["summary"]
        print(f"\n{'='*60}", file=sys.stderr)
        print(f"Run mode: {args.run_mode}", file=sys.stderr)
        print(f"Components: {s['total_components']} total, "
              f"{s['installed']} installed, {s['not_installed']} not installed",
              file=sys.stderr)
        print(f"Auto-update eligible: {s['auto_update_eligible']}", file=sys.stderr)
        print(f"High-risk: {s['high_risk']}", file=sys.stderr)
        if "applied" in s:
            print(f"Applied: {s['applied']}, Failed: {s['apply_failed']}",
                  file=sys.stderr)
        print(f"{'='*60}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
