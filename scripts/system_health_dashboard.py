from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

try:
    from scripts import audit_pending_crystallization, cron_status_reconcile, profile_preflight
except ModuleNotFoundError:
    import audit_pending_crystallization  # type: ignore
    import cron_status_reconcile  # type: ignore
    import profile_preflight  # type: ignore

REQUIRED_RECEIPT_FILES = {
    "execution_receipt.json",
    "exit_code",
    "codex.log",
    "before.sha256",
    "after.sha256",
    "changed_files.txt",
}


def _default_git_log_runner(root: Path) -> list[str]:
    completed = subprocess.run(
        ["git", "-C", str(root), "log", "-5", "--oneline"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return [line for line in completed.stdout.splitlines() if line.strip()]


def _read_int(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _read_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _read_head(path: Path, limit: int = 65536) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return handle.read(limit)
    except OSError:
        return ""


def _collect_receipts(root: Path) -> dict:
    receipt_root = root / "execution_receipt"
    missing_required_files: list[dict] = []
    nonzero_exit_codes: list[dict] = []
    timeouts: list[dict] = []
    unreviewed_receipts: list[dict] = []

    if not receipt_root.exists():
        return {
            "missing_required_files": missing_required_files,
            "nonzero_exit_codes": nonzero_exit_codes,
            "timeouts": timeouts,
            "unreviewed_receipts": unreviewed_receipts,
        }

    for receipt_dir in sorted(path for path in receipt_root.iterdir() if path.is_dir()):
        present = {path.name for path in receipt_dir.iterdir() if path.is_file()}
        missing = sorted(REQUIRED_RECEIPT_FILES - present)
        if missing:
            missing_required_files.append({"receipt": receipt_dir.name, "missing": missing})

        exit_code = _read_int(receipt_dir / "exit_code")
        if exit_code is not None and exit_code != 0:
            nonzero_exit_codes.append({"receipt": receipt_dir.name, "exit_code": exit_code})

        codex_log_head = _read_head(receipt_dir / "codex.log").lower()
        if "timed out" in codex_log_head or "timeout" in codex_log_head:
            timeouts.append({"receipt": receipt_dir.name, "source": "codex.log"})

        receipt_json = _read_json(receipt_dir / "execution_receipt.json")
        if "reviewer" not in receipt_json and "verdict" not in receipt_json:
            unreviewed_receipts.append(
                {"receipt": receipt_dir.name, "reason": "missing review metadata"}
            )

    return {
        "missing_required_files": missing_required_files,
        "nonzero_exit_codes": nonzero_exit_codes,
        "timeouts": timeouts,
        "unreviewed_receipts": unreviewed_receipts,
    }


def _collect_cron(root: Path) -> dict:
    cron_path = root / "cron" / "jobs.json"
    if not cron_path.exists():
        cron_path = root / "cron-jobs.json"
    if not cron_path.exists():
        return {"present": False, "job_count": 0, "enabled_count": 0}

    try:
        payload = json.loads(cron_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"present": True, "path": str(cron_path), "job_count": 0, "enabled_count": 0, "parse_error": True}

    jobs = payload.get("jobs", [])
    if not isinstance(jobs, list):
        jobs = []
    enabled_count = sum(1 for job in jobs if not isinstance(job, dict) or job.get("enabled") is not False)
    return {"present": True, "path": str(cron_path), "job_count": len(jobs), "enabled_count": enabled_count}


def _collect_cron_reconcile(root: Path) -> dict:
    return cron_status_reconcile.build_report(root)


def _collect_pending_crystallization(root: Path) -> dict:
    queue = root / "state" / "rainevo" / "pending_fusion_write.jsonl"
    return audit_pending_crystallization.audit_entries(
        audit_pending_crystallization.load_entries(queue),
        now=datetime.now(timezone.utc),
        stale_hours=6,
    )


def _collect_profile_preflight(root: Path) -> dict:
    return profile_preflight.build_report(root, probe_http=False)


def collect_dashboard(
    root: Path,
    *,
    git_log_runner: Callable[[Path], Iterable[str]] = _default_git_log_runner,
) -> dict:
    root = Path(root)
    receipts = _collect_receipts(root)
    cron = _collect_cron(root)
    cron_reconcile = _collect_cron_reconcile(root)
    pending_crystallization = _collect_pending_crystallization(root)
    profiles = _collect_profile_preflight(root)
    report = {
        "root": str(root),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "receipts": receipts,
        "cron": cron,
        "cron_reconcile": cron_reconcile,
        "pending_crystallization": pending_crystallization,
        "profiles": profiles,
        "git": {"recent_commits": list(git_log_runner(root))},
        "summary": {
            "missing_required_receipts": len(receipts["missing_required_files"]),
            "nonzero_exit_codes": len(receipts["nonzero_exit_codes"]),
            "receipt_timeouts": len(receipts["timeouts"]),
            "unreviewed_receipts": len(receipts["unreviewed_receipts"]),
            "cron_reconcile_problem_jobs": cron_reconcile["problem_count"],
            "pending_crystallization_stale": pending_crystallization["stale_count"],
            "pending_crystallization_commit_pending": pending_crystallization["commit_pending_count"],
            "profile_preflight_issues": profiles["issue_count"],
            "profile_preflight_warnings": profiles["warning_count"],
        },
    }
    return report


def _write_report(root: Path, report: dict) -> Path:
    report_dir = root / "reports" / "system_health"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"system_health_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report_path


def main(
    argv: list[str] | None = None,
    *,
    git_log_runner: Callable[[Path], Iterable[str]] = _default_git_log_runner,
    email_sender: Callable[[Path, Path, str], int] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Collect Hermes system health dashboard data.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument("--email", action="store_true")
    parser.add_argument("--subject", default="Hermes System Health")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    report = collect_dashboard(root, git_log_runner=git_log_runner)

    if args.write_report or args.email:
        report_path = _write_report(root, report)
        report["report_path"] = str(report_path)
    else:
        report_path = None

    if args.email:
        if report_path is None:
            report_path = _write_report(root, report)
            report["report_path"] = str(report_path)
        sender = email_sender or (lambda _root, _path, _subject: 0)
        exit_code = sender(root, report_path, args.subject)
        report["email"] = {"sent": exit_code == 0, "exit_code": exit_code}

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Hermes system health: {report['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
