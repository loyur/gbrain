#!/usr/bin/env python3
"""Verify Harness manifests by checking predicted fixes against code changes.

Reads verdict:pending manifests and checks whether predicted_fix items are reflected
in the git history. Updates verdict to confirmed-effective or reverted accordingly.

CLI:
    python3 scripts/harness_verify_manifest.py [--all] [--id <manifest_id>]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_DIR = WORKSPACE_ROOT / "state" / "harness_manifests"

# ── helpers ────────────────────────────────────────────────────────────────


def iter_manifests(*, all_: bool = False, verdict_filter: str | None = None) -> list[dict[str, Any]]:
    """Return manifests from the harness directory."""
    if not MANIFEST_DIR.exists():
        return []
    records: list[dict[str, Any]] = []
    for path in sorted(MANIFEST_DIR.glob("manifest_*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue
        if not all_:
            if verdict_filter and record.get("verdict") != verdict_filter:
                continue
            elif not verdict_filter and record.get("verdict") != "pending":
                continue
        records.append(record)
    return records


def load_manifest(manifest_id: str) -> dict[str, Any]:
    path = MANIFEST_DIR / f"{manifest_id}.json" if not manifest_id.endswith(".json") else MANIFEST_DIR / manifest_id
    if not path.exists():
        raise FileNotFoundError(f"manifest not found: {manifest_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(data: dict[str, Any]) -> Path:
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    path = MANIFEST_DIR / f"{data['id']}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def extract_keywords(text: str, max_kw: int = 5) -> list[str]:
    """Extract meaningful search keywords from a description."""
    words = re.split(r"[\s,，、。；;：:（）()\[\]【】{}<>/\\]+", text)
    stop_words: set[str] = {
        "the", "a", "an", "is", "in", "on", "at", "to", "for", "of", "and", "or",
        "的", "了", "是", "在", "和", "与", "或", "不", "也", "都", "就", "要",
        "这", "那", "从", "到", "将", "会", "把", "被",
    }
    keywords: list[str] = []
    for w in words:
        w = w.strip()
        if len(w) >= 2 and w.lower() not in stop_words:
            keywords.append(w)
    return keywords[:max_kw]


def git_log_keyword_match(keyword: str, limit: int = 30) -> bool:
    """Check if a keyword appears in recent git log."""
    proc = subprocess.run(
        ["git", "log", "--all", "--oneline", f"-{limit}"],
        cwd=WORKSPACE_ROOT,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        return False
    return keyword.lower() in proc.stdout.lower()


def git_diff_file_check(file_path: str, limit: int = 10) -> bool:
    """Check if a file has recent non-trivial changes."""
    proc = subprocess.run(
        ["git", "diff", f"HEAD~{limit}", "--", file_path],
        cwd=WORKSPACE_ROOT,
        text=True,
        capture_output=True,
    )
    return proc.returncode == 0 and bool(proc.stdout.strip())


def git_log_file_check(file_path: str, limit: int = 10) -> bool:
    """Check if a file has recent commits."""
    proc = subprocess.run(
        ["git", "log", "--oneline", f"-{limit}", "--", file_path],
        cwd=WORKSPACE_ROOT,
        text=True,
        capture_output=True,
    )
    return proc.returncode == 0 and bool(proc.stdout.strip())


# ── verification logic ─────────────────────────────────────────────────────


def verify_fix(fix: str, file_path: str | None = None) -> tuple[str, str]:
    """Verify a single predicted fix against git history.

    Returns (status_label, detail_reason).
    Status labels: verified ✅ | not_found ❌ | unknown ⚠️
    """
    # Strategy 1: file-specific check if a file path is available
    if file_path:
        file_abs = WORKSPACE_ROOT / file_path
        if not file_abs.exists():
            return ("unknown ⚠️", f"target file {file_path} does not exist on disk")

        file_changed = git_diff_file_check(file_path) or git_log_file_check(file_path)
        if not file_changed:
            return ("not_found ❌", f"no recent changes in {file_path}")

        keywords = extract_keywords(fix)
        if not keywords:
            return ("verified ✅", f"file {file_path} has recent changes (no keywords extracted)")

        for kw in keywords:
            if git_log_keyword_match(kw):
                return ("verified ✅", f"keyword '{kw}' matched in git log; file={file_path}")
        return ("unknown ⚠️", f"file changed but no keywords matched: {fix[:60]}")

    # Strategy 2: keyword search in git log
    keywords = extract_keywords(fix)
    if not keywords:
        return ("unknown ⚠️", f"no searchable keywords extracted from: {fix[:60]}")

    matched: list[str] = []
    for kw in keywords:
        if git_log_keyword_match(kw):
            matched.append(kw)

    if matched:
        return ("verified ✅", f"keywords matched: {', '.join(matched[:3])}")
    return ("not_found ❌", f"no keywords matched in git log: {fix[:60]}")


def verify_manifest(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Run all verification checks for a single manifest."""
    fixes: list[str] = manifest.get("predicted_fix") or []
    file_path: str | None = manifest.get("file")

    results: list[dict[str, Any]] = []
    for fix in fixes:
        status, detail = verify_fix(fix, file_path)
        results.append({"fix": fix, "status": status, "detail": detail})
    return results


def determine_verdict(results: list[dict[str, Any]]) -> str:
    """Determine overall verdict from fix-level results."""
    if not results:
        return "pending"

    statuses = {r["status"] for r in results}
    if "verified ✅" in statuses:
        return "confirmed-effective"
    if statuses == {"not_found ❌"}:
        return "reverted"
    # mixed unknown / not_found — keep pending
    return "pending"


# ── formatting ──────────────────────────────────────────────────────────────


def print_results_table(manifest_id: str, results: list[dict[str, Any]], verdict: str) -> None:
    """Print a human-readable table for one manifest."""
    bar = "─" * 70
    print(bar)
    print(f"  Manifest: {manifest_id}")
    print(f"  Verdict : {verdict}")
    print(bar)
    if not results:
        print("  (no predicted_fix entries)")
        print()
        return
    print(f"  {'#':<3} {'Status':<18} {'Fix':<45}")
    print(f"  {'-'*3} {'-'*18} {'-'*45}")
    for i, r in enumerate(results, 1):
        fix_text = r["fix"][:42] + "..." if len(r["fix"]) > 45 else r["fix"]
        print(f"  {i:<3} {r['status']:<18} {fix_text:<45}")
    print()


def print_summary(all_results: list[tuple[str, list[dict[str, Any]], str]]) -> None:
    """Print a summary table for all manifests."""
    print()
    print("═" * 70)
    print("  SUMMARY")
    print("═" * 70)
    print(f"  {'Manifest':<30} {'Verdict':<22} {'Fixes':<8}")
    print(f"  {'-'*30} {'-'*22} {'-'*8}")
    totals = {"verified ✅": 0, "not_found ❌": 0, "unknown ⚠️": 0}
    for mid, results, verdict in all_results:
        verified = sum(1 for r in results if r["status"] == "verified ✅")
        not_found = sum(1 for r in results if r["status"] == "not_found ❌")
        unknown = sum(1 for r in results if r["status"] == "unknown ⚠️")
        totals["verified ✅"] += verified
        totals["not_found ❌"] += not_found
        totals["unknown ⚠️"] += unknown
        brief = f"{verified}v/{len(results)}t"
        print(f"  {mid:<30} {verdict:<22} {brief:<8}")
    print(f"  {'─'*30} {'─'*22} {'─'*8}")
    print(f"  {'TOTAL':<30} {len(all_results)} manifests    "
          f"✅{totals['verified ✅']} ❌{totals['not_found ❌']} ⚠️{totals['unknown ⚠️']}")
    print()


# ── CLI ─────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify Harness manifests against git history",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="verify all manifests (default: only pending)",
    )
    parser.add_argument("--id", help="verify a specific manifest by id")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="print verification results without updating manifest files",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # ── collect manifests ────────────────────────────────────────────────
    if args.id:
        try:
            manifest = load_manifest(args.id)
        except FileNotFoundError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        manifests = [manifest]
    else:
        manifests = iter_manifests(all_=args.all, verdict_filter="pending" if not args.all else None)

    if not manifests:
        if args.id:
            print(f"No manifest found with id: {args.id}")
        elif not MANIFEST_DIR.exists() or not list(MANIFEST_DIR.glob("manifest_*.json")):
            print("No manifest files found — state/harness_manifests/ is empty.")
        else:
            print("No pending manifests to verify.")
        return 0

    # ── verify each ──────────────────────────────────────────────────────
    all_results: list[tuple[str, list[dict[str, Any]], str]] = []
    error_count = 0

    for manifest in manifests:
        results = verify_manifest(manifest)
        verdict = determine_verdict(results)
        mid = manifest["id"]

        print_results_table(mid, results, verdict)

        # Update manifest verdict (unless dry-run)
        if not args.dry_run:
            try:
                manifest["verdict"] = verdict
                write_manifest(manifest)
            except Exception as exc:
                print(f"  ⚠️  failed to update manifest {mid}: {exc}", file=sys.stderr)
                error_count += 1

        all_results.append((mid, results, verdict))

    # ── summary ──────────────────────────────────────────────────────────
    print_summary(all_results)

    if args.dry_run:
        print("[dry-run] Manifest files were NOT updated.\n")

    return 1 if error_count > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
