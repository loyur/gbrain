#!/usr/bin/env python3
"""Cron failure heal watcher for Hermes cron jobs.

The watcher scans enabled jobs from ~/.hermes/cron/jobs.json, inspects their recent run
history, classifies recoverable failures, and applies a conservative retry / suspension
policy. It is intended to run from cron itself, so all logs are emitted to stdout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import os

WORKSPACE = Path("/Users/loyuruan/.hermes")
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))
USER_HOME = WORKSPACE.parents[1]

from skills.rainevo.heal.cron_failure_modes import classify_failure_text, retry_write_operation

CRON_JOBS_PATH = Path.home() / ".hermes" / "cron" / "jobs.json"
CRON_OUTPUT_PATH = Path.home() / ".hermes" / "cron" / "output"
TASK_REGISTRY_PATH = WORKSPACE / "任务管理.md"
STATE_PATH = WORKSPACE / "state" / "cron_heal_state.json"
CRON_HEALTH_PATH = WORKSPACE / "state" / "cron_health.json"
RUN_HISTORY_LIMIT = 5
LOG_TAIL_LINES = 300
EXEC_LOG_STALE_GRACE_SECONDS = 5
HERMES_TIMEOUT_SECONDS = 30
HERMES_BIN = os.environ.get("HERMES_BIN", "/Users/loyuruan/.local/bin/hermes")
CODEX_BIN = os.environ.get("CODEX_BIN", "/opt/homebrew/bin/codex")
CODEX_REPAIR_TIMEOUT_SECONDS = 600
NATIVE_RETRY_GRACE_SECONDS = 120
HEAL_DEDUP_SECONDS = 300
ALERT_DEDUP_SECONDS = 300
SUCCESS_RESET_THRESHOLD = 3
RETRY_DELAYS_SECONDS = {1: 60, 2: 300}
MAX_FAILURES_BEFORE_SUSPEND = 3
MAX_AUTO_HEAL_ATTEMPTS_PER_JOB = 1

CRAWLER_JOB_IDS: frozenset[str] = frozenset({
    "crawl-01-midnight",
    "crawl-02-morning",
    "crawl-03-noon",
    "crawl-04-post-market",
    "crawl-05-evening",
})
LOCAL_TZ = ZoneInfo("Asia/Shanghai")

# Backwards-compatible name for older tests/imports. Policy decisions below no
# longer use a hard blacklist.
RETRY_BLACKLIST = CRAWLER_JOB_IDS

AUTO_REPAIR_PATTERNS: dict[str, list[str]] = {
    "network_transient": [
        "connection refused",
        "dns",
        "timeout",
        "timed out",
        "temporary failure",
        "econnrefused",
        "etimedout",
        "enotfound",
    ],
    "rate_limit": [
        "rate limit",
        "too many requests",
        "429",
    ],
    "model_error": [
        "provider error",
        "overloaded",
        "model_error",
    ],
    "delivery_error": [
        "axioserror",
        "request failed with status code",
        "bad request",
        "delivery",
        "feishu",
    ],
}

NON_REPAIR_PATTERNS: dict[str, list[str]] = {
    "script_bug": [
        "traceback",
        "syntaxerror",
    ],
    "auth_failure": [
        "401",
        "403",
        "unauthorized",
        "认证失败",
        "authentication failed",
        "permission denied",
    ],
    "infra_failure": [
        "no space",
        "disk full",
    ],
    "config_parse_error": [
        "jsondecodeerror",
        "yamlerror",
        "parsererror",
        "while parsing",
    ],
}

HEALABLE_ERROR_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ModuleNotFoundError", re.compile(r"ModuleNotFoundError:\s+No module named ['\"]([^'\"]+)['\"]", re.I)),
    ("ImportError", re.compile(r"(?:ImportError:\s+No module named|No module named) ['\"]([^'\"]+)['\"]", re.I)),
    ("ConnectionError", re.compile(r"(ConnectionError|OperationalError|psycopg2\.OperationalError|could not connect|connection refused|database .*connection|pg_isready)", re.I)),
    ("FileNotFoundError", re.compile(r"FileNotFoundError:\s+\[Errno 2\]\s+No such file or directory:\s+['\"]([^'\"]+)['\"]", re.I)),
    ("FileNotFoundError", re.compile(r"can't open file ['\"]([^'\"]+)['\"].*No such file or directory", re.I)),
    ("FileNotFoundError", re.compile(r"(?:No such file or directory|cannot find (?:file|directory))[:\s]+['\"]([^'\"]+)['\"]", re.I)),
    ("CommandNotFound", re.compile(r"(?:command not found|not found):\s*([^\s]+)", re.I)),
    ("script_bug", re.compile(r"\bTraceback \(most recent call last\):", re.I)),
]

NON_HEALABLE_ERROR_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("SyntaxError", re.compile(r"\bSyntaxError\b", re.I)),
    ("ConfigParseError", re.compile(r"(JSONDecodeError|YAMLError|ParserError|while parsing|Expecting value)", re.I)),
    ("AuthError", re.compile(r"(PermissionError|permission denied|unauthorized|authentication failed|forbidden|\b40[13]\b)", re.I)),
]


@dataclass
class RunRecord:
    """Normalized cron run record from cron output files or jobs.json metadata."""

    status: str
    summary: str
    duration_ms: int | None
    completed_at_ms: int | None
    raw: dict[str, Any]


@dataclass
class ManagedTask:
    """Legacy system-crontab task entry parsed from the removed task registry."""

    task_id: str
    name: str
    schedule: str
    command_summary: str
    log_path: str
    status: str


@dataclass
class FailureClassification:
    """Result of classifying a failed run."""

    trigger: str  # retry | alert | ignore
    failure_type: str | None
    reason: str
    failure_class: str | None = None


@dataclass(frozen=True)
class HealPolicy:
    """Per-job policy for retry, suspension, and degraded-signal handling."""

    retry_allowed: bool = True
    suspend_after: int | None = MAX_FAILURES_BEFORE_SUSPEND
    degraded_is_success: bool = False
    auto_unfreeze_on_healthy: bool = True
    alert_on_failure: bool = True


@dataclass
class ExtractedError:
    """Error type and optional detail extracted from failed cron output."""

    error_type: str
    detail: str | None
    healable: bool


@dataclass
class LogInspection:
    """Health signal extracted from the most recent system crontab log tail."""

    healthy: bool
    failure_type: str | None
    error_summary: str | None
    log_path: Path | None
    checked_lines: int
    status: str = "healthy"
    evidence: str | None = None


@dataclass
class HealResult:
    """Result of one automatic heal attempt."""

    attempted: bool
    success: bool
    action: str
    reason: str


@dataclass(frozen=True)
class CrawlerSlot:
    """Expected Hermes crawler cron slot."""

    job_id: str
    expected_time: str
    weekdays_only: bool = False


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return now_utc().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def log(message: str) -> None:
    print(f"[{iso_now()}] {message}", flush=True)


def default_state() -> dict[str, Any]:
    return {
        "jobs": {},
        "crontab_jobs": {},
        "stats": {
            "total_scans": 0,
            "total_crontab_scans": 0,
            "total_heals": 0,
            "total_suspensions": 0,
            "last_scan_time": None,
        },
    }


def default_job_state() -> dict[str, Any]:
    return {
        "consecutive_failures": 0,
        "last_failure_type": None,
        "last_heal_time": None,
        "last_alert_time": None,
        "last_alert_key": None,
        "heal_attempts": [],
        "suspended": False,
        "suspended_at": None,
        "suspended_reason": None,
        "total_heals": 0,
        "last_success_time": None,
    }


def default_crontab_job_state() -> dict[str, Any]:
    return {
        "consecutive_failures": 0,
        "last_failure_type": None,
        "last_error": None,
        "last_error_at": None,
        "last_alert_time": None,
        "last_alert_key": None,
        "last_success_time": None,
        "last_check_time": None,
        "last_trigger": None,
        "healthy": None,
        "suspended": False,
        "suspended_at": None,
        "suspended_reason": None,
        "total_heals": 0,
        "log_path": None,
        "resolved_log_path": None,
        "status": None,
        "schedule": None,
    }


def load_json_file(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_all_jobs() -> list[dict[str, Any]]:
    data = load_json_file(CRON_JOBS_PATH)
    jobs = data.get("jobs", data if isinstance(data, list) else [])
    if not isinstance(jobs, list):
        raise ValueError(f"Invalid cron jobs format in {CRON_JOBS_PATH}")
    return [job for job in jobs if isinstance(job, dict) and job.get("id")]


def load_enabled_jobs() -> list[dict[str, Any]]:
    jobs = load_all_jobs()
    return [job for job in jobs if job.get("enabled") is True and job.get("id")]


def _clean_markdown_cell(value: str) -> str:
    value = value.strip()
    if value.startswith("`") and value.endswith("`") and len(value) >= 2:
        value = value[1:-1]
    return value.replace("\\|", "|").strip()


def parse_task_registry_table(text: str) -> list[ManagedTask]:
    """Parse task rows from the markdown registry table.

    The registry has several markdown tables; only rows with the expected six
    columns are treated as managed task entries.
    """
    tasks: list[ManagedTask] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or not stripped.endswith("|"):
            continue
        cells = [_clean_markdown_cell(cell) for cell in stripped.strip("|").split("|")]
        if len(cells) < 6:
            continue
        task_id, name, schedule, command_summary, log_path, status = cells[:6]
        if task_id in {"ID", "---"} or set(task_id) <= {"-"}:
            continue
        if not task_id or not schedule or not log_path:
            continue
        tasks.append(
            ManagedTask(
                task_id=task_id,
                name=name,
                schedule=schedule,
                command_summary=command_summary,
                log_path=log_path,
                status=status,
            )
        )
    return tasks


def load_managed_tasks() -> list[ManagedTask]:
    if not TASK_REGISTRY_PATH.exists():
        return []
    with TASK_REGISTRY_PATH.open("r", encoding="utf-8") as handle:
        return parse_task_registry_table(handle.read())


def is_crontab_active_task(task: ManagedTask) -> bool:
    return "crontab-active" in task.status.lower()


def read_system_crontab() -> tuple[str, str | None]:
    """Read the current user crontab for presence checks only."""
    try:
        completed = subprocess.run(
            ["crontab", "-l"],
            cwd=str(WORKSPACE),
            text=True,
            capture_output=True,
            timeout=HERMES_TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return "", str(exc)

    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout or "crontab -l failed").strip()
        if "no crontab" in message.lower():
            return "", None
        return "", message
    return completed.stdout, None


def _backup_corrupt_state(error: Exception) -> None:
    """Back up a corrupted state file before resetting, so data is not lost."""
    if not STATE_PATH.exists():
        return
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = STATE_PATH.with_suffix(f".json.corrupt_{ts}")
    try:
        STATE_PATH.rename(backup)
        log(f"Backed up corrupt state to {backup}")
    except OSError:
        pass


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return default_state()
    try:
        state = load_json_file(STATE_PATH)
    except (OSError, json.JSONDecodeError) as exc:
        log(f"WARN failed to read state file {STATE_PATH}: {exc}; backing up corrupt file")
        _backup_corrupt_state(exc)
        return default_state()

    if not isinstance(state, dict):
        log(f"WARN state file is not a dict, backing up and resetting")
        _backup_corrupt_state(ValueError("state is not a dict"))
        return default_state()
    state.setdefault("jobs", {})
    state.setdefault("crontab_jobs", {})
    state.setdefault("stats", {})
    stats = state["stats"]
    stats.setdefault("total_scans", 0)
    stats.setdefault("total_crontab_scans", 0)
    stats.setdefault("total_heals", 0)
    stats.setdefault("total_suspensions", 0)
    stats.setdefault("last_scan_time", None)
    return state


def save_state(state: dict[str, Any], dry_run: bool) -> None:
    if dry_run:
        log("DRY-RUN state file not written")
        return

    def write_once() -> None:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = STATE_PATH.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        tmp_path.replace(STATE_PATH)

    retry_write_operation(
        write_once,
        attempts=3,
        delay_seconds=5,
        on_retry=lambda attempt, exc: log(
            f"WARN state write failed attempt={attempt}/3 error={exc}; retrying in 5s"
        ),
    )


def ensure_job_state(state: dict[str, Any], job_id: str) -> dict[str, Any]:
    jobs_state = state.setdefault("jobs", {})
    existing = jobs_state.get(job_id)
    if not isinstance(existing, dict):
        existing = default_job_state()
        jobs_state[job_id] = existing
    defaults = default_job_state()
    for key, value in defaults.items():
        existing.setdefault(key, value)
    if not isinstance(existing.get("heal_attempts"), list):
        existing["heal_attempts"] = []
    return existing


def ensure_crontab_job_state(state: dict[str, Any], job_id: str) -> dict[str, Any]:
    jobs_state = state.setdefault("crontab_jobs", {})
    existing = jobs_state.get(job_id)
    if not isinstance(existing, dict):
        existing = default_crontab_job_state()
        jobs_state[job_id] = existing
    defaults = default_crontab_job_state()
    for key, value in defaults.items():
        existing.setdefault(key, value)
    return existing


def run_hermes_command(args: list[str]) -> subprocess.CompletedProcess[str]:
    command = [HERMES_BIN, *args[1:]] if args and args[0] == "hermes" else args
    return subprocess.run(
        command,
        cwd=str(WORKSPACE),
        text=True,
        capture_output=True,
        timeout=HERMES_TIMEOUT_SECONDS,
        check=False,
    )


def build_alert_key(failure_type: str | None, reason: str) -> str:
    normalized_reason = " ".join((reason or "").split())
    evidence_hash = hashlib.sha256(normalized_reason.encode("utf-8")).hexdigest()[:12]
    return f"{failure_type or 'unknown'}:{evidence_hash}"


def should_skip_duplicate_alert(job_state: dict[str, Any], alert_key: str) -> bool:
    if job_state.get("last_alert_key") != alert_key:
        return False
    last_alert = parse_iso_datetime(job_state.get("last_alert_time"))
    if not last_alert:
        return False
    elapsed = (now_utc() - last_alert).total_seconds()
    return elapsed < ALERT_DEDUP_SECONDS


def notify_master(message: str, dry_run: bool) -> bool:
    if dry_run:
        log(f"DRY-RUN would notify master: {message[:300]}")
        return True
    log(f"INFO master alert notification skipped in-script: delivery moved to job-level hermes-weixin; message={message[:300]}")
    return True


def notify_non_repairable_alert(
    job_state: dict[str, Any],
    *,
    source: str,
    job_id: str,
    job_name: str,
    failure_type: str | None,
    reason: str,
    dry_run: bool,
    extra: dict[str, str | None] | None = None,
) -> None:
    alert_key = build_alert_key(failure_type, reason)
    if should_skip_duplicate_alert(job_state, alert_key):
        log(f"ALERT {source}={job_id} notification skipped: duplicate within last 5 minutes")
        return

    lines = [
        "[cron-heal-watcher] non-healable failure requires manual intervention",
        f"time={iso_now()}",
        f"source={source}",
        f"job_id={job_id}",
        f"name={job_name}",
        f"type={failure_type or 'unknown'}",
        f"reason={reason or 'no reason provided'}",
    ]
    if extra:
        lines.extend(f"{key}={value}" for key, value in extra.items() if value)

    if notify_master("\n".join(lines), dry_run):
        job_state["last_alert_time"] = iso_now()
        job_state["last_alert_key"] = alert_key


def check_cron_store_parseable() -> bool:
    """Check whether Hermes can parse the cron store before scanning jobs."""
    try:
        result = subprocess.run(
            [HERMES_BIN, "cron", "list"],
            cwd=str(WORKSPACE),
            capture_output=True,
            text=True,
            timeout=HERMES_TIMEOUT_SECONDS,
            check=False,
        )
    except Exception as exc:
        log(f"ERROR CRON_STORE_CHECK_FAIL: {exc}")
        return False

    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    combined = f"{stdout}\n{stderr}".lower()
    if result.returncode != 0 or not stdout or "error" in stderr.lower() or "unavailable" in combined:
        detail = (stderr or stdout or "empty output").replace("\n", " ")[:500]
        log(
            "ERROR CRON_STORE_FAIL: cron list failed or empty, "
            f"cron/jobs.json may be damaged; exit={result.returncode} detail={detail}"
        )
        return False
    return True


def extract_json_object(output: str) -> dict[str, Any] | None:
    """Extract the JSON payload from Hermes output that may include warnings."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\{]", output):
        candidate = output[match.start() :].lstrip()
        try:
            parsed, _ = decoder.raw_decode(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def fetch_job_diagnostic(job_id: str) -> str:
    """Fetch the diagnostic field from `hermes cron show <id>` for deeper error info."""
    try:
        completed = run_hermes_command(["hermes", "cron", "show", job_id])
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"WARN job={job_id} cron show failed: {exc}")
        return ""
    combined = f"{completed.stdout}\n{completed.stderr}"
    if completed.returncode != 0:
        return ""
    for line in combined.splitlines():
        stripped = line.strip()
        if stripped.startswith("diagnostic:") and len(stripped) > len("diagnostic:"):
            diag = stripped.split("diagnostic:", 1)[1].strip()
            if diag and diag != "-":
                return diag
    return ""


def fetch_recent_runs(job_id: str) -> list[RunRecord]:
    """Compatibility wrapper for callers that only have a job id."""

    try:
        job = next(job for job in load_all_jobs() if str(job.get("id")) == job_id)
    except (OSError, json.JSONDecodeError, ValueError, StopIteration) as exc:
        log(f"WARN job={job_id} failed to load local cron run evidence: {exc}")
        return []
    return fetch_recent_runs_from_store(job)




def is_recently_completed(run: RunRecord) -> bool:
    if not run.completed_at_ms:
        return False
    age_seconds = time.time() - (run.completed_at_ms / 1000)
    return 0 <= age_seconds < NATIVE_RETRY_GRACE_SECONDS


def has_pattern(text: str, patterns: list[str]) -> bool:
    lower_text = text.lower()
    return any(pattern.lower() in lower_text for pattern in patterns)


def is_crawler_job(job_id: str) -> bool:
    return job_id in CRAWLER_JOB_IDS or job_id.startswith("crawl-")


def get_heal_policy(job_id: str) -> HealPolicy:
    if is_crawler_job(job_id):
        return HealPolicy(
            retry_allowed=False,
            suspend_after=None,
            degraded_is_success=True,
            auto_unfreeze_on_healthy=True,
            alert_on_failure=True,
        )
    return HealPolicy()


def classify_failure_class(failure_type: str | None, reason: str = "") -> str:
    text = f"{failure_type or ''}\n{reason or ''}".lower()
    if any(marker in text for marker in ("auth", "config", "token", "jsondecode", "yaml", "parser")):
        return "config"
    if any(marker in text for marker in ("traceback", "syntax", "module", "import", "filenotfound", "runtime_error")):
        return "code_or_schema"
    if any(marker in text for marker in ("delivery", "feishu", "axios", "bad request")):
        return "delivery_only"
    if any(marker in text for marker in ("timeout", "timed out", "429", "rate_limit", "connection", "network")):
        return "transient"
    if any(marker in text for marker in ("degraded", "crawler_degraded")):
        return "degraded"
    return "core_failure"


def extract_error_type(error_msg: str) -> ExtractedError:
    """Extract a known error type from cron failure output."""
    for error_type, pattern in NON_HEALABLE_ERROR_PATTERNS:
        match = pattern.search(error_msg)
        if match:
            return ExtractedError(error_type, match.group(0), False)

    for error_type, pattern in HEALABLE_ERROR_PATTERNS:
        match = pattern.search(error_msg)
        if match:
            detail = match.group(1) if match.groups() else match.group(0)
            return ExtractedError(error_type, detail, True)

    return ExtractedError("UnknownError", None, False)


def verify_job_run(job_id: str) -> bool:
    try:
        completed = run_hermes_command(["hermes", "cron", "run", job_id])
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"[HEAL] job={job_id} verify=hermes cron run result=fail reason={exc}")
        return False
    output = f"{completed.stdout}\n{completed.stderr}".strip()
    if completed.returncode != 0:
        log(f"[HEAL] job={job_id} verify=hermes cron run result=fail output={output[:300]}")
        return False
    return True


def _job_completed_at_ms(job: dict[str, Any]) -> int | None:
    completed_at = parse_iso_datetime(str(job.get("last_run_at") or ""))
    if completed_at is None:
        return None
    return int(completed_at.timestamp() * 1000)


def _summary_from_job_metadata(job: dict[str, Any]) -> str:
    parts = [
        str(job.get("last_error") or "").strip(),
        str(job.get("last_delivery_error") or "").strip(),
        str(job.get("diagnostic") or "").strip(),
    ]
    return "\n".join(part for part in parts if part) or "jobs.json metadata"


def _summarize_output(content: str) -> str:
    stripped = content.strip()
    if not stripped:
        return "[empty output]"
    lines = [line.rstrip() for line in stripped.splitlines()[:80]]
    summary = "\n".join(lines).strip()
    if len(summary) > 4000:
        return summary[:4000] + "\n[truncated]"
    return summary


def _infer_status_from_output(content: str, fallback_status: str | None) -> str:
    normalized_fallback = (fallback_status or "").strip().lower()
    stripped = content.strip()
    if not stripped or stripped == "[SILENT]":
        return "error"
    lowered = stripped.lower()
    if stripped and re.search(r"\b(traceback|exception|error|failed|exit=[1-9]\d*)\b", lowered):
        return "error"
    if ">>" in stripped and not re.search(r"\d{4}-\d{2}-\d{2}|\d{2}:\d{2}:\d{2}", stripped):
        return "error"
    if normalized_fallback:
        return normalized_fallback
    return "ok"


def fetch_recent_runs_from_store(job: dict[str, Any]) -> list[RunRecord]:
    """Read recent run evidence from Hermes cron output files and jobs.json.

    `hermes cron runs` is not a supported CLI command in this Hermes install;
    output artifacts plus job metadata are the canonical local evidence.
    """

    job_id = str(job["id"])
    output_dir = CRON_OUTPUT_PATH / job_id
    records: list[RunRecord] = []
    output_files = sorted(
        output_dir.glob("*.md"),
        key=lambda candidate: candidate.stat().st_mtime,
        reverse=True,
    )[:RUN_HISTORY_LIMIT]

    for index, output_file in enumerate(output_files):
        try:
            content = output_file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log(f"WARN job={job_id} failed to read cron output {output_file}: {exc}")
            continue
        fallback_status = str(job.get("last_status") or "") if index == 0 else None
        records.append(
            RunRecord(
                status=_infer_status_from_output(content, fallback_status),
                summary=_summarize_output(content),
                duration_ms=None,
                completed_at_ms=int(output_file.stat().st_mtime * 1000),
                raw={"source": "cron_output", "path": str(output_file)},
            )
        )

    if records:
        return records

    completed_at_ms = _job_completed_at_ms(job)
    if completed_at_ms is None:
        return []
    return [
        RunRecord(
            status=str(job.get("last_status") or "unknown").lower(),
            summary=_summary_from_job_metadata(job),
            duration_ms=None,
            completed_at_ms=completed_at_ms,
            raw={"source": "jobs_json", "id": job_id},
        )
    ]






def build_codex_repair_prompt(job_name: str, job_id: str, error_summary: str, diagnostic: str) -> str:
    diagnostic_section = diagnostic.strip() or "(none)"
    return (
        "你是 Codex CLI，正在由 Hermes 自愈机制调用。发现 cron job 失败后，请修复问题并提交 commit。\n\n"
        "## 目标\n"
        f"修复 Hermes cron job 失败：{job_name} ({job_id})。\n\n"
        "## 证据\n"
        f"错误摘要：\n{error_summary[:4000]}\n\n"
        f"诊断信息：\n{diagnostic_section[:4000]}\n\n"
        "## 必须遵守\n"
        "1. 只处理该 cron job 的直接根因，保护无关未提交改动。\n"
        "2. 高后果项（权限、密钥/provider、SQL/迁移、删除/清理、重启、实盘、对外发送）先 BLOCKED，不得直接执行。\n"
        "3. 做最小修复；最后一次改动后执行 fresh verification。\n"
        "4. 必须执行 `scripts/review_gate.sh --uncommitted`；必要时设置 CODEX_REVIEW_PATHS/CODEX_REVIEW_AUTO_COMMIT_PATHS 限定本次改动文件。\n"
        "5. review gate 失败则修复后重跑，不得跳过。\n"
        "6. gate 通过后 commit，commit message 使用 `fix(self-heal): repair <job-name>` 风格。\n"
        "7. 终态以 DONE / DONE_WITH_CONCERNS / BLOCKED 开头，包含验证命令、review gate 结果和 commit hash；如未提交说明原因。\n"
    )


def run_review_gate_after_codex(job_id: str) -> tuple[bool, str]:
    review_script = WORKSPACE / "scripts" / "review_gate.sh"
    if not review_script.exists():
        return False, f"missing review gate: {review_script}"
    try:
        completed = subprocess.run(
            [str(review_script), "--uncommitted"],
            cwd=str(WORKSPACE),
            text=True,
            capture_output=True,
            timeout=CODEX_REPAIR_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"review gate timed out after {CODEX_REPAIR_TIMEOUT_SECONDS}s"
    except OSError as exc:
        return False, f"failed to run review gate: {exc}"

    output = f"{completed.stdout}\n{completed.stderr}".strip()
    if completed.returncode != 0:
        return False, f"review gate exit={completed.returncode} output={output[:500]}"
    return True, output[:500] or "review gate passed"


def attempt_codex_repair(
    job_name: str,
    job_id: str,
    error_summary: str,
    diagnostic: str,
    dry_run: bool,
    verify_cron_job: bool = True,
) -> HealResult:
    action = "codex repair + review gate + commit"
    prompt = build_codex_repair_prompt(job_name, job_id, error_summary, diagnostic)
    command = [
        CODEX_BIN,
        "exec",
        "-C",
        str(WORKSPACE),
        "--sandbox",
        "danger-full-access",
        "--ask-for-approval",
        "never",
        prompt,
    ]
    if dry_run:
        log(f"DRY-RUN job={job_id} would run Codex repair, review gate, and commit")
        return HealResult(False, False, action, "dry-run")

    log(f"[HEAL] job={job_id} action={action} dispatch=codex exec")
    try:
        completed = subprocess.run(
            command,
            cwd=str(WORKSPACE),
            text=True,
            capture_output=True,
            timeout=CODEX_REPAIR_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        reason = f"codex dispatch timed out after {CODEX_REPAIR_TIMEOUT_SECONDS}s"
        log(f"[HEAL] job={job_id} action={action} result=fail reason={reason}")
        return HealResult(True, False, action, reason)
    except OSError as exc:
        reason = f"failed to start codex dispatch: {exc}"
        log(f"[HEAL] job={job_id} action={action} result=fail reason={reason}")
        return HealResult(True, False, action, reason)

    output = f"{completed.stdout}\n{completed.stderr}".strip()
    if completed.returncode != 0:
        reason = f"codex dispatch exit={completed.returncode} output={output[:500]}"
        log(f"[HEAL] job={job_id} action={action} result=fail reason={reason}")
        return HealResult(True, False, action, reason)

    if verify_cron_job and not verify_job_run(job_id):
        reason = f"codex completed, but local cron verification failed; output={output[:500]}"
        log(f"[HEAL] job={job_id} action={action} result=fail reason={reason}")
        return HealResult(True, False, action, reason)

    review_ok, review_reason = run_review_gate_after_codex(job_id)
    if not review_ok:
        reason = f"codex completed and local cron verification passed, but {review_reason}"
        log(f"[HEAL] job={job_id} action={action} result=fail reason={reason}")
        return HealResult(True, False, action, reason)

    verification = "local cron verification passed" if verify_cron_job else "cron run verification skipped for system crontab task"
    reason = (output[:300] or "codex completed") + f"; {verification}; review_gate={review_reason[:200]}"
    log(f"[HEAL] job={job_id} action={action} result=ok output={reason}")
    return HealResult(True, True, action, reason)


def has_exhausted_heal_attempts(job_state: dict[str, Any]) -> bool:
    attempts = job_state.get("heal_attempts")
    if not isinstance(attempts, list):
        return False
    attempted_count = sum(1 for attempt in attempts if isinstance(attempt, dict) and attempt.get("attempted"))
    return attempted_count >= MAX_AUTO_HEAL_ATTEMPTS_PER_JOB


def has_recorded_heal_marker(job_state: dict[str, Any], error_type: str) -> bool:
    attempts = job_state.get("heal_attempts")
    if not isinstance(attempts, list):
        return False
    return any(
        isinstance(attempt, dict)
        and attempt.get("error_type") == error_type
        and attempt.get("attempted") is False
        for attempt in attempts
    )


def record_heal_attempt(
    job_state: dict[str, Any],
    job_name: str,
    error_type: str,
    heal_result: HealResult,
) -> None:
    attempts = job_state.setdefault("heal_attempts", [])
    if not isinstance(attempts, list):
        attempts = []
        job_state["heal_attempts"] = attempts
    attempts.append(
        {
            "time": iso_now(),
            "job": job_name,
            "error_type": error_type,
            "action": heal_result.action,
            "attempted": heal_result.attempted,
            "success": heal_result.success,
            "reason": heal_result.reason,
        }
    )


def classify_run(job_id: str, run: RunRecord, diagnostic: str = "") -> FailureClassification:
    # Combine summary with diagnostic for richer pattern matching.
    summary = run.summary or ""
    full_text = f"{summary}\n{diagnostic}".strip() if diagnostic else summary
    status = (run.status or "").lower()

    # crawl jobs may legitimately produce zero items; only non-ok status is treated
    # as a failure. This guard prevents future item-count heuristics from affecting
    # crawl jobs.
    if job_id.startswith("crawl-") and status == "ok":
        return FailureClassification("ignore", None, "crawl job status ok")

    if status == "ok":
        return FailureClassification("ignore", None, "status ok")

    failure_mode = classify_failure_text(full_text, status)
    if failure_mode.mode == "auxiliary_operation_failure":
        return FailureClassification(
            "ignore",
            "auxiliary_operation_failure",
            failure_mode.reason,
            "delivery_only",
        )

    policy = get_heal_policy(job_id)
    if not policy.retry_allowed:
        fallback_type = failure_mode.mode if failure_mode.mode != "ok" else status or "unknown_failure"
        failure_class = classify_failure_class(fallback_type, full_text)
        return FailureClassification(
            "alert" if policy.alert_on_failure else "ignore",
            fallback_type,
            f"{failure_class} failure under no-auto-retry policy",
            failure_class,
        )

    # Try classification on full text first (summary + diagnostic), then fall
    # back to summary-only if full text yields nothing actionable.
    for text in (full_text, summary):
        if not text:
            continue
        extracted_error = extract_error_type(text)
        if extracted_error.healable:
            return FailureClassification(
                "retry",
                extracted_error.error_type,
                f"matched healable {extracted_error.error_type}",
                classify_failure_class(extracted_error.error_type, text),
            )

        if extracted_error.error_type in {"SyntaxError", "ConfigParseError", "AuthError"}:
            return FailureClassification(
                "alert",
                extracted_error.error_type,
                f"matched non-healable {extracted_error.error_type}",
                classify_failure_class(extracted_error.error_type, text),
            )

        for failure_type, patterns in NON_REPAIR_PATTERNS.items():
            if has_pattern(text, patterns):
                return FailureClassification(
                    "alert",
                    failure_type,
                    f"matched non-repairable {failure_type}",
                    classify_failure_class(failure_type, text),
                )

    if status == "model_error":
        return FailureClassification("retry", "model_error", "status model_error", "transient")

    if status == "timeout":
        return FailureClassification("retry", "timeout", "status timeout", "transient")

    for failure_type, patterns in AUTO_REPAIR_PATTERNS.items():
        if has_pattern(full_text, patterns):
            return FailureClassification(
                "retry",
                failure_type,
                f"matched repairable {failure_type}",
                classify_failure_class(failure_type, full_text),
            )

    if status and status not in {"ok", "success"}:
        # Fallback: retry unknown errors (conservative — the watcher suspends after
        # MAX_FAILURES_BEFORE_SUSPEND consecutive retry failures, so a truly broken
        # job will be contained quickly).
        return FailureClassification("retry", "unknown_failure", f"unclassified status {status}", "core_failure")

    return FailureClassification("ignore", None, "no failure detected")


def count_leading_successes(runs: list[RunRecord]) -> int:
    count = 0
    for run in runs:
        if run.status == "ok":
            count += 1
        else:
            break
    return count


def resolve_log_path(log_path_text: str) -> Path | None:
    """Resolve a registry log path, including simple date-token patterns."""
    if not log_path_text:
        return None

    expanded_text = log_path_text.strip().replace("YYYYMMDD", "*").replace("yyyymmdd", "*")
    expanded_text = re.sub(r"\$\([^)]*date[^)]*\)", "*", expanded_text)
    if expanded_text == "~" or expanded_text.startswith("~/"):
        path = USER_HOME / expanded_text.removeprefix("~/")
    else:
        path = Path(expanded_text).expanduser()
    if not path.is_absolute():
        path = WORKSPACE / path

    if "*" in str(path):
        matches = [candidate for candidate in path.parent.glob(path.name) if candidate.is_file()]
        if matches:
            return max(matches, key=lambda candidate: candidate.stat().st_mtime)
        return path

    return path


def tail_last_lines(path: Path, line_count: int = LOG_TAIL_LINES) -> list[str]:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
    except OSError:
        return []
    return [line.rstrip("\n") for line in lines[-line_count:]]


def _summary_all_healthy(lines: list[str]) -> bool:
    """Return True when the 📊 爬虫执行摘要 table exists and every sub-task row is ok/degraded/skipped."""
    in_summary = False
    found_task = False
    for line in lines:
        stripped = line.strip()
        if line.startswith("📊 爬虫执行摘要"):
            in_summary = True
            continue
        if not in_summary:
            continue
        # header separator: ------- ------ -------- ---
        if stripped.startswith("-------"):
            continue
        # column header line
        if stripped.startswith("crawler") and "status" in stripped:
            continue
        # blank line after tasks marks end of table
        if not stripped:
            if found_task:
                break
            continue
        parts = stripped.split()
        if len(parts) < 2:
            continue
        status = parts[1]
        if status in ("ok", "degraded", "skipped"):
            found_task = True
            continue
        # exit=N, TIMEOUT, or any other failure status
        return False
    return found_task


def find_log_error(lines: list[str]) -> tuple[str | None, str | None]:
    """Return (failure_type, summary) for errors in a log tail."""
    if not lines:
        return None, None

    latest_crawl_start = None
    for index, line in enumerate(lines):
        if line.startswith("🔥 统一爬虫入口 "):
            latest_crawl_start = index
    if latest_crawl_start is not None:
        lines = lines[latest_crawl_start:]
    elif any(line.startswith("📊 爬虫执行摘要") for line in lines):
        latest_summary_start = None
        for index, line in enumerate(lines):
            if line.startswith("📊 爬虫执行摘要"):
                latest_summary_start = index
        if latest_summary_start is not None:
            lines = lines[latest_summary_start:]

    if latest_crawl_start is not None or any(line.startswith("📊 爬虫执行摘要") for line in lines):
        latest_completion: str | None = None
        for line in lines:
            if "统一爬虫完成" in line:
                latest_completion = line
        if latest_completion and latest_completion.startswith("✅"):
            return None, None
        joined_latest_crawl = "\n".join(lines)
        if "缺少 ZSXQ_ACCESS_TOKEN" in joined_latest_crawl:
            return "config_error", "缺少 ZSXQ_ACCESS_TOKEN"
        if not latest_completion and "HERMES_CRAWLER_EXIT" not in joined_latest_crawl:
            # Summary-table fallback: if all sub-tasks show ok/degraded/skipped,
            # the crawl core succeeded even without an explicit completion marker.
            if _summary_all_healthy(lines):
                return None, None
            return "incomplete_crawl", "latest crawl log has no completion marker"
        if latest_completion and latest_completion.startswith("❌") and is_known_crawler_degraded_block(joined_latest_crawl):
            return "crawler_degraded", "known crawler source degradation"
        if re.search(r"HERMES_CRAWLER_EXIT\s+\S+\s+rc=0\b", joined_latest_crawl):
            return None, None

    joined = "\n".join(lines)
    exit_matches = list(re.finditer(r"\bexit(?:\s+code)?\s*[=:]\s*(-?\d+)\b", joined, re.I))
    for match in reversed(exit_matches):
        code = match.group(1)
        if code != "0":
            return "nonzero_exit", f"exit code {code}"

    for line in reversed(lines):
        if "Traceback" in line:
            return "traceback", line.strip()[:300]

    runtime_error_re = re.compile(
        r"(can't open file|No such file or directory|ModuleNotFoundError|ImportError|command not found|not found:)",
        re.I,
    )
    for line in reversed(lines):
        if runtime_error_re.search(line):
            return "runtime_error", line.strip()[:300]

    for line in reversed(lines):
        if "ERROR" in line:
            return "error_log", line.strip()[:300]

    return None, None


def is_known_crawler_degraded_block(text: str) -> bool:
    """Return True when a failed crawl block contains only known source degradations."""
    if "缺少 ZSXQ_ACCESS_TOKEN" in text:
        return False

    statuses = re.findall(r"(?m)^[A-Za-z0-9_]+\s+(exit=\d+|TIMEOUT|degraded)\s+", text)
    failing_statuses = [status for status in statuses if status not in {"degraded"}]
    if not failing_statuses:
        return False
    if all(status in {"exit=124", "TIMEOUT"} for status in failing_statuses):
        return True

    degraded_pattern = re.compile(
        r"API_403_熔断|SSR list page .*FAILED|fallback failed|未登录或登录态过期|BadStatusLine|HTTP 429|操作过于频繁|TIMEOUT after",
        re.I,
    )
    return bool(degraded_pattern.search(text))


def extract_exec_log_paths(message: str) -> list[str]:
    """Extract stdout/stderr log redirection targets from an exec payload."""
    if not message.startswith("exec:"):
        return []

    paths: list[str] = []
    redirect_re = re.compile(r"(?<!\d)(?:>>|>)\s*(?P<path>.+?)(?=\s+(?:2>&1|1>&2|&&|\|\||;)|$)")
    for match in redirect_re.finditer(message):
        raw_path = match.group("path").strip()
        if not raw_path:
            continue
        if (raw_path.startswith("'") and raw_path.endswith("'")) or (
            raw_path.startswith('"') and raw_path.endswith('"')
        ):
            raw_path = raw_path[1:-1].strip()
        if raw_path == "/dev/null":
            continue
        if raw_path and raw_path not in paths:
            paths.append(raw_path)
    return paths


def extract_job_exec_log_paths(job: dict[str, Any]) -> list[str]:
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    message = str(payload.get("message") or "")
    paths = extract_exec_log_paths(message)
    launcher_match = re.search(r"run_all_cron_launcher\.sh\s+([A-Za-z0-9_.:-]+)", message)
    if launcher_match:
        log_path = str(WORKSPACE / "logs" / "system_crontab" / f"{launcher_match.group(1)}.log")
        if log_path not in paths:
            paths.append(log_path)
    return paths


def get_job_exec_message(job: dict[str, Any]) -> str:
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    return str(payload.get("message") or "")


def is_stale_exec_log(log_path: Path | None, job: dict[str, Any], latest: RunRecord | None = None) -> bool:
    if log_path is None or not log_path.exists():
        return False
    log_mtime_ms = int(log_path.stat().st_mtime * 1000)
    latest_started_at_ms = run_started_at_ms(latest)
    if latest_started_at_ms is not None and log_mtime_ms + (EXEC_LOG_STALE_GRACE_SECONDS * 1000) < latest_started_at_ms:
        return True
    updated_at_ms = job.get("updatedAtMs")
    current_message = get_job_exec_message(job)
    latest_summary = latest.summary if latest else ""
    if not isinstance(updated_at_ms, int) and current_message and latest_summary.startswith("exec:"):
        if current_message != latest_summary and CRON_JOBS_PATH.exists():
            updated_at_ms = int(CRON_JOBS_PATH.stat().st_mtime * 1000)
    if not isinstance(updated_at_ms, int):
        return False
    return log_mtime_ms + (EXEC_LOG_STALE_GRACE_SECONDS * 1000) < updated_at_ms


def run_started_at_ms(run: RunRecord | None) -> int | None:
    if run is None:
        return None
    for key in ("startedAtMs", "startAtMs", "runAtMs", "started_at_ms"):
        value = run.raw.get(key)
        if isinstance(value, (int, float)):
            return int(value)
    if run.completed_at_ms is not None and run.duration_ms is not None:
        return max(0, int(run.completed_at_ms) - max(0, int(run.duration_ms)))
    return None


def log_mtime_covers_run_completion(log_path: Path | None, run: RunRecord | None) -> bool:
    if log_path is None or run is None or run.completed_at_ms is None or not log_path.exists():
        return False
    log_mtime_ms = int(log_path.stat().st_mtime * 1000)
    return log_mtime_ms + (EXEC_LOG_STALE_GRACE_SECONDS * 1000) >= int(run.completed_at_ms)


def crawler_exit_zero_marker(lines: list[str], job_id: str | None = None) -> str | None:
    expected_names = [job_id, "crawler"] if job_id else [None]
    for line in reversed(lines):
        for expected_name in expected_names:
            if expected_name:
                pattern = rf"\bHERMES_CRAWLER_EXIT\s+{re.escape(expected_name)}\s+rc=0\b"
            else:
                pattern = r"\bHERMES_CRAWLER_EXIT\s+\S+\s+rc=0\b"
            if re.search(pattern, line):
                return line.strip()
    return None


def crawler_exit_marker_covers_run(marker: str, latest: RunRecord | None) -> bool:
    if latest is None or latest.completed_at_ms is None:
        return True
    match = re.search(r"\bat=([0-9T:+-]+)", marker)
    if not match:
        return False
    raw = match.group(1)
    marker_dt = parse_iso_datetime(raw)
    if marker_dt is None:
        try:
            marker_dt = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return False
    marker_ms = int(marker_dt.timestamp() * 1000)
    return marker_ms + EXEC_LOG_STALE_GRACE_SECONDS * 1000 >= int(latest.completed_at_ms)


def crawler_exec_postcheck_ok(job_id: str, inspection: LogInspection, latest: RunRecord | None) -> bool:
    """Verify a crawler exec log really belongs to the latest Hermes run."""
    if not inspection.healthy or inspection.log_path is None:
        return False
    if not log_mtime_covers_run_completion(inspection.log_path, latest):
        return False
    marker = crawler_exit_zero_marker(tail_last_lines(inspection.log_path), job_id)
    return marker is not None and crawler_exit_marker_covers_run(marker, latest)


def inspect_job_exec_logs(job: dict[str, Any], latest: RunRecord | None = None) -> LogInspection | None:
    """Inspect logs referenced by an Hermes exec payload.

    Hermes records whether the agent turn completed, but a shell command inside
    that turn can fail and only write the real error to its redirected log.
    """
    for log_path_text in extract_job_exec_log_paths(job):
        inspection = inspect_crontab_log(log_path_text)
        if is_stale_exec_log(inspection.log_path, job, latest):
            continue
        if inspection.healthy:
            return None
        if not inspection.healthy:
            return inspection
    return None


def has_healthy_job_exec_log(job: dict[str, Any], latest: RunRecord | None = None) -> bool:
    job_id = str(job.get("id") or "")
    for log_path_text in extract_job_exec_log_paths(job):
        inspection = inspect_crontab_log(log_path_text)
        if is_stale_exec_log(inspection.log_path, job, latest):
            continue
        if is_crawler_job(job_id):
            if crawler_exec_postcheck_ok(job_id, inspection, latest):
                return True
            continue
        if inspection.healthy:
            return True
    return False


def inspect_crontab_log(log_path_text: str) -> LogInspection:
    resolved_path = resolve_log_path(log_path_text)
    if resolved_path is None:
        return LogInspection(False, "missing_log_path", "empty log path", None, 0, "missing", "empty log path")
    if not resolved_path.exists() or not resolved_path.is_file():
        summary = f"missing log file: {resolved_path}"
        return LogInspection(False, "missing_log", summary, resolved_path, 0, "missing", summary)

    lines = tail_last_lines(resolved_path)
    failure_type, summary = find_log_error(lines)
    if failure_type == "crawler_degraded":
        return LogInspection(True, None, summary, resolved_path, len(lines), "degraded", summary)
    if failure_type:
        return LogInspection(False, failure_type, summary, resolved_path, len(lines), "failed", summary)

    return LogInspection(True, None, None, resolved_path, len(lines), "healthy", None)


def should_skip_duplicate_heal(job_state: dict[str, Any]) -> bool:
    last_heal = parse_iso_datetime(job_state.get("last_heal_time"))
    if not last_heal:
        return False
    elapsed = (now_utc() - last_heal).total_seconds()
    return elapsed < HEAL_DEDUP_SECONDS


def execute_retry(job_id: str, failure_count: int, dry_run: bool) -> bool:
    delay = RETRY_DELAYS_SECONDS.get(failure_count, RETRY_DELAYS_SECONDS[2])
    if dry_run:
        log(f"DRY-RUN job={job_id} would wait {delay}s then run: hermes cron run {job_id}")
        return False

    log(f"job={job_id} waiting {delay}s before retry")
    time.sleep(delay)
    try:
        completed = run_hermes_command(["hermes", "cron", "run", job_id])
    except subprocess.TimeoutExpired:
        log(f"WARN job={job_id} hermes cron run timed out after {HERMES_TIMEOUT_SECONDS}s")
        return False
    except OSError as exc:
        log(f"WARN job={job_id} failed to execute retry: {exc}")
        return False

    output = f"{completed.stdout}\n{completed.stderr}".strip()
    if completed.returncode != 0:
        log(f"WARN job={job_id} retry command exit={completed.returncode} output={output[:500]}")
        return False

    # Verify the job actually succeeded (not just dispatched)
    try:
        verify = run_hermes_command(["hermes", "cron", "show", job_id])
        if verify.returncode == 0:
            last_status = ""
            for line in verify.stdout.splitlines():
                if "lastRunStatus" in line or "lastRunStatus" in verify.stderr:
                    last_status = line.strip()
            if "error" in last_status.lower() or "failed" in last_status.lower():
                log(f"WARN job={job_id} dispatched but last run shows error: {last_status[:200]}")
                return False
    except Exception as e:
        log(f"WARN job={job_id} could not verify run result: {e}")

    log(f"job={job_id} retry triggered successfully output={output[:300]}")
    return True


def _is_heal_watcher_self(job: dict[str, Any]) -> bool:
    name = str(job.get("name", "")).lower()
    return "heal-watcher" in name or "heal_watcher" in name


def process_job(job: dict[str, Any], state: dict[str, Any], dry_run: bool) -> dict[str, int]:
    job_id = str(job["id"])
    job_name = str(job.get("name") or job_id)
    job_state = ensure_job_state(state, job_id)
    policy = get_heal_policy(job_id)
    result = {"failures": 0, "heals": 0, "suspensions": 0}
    is_self = _is_heal_watcher_self(job)

    runs = fetch_recent_runs(job_id)
    if not runs:
        log(f"job={job_id} name={job_name!r} has no recent runs")
        return result

    latest = runs[0]
    if is_recently_completed(latest):
        log(f"job={job_id} name={job_name!r} skipped: latest run completed within 2 minutes")
        return result

    if is_self:
        log(f"job={job_id} name={job_name!r} skipped: self-monitoring disabled")
        return result

    exec_log_inspection = inspect_job_exec_logs(job, latest)
    job_state["last_exec_log_path"] = str(exec_log_inspection.log_path) if exec_log_inspection else None
    job_state["last_exec_log_error"] = exec_log_inspection.error_summary if exec_log_inspection else None
    job_state["last_exec_log_status"] = exec_log_inspection.status if exec_log_inspection else None

    has_healthy_exec = has_healthy_job_exec_log(job, latest)
    if is_crawler_job(job_id):
        for raw_log_path in extract_job_exec_log_paths(job):
            log_path = Path(raw_log_path).expanduser()
            if not log_path.exists():
                continue
            log_lines = tail_last_lines(log_path)
            failure_type, _summary = find_log_error(log_lines)
            if failure_type == "crawler_degraded":
                job_state["consecutive_failures"] = 0
                job_state["last_success_time"] = iso_now()
                return result
            if job_state.get("suspended") and crawler_exit_zero_marker(log_lines, job_id):
                job_state["suspended"] = False
                job_state["suspended_at"] = None
                job_state["suspended_reason"] = None
                job_state["consecutive_failures"] = 0
                job_state["last_failure_type"] = None
                job_state["last_success_time"] = iso_now()
                return result
    if is_crawler_job(job_id) and exec_log_inspection and exec_log_inspection.status == "degraded":
        job_state["consecutive_failures"] = 0
        job_state["last_success_time"] = iso_now()
        return result
    if (
        job_state.get("suspended")
        and is_crawler_job(job_id)
        and exec_log_inspection
        and exec_log_inspection.healthy
        and exec_log_inspection.log_path
        and crawler_exit_zero_marker(tail_last_lines(exec_log_inspection.log_path), job_id)
    ):
        job_state["suspended"] = False
        job_state["suspended_at"] = None
        job_state["suspended_reason"] = None
        job_state["consecutive_failures"] = 0
        job_state["last_failure_type"] = None
        job_state["last_success_time"] = iso_now()
        return result
    if job_state.get("suspended"):
        can_unfreeze = (
            policy.auto_unfreeze_on_healthy
            and (
                (latest.status == "ok" and exec_log_inspection is None)
                or has_healthy_exec
                or (exec_log_inspection is not None and exec_log_inspection.status == "degraded" and policy.degraded_is_success)
            )
        )
        if can_unfreeze:
            log(f"job={job_id} name={job_name!r} auto-unfreezing after healthy/degraded signal")
            job_state["suspended"] = False
            job_state["suspended_at"] = None
            job_state["suspended_reason"] = None
            job_state["consecutive_failures"] = 0
            job_state["last_failure_type"] = None
            job_state["last_success_time"] = iso_now()
            return result
        log(f"job={job_id} name={job_name!r} skipped: suspended")
        return result

    if is_crawler_job(job_id) and latest.status != "ok" and has_healthy_exec:
        log(f"job={job_id} name={job_name!r} ignoring outer cron status={latest.status!r}; crawler exec log is healthy")
        job_state["consecutive_failures"] = 0
        job_state["last_failure_type"] = None
        job_state["last_success_time"] = iso_now()
        return result

    leading_successes = count_leading_successes(runs)
    if exec_log_inspection is None and leading_successes >= SUCCESS_RESET_THRESHOLD:
        if job_state.get("consecutive_failures"):
            log(f"job={job_id} reset failure counter after {leading_successes} consecutive successes")
        job_state["consecutive_failures"] = 0
        job_state["last_failure_type"] = None
        job_state["last_success_time"] = iso_now()
        return result

    diagnostic = fetch_job_diagnostic(job_id) if not latest.summary else ""
    classification_run = latest
    if exec_log_inspection is not None:
        exec_summary = exec_log_inspection.error_summary or "exec payload log check failed"
        diagnostic = "\n".join(part for part in [diagnostic, exec_summary] if part)
        classification_run = RunRecord(
            status="error",
            summary=exec_summary,
            duration_ms=latest.duration_ms,
            completed_at_ms=latest.completed_at_ms,
            raw={
                "source": "exec_log",
                "job_status": latest.status,
                "log_path": str(exec_log_inspection.log_path) if exec_log_inspection.log_path else None,
            },
        )
        log(
            "job=%s name=%r exec log failure detected log=%s error=%s"
            % (
                job_id,
                job_name,
                str(exec_log_inspection.log_path) if exec_log_inspection.log_path else None,
                exec_summary[:300],
            )
        )

    classification = classify_run(job_id, classification_run, diagnostic)
    if classification.trigger == "ignore":
        if latest.status == "ok" or classification.failure_type == "auxiliary_operation_failure":
            job_state["last_success_time"] = iso_now()
            job_state["consecutive_failures"] = 0
            job_state["last_failure_type"] = None
        if classification.failure_type == "auxiliary_operation_failure":
            job_state["last_auxiliary_failure_time"] = iso_now()
        return result

    result["failures"] = 1
    job_state["consecutive_failures"] = int(job_state.get("consecutive_failures") or 0) + 1
    job_state["last_failure_type"] = classification.failure_type
    job_state["last_failure_class"] = classification.failure_class or classify_failure_class(
        classification.failure_type,
        classification.reason,
    )
    failure_count = int(job_state["consecutive_failures"])
    log(
        "job=%s name=%r failure_count=%s trigger=%s type=%s class=%s reason=%s"
        % (
            job_id,
            job_name,
            failure_count,
            classification.trigger,
            classification.failure_type,
            job_state["last_failure_class"],
            classification.reason,
        )
    )

    if classification.trigger == "retry" and not policy.retry_allowed:
        classification = FailureClassification(
            "alert",
            classification.failure_type,
            f"{job_state['last_failure_class']} failure under no-auto-retry policy",
            job_state["last_failure_class"],
        )

    if classification.trigger == "alert":
        log(f"ALERT job={job_id} non-repairable failure; dispatching Codex with BLOCKED guardrails")
        error_type = classification.failure_type or "UnknownError"
        notify_non_repairable_alert(
            job_state,
            source="job",
            job_id=job_id,
            job_name=job_name,
            failure_type=error_type,
            reason=classification.reason,
            dry_run=dry_run,
        )


    if is_self:
        log(f"job={job_id} is cron-heal-watcher itself; skipping retry/auto-repair to avoid recursive self-heal")
        return result

    if classification.failure_type == "timeout" and failure_count > 1:
        log(f"ALERT job={job_id} timeout already retried once; skipping further timeout retries")
        return result

    suspend_after = policy.suspend_after
    if suspend_after is not None and failure_count >= suspend_after:
        if dry_run:
            log(
                "DRY-RUN job=%s would suspend after %s consecutive failures (%s)"
                % (job_id, failure_count, classification.failure_type)
            )
            return result
        job_state["suspended"] = True
        job_state["suspended_at"] = iso_now()
        job_state["suspended_reason"] = f"{failure_count} consecutive failures ({classification.failure_type})"
        state.setdefault("stats", {})["total_suspensions"] = int(
            state.setdefault("stats", {}).get("total_suspensions") or 0
        ) + 1
        result["suspensions"] = 1
        log(f"SUSPEND job={job_id} reason={job_state['suspended_reason']}")
        return result

    if should_skip_duplicate_heal(job_state):
        log(f"job={job_id} skipped: heal attempted within last 5 minutes")
        return result

    retry_success = execute_retry(job_id, failure_count, dry_run)
    if retry_success:
        job_state["last_heal_time"] = iso_now()
        job_state["total_heals"] = int(job_state.get("total_heals") or 0) + 1
        state.setdefault("stats", {})["total_heals"] = int(state.setdefault("stats", {}).get("total_heals") or 0) + 1
        result["heals"] = 1
    else:
        job_state["last_heal_time"] = iso_now()

        if not has_exhausted_heal_attempts(job_state):
            heal_result = attempt_codex_repair(
                job_name=job_id,
                job_id=job_id,
                error_summary=latest.summary,
                diagnostic=diagnostic,
                dry_run=dry_run,
            )
            record_heal_attempt(job_state, job_id, classification.failure_type or "UnknownError", heal_result)
            if heal_result.success:
                job_state["total_heals"] = int(job_state.get("total_heals") or 0) + 1
                state.setdefault("stats", {})["total_heals"] = int(state.setdefault("stats", {}).get("total_heals") or 0) + 1
                result["heals"] = 1
        else:
            log(f"[HEAL] job={job_id} skipped: auto heal attempt limit reached")

    return result


def task_present_in_crontab(task: ManagedTask, crontab_text: str) -> bool | None:
    if not crontab_text:
        return None
    needles = [task.task_id, task.name, task.log_path]
    return any(needle and needle in crontab_text for needle in needles)


def process_crontab_task(
    task: ManagedTask,
    state: dict[str, Any],
    dry_run: bool,
    crontab_text: str = "",
) -> dict[str, int]:
    job_id = task.task_id
    job_state = ensure_crontab_job_state(state, job_id)
    policy = get_heal_policy(job_id)
    result = {"failures": 0, "heals": 0, "suspensions": 0}

    job_state["name"] = task.name
    job_state["schedule"] = task.schedule
    job_state["status"] = task.status
    job_state["log_path"] = task.log_path
    job_state["command_summary"] = task.command_summary
    present = task_present_in_crontab(task, crontab_text)
    if present is not None:
        job_state["present_in_system_crontab"] = present

    inspection = inspect_crontab_log(task.log_path)
    job_state["last_check_time"] = iso_now()
    job_state["healthy"] = inspection.healthy
    job_state["last_log_status"] = inspection.status
    job_state["resolved_log_path"] = str(inspection.log_path) if inspection.log_path else None
    job_state["checked_tail_lines"] = inspection.checked_lines

    if job_state.get("suspended"):
        if inspection.healthy and policy.auto_unfreeze_on_healthy:
            log(f"crontab_job={job_id} name={task.name!r} auto-unfreezing after healthy/degraded log")
            job_state["suspended"] = False
            job_state["suspended_at"] = None
            job_state["suspended_reason"] = None
            job_state["consecutive_failures"] = 0
            job_state["last_failure_type"] = None
            job_state["last_error"] = None
            job_state["last_error_at"] = None
            job_state["last_trigger"] = "ignore"
            job_state["last_success_time"] = iso_now()
            return result
        log(f"crontab_job={job_id} name={task.name!r} skipped: monitoring suspended")
        return result

    if inspection.healthy:
        if job_state.get("consecutive_failures"):
            log(f"crontab_job={job_id} reset failure counter after healthy log tail")
        job_state["consecutive_failures"] = 0
        job_state["last_failure_type"] = None
        job_state["last_error"] = None
        job_state["last_error_at"] = None
        job_state["last_trigger"] = "ignore"
        job_state["last_success_time"] = iso_now()
        return result

    result["failures"] = 1
    error_summary = inspection.error_summary or "system crontab log check failed"
    failure_run = RunRecord(
        status="error",
        summary=error_summary,
        duration_ms=None,
        completed_at_ms=None,
        raw={"source": "system_crontab", "log_path": task.log_path},
    )
    classification = classify_run(job_id, failure_run)
    failure_count = int(job_state.get("consecutive_failures") or 0) + 1
    failure_type = classification.failure_type
    if not failure_type or failure_type == "unknown_failure":
        failure_type = inspection.failure_type or failure_type
    job_state["consecutive_failures"] = failure_count
    job_state["last_failure_type"] = failure_type
    job_state["last_error"] = error_summary
    job_state["last_error_at"] = iso_now()
    job_state["last_trigger"] = classification.trigger
    job_state["last_failure_class"] = classification.failure_class or classify_failure_class(
        failure_type,
        classification.reason or error_summary,
    )

    log(
        "crontab_job=%s name=%r failure_count=%s trigger=%s type=%s class=%s log=%s error=%s"
        % (
            job_id,
            task.name,
            failure_count,
            classification.trigger,
            job_state["last_failure_type"],
            job_state["last_failure_class"],
            job_state.get("resolved_log_path"),
            error_summary[:300],
        )
    )

    suspend_after = policy.suspend_after
    if suspend_after is not None and failure_count >= suspend_after:
        if dry_run:
            log(
                "DRY-RUN crontab_job=%s would mark monitoring suspended after %s consecutive failures (%s)"
                % (job_id, failure_count, job_state["last_failure_type"])
            )
            return result
        job_state["suspended"] = True
        job_state["suspended_at"] = iso_now()
        job_state["suspended_reason"] = f"{failure_count} consecutive failures ({job_state['last_failure_type']})"
        state.setdefault("stats", {})["total_suspensions"] = int(
            state.setdefault("stats", {}).get("total_suspensions") or 0
        ) + 1
        result["suspensions"] = 1
        log(f"SUSPEND crontab_job={job_id} reason={job_state['suspended_reason']}")
        return result

    if classification.trigger == "retry":
        # System crontab monitoring is intentionally read-only: record the retry
        # recommendation, but do not execute the underlying script.
        log(f"ALERT crontab_job={job_id} retry recommended; read-only watcher will not rerun system task")
    elif classification.trigger == "alert":
        log(f"ALERT crontab_job={job_id} non-repairable failure; manual intervention required")
        notify_non_repairable_alert(
            job_state,
            source="crontab_job",
            job_id=job_id,
            job_name=task.name,
            failure_type=job_state["last_failure_type"],
            reason=classification.reason or error_summary,
            dry_run=dry_run,
            extra={
                "log_path": job_state.get("resolved_log_path"),
                "error": error_summary[:300],
            },
        )

    if classification.trigger in {"retry", "alert"}:
        if not has_exhausted_heal_attempts(job_state):
            heal_result = attempt_codex_repair(
                job_name=task.name,
                job_id=job_id,
                error_summary=error_summary,
                diagnostic=str(job_state.get("resolved_log_path") or ""),
                dry_run=dry_run,
                verify_cron_job=False,
            )
            record_heal_attempt(job_state, job_id, job_state["last_failure_type"] or "UnknownError", heal_result)
            if heal_result.success:
                result["heals"] = 1
        else:
            log(f"[HEAL] crontab_job={job_id} skipped: auto heal attempt limit reached")
    else:
        log(f"ALERT crontab_job={job_id} failure detected in log tail")

    return result


def process_crontab_tasks(
    tasks: list[ManagedTask],
    state: dict[str, Any],
    dry_run: bool,
    crontab_text: str,
) -> dict[str, int]:
    result = {"scanned": 0, "failures": 0, "heals": 0, "suspensions": 0}
    for task in tasks:
        if not is_crontab_active_task(task):
            continue
        result["scanned"] += 1
        try:
            task_result = process_crontab_task(task, state, dry_run, crontab_text)
        except Exception as exc:  # pragma: no cover - defensive cron guard
            log(f"ERROR crontab_job={task.task_id} unexpected watcher error: {exc}")
            continue
        result["failures"] += task_result["failures"]
        result["heals"] += task_result["heals"]
        result["suspensions"] += task_result["suspensions"]
    return result


def update_scan_stats(state: dict[str, Any]) -> None:
    stats = state.setdefault("stats", {})
    stats["total_scans"] = int(stats.get("total_scans") or 0) + 1
    stats["last_scan_time"] = iso_now()


def update_crontab_scan_stats(state: dict[str, Any], scanned: int) -> None:
    stats = state.setdefault("stats", {})
    stats["total_crontab_scans"] = int(stats.get("total_crontab_scans") or 0) + scanned


# -------------------------------------------------------------------
# Crawl staleness check + alert
# -------------------------------------------------------------------

CRAWL_SLOTS: list[CrawlerSlot] = [
    CrawlerSlot("crawl-01-midnight", "00:00", weekdays_only=True),
    CrawlerSlot("crawl-02-morning", "08:00", weekdays_only=True),
    CrawlerSlot("crawl-03-noon", "11:40", weekdays_only=True),
    CrawlerSlot("crawl-04-post-market", "16:02", weekdays_only=True),
    CrawlerSlot("crawl-05-evening", "20:04", weekdays_only=True),
]
CRAWL_STALE_THRESHOLD_HOURS = 24
CRAWL_EXPECTED_GRACE_MINUTES = 180


def _send_crawl_alert(content: str, dry_run: bool = False) -> None:
    """保留告警入口，但不在脚本内发送飞书/微信消息；统一写入日志。"""
    if dry_run:
        log(f"DRY-RUN would emit crawler alert: {content[:500]}")
        return
    log(f"CRAWL_STALE alert emitted: {content[:500]}")


def _parse_slot_time(slot: CrawlerSlot) -> tuple[int, int]:
    hour, minute = slot.expected_time.split(":", 1)
    return int(hour), int(minute)


def _slot_applies_to_date(slot: CrawlerSlot, value: datetime) -> bool:
    return not slot.weekdays_only or value.weekday() < 5


def previous_expected_run(slot: CrawlerSlot, now_local: datetime) -> datetime:
    hour, minute = _parse_slot_time(slot)
    for days_back in range(0, 10):
        candidate_date = (now_local.date()).toordinal() - days_back
        candidate = datetime.fromordinal(candidate_date).replace(
            hour=hour,
            minute=minute,
            second=0,
            microsecond=0,
            tzinfo=LOCAL_TZ,
        )
        if candidate <= now_local and _slot_applies_to_date(slot, candidate):
            return candidate
    raise ValueError(f"could not calculate previous expected run for {slot.job_id}")


def next_expected_run(slot: CrawlerSlot, now_local: datetime) -> datetime:
    hour, minute = _parse_slot_time(slot)
    for days_forward in range(0, 10):
        candidate_date = (now_local.date()).toordinal() + days_forward
        candidate = datetime.fromordinal(candidate_date).replace(
            hour=hour,
            minute=minute,
            second=0,
            microsecond=0,
            tzinfo=LOCAL_TZ,
        )
        if candidate > now_local and _slot_applies_to_date(slot, candidate):
            return candidate
    raise ValueError(f"could not calculate next expected run for {slot.job_id}")


def _crawler_present_in_system_crontab(job_id: str, crontab_text: str) -> bool:
    return bool(crontab_text and (job_id in crontab_text or f"{job_id}.log" in crontab_text))


def _write_cron_health(payload: dict[str, Any], dry_run: bool) -> None:
    if dry_run:
        log(f"DRY-RUN cron health state not written: {CRON_HEALTH_PATH}")
        return
    CRON_HEALTH_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CRON_HEALTH_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(CRON_HEALTH_PATH)


def check_crawl_staleness(
    all_jobs: list[dict[str, Any]],
    crontab_text: str,
    dry_run: bool,
) -> list[str]:
    """Check crawler enablement, expected-run log freshness, and double-sided disablement."""
    now = now_utc()
    now_local = now.astimezone(LOCAL_TZ)
    stale_names: list[str] = []
    stale_details: list[str] = []
    log_dir = WORKSPACE / "logs" / "system_crontab"
    jobs_by_id = {str(job.get("id")): job for job in all_jobs if job.get("id")}
    enabled_jobs = [
        slot.job_id
        for slot in CRAWL_SLOTS
        if isinstance(jobs_by_id.get(slot.job_id), dict) and jobs_by_id[slot.job_id].get("enabled") is True
    ]
    missing_jobs = [slot.job_id for slot in CRAWL_SLOTS if slot.job_id not in jobs_by_id]
    disabled_jobs = [
        slot.job_id
        for slot in CRAWL_SLOTS
        if isinstance(jobs_by_id.get(slot.job_id), dict) and jobs_by_id[slot.job_id].get("enabled") is not True
    ]
    bilateral_disabled = [
        job_id
        for job_id in disabled_jobs
        if not _crawler_present_in_system_crontab(job_id, crontab_text)
    ]
    expected_next_runs: dict[str, str] = {}
    expected_overdue: list[dict[str, Any]] = []

    if missing_jobs:
        log(f"CRAWL_CONFIG_MISSING: expected crawler job(s) absent from ~/.hermes/cron/jobs.json: {', '.join(missing_jobs)}")
    if disabled_jobs:
        log(f"CRAWL_CONFIG_DISABLED: expected crawler job(s) disabled: {', '.join(disabled_jobs)}")
    if bilateral_disabled:
        log(
            "CRAWL_BILATERAL_DISABLED: enabled=false and no matching system crontab row for "
            + ", ".join(bilateral_disabled)
        )

    for slot in CRAWL_SLOTS:
        name = slot.job_id
        expected_prev = previous_expected_run(slot, now_local)
        expected_next = next_expected_run(slot, now_local)
        expected_next_runs[name] = expected_next.isoformat()
        grace_deadline = expected_prev + timedelta(minutes=CRAWL_EXPECTED_GRACE_MINUTES)
        slot_hour, slot_minute = _parse_slot_time(slot)
        today_expected = now_local.replace(
            hour=slot_hour, minute=slot_minute, second=0, microsecond=0
        )
        if not _slot_applies_to_date(slot, now_local) or now_local < today_expected + timedelta(
            minutes=CRAWL_EXPECTED_GRACE_MINUTES
        ):
            continue
        log_path = log_dir / f"{name}.log"
        if not log_path.exists():
            log(f"CRAWL_MISSING: {name} 日志文件不存在 ({log_path})")
            stale_names.append(name)
            stale_details.append(f"• **{name}**：日志文件不存在")
            expected_overdue.append(
                {
                    "jobId": name,
                    "reason": "log_missing",
                    "expected_last_run": expected_prev.isoformat(),
                    "expected_next_run": expected_next.isoformat(),
                    "grace_deadline": grace_deadline.isoformat(),
                }
            )
            continue

        mtime = datetime.fromtimestamp(log_path.stat().st_mtime, tz=timezone.utc)
        age_hours = (now - mtime).total_seconds() / 3600
        mtime_local = mtime.astimezone(LOCAL_TZ)

        if age_hours > CRAWL_STALE_THRESHOLD_HOURS:
            log(
                f"CRAWL_STALE: {name} 最后更新 {mtime.isoformat()}，"
                f"距今 {age_hours:.1f} 小时，超过阈值 {CRAWL_STALE_THRESHOLD_HOURS}h"
            )
            stale_names.append(name)
            stale_details.append(
                f"• **{name}**：最后更新 {mtime.strftime('%m-%d %H:%M')} UTC，"
                f"距今 {age_hours:.1f}h"
            )
        elif now_local > grace_deadline and mtime_local < expected_prev:
            log(
                f"CRAWL_EXPECTED_OVERDUE: {name} expected_last_run={expected_prev.isoformat()} "
                f"mtime={mtime_local.isoformat()} grace_deadline={grace_deadline.isoformat()}"
            )
            stale_names.append(name)
            stale_details.append(
                f"• **{name}**：expected_last_run={expected_prev.strftime('%m-%d %H:%M %Z')}，"
                f"日志 mtime={mtime_local.strftime('%m-%d %H:%M %Z')}，超过 {CRAWL_EXPECTED_GRACE_MINUTES}min 宽限"
            )
            expected_overdue.append(
                {
                    "jobId": name,
                    "reason": "expected_run_overdue",
                    "expected_last_run": expected_prev.isoformat(),
                    "expected_next_run": expected_next.isoformat(),
                    "grace_deadline": grace_deadline.isoformat(),
                    "mtime": mtime_local.isoformat(),
                }
            )
        else:
            log(
                f"CRAWL_OK: {name} 最后更新 {mtime.isoformat()}，距今 {age_hours:.1f}h，"
                f"expected_next_run={expected_next.isoformat()}"
            )

    health_payload = {
        "checkedAt": iso_now(),
        "expectedCrawlerJobs": len(CRAWL_SLOTS),
        "enabledCrawlerJobs": len(enabled_jobs),
        "missing": missing_jobs,
        "disabled": disabled_jobs,
        "expected_next_run": expected_next_runs,
        "expected_overdue": expected_overdue,
        "bilateral_disabled_without_crontab": bilateral_disabled,
        "action": "alert-only",
    }
    _write_cron_health(health_payload, dry_run)

    config_alerts = []
    if missing_jobs:
        config_alerts.append("缺失：" + ", ".join(missing_jobs))
    if disabled_jobs:
        config_alerts.append("disabled=false/非 enabled：" + ", ".join(disabled_jobs))
    if bilateral_disabled:
        config_alerts.append("双边失效：" + ", ".join(bilateral_disabled))

    if stale_details or config_alerts:
        alert_lines = [
            f"⚠️ **爬虫巡检告警**（{iso_now()}）",
            "以下 crawler slot 未满足 enabled / expected_next_run / 日志更新守卫：",
            "",
        ] + [f"• {item}" for item in config_alerts] + stale_details
        alert_msg = "\n".join(alert_lines)
        _send_crawl_alert(alert_msg, dry_run=dry_run)

    return list(dict.fromkeys([*missing_jobs, *disabled_jobs, *stale_names, *bilateral_disabled]))


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Hermes cron failure heal watcher")
    parser.add_argument("--dry-run", action="store_true", help="scan only; do not retry or write state")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    log(f"cron heal watcher started dry_run={args.dry_run}")

    check_cron_store_parseable()

    try:
        all_jobs = load_all_jobs()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        log(f"ERROR failed to load cron jobs from {CRON_JOBS_PATH}: {exc}")
        return 1
    jobs = [job for job in all_jobs if job.get("enabled") is True and job.get("id")]

    try:
        managed_tasks = load_managed_tasks()
    except OSError as exc:
        log(f"WARN failed to load task registry from {TASK_REGISTRY_PATH}: {exc}")
        managed_tasks = []

    crontab_text, crontab_error = read_system_crontab()
    if crontab_error:
        log(f"WARN failed to read system crontab: {crontab_error}")

    # Check crawler guardrails before general failure healing.  This is
    # alert-only and remains write-free under --dry-run.
    try:
        stale = check_crawl_staleness(all_jobs, crontab_text, args.dry_run)
        if stale:
            log(f"CRAWL_GUARDRAIL_SUMMARY: {len(stale)} issue(s): {', '.join(stale)}")
    except Exception as exc:
        log(f"ERROR check_crawl_staleness failed: {exc}")

    state = load_state()
    scanned = len(jobs)
    crontab_scanned = 0
    failures = 0
    heals = 0
    suspensions = 0

    for job in jobs:
        try:
            result = process_job(job, state, args.dry_run)
        except Exception as exc:  # pragma: no cover - defensive cron guard
            log(f"ERROR job={job.get('id')} unexpected watcher error: {exc}")
            continue
        failures += result["failures"]
        heals += result["heals"]
        suspensions += result["suspensions"]

    crontab_result = process_crontab_tasks(managed_tasks, state, args.dry_run, crontab_text)
    crontab_scanned = crontab_result["scanned"]
    failures += crontab_result["failures"]
    heals += crontab_result["heals"]
    suspensions += crontab_result["suspensions"]

    update_scan_stats(state)
    update_crontab_scan_stats(state, crontab_scanned)
    try:
        save_state(state, args.dry_run)
    except OSError as exc:
        log(f"ERROR failed to write state file {STATE_PATH}: {exc}")
        return 1

    log(
        "SUMMARY hermes_scanned=%s crontab_scanned=%s failures=%s retried=%s suspended=%s dry_run=%s"
        % (scanned, crontab_scanned, failures, heals, suspensions, args.dry_run)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
