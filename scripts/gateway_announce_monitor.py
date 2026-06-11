#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

DEFAULT_WORKSPACE = Path("/Users/loyuruan/.hermes")
DEFAULT_STATE_DIR = Path.home() / ".hermes"
DEFAULT_GATEWAY_LOG = DEFAULT_STATE_DIR / "logs" / "gateway.log"
DEFAULT_GATEWAY_ERR_LOG = DEFAULT_STATE_DIR / "logs" / "gateway.err.log"
DEFAULT_CRON_RUNS_DIR = DEFAULT_STATE_DIR / "cron" / "runs"
DEFAULT_CRON_JOBS_STATE = DEFAULT_STATE_DIR / "cron" / "jobs-state.json"
DEFAULT_COMPENSATION_LOG = DEFAULT_STATE_DIR / "logs" / "gateway-announce-compensation.jsonl"

TS_RE = re.compile(r"^(?P<ts>\d{4}-\d{2}-\d{2}T[^ ]+) ")
GIVE_UP_RE = re.compile(
    r"Subagent announce give up \(retry-limit\) run=(?P<run>[0-9a-f-]+) "
    r"child=(?P<child>agent:[^ ]+) requester=(?P<requester>agent:[^ ]+) "
    r"retries=(?P<retries>\d+) endedAgo=(?P<ended_ago>\d+)s"
)
DIRECT_FAIL_RE = re.compile(
    r"Subagent completion direct announce failed for run (?P<run>[0-9a-f-]+): (?P<error>.+)$"
)
GENERIC_FAIL_RE = re.compile(r"Subagent announce failed: (?P<error>.+)$")
WS_ANNOUNCE_FAIL_RE = re.compile(
    r"runId=announce:v1:(?P<child>agent:[^:]+:subagent:[^:]+):(?P<run>[0-9a-f-]+)"
)
CRON_SESSION_KEY_RE = re.compile(
    r"^agent:(?P<agent>[^:]+):cron:(?P<job>.+):run:(?P<session>[0-9a-f-]+)$"
)

OK_STOP_REASONS = {"stop", "endturn", "end_turn"}
BAD_STOP_REASONS = {"aborted", "error"}


@dataclass
class SessionAnalysis:
    session_key: str | None
    session_id: str | None
    agent: str | None
    registry_status: str | None
    actual_status: str
    verdict: str
    last_timestamp: str | None
    evidence: list[str]
    final_text: str | None


@dataclass
class Incident:
    run_id: str
    timestamp: str
    child_session_key: str | None
    requester_session_key: str | None
    retries: int
    ended_ago_seconds: int | None
    errors: list[str]
    error_timestamps: list[str]
    error_types: list[str]
    source: str
    session: SessionAnalysis | None = None

    @property
    def failed_attempts(self) -> int:
        if self.errors:
            return len(self.errors)
        return max(self.retries, 1)


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def extract_timestamp(line: str) -> str | None:
    match = TS_RE.match(line)
    return match.group("ts") if match else None


def within_window(ts: str | None, since: datetime | None) -> bool:
    if since is None or ts is None:
        return True
    try:
        return parse_ts(ts) >= since
    except ValueError:
        return False


def normalize_error_type(error: str) -> str:
    lower = error.lower()
    if "gateway timeout" in lower:
        return "gateway_timeout"
    if "chat.history unavailable" in lower:
        return "chat_history_unavailable"
    if "gateway closed" in lower:
        return "gateway_closed"
    if "econnreset" in lower:
        return "econnreset"
    if "speech-core/runtime-api.js" in lower:
        return "plugin_surface_missing"
    if "bundled plugin public surface" in lower:
        return "plugin_surface_missing"
    return "other"


def load_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def parse_incidents(gateway_log: Path, gateway_err_log: Path, since: datetime | None) -> list[Incident]:
    incidents: dict[str, Incident] = {}
    pending_by_time: list[tuple[datetime, str, str]] = []
    child_by_run: dict[str, str] = {}

    for line in load_lines(gateway_log):
        ts = extract_timestamp(line)
        if not within_window(ts, since):
            continue

        match = WS_ANNOUNCE_FAIL_RE.search(line)
        if match:
            child_by_run[match.group("run")] = match.group("child")

        match = GIVE_UP_RE.search(line)
        if not match:
            continue

        run_id = match.group("run")
        incidents[run_id] = Incident(
            run_id=run_id,
            timestamp=ts or "",
            child_session_key=match.group("child"),
            requester_session_key=match.group("requester"),
            retries=int(match.group("retries")),
            ended_ago_seconds=int(match.group("ended_ago")),
            errors=[],
            error_timestamps=[],
            error_types=[],
            source="gateway_give_up",
        )

    for line in load_lines(gateway_err_log):
        ts = extract_timestamp(line)
        if not within_window(ts, since):
            continue

        match = DIRECT_FAIL_RE.search(line)
        if match:
            run_id = match.group("run")
            incident = incidents.setdefault(
                run_id,
                Incident(
                    run_id=run_id,
                    timestamp=ts or "",
                    child_session_key=child_by_run.get(run_id),
                    requester_session_key=None,
                    retries=0,
                    ended_ago_seconds=None,
                    errors=[],
                    error_timestamps=[],
                    error_types=[],
                    source="gateway_direct_fail",
                ),
            )
            if not incident.child_session_key:
                incident.child_session_key = child_by_run.get(run_id)
            error = match.group("error")
            incident.errors.append(error)
            if ts:
                incident.error_timestamps.append(ts)
            incident.error_types.append(normalize_error_type(error))
            continue

        match = GENERIC_FAIL_RE.search(line)
        if match and ts:
            try:
                pending_by_time.append((parse_ts(ts), ts, match.group("error")))
            except ValueError:
                continue

    unmatched_pending: list[tuple[datetime, str, str]] = []
    for when, ts, error in sorted(pending_by_time, key=lambda item: item[0]):
        chosen: Incident | None = None
        chosen_delta: float | None = None
        for incident in incidents.values():
            if not incident.timestamp:
                continue
            try:
                delta = abs((parse_ts(incident.timestamp) - when).total_seconds())
            except ValueError:
                continue
            if delta > 60:
                continue
            if chosen is None or delta < chosen_delta:  # type: ignore[operator]
                chosen = incident
                chosen_delta = delta
        if chosen is None:
            unmatched_pending.append((when, ts, error))
            continue
        chosen.errors.append(error)
        chosen.error_timestamps.append(ts)
        chosen.error_types.append(normalize_error_type(error))

    for idx, (_, ts, error) in enumerate(unmatched_pending, 1):
        run_id = f"unmatched-{idx}"
        incidents[run_id] = Incident(
            run_id=run_id,
            timestamp=ts,
            child_session_key=None,
            requester_session_key=None,
            retries=1,
            ended_ago_seconds=None,
            errors=[error],
            error_timestamps=[ts],
            error_types=[normalize_error_type(error)],
            source="gateway_unmatched_error",
        )

    for incident in incidents.values():
        if not incident.child_session_key and incident.run_id in child_by_run:
            incident.child_session_key = child_by_run[incident.run_id]
        if incident.retries == 0 and incident.errors:
            incident.retries = len(incident.errors)
        if not incident.error_types and incident.errors:
            incident.error_types = [normalize_error_type(item) for item in incident.errors]

    return sorted(incidents.values(), key=lambda item: item.timestamp)


def load_sessions_registry(agent: str, state_dir: Path) -> dict[str, Any]:
    path = state_dir / "agents" / agent / "sessions" / "sessions.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def extract_text(message: dict[str, Any]) -> str:
    content = message.get("content") or []
    texts: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text" and item.get("text"):
            texts.append(str(item["text"]))
    return "\n".join(texts).strip()


def resolve_session_file(base_dir: Path, session_id: str) -> Path | None:
    direct = base_dir / f"{session_id}.jsonl"
    if direct.exists():
        return direct
    candidates = sorted(base_dir.glob(f"{session_id}.jsonl*"))
    return candidates[0] if candidates else None


def analyze_session(session_key: str | None, state_dir: Path, fallback_session_id: str | None = None, fallback_agent: str | None = None) -> SessionAnalysis:
    if not session_key and not (fallback_session_id and fallback_agent):
        return SessionAnalysis(None, None, None, None, "unknown", "unknown", None, ["missing-session-reference"], None)

    agent: str | None = fallback_agent
    if session_key:
        parts = session_key.split(":")
        if len(parts) >= 2:
            agent = parts[1]
    if not agent:
        return SessionAnalysis(session_key, fallback_session_id, None, None, "unknown", "unknown", None, ["missing-agent"], None)

    registry = load_sessions_registry(agent, state_dir)
    record: dict[str, Any] | None = registry.get(session_key) if session_key else None
    if record is None and fallback_session_id:
        for key, candidate in registry.items():
            if isinstance(candidate, dict) and candidate.get("sessionId") == fallback_session_id:
                session_key = key
                record = candidate
                break

    session_id = fallback_session_id
    registry_status = None
    evidence: list[str] = []
    if record:
        session_id = record.get("sessionId") or session_id
        registry_status = record.get("status")
        if registry_status:
            evidence.append(f"registry_status={registry_status}")

    if not session_id:
        return SessionAnalysis(session_key, None, agent, registry_status, "unknown", "unknown", None, evidence + ["missing-session-id"], None)

    sessions_dir = state_dir / "agents" / agent / "sessions"
    session_file = resolve_session_file(sessions_dir, session_id)
    if session_file is None:
        return SessionAnalysis(session_key, session_id, agent, registry_status, "unknown", "unknown", None, evidence + ["missing-session-file"], None)
    if session_file.name != f"{session_id}.jsonl":
        evidence.append(f"session-file={session_file.name}")

    last_timestamp: str | None = None
    last_user_idx = -1
    last_assistant_text: str | None = None
    last_assistant_stop: str | None = None
    prompt_error = False
    aborted = False
    unknown_tool_errors = 0
    exit_zero_seen = False
    total_lines = 0

    for idx, raw in enumerate(session_file.read_text(encoding="utf-8", errors="replace").splitlines()):
        total_lines += 1
        try:
            item = json.loads(raw)
        except json.JSONDecodeError:
            continue
        last_timestamp = item.get("timestamp") or last_timestamp
        if item.get("type") == "custom" and item.get("customType") == "Hermes:prompt-error":
            prompt_error = True
            continue
        if item.get("type") != "message":
            continue
        message = item.get("message") or {}
        role = message.get("role")
        if role == "user":
            last_user_idx = idx
        if role == "toolResult":
            details = message.get("details") or {}
            if details.get("exitCode") == 0 or details.get("status") == "completed":
                exit_zero_seen = True
            joined = json.dumps(message, ensure_ascii=False)
            if "Tool  not found" in joined or '"toolName":"unknown"' in joined:
                unknown_tool_errors += 1
            continue
        if role != "assistant":
            continue
        stop_reason = str(message.get("stopReason") or "").strip()
        normalized_stop = stop_reason.lower()
        text = extract_text(message)
        if idx >= last_user_idx and text:
            last_assistant_text = text
            last_assistant_stop = normalized_stop or None
        if normalized_stop in BAD_STOP_REASONS or message.get("errorMessage"):
            aborted = True

    if last_assistant_text and (not last_assistant_stop or last_assistant_stop in OK_STOP_REASONS):
        actual_status = "completed"
        verdict = "timeout_but_completed" if registry_status in {"running", "timeout", "error", "failed"} else "completed"
        evidence.append("final-assistant-text")
        if exit_zero_seen:
            evidence.append("exit-code-0-observed")
    elif prompt_error or aborted:
        actual_status = "failed"
        verdict = "true_failure"
        if prompt_error:
            evidence.append("prompt-error")
        if aborted:
            evidence.append("assistant-aborted")
    elif unknown_tool_errors >= 3:
        actual_status = "failed"
        verdict = "true_failure"
        evidence.append(f"unknown-tool-errors={unknown_tool_errors}")
    elif registry_status in {"completed", "ok", "done"}:
        actual_status = "completed"
        verdict = "completed"
    elif registry_status in {"timeout", "error", "failed"}:
        actual_status = "failed"
        verdict = "true_failure"
    elif registry_status == "running":
        actual_status = "incomplete"
        verdict = "unknown"
    else:
        actual_status = "unknown"
        verdict = "unknown"

    evidence.append(f"session_lines={total_lines}")
    return SessionAnalysis(
        session_key=session_key,
        session_id=session_id,
        agent=agent,
        registry_status=registry_status,
        actual_status=actual_status,
        verdict=verdict,
        last_timestamp=last_timestamp,
        evidence=evidence,
        final_text=last_assistant_text,
    )


def attach_session_analysis(incidents: Iterable[Incident], state_dir: Path) -> None:
    for incident in incidents:
        incident.session = analyze_session(incident.child_session_key, state_dir)


def load_cron_entries(runs_dir: Path, since: datetime | None) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in sorted(runs_dir.glob("*.jsonl")):
        for raw in load_lines(path):
            try:
                item = json.loads(raw)
            except json.JSONDecodeError:
                continue
            run_at = item.get("runAtMs")
            if since is not None and isinstance(run_at, int):
                dt = datetime.fromtimestamp(run_at / 1000, tz=timezone.utc).astimezone()
                if dt < since:
                    continue
            item["_path"] = str(path)
            entries.append(item)
    return entries


def analyze_cron_candidates(entries: Iterable[dict[str, Any]], state_dir: Path) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for item in entries:
        if item.get("action") != "finished":
            continue
        session_key = item.get("sessionKey")
        session_id = item.get("sessionId")
        if not session_key or not session_id:
            continue
        bad_delivery = item.get("deliveryStatus") in {"unknown", "not-delivered"}
        bad_status = item.get("status") == "error"
        if not bad_delivery and not bad_status:
            continue
        match = CRON_SESSION_KEY_RE.match(session_key)
        agent = match.group("agent") if match else None
        analysis = analyze_session(session_key, state_dir, fallback_session_id=session_id, fallback_agent=agent)
        compensation = analysis.verdict if analysis.verdict != "completed" else "completed"
        if bad_status and analysis.actual_status == "completed":
            compensation = "announce_timeout_but_completed"
        elif bad_status and analysis.actual_status == "failed":
            compensation = "true_failure"
        results.append(
            {
                "jobId": item.get("jobId"),
                "runAtMs": item.get("runAtMs"),
                "status": item.get("status"),
                "deliveryStatus": item.get("deliveryStatus"),
                "error": item.get("error"),
                "sessionKey": session_key,
                "sessionId": session_id,
                "session": session_analysis_to_dict(analysis),
                "compensationVerdict": compensation,
                "sourcePath": item.get("_path"),
            }
        )
    return results


def session_analysis_to_dict(item: SessionAnalysis | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "sessionKey": item.session_key,
        "sessionId": item.session_id,
        "agent": item.agent,
        "registryStatus": item.registry_status,
        "actualStatus": item.actual_status,
        "verdict": item.verdict,
        "lastTimestamp": item.last_timestamp,
        "evidence": item.evidence,
        "finalText": item.final_text,
    }


def incident_to_dict(item: Incident) -> dict[str, Any]:
    return {
        "runId": item.run_id,
        "timestamp": item.timestamp,
        "childSessionKey": item.child_session_key,
        "requesterSessionKey": item.requester_session_key,
        "retries": item.retries,
        "endedAgoSeconds": item.ended_ago_seconds,
        "failedAttempts": item.failed_attempts,
        "errors": item.errors,
        "errorTimestamps": item.error_timestamps,
        "errorTypes": item.error_types,
        "source": item.source,
        "session": session_analysis_to_dict(item.session),
    }


def build_report(incidents: list[Incident], cron_entries: list[dict[str, Any]], since: datetime | None) -> dict[str, Any]:
    delivered_runs = 0
    failed_visible_runs = 0
    for entry in cron_entries:
        if entry.get("action") != "finished":
            continue
        status = entry.get("deliveryStatus")
        if status == "delivered":
            delivered_runs += 1
        elif status in {"unknown", "not-delivered"} and entry.get("sessionId"):
            failed_visible_runs += 1

    failure_attempts = sum(item.failed_attempts for item in incidents)
    give_up_incidents = sum(1 for item in incidents if item.source == "gateway_give_up")
    verdict_counter = Counter()
    session_status_counter = Counter()
    error_counter = Counter()
    for item in incidents:
        for error_type in item.error_types:
            error_counter[error_type] += 1
        if item.session:
            verdict_counter[item.session.verdict] += 1
            session_status_counter[item.session.actual_status] += 1
        else:
            verdict_counter["unknown"] += 1

    denom = delivered_runs + failure_attempts
    attempt_success_rate = round(delivered_runs / denom, 4) if denom else None
    run_denom = delivered_runs + failed_visible_runs
    run_success_rate = round(delivered_runs / run_denom, 4) if run_denom else None

    return {
        "generatedAt": iso_now(),
        "windowStart": since.isoformat(timespec="seconds") if since else None,
        "metrics": {
            "announceFailureIncidents": len(incidents),
            "announceGiveUps": give_up_incidents,
            "announceFailureAttempts": failure_attempts,
            "deliveredRuns": delivered_runs,
            "failedVisibleRuns": failed_visible_runs,
            "announceAttemptSuccessRate": attempt_success_rate,
            "visibleRunDeliverySuccessRate": run_success_rate,
            "incidentVerdicts": dict(verdict_counter),
            "actualSessionStatuses": dict(session_status_counter),
            "errorTypes": dict(error_counter),
        },
        "incidents": [incident_to_dict(item) for item in incidents],
    }


def patch_jobs_state(jobs_state_path: Path, cron_candidates: list[dict[str, Any]], write: bool) -> dict[str, Any]:
    if not jobs_state_path.exists():
        return {"updated": 0, "skipped": len(cron_candidates), "reason": "jobs-state-missing"}

    data = json.loads(jobs_state_path.read_text(encoding="utf-8"))
    jobs = data.get("jobs") or {}
    updated = 0
    skipped = 0
    notes: list[str] = []

    for item in cron_candidates:
        if item.get("compensationVerdict") != "announce_timeout_but_completed":
            skipped += 1
            continue
        job_id = item.get("jobId")
        run_at_ms = item.get("runAtMs")
        job_entry = jobs.get(job_id)
        if not isinstance(job_entry, dict):
            skipped += 1
            notes.append(f"missing-job:{job_id}")
            continue
        state = job_entry.get("state")
        if not isinstance(state, dict):
            skipped += 1
            notes.append(f"missing-state:{job_id}")
            continue
        if state.get("lastRunAtMs") != run_at_ms:
            skipped += 1
            notes.append(f"run-mismatch:{job_id}")
            continue
        state["lastRunStatus"] = "ok"
        state["lastStatus"] = "ok"
        state["lastDeliveryStatus"] = f"compensated:{item.get('deliveryStatus') or 'unknown'}"
        state["lastDelivered"] = False
        state["consecutiveErrors"] = 0
        state.pop("lastError", None)
        state.pop("lastErrorReason", None)
        state["lastCompensation"] = {
            "kind": "announce_timeout_but_completed",
            "compensatedAt": iso_now(),
            "sessionId": item.get("sessionId"),
            "sessionKey": item.get("sessionKey"),
            "sourcePath": item.get("sourcePath"),
        }
        updated += 1

    if write and updated:
        backup = jobs_state_path.with_suffix(jobs_state_path.suffix + f".bak.{datetime.now().strftime('%Y%m%d%H%M%S')}")
        backup.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        jobs_state_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        notes.append(f"backup={backup}")

    return {"updated": updated, "skipped": skipped, "notes": notes, "write": write}


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Monitor and compensate Hermes gateway announce timeouts.")
    parser.add_argument("command", choices=["report", "compensate"], nargs="?", default="report")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    parser.add_argument("--gateway-log", type=Path, default=DEFAULT_GATEWAY_LOG)
    parser.add_argument("--gateway-err-log", type=Path, default=DEFAULT_GATEWAY_ERR_LOG)
    parser.add_argument("--cron-runs-dir", type=Path, default=DEFAULT_CRON_RUNS_DIR)
    parser.add_argument("--jobs-state", type=Path, default=DEFAULT_CRON_JOBS_STATE)
    parser.add_argument("--since-hours", type=float, default=24.0)
    parser.add_argument("--json", action="store_true", help="Print JSON instead of human-readable output")
    parser.add_argument("--append-ledger", type=Path, default=None, help="Append report/compensation result to JSONL ledger")
    parser.add_argument("--write-jobs-state", action="store_true", help="Patch cron/jobs-state.json when compensation verdict is announce_timeout_but_completed")
    return parser.parse_args(argv)


def human_print_report(report: dict[str, Any], cron_candidates: list[dict[str, Any]]) -> None:
    metrics = report["metrics"]
    print("# Gateway announce monitor")
    print(f"generated_at: {report['generatedAt']}")
    if report.get("windowStart"):
        print(f"window_start: {report['windowStart']}")
    print()
    print("## Metrics")
    for key in [
        "announceFailureIncidents",
        "announceGiveUps",
        "announceFailureAttempts",
        "deliveredRuns",
        "failedVisibleRuns",
        "announceAttemptSuccessRate",
        "visibleRunDeliverySuccessRate",
    ]:
        print(f"- {key}: {metrics.get(key)}")
    print(f"- incidentVerdicts: {json.dumps(metrics.get('incidentVerdicts', {}), ensure_ascii=False)}")
    print(f"- actualSessionStatuses: {json.dumps(metrics.get('actualSessionStatuses', {}), ensure_ascii=False)}")
    print(f"- errorTypes: {json.dumps(metrics.get('errorTypes', {}), ensure_ascii=False)}")
    print()
    print("## Failed announce incidents")
    for item in report["incidents"]:
        session = item.get("session") or {}
        print(
            f"- {item['timestamp']} run={item['runId']} retries={item['retries']} "
            f"session_status={session.get('actualStatus')} verdict={session.get('verdict')} "
            f"errors={','.join(item.get('errorTypes') or []) or '-'}"
        )
    print()
    print("## Cron compensation candidates")
    if not cron_candidates:
        print("- none")
        return
    for item in cron_candidates:
        session = item.get("session") or {}
        print(
            f"- job={item.get('jobId')} runAtMs={item.get('runAtMs')} status={item.get('status')} "
            f"delivery={item.get('deliveryStatus')} verdict={item.get('compensationVerdict')} "
            f"session_status={session.get('actualStatus')} session_id={item.get('sessionId')}"
        )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    since = datetime.now().astimezone() - timedelta(hours=args.since_hours) if args.since_hours is not None else None

    incidents = parse_incidents(args.gateway_log, args.gateway_err_log, since)
    attach_session_analysis(incidents, args.state_dir)
    cron_entries = load_cron_entries(args.cron_runs_dir, since)
    cron_candidates = analyze_cron_candidates(cron_entries, args.state_dir)
    report = build_report(incidents, cron_entries, since)

    payload: dict[str, Any]
    if args.command == "compensate":
        patch_result = patch_jobs_state(args.jobs_state, cron_candidates, write=args.write_jobs_state)
        payload = {
            "generatedAt": report["generatedAt"],
            "windowStart": report.get("windowStart"),
            "incidents": report["incidents"],
            "cronCompensationCandidates": cron_candidates,
            "patchJobsState": patch_result,
        }
    else:
        payload = {
            "generatedAt": report["generatedAt"],
            "windowStart": report.get("windowStart"),
            "metrics": report["metrics"],
            "incidents": report["incidents"],
            "cronCompensationCandidates": cron_candidates,
        }

    if args.append_ledger:
        append_jsonl(args.append_ledger, payload)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        human_print_report(report, cron_candidates)
        if args.command == "compensate":
            print()
            print("## Patch jobs-state")
            print(json.dumps(payload["patchJobsState"], ensure_ascii=False, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
