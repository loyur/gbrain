#!/usr/bin/env python3
"""unified-upgrader cli.py — single entry point for check/apply/rollback/report.

Production mode (B): 全自动 apply + 安全网。
- auto_update=true 组件：snapshot → update → smoke → (rollback on failure)
- 高风险组件（凭证/brew/venv）：首次强制 dry-run，后续仍只检测
- 失败/ smoke 不通/ rollback 失败 → 立即中止 + 飞书报警

Usage:
    python3 -m skills.unified_upgrader.cli list [--registry path]
    python3 -m skills.unified_upgrader.cli run --all [--dry-run] [--registry path]
    python3 -m skills.unified_upgrader.cli run --component <id> [--dry-run] [--registry path]
    python3 -m skills.unified_upgrader.cli rollback --run-id <id> [--component <id>] [--all-failed]
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

# ── paths ──────────────────────────────────────────────────────────────────────
SKILL_DIR = Path(__file__).resolve().parent
WORKSPACE = Path(os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes")))
DEFAULT_REGISTRY = SKILL_DIR / "registry.yaml"
LOG_DIR = WORKSPACE / "logs" / "unified-upgrader"
REPORT_DIR = WORKSPACE / "reports" / "unified-upgrader"
STATE_DIR = WORKSPACE / "state" / "unified-upgrader"
SNAPSHOT_DIR = STATE_DIR / "snapshots"
SKILL_INDEX_JSON = WORKSPACE / "reports" / "skill-index" / "latest.json"

# ── redaction ──────────────────────────────────────────────────────────────────
REDACT_PATTERNS = [
    (re.compile(r'(Bearer\s+)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(Authorization[:\s]+)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(token[=:]\s*)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(api[_-]?key[=:]\s*)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'((?:password|passwd|secret)[=:]\s*)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(--token[=]\s*)\S+', re.IGNORECASE), r'\1[REDACTED]'),
    (re.compile(r'(hf[_-]?token[=:]\s*)\S+', re.IGNORECASE), r'\1[REDACTED]'),
]


def redact(text: str) -> str:
    """Remove sensitive patterns from command output."""
    result = text
    for pattern, repl in REDACT_PATTERNS:
        result = pattern.sub(repl, result)
    return result


def run_cmd(cmd: str, timeout: int = 60) -> tuple[str, str, int]:
    """Run a shell command, return (stdout, stderr, returncode). Output redacted."""
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout
        )
        return redact(result.stdout.strip()), redact(result.stderr.strip()), result.returncode
    except subprocess.TimeoutExpired:
        return "", "timeout", -1
    except Exception as e:
        return "", redact(str(e)), -2


def detect_version(version_cmd: str, timeout: int = 30) -> str:
    """Extract current version from a command."""
    if not version_cmd or version_cmd.startswith("not ") or version_cmd.startswith("n/a"):
        return "n/a"
    out, _, rc = run_cmd(version_cmd, timeout=timeout)
    if out and out not in ("timeout", "error:", ""):
        return out[:200]  # cap length
    return "unknown"


def detect_latest(latest_cmd: str, timeout: int = 30) -> str:
    """Extract latest version from a command."""
    if not latest_cmd or latest_cmd in ("n/a", ""):
        return "n/a"
    if latest_cmd.startswith("not ") or latest_cmd.startswith("via "):
        return "n/a"
    out, _, rc = run_cmd(latest_cmd, timeout=timeout)
    if out and out not in ("timeout", "error:", ""):
        return out[:200]
    return "unknown"


def needs_update(current: str, latest: str, comp: dict) -> bool:
    """Check if component needs update (current != latest, both known)."""
    if current in ("unknown", "n/a", "") or latest in ("unknown", "n/a", ""):
        return False
    # For brew: outdated output means needs update
    if latest and "outdated" not in latest:
        return current != latest
    return True


# ── skill-index usage-aware helpers ────────────────────────────────────────────
def load_skill_index(max_age_days: int = 8) -> dict[str, dict]:
    """Load skill-index latest.json if it exists and is fresh.

    Returns a dict mapping skill name → {classification, use_count, ...}.
    Returns empty dict if file missing, stale, or unparseable (silent fallback).
    """
    if not SKILL_INDEX_JSON.exists():
        return {}
    try:
        import time as _time
        mtime = SKILL_INDEX_JSON.stat().st_mtime
        age_days = (_time.time() - mtime) / 86400
        if age_days > max_age_days:
            return {}
        data = json.loads(SKILL_INDEX_JSON.read_text(encoding="utf-8"))
        skills = data.get("skills", [])
        return {s["name"]: s for s in skills if isinstance(s, dict) and "name" in s}
    except Exception:
        return {}


# Priority ordering for usage classes (lower number = higher priority)
_USAGE_PRIORITY = {
    "core": 0,
    "occasional": 1,
    "standby": 2,
    "unused": 3,
}


def resolve_usage_class(
    component_name: str, skill_index: dict[str, dict]
) -> tuple[str | None, int]:
    """Resolve a component's usage class from skill-index data.

    Returns (classification, priority_number) or (None, 999) if no match.
    Matching strategy:
      1. Exact name match (component name == skill name)
      2. Fuzzy: skill name contains component name or vice versa
    """
    # Exact match
    if component_name in skill_index:
        cls = skill_index[component_name].get("classification", "")
        return (cls, _USAGE_PRIORITY.get(cls, 999))

    # Fuzzy match (substring containment, prefer shorter skill name)
    candidates = []
    for sname, sdata in skill_index.items():
        if component_name in sname or sname in component_name:
            candidates.append((sname, sdata))
    if candidates:
        # Prefer exact-like matches (shortest name that contains the component name)
        candidates.sort(key=lambda x: len(x[0]))
        best = candidates[0][1]
        cls = best.get("classification", "")
        return (cls, _USAGE_PRIORITY.get(cls, 999))

    return (None, 999)


# ── snapshot ───────────────────────────────────────────────────────────────────
def create_snapshot(run_id: str, comp: dict, current_version: str) -> dict:
    """Create snapshot before update."""
    name = comp["name"]
    snap = {
        "run_id": run_id,
        "component": name,
        "type": comp.get("type", "unknown"),
        "timestamp": datetime.datetime.now(
            datetime.timezone(datetime.timedelta(hours=8))
        ).isoformat(),
        "old_version": current_version,
        "update_cmd": comp.get("update_cmd", ""),
        "rollback_cmd": comp.get("rollback_cmd", ""),
        "smoke_cmd": comp.get("smoke_cmd", ""),
    }
    # Type-specific snapshot
    typ = comp.get("type", "")
    if typ == "npm":
        # Extract package name from version_cmd
        pkg = ""
        vc = comp.get("version_cmd", "")
        m = re.search(r'npm ls -g --depth=0 (\S+)', vc)
        if m:
            pkg = m.group(1)
            out, _, _ = run_cmd(f"npm ls -g --depth=0 {pkg} 2>/dev/null")
            snap["npm_version_before"] = out.strip()[:200]
    elif typ == "git":
        vc = comp.get("version_cmd", "")
        m = re.search(r'git -C (\S+)', vc)
        if m:
            repo = m.group(1)
            out, _, _ = run_cmd(f"git -C {repo} rev-parse HEAD 2>/dev/null")
            snap["git_commit_before"] = out.strip()[:100]
            out2, _, _ = run_cmd(f"git -C {repo} status --short 2>/dev/null")
            snap["git_status_before"] = out2.strip()[:200]
    elif typ == "brew":
        out, _, _ = run_cmd(f"brew list --versions {name} 2>/dev/null")
        snap["brew_version_before"] = out.strip()[:200]
    elif typ == "pip":
        out, _, _ = run_cmd("pip freeze 2>/dev/null | head -20")
        snap["pip_freeze_before"] = out.strip()[:500]

    snap_path = SNAPSHOT_DIR / run_id / f"{name}.json"
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    snap_path.write_text(json.dumps(snap, indent=2), encoding="utf-8")
    return snap


# ── smoke test ────────────────────────────────────────────────────────────────
def run_smoke(comp: dict) -> tuple[bool, str]:
    """Run smoke test for a component. Returns (passed, detail)."""
    smoke_cmd = comp.get("smoke_cmd", "")
    if not smoke_cmd or smoke_cmd in ("n/a", ""):
        return True, "no smoke test defined"
    
    out, err, rc = run_cmd(smoke_cmd, timeout=30)
    if rc == 0:
        return True, out[:200] if out else "ok"
    return False, f"rc={rc}, out={out[:100]}, err={err[:100]}"


# ── rollback ──────────────────────────────────────────────────────────────────
def run_rollback(snap: dict) -> tuple[bool, str]:
    """Rollback a component using its snapshot."""
    comp_name = snap["component"]
    old_ver = snap.get("old_version", "")
    rollback_cmd = snap.get("rollback_cmd", "")
    
    if not rollback_cmd:
        return False, "no rollback_cmd defined"
    
    # Resolve <old> placeholder
    rc_cmd = rollback_cmd.replace("<old>", old_ver)
    # Also handle <old_commit> for git
    git_commit = snap.get("git_commit_before", "")
    if git_commit:
        rc_cmd = rc_cmd.replace("<old_commit>", git_commit)
    
    if "<old" in rc_cmd or "<old_commit>" in rc_cmd:
        return False, f"rollback_cmd has unresolved placeholders: {rc_cmd}"
    
    out, err, rc = run_cmd(rc_cmd, timeout=120)
    if rc == 0:
        return True, f"rolled back {comp_name}"
    return False, f"rollback failed rc={rc}: {err[:200]}"


# ── update component ──────────────────────────────────────────────────────────
def update_component(
    comp: dict, run_id: str, dry_run: bool,
    usage_class: str | None = None, usage_priority: int = 999,
) -> dict:
    """Update a single component. Returns result dict."""
    name = comp["name"]
    typ = comp.get("type", "unknown")
    risk = comp.get("risk", "unknown")
    auto = comp.get("auto_update", False)

    result = {
        "name": name,
        "type": typ,
        "risk_level": risk,
        "auto_update": auto,
        "action": "skipped",
        "status": "ok",
        "detail": "",
        "usage_class": usage_class,
        "usage_priority": usage_priority,
    }

    # ── Check if component is auto-update eligible ──
    if not auto:
        result["action"] = "check-only"
        result["detail"] = "auto_update=false, check only"
        return result

    # ── Usage-aware override: standby/unused → dry-run ──
    if usage_class in ("standby", "unused"):
        # Detect versions even in usage-aware dry-run for reporting
        current = detect_version(comp.get("version_cmd", ""))
        latest = detect_latest(comp.get("latest_cmd", ""))
        result["current_version"] = current
        result["latest_version"] = latest
        needs = needs_update(current, latest, comp) if current not in ("unknown", "n/a", "") and latest not in ("unknown", "n/a", "") else False
        result["action"] = "dry-run"
        result["status"] = "usage-aware-held"
        result["detail"] = f"{usage_class}: usage-aware — update held (priority {usage_priority})"
        return result
    
    # ── High-risk types: detect-only, never auto-update ──
    if typ in ("brew", "pip", "venv", "credential", "launchd"):
        first_run_flag = STATE_DIR / f".first_run_{name}"
        is_first_run = not first_run_flag.exists()
        if is_first_run:
            result["action"] = "dry-run-first"
            result["detail"] = "high-risk first run: dry-run only"
        else:
            result["action"] = "detect-only"
            result["detail"] = "high-risk type: detect-only, no auto-update"
        # Write flag only on actual runs (not dry-run)
        if not dry_run and is_first_run:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            first_run_flag.write_text("first_run_done")
        return result
    
    # ── Global dry-run mode ──
    if dry_run:
        result["action"] = "dry-run"
        result["detail"] = "dry-run mode, no update applied"
        return result
    
    # ── Health-only types ──
    if typ in ("credential", "mcp-saas"):
        result["action"] = "health-check"
        result["detail"] = "credential/saas type, health check only"
        # Still run smoke for health
        passed, smoke_detail = run_smoke(comp)
        result["status"] = "ok" if passed else "smoke_failed"
        result["detail"] = smoke_detail
        return result
    
    # ── Bundled types follow core ──
    if typ == "bundled":
        result["action"] = "bundled-follows-core"
        result["detail"] = "version tied to Hermes core"
        return result
    
    # ── Detect versions ──
    current = detect_version(comp.get("version_cmd", ""))
    latest = detect_latest(comp.get("latest_cmd", ""))
    result["current_version"] = current
    result["latest_version"] = latest
    
    if not needs_update(current, latest, comp):
        result["action"] = "up-to-date"
        result["detail"] = "already latest version"
        return result
    
    # ── Apply update with safety net ──
    result["action"] = "update"
    
    # Step 1: Snapshot
    snap = create_snapshot(run_id, comp, current)
    
    # Step 2: Update
    update_cmd = comp.get("update_cmd", "")
    if not update_cmd or update_cmd.startswith("not ") or update_cmd.startswith("manual"):
        result["status"] = "skipped_no_cmd"
        result["detail"] = f"no valid update_cmd: {update_cmd[:50]}"
        return result
    
    out, err, rc = run_cmd(update_cmd, timeout=300)
    if rc != 0:
        result["status"] = "update_failed"
        result["detail"] = f"rc={rc}, err={err[:200]}"
        # Try rollback
        rb_ok, rb_detail = run_rollback(snap)
        result["rollback"] = rb_detail
        if not rb_ok:
            result["rollback_status"] = "rollback_failed"
        else:
            result["rollback_status"] = "rolled_back"
        return result
    
    # Step 3: Smoke test
    passed, smoke_detail = run_smoke(comp)
    if not passed:
        result["status"] = "smoke_failed"
        result["detail"] = smoke_detail
        # Auto rollback on smoke failure
        rb_ok, rb_detail = run_rollback(snap)
        result["rollback"] = rb_detail
        if not rb_ok:
            result["rollback_status"] = "rollback_failed"
        else:
            result["rollback_status"] = "rolled_back"
        return result
    
    # Success
    result["status"] = "updated"
    result["detail"] = smoke_detail
    result["snapshot"] = str(SNAPSHOT_DIR / run_id / f"{name}.json")
    return result


# ── commands ──────────────────────────────────────────────────────────────────
def cmd_list(registry_path: Path) -> int:
    """List all components and their current status."""
    with open(registry_path) as f:
        registry = yaml.safe_load(f)
    
    components = registry.get("components", [])
    
    print(f"{'#':<4} {'Name':<35} {'Type':<12} {'Risk':<8} {'Auto':<6} {'Current':<30} {'Latest':<30}")
    print("-" * 125)
    
    for i, comp in enumerate(components, 1):
        name = comp.get("name", "unknown")
        typ = comp.get("type", "unknown")
        risk = comp.get("risk", "unknown")
        auto = "yes" if comp.get("auto_update", False) else "no"
        current = detect_version(comp.get("version_cmd", ""))
        latest = detect_latest(comp.get("latest_cmd", ""))
        
        print(f"{i:<4} {name:<35} {typ:<12} {risk:<8} {auto:<6} "
              f"{current[:29]:<30} {latest[:29]:<30}")
    
    print(f"\nTotal: {len(components)} components")
    auto_count = sum(1 for c in components if c.get("auto_update", False))
    print(f"Auto-update eligible: {auto_count}")
    high_risk = sum(1 for c in components if c.get("risk") == "high")
    print(f"High-risk: {high_risk}")
    
    return 0


def cmd_run(registry_path: Path, component: str | None, all_components: bool, dry_run: bool) -> int:
    """Run check/update for specified component(s)."""
    with open(registry_path) as f:
        registry = yaml.safe_load(f)

    components = registry.get("components", [])
    tz_cst = datetime.timezone(datetime.timedelta(hours=8))
    now = datetime.datetime.now(tz_cst)
    run_id = now.strftime("%Y%m%d_%H%M%S")
    date_str = now.strftime("%Y-%m-%d")

    # ── Load skill-index for usage-aware priority ──
    skill_index = load_skill_index()
    usage_aware_active = bool(skill_index)

    # Filter components
    if component:
        components = [c for c in components if c.get("name") == component]
        if not components:
            print(f"ERROR: component '{component}' not found in registry", file=sys.stderr)
            return 1

    # ── Resolve usage class for each component ──
    comp_usage = {}  # component_name → (usage_class, usage_priority)
    for comp in components:
        name = comp.get("name", "unknown")
        cls, prio = resolve_usage_class(name, skill_index)
        comp_usage[name] = (cls, prio)

    # ── Sort auto_update components by usage priority ──
    # Core=0 first, Occasional=1, Standby=2, Unused=3 last, no match=999 at end
    def _sort_key(comp):
        name = comp.get("name", "unknown")
        _, prio = comp_usage.get(name, (None, 999))
        return prio

    components_sorted = sorted(components, key=_sort_key)

    results = []
    summary = {
        "total": len(components),
        "up_to_date": 0,
        "updated": 0,
        "skipped": 0,
        "check_only": 0,
        "dry_run_first": 0,
        "health_check": 0,
        "usage_aware_held": 0,
        "failed": 0,
        "rolled_back": 0,
        "rollback_failed": 0,
    }

    print(f"\n=== Unified Upgrader Run ===")
    print(f"Run ID: {run_id}")
    print(f"Time: {now.isoformat()}")
    print(f"Mode: {'dry-run' if dry_run else 'auto-apply'}")
    print(f"Components: {len(components)}")
    if usage_aware_active:
        print(f"Usage-aware: active (skill-index loaded, {len(skill_index)} skills)")
    else:
        print(f"Usage-aware: inactive (no fresh skill-index data)")
    print()

    for comp in components_sorted:
        name = comp.get("name", "unknown")
        usage_class, usage_priority = comp_usage.get(name, (None, 999))
        usage_label = f" [{usage_class}:p{usage_priority}]" if usage_class else ""
        print(f"[{name}]{usage_label} ...")

        result = update_component(
            comp, run_id, dry_run,
            usage_class=usage_class, usage_priority=usage_priority,
        )
        results.append(result)

        # Update summary
        action = result.get("action", "")
        status = result.get("status", "")

        if action in ("up-to-date",):
            summary["up_to_date"] += 1
        elif action == "update" and status == "updated":
            summary["updated"] += 1
        elif action in ("skipped", "check-only", "bundled-follows-core"):
            summary["check_only"] += 1
        elif action == "dry-run-first":
            summary["dry_run_first"] += 1
        elif action == "health-check":
            summary["health_check"] += 1
        elif status == "usage-aware-held":
            summary["usage_aware_held"] += 1
        elif status in ("update_failed", "smoke_failed"):
            summary["failed"] += 1
            if result.get("rollback_status") == "rolled_back":
                summary["rolled_back"] += 1
            elif result.get("rollback_status") == "rollback_failed":
                summary["rollback_failed"] += 1

        print(f"  → {action} ({status}): {result.get('detail', '')[:100]}")

        # Immediate abort on failure in auto-apply mode
        if not dry_run and status in ("update_failed", "smoke_failed", "rollback_failed"):
            print(f"  ABORT: {name} failed — stopping further updates", file=sys.stderr)
            break
    
    # ── Check for abort conditions ──
    has_abort = summary["rollback_failed"] > 0 or summary["failed"] > 0
    abort_msg = ""
    if summary["rollback_failed"] > 0:
        abort_msg = f"ABORT: {summary['rollback_failed']} rollback(s) failed — needs manual intervention"
    elif summary["failed"] > 0:
        abort_msg = f"WARN: {summary['failed']} update(s) failed"
    
    # Save report
    data = {
        "run_id": run_id,
        "timestamp": now.isoformat(),
        "date": date_str,
        "mode": "dry-run" if dry_run else "auto-apply",
        "summary": summary,
        "results": results,
    }
    
    report_path, log_path = save_report(data)
    
    # Print summary
    print(f"\n=== Summary ===")
    print(f"Total: {summary['total']}")
    print(f"Updated: {summary['updated']}")
    print(f"Up-to-date: {summary['up_to_date']}")
    print(f"Check-only: {summary['check_only']}")
    print(f"Dry-run (first run): {summary['dry_run_first']}")
    print(f"Health-check: {summary['health_check']}")
    print(f"Usage-aware held: {summary.get('usage_aware_held', 0)}")
    print(f"Failed: {summary['failed']}")
    print(f"Rolled back: {summary['rolled_back']}")
    print(f"Rollback failed: {summary['rollback_failed']}")
    if abort_msg:
        print(f"\n{abort_msg}")
    print(f"\nReport: {report_path}")
    print(f"Log: {log_path}")
    
    # Return non-zero on abort
    if has_abort:
        return 2
    return 0


def cmd_rollback(run_id: str, component: str | None, all_failed: bool) -> int:
    """Rollback components from a previous run."""
    snap_dir = SNAPSHOT_DIR / run_id
    
    if not snap_dir.exists():
        print(f"ERROR: snapshot directory not found: {snap_dir}", file=sys.stderr)
        return 1
    
    # Find snapshots to rollback
    snap_files = sorted(snap_dir.glob("*.json"))
    if not snap_files:
        print(f"No snapshots found in {snap_dir}", file=sys.stderr)
        return 1
    
    if component:
        target = snap_dir / f"{component}.json"
        if not target.exists():
            print(f"ERROR: snapshot for '{component}' not found in run {run_id}", file=sys.stderr)
            return 1
        snap_files = [target]
    
    if all_failed:
        # Read the last-run state file to determine which components failed
        _report_path = STATE_DIR / "last-run.json"
        try:
            _report = json.loads(_report_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            _report = {}
        _report_run_id = _report.get("run_id", "")
        if _report_run_id == run_id:
            _failed_names = {
                r["name"] for r in _report.get("results", [])
                if r.get("status") in ("update_failed", "smoke_failed", "rollback_failed")
            }
            if _failed_names:
                snap_files = [sf for sf in snap_files if sf.stem in _failed_names]
            else:
                snap_files = []
                print("No failed components found in run report", file=sys.stderr)
        else:
            print(f"WARNING: last-run report is for '{_report_run_id}', not '{run_id}'", file=sys.stderr)
            print("Rolling back all snapshots in run as conservative fallback", file=sys.stderr)
    
    for sf in snap_files:
        snap = json.loads(sf.read_text(encoding="utf-8"))
        name = snap["component"]
        print(f"[{name}] rolling back from run {run_id}...")
        ok, detail = run_rollback(snap)
        status = "OK" if ok else "FAILED"
        print(f"  → {status}: {detail}")
    
    return 0


def render_report(data: dict) -> str:
    """Render report as markdown."""
    mode = data.get("mode", "dry-run")
    lines = []
    lines.append(f"# Unified Upgrader Report — {data['date']}")
    lines.append(f"")
    lines.append(f"**Run ID**: {data['run_id']}")
    lines.append(f"**Timestamp**: {data['timestamp']}")
    lines.append(f"**Mode**: {mode}")
    lines.append(f"")
    
    s = data["summary"]
    lines.append("## Summary")
    lines.append(f"")
    lines.append(f"| Metric | Count |")
    lines.append(f"|---|---|")
    lines.append(f"| Total components | {s['total']} |")
    lines.append(f"| Updated | {s['updated']} |")
    lines.append(f"| Up-to-date | {s.get('up_to_date', 0)} |")
    lines.append(f"| Check-only | {s.get('check_only', 0)} |")
    lines.append(f"| Dry-run (first run) | {s.get('dry_run_first', 0)} |")
    lines.append(f"| Health-check | {s.get('health_check', 0)} |")
    lines.append(f"| Failed | {s.get('failed', 0)} |")
    lines.append(f"| Rolled back | {s.get('rolled_back', 0)} |")
    lines.append(f"| Rollback failed | {s.get('rollback_failed', 0)} |")
    lines.append(f"| Usage-aware held | {s.get('usage_aware_held', 0)} |")
    lines.append(f"")
    
    lines.append("## Component Details")
    lines.append(f"")
    lines.append("| # | Name | Type | Risk | Auto | Usage Class | Priority | Action | Status | Detail |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    
    for i, r in enumerate(data["results"], 1):
        auto_str = "yes" if r.get("auto_update") else "no"
        cur = r.get("current_version", "-")[:30]
        lat = r.get("latest_version", "-")[:30]
        action = r.get("action", "-")
        status = r.get("status", "-")
        detail = r.get("detail", "")[:80]
        uc = r.get("usage_class", "-")
        up = r.get("usage_priority", "-")
        lines.append(
            f"| {i} | {r['name']} | {r['type']} | {r['risk_level']} "
            f"| {auto_str} | {uc} | {up} | {action} | {status} | {detail} |"
        )
    
    # Usage-aware held section
    lines.append(f"")
    lines.append("## Usage-Aware Held Components")
    lines.append(f"")
    usage_held = [r for r in data["results"] if r.get("status") == "usage-aware-held"]
    if usage_held:
        for r in usage_held:
            lines.append(
                f"- **{r['name']}** ({r.get('usage_class', '?')}): "
                f"priority={r.get('usage_priority', '?')}, "
                f"current={r.get('current_version', '-')}, latest={r.get('latest_version', '-')}"
            )
    else:
        lines.append("(none — all auto_update components proceed normally)")

    # High-risk section
    lines.append(f"")
    lines.append("## High-Risk Components (auto_update: false)")
    lines.append(f"")
    high_risk = [r for r in data["results"] if r.get("risk_level") == "high"]
    if high_risk:
        for r in high_risk:
            lines.append(f"- **{r['name']}** ({r['type']}): "
                        f"action={r.get('action', '-')}, status={r.get('status', '-')}")
    else:
        lines.append("(none)")
    
    # Rollback manifest
    lines.append(f"")
    lines.append("## Rollback Manifest")
    lines.append(f"")
    updated = [r for r in data["results"] if r.get("action") == "update" and r.get("status") == "updated"]
    if updated:
        lines.append(f"Run ID: `{data['run_id']}`")
        for r in updated:
            snap_path = SNAPSHOT_DIR / data['run_id'] / f"{r['name']}.json"
            snap_exists = snap_path.exists()
            lines.append(f"- `{r['name']}`: snapshot={'✓' if snap_exists else '✗'}")
    else:
        lines.append("(no components updated in this run)")
    
    lines.append(f"")
    lines.append("---")
    lines.append(f"*Generated by unified-upgrader {mode}.*")
    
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
        "mode": data.get("mode", "dry-run"),
        "summary": data["summary"],
        "results": data.get("results", []),
        "report": str(report_path),
    }
    state_path.write_text(json.dumps(state_data, indent=2), encoding="utf-8")
    
    return report_path, log_path


def main():
    parser = argparse.ArgumentParser(
        description="Unified Upgrader CLI — check, update, rollback"
    )
    # Backward-compat aliases for legacy --run-mode interface
    parser.add_argument(
        "--run-mode", dest="run_mode", default=None, metavar="MODE",
        help="[deprecated] alias for the 'dry-run' subcommand",
    )
    parser.add_argument(
        "--output", dest="output", default=None,
        help="[deprecated] ignored; reports auto-save to REPORT_DIR",
    )
    parser.add_argument(
        "--component", dest="component", default=None,
        help="[deprecated] ignored in current version",
    )
    subparsers = parser.add_subparsers(dest="command")
    
    # list
    list_parser = subparsers.add_parser("list", help="List all components")
    list_parser.add_argument(
        "--registry", type=str, default=str(DEFAULT_REGISTRY),
        help="Path to registry.yaml"
    )
    
    # run
    run_parser = subparsers.add_parser("run", help="Run check/update")
    run_parser.add_argument("--all", action="store_true", help="Run all components")
    run_parser.add_argument("--component", type=str, default=None, help="Run specific component")
    run_parser.add_argument("--dry-run", action="store_true", help="Dry-run mode (no updates)")
    run_parser.add_argument(
        "--registry", type=str, default=str(DEFAULT_REGISTRY),
        help="Path to registry.yaml"
    )
    
    # rollback
    rollback_parser = subparsers.add_parser("rollback", help="Rollback components")
    rollback_parser.add_argument("--run-id", type=str, required=True, help="Run ID to rollback")
    rollback_parser.add_argument("--component", type=str, default=None, help="Specific component")
    rollback_parser.add_argument("--all-failed", action="store_true", help="Rollback all failed")
    
    # dry-run (backward compat alias)
    dryrun_parser = subparsers.add_parser("dry-run", help="Alias: run --all --dry-run")
    dryrun_parser.add_argument(
        "--registry", type=str, default=str(DEFAULT_REGISTRY),
        help="Path to registry.yaml"
    )
    
    args, _unknown = parser.parse_known_args()
    
    # Legacy --run-mode alias → route to dry-run with deprecation warning
    if args.run_mode is not None:
        print(
            "WARNING: --run-mode is deprecated; "
            "use the 'dry-run' subcommand instead.",
            file=sys.stderr,
        )
        args.command = "dry-run"
        if not hasattr(args, "registry") or args.registry is None:
            args.registry = str(DEFAULT_REGISTRY)
    
    if args.command == "list":
        registry_path = Path(args.registry)
        if not registry_path.exists():
            print(f"ERROR: registry not found at {registry_path}", file=sys.stderr)
            sys.exit(1)
        rc = cmd_list(registry_path)
        sys.exit(rc)
    
    elif args.command == "run":
        if not args.all and not args.component:
            # Default to --all when neither specified
            args.all = True
        registry_path = Path(args.registry)
        if not registry_path.exists():
            print(f"ERROR: registry not found at {registry_path}", file=sys.stderr)
            sys.exit(1)
        rc = cmd_run(registry_path, args.component, args.all, args.dry_run)
        sys.exit(rc)
    
    elif args.command == "rollback":
        rc = cmd_rollback(args.run_id, args.component, args.all_failed)
        sys.exit(rc)
    
    elif args.command == "dry-run":
        registry_path = Path(args.registry)
        if not registry_path.exists():
            print(f"ERROR: registry not found at {registry_path}", file=sys.stderr)
            sys.exit(1)
        rc = cmd_run(registry_path, None, True, True)
        sys.exit(rc)
    
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
