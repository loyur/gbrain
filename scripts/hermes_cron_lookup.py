#!/usr/bin/env python3
"""Read-only lookup for Hermes cron jobs, state, and recent runs."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


def hermes_home() -> Path:
    configured = os.environ.get("HERMES_HOME")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".hermes"


def load_json(path: Path, *, default: Any | None = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if default is not None:
            return default
        raise SystemExit(f"missing file: {path}")
    except json.JSONDecodeError as exc:
        raise SystemExit(f"invalid JSON in {path}: {exc}") from exc


def load_cron_jobs(cron_dir: Path, *, source_label: str | None = None) -> tuple[list[dict[str, Any]], str]:
    """加载 Hermes cron jobs，返回 (jobs_list, source_label)。"""
    primary = cron_dir / "jobs.json"
    if primary.exists():
        data = load_json(primary)
        return iter_jobs(data), source_label or "~/.hermes/cron/jobs.json"

    raise SystemExit("Hermes cron jobs not found — ~/.hermes/cron/jobs.json is missing")


def iter_jobs(data: Any) -> list[dict[str, Any]]:
    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    if isinstance(jobs, list):
        return [job for job in jobs if isinstance(job, dict)]
    if isinstance(jobs, dict):
        return [job for job in jobs.values() if isinstance(job, dict)]
    return []


def job_id(job: dict[str, Any]) -> str:
    return str(job.get("id") or job.get("jobId") or "")


def job_agent(job: dict[str, Any]) -> str:
    for key in ("agent", "agentId"):
        value = job.get(key)
        if isinstance(value, str) and value:
            return value
    target = job.get("target") if isinstance(job.get("target"), dict) else {}
    value = target.get("agentId")
    return str(value) if value else "-"


def job_schedule(job: dict[str, Any]) -> str:
    schedule = job.get("schedule") if isinstance(job.get("schedule"), dict) else {}
    expr = schedule.get("expr") or schedule.get("cron") or job.get("cron")
    tz = schedule.get("tz") or job.get("timezone")
    if expr and tz:
        return f"{expr} [{tz}]"
    if expr:
        return str(expr)
    return "-"


def searchable_text(job: dict[str, Any]) -> str:
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    parts = [
        job_id(job),
        str(job.get("name") or ""),
        str(job.get("label") or ""),
        str(job.get("description") or ""),
        str(job.get("commentZh") or ""),
        str(payload.get("message") or ""),
        job_agent(job),
    ]
    return "\n".join(parts).lower()


def state_for(job: dict[str, Any], state_data: Any, jid: str) -> dict[str, Any]:
    embedded_state = job.get("state")
    if isinstance(embedded_state, dict) and embedded_state:
        return embedded_state
    if not isinstance(state_data, dict):
        return {}
    jobs = state_data.get("jobs")
    if isinstance(jobs, dict):
        entry = jobs.get(jid)
        if isinstance(entry, dict):
            state = entry.get("state")
            return state if isinstance(state, dict) else entry
    entry = state_data.get(jid)
    return entry if isinstance(entry, dict) else {}


def format_ms(ms: Any) -> str:
    if not isinstance(ms, (int, float)) or ms <= 0:
        return "-"
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def latest_status(state: dict[str, Any]) -> str:
    for key in ("lastRunStatus", "lastStatus", "status"):
        value = state.get(key)
        if value:
            return str(value)
    return "-"


def job_record(job: dict[str, Any], state_data: Any) -> dict[str, Any]:
    jid = job_id(job)
    state = state_for(job, state_data, jid)
    return {
        "runner": "hermes-cron",
        "id": jid,
        "enabled": bool(job.get("enabled", False)),
        "agent": job_agent(job),
        "schedule": job_schedule(job),
        "nextRunAt": format_ms(state.get("nextRunAtMs")),
        "lastRunAt": format_ms(state.get("lastRunAtMs")),
        "lastStatus": latest_status(state),
        "name": str(job.get("name") or job.get("label") or ""),
        "source": str(job.get("_source") or "~/.hermes/cron/jobs.json"),
    }


def filter_records(records: list[dict[str, Any]], args: argparse.Namespace) -> list[dict[str, Any]]:
    result = records
    if args.id:
        wanted = set(args.id)
        result = [record for record in result if record["id"] in wanted]
    if args.grep:
        needle = args.grep.lower()
        result = [record for record in result if needle in record_searchable_text(record)]
    if args.enabled:
        result = [record for record in result if bool(record.get("enabled", False))]
    if args.runner != "all":
        result = [record for record in result if record["runner"] == args.runner]
    return result


def print_jobs(records: list[dict[str, Any]]) -> None:
    if not records:
        print("no matching cron jobs")
        return
    print("runner\tid\tenabled\tagent\tschedule\tnextRunAt\tlastRunAt\tlastStatus\tname")
    for record in records:
        print(
            "\t".join(
                str(record[key])
                for key in (
                    "runner",
                    "id",
                    "enabled",
                    "agent",
                    "schedule",
                    "nextRunAt",
                    "lastRunAt",
                    "lastStatus",
                    "name",
                )
            )
        )


def record_searchable_text(record: dict[str, Any]) -> str:
    parts = [
        str(record.get("runner") or ""),
        str(record.get("id") or ""),
        str(record.get("agent") or ""),
        str(record.get("schedule") or ""),
        str(record.get("name") or ""),
        str(record.get("source") or ""),
        str(record.get("command") or ""),
    ]
    return "\n".join(parts).lower()


def read_system_crontab(crontab_file: Path | None) -> str:
    if crontab_file is not None:
        return crontab_file.expanduser().read_text(encoding="utf-8")
    proc = subprocess.run(
        ["crontab", "-l"],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        stderr = proc.stderr.strip()
        if "no crontab" in stderr.lower():
            return ""
        raise SystemExit(f"failed to read system crontab: {stderr or proc.returncode}")
    return proc.stdout


def parse_crontab_records(text: str, *, source: str = "system crontab") -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    pending_comment = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            pending_comment = ""
            continue
        if line.startswith("#"):
            comment = line.lstrip("#").strip()
            if comment and not comment.upper().startswith(("BEGIN ", "END ")):
                pending_comment = comment
            continue
        if "=" in line and not line.startswith("@") and line.split("=", 1)[0].replace("_", "").isalnum():
            continue

        parts = line.split(None, 5)
        if line.startswith("@"):
            if len(parts) < 2:
                continue
            schedule, command = parts[0], parts[1]
        else:
            if len(parts) < 6:
                continue
            schedule, command = " ".join(parts[:5]), parts[5]
        name = pending_comment or command.split()[0]
        records.append(
            {
                "runner": "system-crontab",
                "id": name,
                "enabled": True,
                "agent": "-",
                "schedule": schedule,
                "nextRunAt": "-",
                "lastRunAt": "-",
                "lastStatus": "-",
                "name": name,
                "source": source,
                "command": command,
            }
        )
        pending_comment = ""
    return records


def load_runs(runs_dir: Path, jid: str, tail: int) -> list[dict[str, Any]]:
    path = runs_dir / f"{jid}.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    runs: list[dict[str, Any]] = []
    for line in lines[-max(tail * 3, tail) :]:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            runs.append(event)
    return runs[-tail:]


def load_live_jobs_overlay() -> dict[str, dict[str, Any]]:
    return {}


def apply_live_overlay(jobs: list[dict[str, Any]], live_jobs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if not live_jobs:
        return jobs
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for job in jobs:
        jid = job_id(job)
        seen.add(jid)
        merged.append(live_jobs.get(jid, job))
    for jid, job in live_jobs.items():
        if jid not in seen:
            merged.append(job)
    return merged


def run_record(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "ts": format_ms(event.get("ts")),
        "runAt": format_ms(event.get("runAtMs")),
        "status": str(event.get("status") or "-"),
        "durationMs": event.get("durationMs", "-"),
        "runId": str(event.get("runId") or "-"),
        "sessionId": str(event.get("sessionId") or "-"),
        "error": str(event.get("error") or event.get("deliveryError") or ""),
    }


def print_runs(records: list[dict[str, Any]]) -> None:
    if not records:
        print("no run history")
        return
    print("ts\trunAt\tstatus\tdurationMs\trunId\tsessionId\terror")
    for record in records:
        print(
            "\t".join(
                str(record[key])
                for key in ("ts", "runAt", "status", "durationMs", "runId", "sessionId", "error")
            )
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Look up Hermes cron jobs from disk.")
    parser.add_argument("--cron-dir", type=Path, default=None, help="Override ~/.hermes/cron")
    parser.add_argument("--id", action="append", help="Exact job id. Can be repeated.")
    parser.add_argument("--grep", help="Case-insensitive search over id/name/comment/payload/agent")
    parser.add_argument("--enabled", action="store_true", help="Show only enabled jobs")
    parser.add_argument("--next", type=int, nargs="?", const=20, help="Show next N jobs by jobs-state nextRunAtMs")
    parser.add_argument("--runs", help="Show recent run history for a job id")
    parser.add_argument("--tail", type=int, default=5, help="Run history lines to show with --runs")
    parser.add_argument("--include-crontab", action="store_true", help="Include system crontab entries")
    parser.add_argument("--crontab-file", type=Path, default=None, help="Read crontab entries from a file instead of crontab -l")
    parser.add_argument(
        "--runner",
        choices=("all", "hermes-cron", "system-crontab"),
        default="all",
        help="Filter by scheduler runner",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of tab-separated text")
    parser.add_argument("--sort", choices=("lastRunAt","agent","name","id","nextRunAt"), default=None, help="Sort output by field (ascending) — ignored in --json and --next modes")
    parser.add_argument("--group", action="store_true", help="Group output by agent field (ignored in --json mode)")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cron_dir = args.cron_dir.expanduser() if args.cron_dir else hermes_home() / "cron"
    jobs, source_label = load_cron_jobs(cron_dir, source_label=None)
    state_data = load_json(cron_dir / "jobs-state.json", default={"jobs": {}})

    if args.runs:
        runs = [run_record(event) for event in load_runs(cron_dir / "runs", args.runs, args.tail)]
        if args.json:
            print(json.dumps({"jobId": args.runs, "runs": runs}, ensure_ascii=False, indent=2))
        else:
            print_runs(runs)
        return 0

    jobs = apply_live_overlay(jobs, load_live_jobs_overlay())
    for job in jobs:
        job.setdefault("_source", source_label)
    records = [job_record(job, state_data) for job in jobs]
    if args.include_crontab:
        crontab_text = read_system_crontab(args.crontab_file)
        source = str(args.crontab_file) if args.crontab_file else "crontab -l"
        records.extend(parse_crontab_records(crontab_text, source=source))
    records = filter_records(records, args)
    if args.next is not None:
        with_next = [record for record in records if record["nextRunAt"] != "-"]
        if with_next:
            records = sorted(with_next, key=lambda record: record["nextRunAt"])[: args.next]
        else:
            records = records[: args.next]

    # Apply --sort (only when --next is not active, and not --json)
    if args.sort and args.next is None and not args.json:
        sort_field = args.sort
        missing_sentinel = "" if sort_field != "lastRunAt" else "-"
        records = sorted(
            records,
            key=lambda r: (str(r.get(sort_field, missing_sentinel) or missing_sentinel)),
        )

    if args.json:
        print(json.dumps({"jobs": records}, ensure_ascii=False, indent=2))
    elif args.group:
        # Group by agent, print groups separated by blank lines
        from itertools import groupby
        groups: dict[str, list[dict[str, Any]]] = {}
        for rec in records:
            agent = str(rec.get("agent", "-"))
            groups.setdefault(agent, []).append(rec)
        first = True
        for agent in sorted(groups.keys()):
            if not first:
                print()
            first = False
            print(f"=== Agent: {agent} ({len(groups[agent])} jobs) ===")
            print_jobs(groups[agent])
    else:
        print_jobs(records)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
