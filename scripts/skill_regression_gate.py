#!/usr/bin/env python3
"""Run deterministic regression cases for Hermes rule and skill documents.

This is a lightweight SkillOpt-style gate: rule edits are accepted only when a
small held-out set of governance assertions still passes. It intentionally uses
deterministic checks so the cron loop is cheap and auditable.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


WORKSPACE = Path(__file__).resolve().parents[1]
DEFAULT_CASES = WORKSPACE / "tests" / "fixtures" / "skill_regression_cases.json"
DEFAULT_REPORT_DIR = WORKSPACE / "reports" / "skill_regression_gate"


@dataclass
class CheckResult:
    status: str
    type: str
    detail: str
    path: str | None = None
    cmd: list[str] | None = None
    stdout: str = ""
    stderr: str = ""
    returncode: int | None = None


@dataclass
class CaseResult:
    id: str
    description: str
    status: str
    checks: list[CheckResult] = field(default_factory=list)


def load_cases(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SystemExit(f"case file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise SystemExit(f"invalid case JSON: {path}: {exc}") from exc
    if not isinstance(data.get("cases"), list):
        raise SystemExit(f"invalid case JSON: {path}: top-level cases must be a list")
    return data


def workspace_path(raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = WORKSPACE / path
    return path


def clip(text: str, limit: int = 1200) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n[truncated]"


def check_file_exists(check: dict[str, Any]) -> CheckResult:
    raw_path = str(check.get("path") or "")
    path = workspace_path(raw_path)
    if path.exists():
        return CheckResult(status="pass", type="file_exists", path=raw_path, detail="exists")
    return CheckResult(status="fail", type="file_exists", path=raw_path, detail="missing")


def check_file_contains(check: dict[str, Any]) -> CheckResult:
    raw_path = str(check.get("path") or "")
    pattern = str(check.get("pattern") or "")
    path = workspace_path(raw_path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return CheckResult(status="fail", type="file_contains", path=raw_path, detail="missing")
    except UnicodeDecodeError as exc:
        return CheckResult(status="fail", type="file_contains", path=raw_path, detail=f"decode failed: {exc}")

    use_regex = bool(check.get("regex"))
    ok = bool(re.search(pattern, text, flags=re.MULTILINE)) if use_regex else pattern in text
    if ok:
        return CheckResult(status="pass", type="file_contains", path=raw_path, detail="matched")
    return CheckResult(status="fail", type="file_contains", path=raw_path, detail=f"missing pattern: {pattern}")


def check_file_not_contains(check: dict[str, Any]) -> CheckResult:
    raw_path = str(check.get("path") or "")
    pattern = str(check.get("pattern") or "")
    path = workspace_path(raw_path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return CheckResult(status="pass", type="file_not_contains", path=raw_path, detail="file missing")
    except UnicodeDecodeError as exc:
        return CheckResult(status="fail", type="file_not_contains", path=raw_path, detail=f"decode failed: {exc}")

    use_regex = bool(check.get("regex"))
    found = bool(re.search(pattern, text, flags=re.MULTILINE)) if use_regex else pattern in text
    if found:
        return CheckResult(status="fail", type="file_not_contains", path=raw_path, detail=f"unexpected pattern: {pattern}")
    return CheckResult(status="pass", type="file_not_contains", path=raw_path, detail="absent")


def check_command(check: dict[str, Any]) -> CheckResult:
    cmd = check.get("cmd")
    if not isinstance(cmd, list) or not all(isinstance(item, str) for item in cmd):
        return CheckResult(status="fail", type="command", detail="cmd must be a list of strings")
    timeout = int(check.get("timeoutSeconds") or 30)
    try:
        completed = subprocess.run(
            cmd,
            cwd=WORKSPACE,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return CheckResult(status="fail", type="command", cmd=cmd, detail=f"timeout after {timeout}s")

    status = "pass" if completed.returncode == 0 else "fail"
    return CheckResult(
        status=status,
        type="command",
        cmd=cmd,
        detail="returncode=0" if status == "pass" else f"returncode={completed.returncode}",
        stdout=clip(completed.stdout.strip()),
        stderr=clip(completed.stderr.strip()),
        returncode=completed.returncode,
    )


CHECKS = {
    "file_exists": check_file_exists,
    "file_contains": check_file_contains,
    "file_not_contains": check_file_not_contains,
    "command": check_command,
}


def run_check(check: dict[str, Any]) -> CheckResult:
    check_type = str(check.get("type") or "")
    handler = CHECKS.get(check_type)
    if handler is None:
        return CheckResult(status="fail", type=check_type or "unknown", detail=f"unsupported check type: {check_type}")
    return handler(check)


def run_cases(cases: list[dict[str, Any]]) -> list[CaseResult]:
    results: list[CaseResult] = []
    for case in cases:
        case_id = str(case.get("id") or "unnamed")
        description = str(case.get("description") or "")
        raw_checks = case.get("checks") or []
        if not isinstance(raw_checks, list):
            checks = [CheckResult(status="fail", type="case", detail="checks must be a list")]
        else:
            checks = [run_check(check) for check in raw_checks if isinstance(check, dict)]
            if len(checks) != len(raw_checks):
                checks.append(CheckResult(status="fail", type="case", detail="all checks must be objects"))
        status = "pass" if checks and all(check.status == "pass" for check in checks) else "fail"
        results.append(CaseResult(id=case_id, description=description, status=status, checks=checks))
    return results


def result_to_dict(result: CaseResult) -> dict[str, Any]:
    return {
        "id": result.id,
        "description": result.description,
        "status": result.status,
        "checks": [
            {
                "status": check.status,
                "type": check.type,
                "detail": check.detail,
                "path": check.path,
                "cmd": check.cmd,
                "stdout": check.stdout,
                "stderr": check.stderr,
                "returncode": check.returncode,
            }
            for check in result.checks
        ],
    }


def build_summary(case_data: dict[str, Any], results: list[CaseResult]) -> dict[str, Any]:
    failed = [result for result in results if result.status != "pass"]
    return {
        "status": "pass" if not failed else "fail",
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "caseFileVersion": case_data.get("version"),
        "caseCount": len(results),
        "passed": sum(1 for result in results if result.status == "pass"),
        "failed": len(failed),
        "results": [result_to_dict(result) for result in results],
    }


def build_markdown(summary: dict[str, Any]) -> str:
    lines = [
        f"# Skill Regression Gate {summary['generatedAt']}",
        "",
        f"- Status: {summary['status']}",
        f"- Cases: {summary['passed']}/{summary['caseCount']} passed",
        "",
    ]
    for result in summary["results"]:
        marker = "PASS" if result["status"] == "pass" else "FAIL"
        lines.append(f"## {marker} {result['id']}")
        if result["description"]:
            lines.append(result["description"])
        for check in result["checks"]:
            target = check.get("path") or " ".join(check.get("cmd") or [])
            lines.append(f"- {check['status']} {check['type']} {target}: {check['detail']}")
            if check.get("stderr"):
                lines.append(f"  stderr: {check['stderr']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_reports(summary: dict[str, Any], report_dir: Path) -> dict[str, str]:
    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / "latest.json"
    md_path = report_dir / "latest.md"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(build_markdown(summary), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Hermes governance regression cases.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument("--json", action="store_true", help="print machine-readable summary")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    case_data = load_cases(args.cases)
    results = run_cases(case_data["cases"])
    summary = build_summary(case_data, results)
    if args.write_report:
        summary["reports"] = write_reports(summary, args.report_dir)

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(build_markdown(summary))
        if summary.get("reports"):
            print(f"REPORT_JSON={summary['reports']['json']}")
            print(f"REPORT_MARKDOWN={summary['reports']['markdown']}")
    return 0 if summary["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
