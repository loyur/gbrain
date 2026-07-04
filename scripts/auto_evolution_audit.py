#!/usr/bin/env python3
"""
auto_evolution_audit.py — Weekly self-audit for auto-evolution skill health.

Audit items:
  1. Reference file existence — all paths in SKILL.md §References
  2. Pitfall directory integrity — all files listed in pitfalls/index.md
  3. Dispatcher consistency — key fields vs SKILL.md description
  4. Candidate pool status — non-empty, empty days, last replenish

Output: Markdown audit report to stdout (cron delivery).
"""

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

# --- Paths ---
HERMES_HOME = Path.home() / ".hermes"
SKILL_DIR = HERMES_HOME / "skills" / "local-imports" / "auto-evolution"
SKILL_MD = SKILL_DIR / "SKILL.md"
PITFALLS_DIR = SKILL_DIR / "pitfalls"
PITFALLS_INDEX = PITFALLS_DIR / "index.md"
DISPATCHER = HERMES_HOME / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
CANDIDATES_DIR = HERMES_HOME / "candidates"
CANDIDATES_FILE = CANDIDATES_DIR / "candidates.json"
CANDIDATES_INDEX = CANDIDATES_DIR / "index.md"

TODAY = date.today().isoformat()


def log(msg: str) -> None:
    print(f"[audit] {msg}", file=sys.stderr)


# ─── Audit 1: Reference file existence ───────────────────────────────


def audit_references() -> dict:
    """Check all reference paths listed in SKILL.md §References exist on disk."""
    if not SKILL_MD.exists():
        return {"status": "error", "message": "SKILL.md not found", "referenced": 0, "existing": 0, "missing": []}

    content = SKILL_MD.read_text()

    # Find §References section and parse markdown links
    refs_section = ""
    in_refs = False
    for line in content.splitlines():
        if line.strip().startswith("## References"):
            in_refs = True
            continue
        if in_refs:
            if line.strip().startswith("## "):
                break
            refs_section += line + "\n"

    # Find all markdown link references: `- \`path/to/file\`` or `[label](path)`
    backtick_refs = re.findall(r"`([^`]+)`", refs_section)
    md_link_refs = re.findall(r"\]\(([^)]+)\)", refs_section)

    all_refs = list(dict.fromkeys(backtick_refs + md_link_refs))  # dedup, preserve order
    existing = []
    missing = []

    for ref in all_refs:
        ref_path = SKILL_DIR / ref
        if ref_path.exists():
            existing.append(ref)
        else:
            missing.append(ref)

    return {
        "status": "ok" if not missing else "warn",
        "referenced": len(all_refs),
        "existing": len(existing),
        "missing": missing,
    }


# ─── Audit 2: Pitfall directory integrity ────────────────────────────


def audit_pitfalls() -> dict:
    """Check all pitfall files listed in pitfalls/index.md exist on disk."""
    if not PITFALLS_INDEX.exists():
        return {"status": "error", "message": "pitfalls/index.md not found", "listed": 0, "existing": 0, "missing": []}

    content = PITFALLS_INDEX.read_text()
    # Find markdown links ending with .md inside the table
    listed = re.findall(r"\(([^)]+\.md)\)", content)
    # Dedup but keep order
    seen: set[str] = set()
    unique_listed: list[str] = []
    for f in listed:
        if f not in seen:
            seen.add(f)
            unique_listed.append(f)

    existing = []
    missing = []
    for fname in unique_listed:
        fpath = PITFALLS_DIR / fname
        if fpath.exists():
            existing.append(fname)
        else:
            missing.append(fname)

    return {
        "status": "ok" if not missing else "warn",
        "listed": len(unique_listed),
        "existing": len(existing),
        "missing": missing,
    }


# ─── Audit 3: Dispatcher consistency ────────────────────────────────


def audit_dispatcher() -> dict:
    """Check dispatcher consistency: version, commit, key fields."""
    results: dict = {}
    results["skill_version"] = "unknown"

    # Read version from SKILL.md frontmatter
    if SKILL_MD.exists():
        content = SKILL_MD.read_text()
        m = re.search(r"^version:\s*([\d.]+)", content, re.MULTILINE)
        if m:
            results["skill_version"] = m.group(1)

    # Check dispatcher file exists
    if not DISPATCHER.exists():
        results["status"] = "error"
        results["message"] = "Dispatcher script not found"
        return results

    # Get git hash for dispatcher
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%H", "--", str(DISPATCHER)],
            capture_output=True, text=True, cwd=HERMES_HOME, timeout=10,
        )
        results["dispatcher_commit"] = result.stdout.strip() or "unknown"
    except Exception as e:
        results["dispatcher_commit"] = f"error: {e}"

    # Check key patterns
    content = DISPATCHER.read_text()
    checks: dict[str, bool] = {}
    checks["has_brief_prompt"] = "BRIEF_PROMPT" in content
    checks["has_run_baihu"] = "run_baihu_with_timeout" in content
    checks["has_parse_output"] = "parse_baihu_output" in content
    checks["has_wiki_write"] = "WIKI_END" in content
    checks["has_stale_tracking"] = "STALE_COUNT" in content
    checks["has_pool_check"] = "check_candidate_pool_empty" in content
    checks["has_crystallize"] = "auto_crystallize" in content
    checks["has_register_candidates_ref"] = "register_candidates" not in content  # not expected in dispatcher
    checks["has_exit_0"] = content.strip().endswith("exit 0")

    results["pattern_checks"] = checks
    total = len(checks)
    passed = sum(1 for v in checks.values() if v)
    results["consistency_score"] = f"{passed}/{total}"
    results["status"] = "ok" if passed == total else "warn"

    return results


# ─── Audit 4: Candidate pool status ──────────────────────────────────


def audit_candidate_pool() -> dict:
    """Check candidate pool status."""
    results: dict = {}

    if not CANDIDATES_FILE.exists():
        results["status"] = "empty"
        results["candidate_count"] = 0
        results["last_replenish"] = "never"
        return results

    try:
        with open(CANDIDATES_FILE) as f:
            candidates = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        results["status"] = "error"
        results["message"] = str(e)
        results["candidate_count"] = -1
        return results

    if not isinstance(candidates, list):
        results["status"] = "error"
        results["message"] = "candidates.json is not a list"
        results["candidate_count"] = -1
        return results

    results["candidate_count"] = len(candidates)

    # Calculate days since last new candidate registration
    last_ts = ""
    for c in candidates:
        ts = c.get("registration_ts", "")
        if ts and (not last_ts or ts > last_ts):
            last_ts = ts

    if last_ts:
        try:
            last_date = datetime.fromisoformat(last_ts).date()
            days_since = (date.today() - last_date).days
            results["last_replenish"] = last_date.isoformat()
            results["days_since_replenish"] = days_since
        except (ValueError, TypeError):
            results["last_replenish"] = last_ts[:10]
            results["days_since_replenish"] = -1
    else:
        results["last_replenish"] = "unknown (no registration_ts)"
        results["days_since_replenish"] = -1

    # Empty days tracking
    empty_days = results.get("days_since_replenish", -1)
    if results["candidate_count"] == 0:
        results["status"] = "empty"
        results["empty_days"] = empty_days if empty_days > 0 else 0
    else:
        results["status"] = "populated"

    return results


# ─── Report generation ───────────────────────────────────────────────


def health_emoji(ok: bool, warn: bool = False) -> str:
    if ok:
        return "✅"
    if warn:
        return "⚠️"
    return "🔴"


def generate_report(
    ref_result: dict,
    pit_result: dict,
    disp_result: dict,
    pool_result: dict,
) -> str:
    """Generate the markdown audit report."""

    # Overall health
    issues = []
    if ref_result.get("missing"):
        issues.append(f"{len(ref_result['missing'])} reference file(s) missing")
    if pit_result.get("missing"):
        issues.append(f"{len(pit_result['missing'])} pitfall file(s) missing")
    if disp_result.get("status") == "error":
        issues.append("dispatcher error")
    elif disp_result.get("status") == "warn":
        issues.append("dispatcher pattern check incomplete")
    if pool_result.get("status") == "error":
        issues.append("candidate pool error")
    elif pool_result.get("status") == "empty":
        issues.append("candidate pool empty")

    if not issues:
        overall = "🟢 健康"
        health_note = "所有审计项通过，无需操作。"
    elif len(issues) <= 2:
        overall = "🟡 需关注"
        health_note = "存在轻度问题： " + "; ".join(issues)
    else:
        overall = "🔴 不健康"
        health_note = "存在严重问题： " + "; ".join(issues)

    lines = [
        f"## auto-evolution 每周审计报告 — {TODAY}",
        "",
        f"### Overall Health: {overall}",
        "",
        f"**{health_note}**",
        "",
        "---",
        "",
        "### Reference 文件状态",
        f"- SKILL.md 中引用数: {ref_result.get('referenced', 0)}",
        f"- 文件磁盘存在数: {ref_result.get('existing', 0)}",
    ]

    missing_refs = ref_result.get("missing", [])
    if missing_refs:
        lines.append(f"- 缺失: {len(missing_refs)} ❌")
        for m in missing_refs:
            lines.append(f"  - `{m}`")
    else:
        lines.append("- 缺失: 0 ✅")

    lines += [
        "",
        "### Pitfall 目录状态",
        f"- pitfalls/index.md 列出的文件: {pit_result.get('listed', 0)}",
        f"- 磁盘存在: {pit_result.get('existing', 0)}",
    ]

    missing_pits = pit_result.get("missing", [])
    if missing_pits:
        lines.append(f"- 缺失: {len(missing_pits)} ❌")
        for m in missing_pits:
            lines.append(f"  - `{m}`")
    else:
        lines.append("- 缺失: 0 ✅")

    lines += [
        "",
        "### Dispatcher 一致性",
        f"- Skill version: {disp_result.get('skill_version', 'unknown')}",
        f"- Dispatcher commit: {disp_result.get('dispatcher_commit', 'unknown')}",
    ]

    pattern_checks = disp_result.get("pattern_checks", {})
    if pattern_checks:
        consist_ok = all(pattern_checks.values()) if pattern_checks else False
        lines.append(f"- 一致性: {'✅' if consist_ok else '⚠️'}")
        for check, ok in pattern_checks.items():
            lines.append(f"  - {check}: {'✅' if ok else '❌'}")
    else:
        lines.append("- 一致性: ❌ (pattern check data unavailable)")

    lines += [
        "",
        "### 候选池状态",
        f"- 候选数: {pool_result.get('candidate_count', 0)}",
    ]

    empty_days = pool_result.get("days_since_replenish", -1)
    if empty_days >= 0:
        lines.append(f"- 空天数: {empty_days}")
    lines.append(f"- 最近 replenish: {pool_result.get('last_replenish', '不详')}")

    if pool_result.get("status") == "empty" and empty_days >= 3:
        lines.append("- ⚠️ 候选池连续空 >= 3 天，需触发 `need_zhuque_replenish`")

    lines += [
        "",
        "### 结论",
        f"- 健康度: {overall}",
        f"- 建议: {health_note}",
        "",
    ]

    return "\n".join(lines)


# ─── Main ────────────────────────────────────────────────────────────


def main() -> None:
    log("Starting weekly auto-evolution audit...")

    ref_result = audit_references()
    log(f"References: {ref_result.get('existing', 0)}/{ref_result.get('referenced', 0)} exist")
    if ref_result.get("missing"):
        log(f"  Missing: {ref_result['missing']}")

    pit_result = audit_pitfalls()
    log(f"Pitfalls: {pit_result.get('existing', 0)}/{pit_result.get('listed', 0)} exist")
    if pit_result.get("missing"):
        log(f"  Missing: {pit_result['missing']}")

    disp_result = audit_dispatcher()
    log(f"Dispatcher: {disp_result.get('status', 'error')}")

    pool_result = audit_candidate_pool()
    log(f"Candidate pool: {pool_result.get('status', 'error')} ({pool_result.get('candidate_count', 0)} candidates)")

    report = generate_report(ref_result, pit_result, disp_result, pool_result)
    print(report)

    log("Audit complete.")


if __name__ == "__main__":
    main()
