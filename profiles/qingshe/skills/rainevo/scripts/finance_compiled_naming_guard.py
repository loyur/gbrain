#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from finance_compiled_naming_audit import DEFAULT_REPORT_DIR, DEFAULT_ROOT, WORKSPACE, Issue, run


DEFAULT_BASELINE = WORKSPACE / "config" / "finance_naming_baseline.json"


def issue_fingerprint(issue: Issue) -> str:
    evidence = issue.evidence or {}
    evidence_key: dict[str, Any] = {}
    if issue.code == "duplicate_stock_code":
        evidence_key = {
            "stock_code": evidence.get("stock_code"),
            "paths": sorted(str(item) for item in (evidence.get("paths") or [])),
        }
    elif issue.code == "duplicate_content_hash":
        evidence_key = {
            "sha256": evidence.get("sha256"),
            "paths": sorted(str(item) for item in (evidence.get("paths") or [])),
        }
    elif evidence:
        evidence_key = evidence
    payload = {
        "code": issue.code,
        "path": issue.path,
        "target": issue.target,
        "evidence": evidence_key,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def load_baseline(path: Path) -> set[str]:
    if not path.exists():
        raise SystemExit(
            f"missing naming baseline: {path}\n"
            f"Run with --init-baseline after intentionally accepting the current backlog."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("issue_fingerprints"), list):
        raise SystemExit(f"invalid naming baseline: {path}")
    return {str(item) for item in data["issue_fingerprints"]}


def write_baseline(path: Path, issues: list[Issue], root: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "root": str(root),
        "issues_total": len(issues),
        "issue_counts": dict(Counter(issue.code for issue in issues)),
        "issue_fingerprints": sorted(issue_fingerprint(issue) for issue in issues),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def summarize_new_issues(new_issues: list[Issue]) -> dict[str, Any]:
    return {
        "new_issues_total": len(new_issues),
        "new_issue_counts": dict(Counter(issue.code for issue in new_issues)),
        "new_issues_sample": [asdict(issue) for issue in new_issues[:40]],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fail finance cron when compiled naming creates new violations.")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--init-baseline", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = args.root.resolve()
    report_dir = args.report_dir.resolve()
    baseline_path = args.baseline.resolve()
    issues, _files, outputs = run(root, report_dir, include_quarantine=False)

    if args.init_baseline:
        write_baseline(baseline_path, issues, root)
        payload = {
            "ok": True,
            "baseline": str(baseline_path),
            "issues_total": len(issues),
            "issue_counts": dict(Counter(issue.code for issue in issues)),
            "audit_summary": str(outputs["summary"]),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) if args.json else f"baseline={baseline_path}\nissues_total={len(issues)}")
        return 0

    baseline = load_baseline(baseline_path)
    new_issues = [issue for issue in issues if issue_fingerprint(issue) not in baseline]
    payload = {
        "ok": not new_issues,
        "baseline": str(baseline_path),
        "issues_total": len(issues),
        "audit_summary": str(outputs["summary"]),
        **summarize_new_issues(new_issues),
    }
    if args.json or new_issues:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"finance compiled naming guard: OK issues_total={len(issues)} new_issues=0")
    return 3 if new_issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
