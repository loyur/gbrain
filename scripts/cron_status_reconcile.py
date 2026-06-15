#!/usr/bin/env python3
"""Read-only reconciliation for Hermes cron runtime status.

The goal is to separate real cron failures from stale runtime state or decode
failures in captured output. This script never mutates cron/jobs.json.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


ENCODING_ERROR_RE = re.compile(r"codec can't decode|UnicodeDecodeError|invalid start byte", re.I)
DAILY_INFO_WINDOW_MARKERS = {
    "morning": ("早", "morning", "09:"),
    "midday": ("中午", "午间", "12:", "midday"),
    "evening": ("晚", "20:", "evening"),
}


@dataclass(frozen=True)
class DecodeSample:
    text: str
    replacement_count: int
    encoding: str


def read_json(path: Path, default: Any | None = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if default is not None:
            return default
        raise


def iter_jobs(data: Any) -> list[dict[str, Any]]:
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    if isinstance(jobs, list):
        return [job for job in jobs if isinstance(job, dict)]
    if isinstance(jobs, dict):
        return [job for job in jobs.values() if isinstance(job, dict)]
    return []


def job_id(job: dict[str, Any]) -> str:
    return str(job.get("id") or job.get("name") or "unknown")


def last_status(job: dict[str, Any]) -> str:
    return str(job.get("last_status") or job.get("lastStatus") or "").strip().lower()


def last_error(job: dict[str, Any]) -> str:
    for key in ("last_error", "lastError", "last_delivery_error", "lastDeliveryError"):
        value = job.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def parse_date(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return datetime.fromisoformat(value[:19]).date().isoformat()
    except ValueError:
        return value[:10] if re.match(r"\d{4}-\d{2}-\d{2}", value[:10]) else None


def infer_daily_info_window(job: dict[str, Any]) -> str | None:
    haystack = json.dumps(job, ensure_ascii=False).lower()
    if "每日信息汇总" not in haystack and "daily_info" not in haystack:
        return None
    for window, markers in DAILY_INFO_WINDOW_MARKERS.items():
        if any(marker.lower() in haystack for marker in markers):
            return window
    return None


def daily_info_success_evidence(job: dict[str, Any], state_root: Path) -> dict[str, Any] | None:
    window = infer_daily_info_window(job)
    run_date = parse_date(job.get("last_run_at") or job.get("lastRunAt"))
    if not window or not run_date:
        return None

    summary = state_root / "daily_info" / run_date / f"{window}.daily_cron_summary.json"
    payload = read_json(summary, default=None)
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        return None
    return {
        "kind": "daily_info_summary_ok",
        "path": str(summary),
        "date": run_date,
        "window": window,
    }


def decode_bytes_lossy(data: bytes) -> DecodeSample:
    best: DecodeSample | None = None
    for encoding in ("utf-8", "gb18030", "gbk"):
        text = data.decode(encoding, errors="replace")
        sample = DecodeSample(text=text, replacement_count=text.count("\ufffd"), encoding=encoding)
        if best is None or sample.replacement_count < best.replacement_count:
            best = sample
    assert best is not None
    return best


def latest_no_agent_log(job: dict[str, Any], logs_root: Path) -> dict[str, Any] | None:
    jid = job_id(job)
    log_dir = logs_root / "cron" / "no_agent"
    candidates = sorted(log_dir.glob(f"{jid}_*.log"))
    if not candidates:
        return None
    path = candidates[-1]
    sample = decode_bytes_lossy(path.read_bytes())
    return {
        "path": str(path),
        "encoding": sample.encoding,
        "replacement_count": sample.replacement_count,
        "tail": sample.text[-800:],
    }


def classify_job(job: dict[str, Any], *, state_root: Path, logs_root: Path) -> dict[str, Any] | None:
    status = last_status(job)
    error = last_error(job)
    if status not in {"error", "failed", "fail", "failure"} and not error:
        return None

    findings: list[str] = []
    evidence: list[dict[str, Any]] = []
    if ENCODING_ERROR_RE.search(error):
        findings.append("encoding_decode_failure")

    daily_evidence = daily_info_success_evidence(job, state_root)
    if daily_evidence:
        findings.append("stale_error_success_evidence")
        evidence.append(daily_evidence)

    log_evidence = latest_no_agent_log(job, logs_root)
    if log_evidence:
        evidence.append({"kind": "latest_no_agent_log", **log_evidence})
        if log_evidence["replacement_count"]:
            findings.append("log_contains_replacement_bytes")

    if not findings:
        findings.append("unclassified_error")

    return {
        "id": job_id(job),
        "name": job.get("name") or "",
        "agent": job.get("agentId") or job.get("agent_id") or job.get("agent") or "",
        "last_status": status or "-",
        "last_error": error,
        "findings": sorted(set(findings)),
        "evidence": evidence,
    }


def build_report(home: Path) -> dict[str, Any]:
    cron_dir = home / "cron"
    jobs_path = cron_dir / "jobs.json"
    jobs = iter_jobs(read_json(jobs_path)) if jobs_path.exists() else []
    records = [
        record
        for job in jobs
        if (record := classify_job(job, state_root=home / "state", logs_root=home / "logs")) is not None
    ]
    return {
        "ok": not records,
        "job_count": len(jobs),
        "problem_count": len(records),
        "records": records,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Hermes Cron Status Reconcile",
        "",
        f"- jobs: {report['job_count']}",
        f"- problem_jobs: {report['problem_count']}",
        "",
        "| job | status | findings | evidence |",
        "|---|---:|---|---|",
    ]
    for record in report["records"]:
        evidence = ", ".join(item.get("kind", "-") for item in record.get("evidence", [])) or "-"
        lines.append(
            "| "
            + " | ".join(
                [
                    str(record["id"]).replace("|", "\\|"),
                    str(record["last_status"]),
                    ", ".join(record["findings"]),
                    evidence,
                ]
            )
            + " |"
        )
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reconcile Hermes cron runtime errors with local evidence.")
    parser.add_argument("--home", type=Path, default=Path.home() / ".hermes")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = build_report(args.home.expanduser())
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
