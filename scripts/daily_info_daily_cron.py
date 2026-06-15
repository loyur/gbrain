#!/usr/bin/env python3
"""Cron wrapper for finance compiled daily-info windows.

Each run updates the current day's finance compiled overview page and runs AI
compile. The state parts remain the durable raw backup; the compiled Wiki page
is always `finance/compiled/每日信息汇总/YYYY-MM-DD.md`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
STATE_ROOT = WORKSPACE_ROOT / "state" / "daily_info"
PAGE_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/finance/compiled/每日信息汇总"

# Module-level flag so tests can verify the gate is wired.
_FINALITY_CHECK_ENABLED = True

if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run daily-info preprocess, raw append, and AI compile.")
    parser.add_argument("--date", dest="target_date", help="YYYY-MM-DD, default today")
    parser.add_argument("--window", choices=("morning", "midday", "evening"), required=True)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def target_date(raw: str | None) -> str:
    return raw or date.today().isoformat()


def run_step(name: str, command: list[str], timeout: int) -> dict[str, Any]:
    try:
        started = subprocess.run(
            command,
            cwd=WORKSPACE_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "name": name,
            "ok": False,
            "returncode": 124,
            "stdout_tail": (exc.stdout or "")[-4000:] if isinstance(exc.stdout, str) else "",
            "stderr_tail": (exc.stderr or "")[-4000:] if isinstance(exc.stderr, str) else "",
            "error": f"timeout after {timeout}s",
            "command": command,
        }
    return {
        "name": name,
        "ok": started.returncode == 0,
        "returncode": started.returncode,
        "stdout_tail": started.stdout[-4000:],
        "stderr_tail": started.stderr[-4000:],
        "command": command,
    }


def _run_finality_scan(day: str, dry_run: bool) -> dict[str, Any]:
    """Run finality scan on the compiled daily-info page after compile step.

    Returns a dict with ``ok`` (bool) and ``blocking_count`` (int).  When the
    compiled page does not exist (e.g. dry-run), returns ``ok=True``.
    """
    compiled_page = PAGE_ROOT / f"{day}.md"
    if not compiled_page.exists():
        return {"ok": True, "blocking_count": 0, "note": "compiled page not found (dry-run?)"}

    try:
        from skills.rainevo.wiki_manager.compiled_finality import scan_compiled_finality
    except ImportError:
        # fail-closed: if finality module unavailable, treat as failure in non-dry-run
        if dry_run:
            return {"ok": True, "blocking_count": 0, "note": "finality module unavailable (dry-run)"}
        return {"ok": False, "blocking_count": 1, "note": "finality module unavailable, fail-closed"}

    # Scan ONLY the target day's compiled page, not the entire PAGE_ROOT,
    # to avoid false positives from historical pages.
    report = scan_compiled_finality({"finance": compiled_page.parent}, since_ns=None)

    # Filter findings to only the target file
    target_str = str(compiled_page)
    target_findings = [f for f in report.get("findings", []) if f.get("path") == target_str]
    target_violations = [v for v in report.get("violations", []) if v.get("path") == target_str]

    return {
        "ok": len(target_findings) == 0,
        "blocking_count": len(target_findings),
        "violation_count": len(target_findings),
        "scanned": 1,
        "findings": target_findings,
        "violations": target_violations,
    }


def main() -> int:
    args = parse_args()
    day = target_date(args.target_date)
    py = sys.executable
    dry = ["--dry-run"] if args.dry_run else []
    triage = []

    results: list[dict[str, Any]] = []
    ok = True
    raw_page_path = str(STATE_ROOT / day / "raw_page" / "daily_raw.md")

    preprocess_result = run_step(
        "preprocess",
        [
            py,
            "scripts/daily_info_preprocess.py",
            "--date",
            day,
            "--window",
            args.window,
            *triage,
        ],
        420,
    )
    results.append(preprocess_result)
    ok = preprocess_result["ok"]

    if ok:
        append_result = run_step(
            "append_raw",
            [
                py,
                "scripts/daily_info_append_raw.py",
                "--date",
                day,
                "--window",
                args.window,
                "--state-root",
                str(STATE_ROOT),
                "--page-root",
                str(PAGE_ROOT),
                "--raw-page-root",
                str(STATE_ROOT),
                *dry,
            ],
            180,
        )
        results.append(append_result)
        ok = append_result["ok"]
        try:
            append_payload = json.loads(append_result.get("stdout_tail") or "{}")
        except json.JSONDecodeError:
            append_payload = {}
        if isinstance(append_payload, dict) and append_payload.get("raw_page_path"):
            raw_page_path = str(append_payload["raw_page_path"])

    compile_skipped = False
    if ok:
        if args.dry_run and not Path(raw_page_path).exists():
            compile_skipped = True
            results.append({
                "name": "compile",
                "ok": True,
                "returncode": 0,
                "stdout_tail": "",
                "stderr_tail": "",
                "command": [
                    py,
                    "scripts/daily_info_compile.py",
                    "--date",
                    day,
                    "--page-root",
                    str(PAGE_ROOT),
                    "--state-root",
                    str(STATE_ROOT),
                    "--raw-page-path",
                    raw_page_path,
                    "--batch-mode",
                    "source-map-reduce",
                    "--source-batches",
                    "topic",
                    *dry,
                ],
                "skipped": True,
                "skip_reason": "dry_run_raw_stage_not_materialized",
            })
        else:
            compile_result = run_step(
                "compile",
                [
                    py,
                    "scripts/daily_info_compile.py",
                    "--date",
                    day,
                    "--page-root",
                    str(PAGE_ROOT),
                    "--state-root",
                    str(STATE_ROOT),
                    "--raw-page-path",
                    raw_page_path,
                    "--batch-mode",
                    "source-map-reduce",
                    "--source-batches",
                    "topic",
                    *dry,
                ],
                1800,
            )
            results.append(compile_result)
            ok = compile_result["ok"]

    # ── Post-compile finality scan ──
    if ok and _FINALITY_CHECK_ENABLED and not compile_skipped:
        finality_result = _run_finality_scan(day, args.dry_run)
        results.append({
            "name": "finality_scan",
            "ok": finality_result.get("ok", True),
            "returncode": 0 if finality_result.get("ok", True) else 1,
            "stdout_tail": json.dumps(finality_result, ensure_ascii=False),
            "stderr_tail": "",
            "command": ["<inline>", "_run_finality_scan", day],
        })
        if not finality_result.get("ok", True):
            ok = False

    # ── DeepSeek audit (runs regardless of finality result) ──
    audit_blocked: bool = False
    audit_result_dict: dict[str, Any] | None = None
    if not compile_skipped:
        compiled_page = PAGE_ROOT / f"{day}.md"
        if compiled_page.exists():
            page_text = compiled_page.read_text(encoding="utf-8")
            if page_text.strip():
                try:
                    from skills.rainevo.wiki_manager.daily_info_compile import _run_deepseek_audit
                    audit_result_dict = _run_deepseek_audit(day, page_text)
                except Exception as exc:
                    audit_result_dict = {
                        "ok": False,
                        "pass": False,
                        "severity": "high",
                        "issues": [{"code": "audit_exception", "severity": "blocking",
                                    "message": f"Audit hook crashed: {exc}"}],
                        "checks": {},
                        "section_headings": [],
                        "suggested_fix": "",
                        "model": "unknown",
                        "retries": 0,
                        "error": str(exc),
                    }
                audit_pass = audit_result_dict.get("ok", False) and audit_result_dict.get("pass", False)
                results.append({
                    "name": "deepseek_audit",
                    "ok": audit_pass,
                    "returncode": 0 if audit_pass else 1,
                    "stdout_tail": json.dumps(audit_result_dict, ensure_ascii=False)[-4000:],
                    "stderr_tail": "",
                    "command": ["<inline>", "_run_deepseek_audit", day],
                })
                # ── Audit blocking logic ──
                # Only severity=blocking blocks delivery and sets ok=False.
                # severity=warning is logged but does not block.
                if not audit_pass and not args.dry_run:
                    audit_severity = (audit_result_dict or {}).get("severity", "blocking")
                    if audit_severity == "blocking":
                        audit_blocked = True
                        ok = False
                    else:
                        # Warning only — log and continue
                        print(f"[daily_info_daily_cron] Audit warning (severity={audit_severity}), "
                              f"not blocking — continuing", file=sys.stderr)

    # Evening window: generate daily_news_important JSON after successful compile
    if args.window == "evening" and ok and not audit_blocked:
        important_script = str(WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / "daily_info_important_report.py")
        if not args.dry_run and Path(important_script).exists():
            imp_cmd = [py, important_script, "--date", day]
            if args.dry_run:
                imp_cmd.append("--dry-run")
            imp_result = run_step("important_report", imp_cmd, 60)
            results.append(imp_result)
            if not imp_result["ok"]:
                ok = False

    summary_path = STATE_ROOT / day / f"{args.window}.daily_cron_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "ok": ok,
        "date": day,
        "window": args.window,
        "page_path": str(PAGE_ROOT / f"{day}.md"),
        "raw_page_path": raw_page_path,
        "summary_path": str(summary_path),
        "audit_blocked": audit_blocked,
        "audit": audit_result_dict,
        "steps": results,
        "dry_run": args.dry_run,
    }
    summary_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    if not args.dry_run and audit_blocked:
        print("[WARN] DeepSeek audit blocked delivery, summary saved", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
