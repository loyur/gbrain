#!/usr/bin/env python3
"""Generate a Markdown health report for Hermes cron jobs.

The script is read-only: it loads cron job definitions and recent run logs, then
prints a structured Markdown report to stdout. Paths are derived from the user's
home directory by default and may be overridden with HERMES_HOME.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from skills.rainevo.heal.cron_failure_modes import classify_cron_event_failure
except ModuleNotFoundError:  # pragma: no cover - direct script execution
    from cron_failure_modes import classify_cron_event_failure

MS_PER_SECOND = 1_000
DEFAULT_WINDOW_HOURS = 24
HIGHLIGHT_KEYWORDS = (
    "feishu",
    "飞书",
    "target",
    "payload.kind",
    "payload kind",
    "同步失败",
    "失败",
    "failed",
    "error",
    "exception",
    "traceback",
    "timeout",
    "timed out",
    "killed",
    "sigterm",
    "connect failed",
)


@dataclass
class JobStats:
    """Aggregated run statistics for one cron job."""

    job_id: str
    job_type: str
    runs: int = 0
    success: int = 0
    failed: int = 0
    skipped: int = 0
    auxiliary_failures: int = 0
    durations_ms: list[int] = field(default_factory=list)
    latest_error: str = ""
    latest_error_ts: int = -1
    recent_statuses: list[tuple[int, str]] = field(default_factory=list)
    flags: set[str] = field(default_factory=set)

    @property
    def success_rate(self) -> str:
        if self.runs == 0:
            return "-"
        return f"{(self.success / self.runs) * 100:.0f}%"

    @property
    def p95_duration_ms(self) -> int | None:
        return percentile(self.durations_ms, 95)

    @property
    def consecutive_failures(self) -> int:
        count = 0
        for _, status in sorted(self.recent_statuses, reverse=True):
            normalized = normalize_status(status)
            if normalized == "failed":
                count += 1
            elif normalized in {"success", "skipped"}:
                break
        return count


def hermes_home() -> Path:
    """Return the Hermes home directory without hard-coding user paths."""

    configured = os.environ.get("HERMES_HOME")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".hermes"


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SystemExit(f"Missing required file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in {path}: {exc}") from exc


def iter_jobs(jobs_data: Any) -> list[dict[str, Any]]:
    jobs = jobs_data.get("jobs", []) if isinstance(jobs_data, dict) else []
    if isinstance(jobs, list):
        return [job for job in jobs if isinstance(job, dict)]
    if isinstance(jobs, dict):
        return [job for job in jobs.values() if isinstance(job, dict)]
    return []


def job_type(job: dict[str, Any]) -> str:
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    target = job.get("target") if isinstance(job.get("target"), dict) else {}
    for value in (
        payload.get("kind"),
        target.get("type"),
        job.get("type"),
        job.get("agentId"),
    ):
        if isinstance(value, str) and value:
            return value
    return "unknown"


def normalize_status(status: Any) -> str:
    text = str(status or "").strip().lower()
    if text in {"ok", "success", "succeeded", "done", "delivered"}:
        return "success"
    if text in {"skip", "skipped", "ignored"}:
        return "skipped"
    if text in {"error", "failed", "fail", "failure", "timeout"}:
        return "failed"
    return text or "unknown"


def event_ts_ms(event: dict[str, Any], fallback_mtime_ms: int) -> int:
    raw = event.get("ts") or event.get("finishedAtMs") or event.get("runAtMs")
    if isinstance(raw, (int, float)):
        # Most cron logs use epoch milliseconds; accept seconds defensively.
        return int(raw * MS_PER_SECOND) if raw < 10_000_000_000 else int(raw)
    return fallback_mtime_ms


def is_finished_event(event: dict[str, Any]) -> bool:
    action = str(event.get("action") or "").lower()
    if action and action != "finished":
        return False
    return "status" in event or "durationMs" in event or "error" in event


def recent_run_files(runs_dir: Path, cutoff_ms: int) -> list[Path]:
    if not runs_dir.exists():
        return []
    files = []
    for path in runs_dir.glob("*.jsonl"):
        try:
            if int(path.stat().st_mtime * MS_PER_SECOND) >= cutoff_ms:
                files.append(path)
        except OSError:
            continue
    return sorted(files)


def scan_runs(runs_dir: Path, stats_by_id: dict[str, JobStats], cutoff_ms: int) -> None:
    for path in recent_run_files(runs_dir, cutoff_ms):
        fallback_mtime_ms = int(path.stat().st_mtime * MS_PER_SECOND)
        try:
            with path.open(encoding="utf-8") as handle:
                for line_no, line in enumerate(handle, start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, dict) or not is_finished_event(event):
                        continue
                    ts_ms = event_ts_ms(event, fallback_mtime_ms)
                    if ts_ms < cutoff_ms:
                        continue
                    add_event(event, stats_by_id, ts_ms)
        except OSError as exc:
            print(f"<!-- warning: cannot read {path}: {exc} -->", file=sys.stderr)


def add_event(event: dict[str, Any], stats_by_id: dict[str, JobStats], ts_ms: int) -> None:
    job_id = str(event.get("jobId") or "unknown")
    stats = stats_by_id.setdefault(job_id, JobStats(job_id=job_id, job_type="unknown"))
    status = normalize_status(event.get("status"))
    failure_mode = classify_cron_event_failure(event)
    auxiliary_failure = status == "failed" and failure_mode.mode == "auxiliary_operation_failure"
    effective_status = "success" if auxiliary_failure else status

    stats.runs += 1
    stats.recent_statuses.append((ts_ms, effective_status))
    if effective_status == "success":
        stats.success += 1
    elif effective_status == "skipped":
        stats.skipped += 1
    else:
        stats.failed += 1
    if auxiliary_failure:
        stats.auxiliary_failures += 1
        stats.flags.add("辅助操作失败")

    duration = event.get("durationMs")
    if isinstance(duration, (int, float)) and duration >= 0:
        stats.durations_ms.append(int(duration))

    error_message = extract_error(event)
    if error_message:
        maybe_flag_error(stats, error_message)
    if auxiliary_failure and error_message:
        error_message = f"auxiliary {failure_mode.operation or 'operation'} failed: {error_message}"
    elif effective_status != "success" and not error_message:
        error_message = f"status={effective_status}"
    if error_message and ts_ms >= stats.latest_error_ts:
        stats.latest_error = error_message
        stats.latest_error_ts = ts_ms


def extract_error(event: dict[str, Any]) -> str:
    for key in ("error", "message", "summary"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            # Some jobs return status=ok while the summary reports a business
            # failure (for example QMT sync failed on a holiday). Keep those as
            # health signals without reclassifying the run status.
            lowered = value.lower()
            if key == "summary":
                if normalize_status(event.get("status")) != "success":
                    return compact(value)
                if not any(keyword in lowered or keyword in value for keyword in HIGHLIGHT_KEYWORDS):
                    continue
                if contains_success_and_failure(value):
                    continue
            return compact(value)
    delivery = event.get("delivery")
    if isinstance(delivery, dict):
        resolved = delivery.get("resolved")
        if isinstance(resolved, dict) and isinstance(resolved.get("error"), str):
            return compact(resolved["error"])
    return ""


def contains_success_and_failure(text: str) -> bool:
    lowered = text.lower()
    success_markers = ("✅", "成功", "ok", "正常", "完成", "执行完成")
    failure_markers = ("❌", "失败", "error", "failed", "timeout", "sigterm", "未配置", "跳过")
    has_success = any(marker in lowered or marker in text for marker in success_markers)
    has_failure = any(marker in lowered or marker in text for marker in failure_markers)
    if "因超时被 sigterm 终止" in lowered or "sigterm 终止" in lowered:
        return False
    return has_success and has_failure


def maybe_flag_error(stats: JobStats, message: str) -> None:
    lower = message.lower()
    if "feishu" in lower or "飞书" in message or "target" in lower:
        stats.flags.add("Feishu target")
    if "payload.kind" in lower or "payload kind" in lower:
        stats.flags.add("payload.kind")
    if "qmt" in lower or "同步失败" in message or "connect failed" in lower:
        stats.flags.add("QMT 同步")


def percentile(values: list[int], pct: int) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = math.ceil((pct / 100) * len(ordered)) - 1
    return ordered[max(0, min(rank, len(ordered) - 1))]


def compact(text: str, max_len: int = 140) -> str:
    one_line = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    if len(one_line) <= max_len:
        return one_line
    return f"{one_line[: max_len - 1]}…"


def escape_markdown_cell(text: Any) -> str:
    value = str(text) if text is not None else ""
    return value.replace("|", "\\|").replace("\n", " ")


def format_duration(ms: int | None) -> str:
    if ms is None:
        return "-"
    if ms < MS_PER_SECOND:
        return f"{ms}ms"
    seconds = ms / MS_PER_SECOND
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    remainder = int(seconds % 60)
    return f"{minutes}m{remainder:02d}s"


def collect_definition_flags(job: dict[str, Any], stats: JobStats) -> None:
    delivery = job.get("delivery") if isinstance(job.get("delivery"), dict) else {}
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    target = job.get("target") if isinstance(job.get("target"), dict) else {}

    if delivery.get("channel") == "feishu" and not delivery.get("to"):
        stats.flags.add("Feishu target")

    payload_kind = payload.get("kind")
    target_type = target.get("type")
    known_payload_kinds = {"agentTurn", "systemEvent"}
    if not payload_kind or payload_kind not in known_payload_kinds:
        stats.flags.add("payload.kind")
    elif target_type and payload_kind != target_type:
        stats.flags.add("payload.kind")

    if contains_qmt(job):
        stats.flags.add("QMT 关注")


def contains_qmt(value: Any) -> bool:
    if isinstance(value, dict):
        return any(contains_qmt(child) for child in value.values())
    if isinstance(value, list):
        return any(contains_qmt(child) for child in value)
    if isinstance(value, str):
        return "qmt" in value.lower()
    return False


def build_stats(jobs: list[dict[str, Any]], runs_dir: Path, cutoff_ms: int) -> dict[str, JobStats]:
    stats_by_id: dict[str, JobStats] = {}
    for job in jobs:
        job_id = str(job.get("id") or "unknown")
        stats = stats_by_id.setdefault(job_id, JobStats(job_id=job_id, job_type=job_type(job)))
        stats.job_type = job_type(job)
        collect_definition_flags(job, stats)
    scan_runs(runs_dir, stats_by_id, cutoff_ms)
    return stats_by_id


def render_report(stats_by_id: dict[str, JobStats], report_date: datetime) -> str:
    lines = [
        f"## Cron 健康报告 {report_date.strftime('%Y-%m-%d')}",
        "",
        "| Job ID | 类型 | 24h 运行次数 | 成功/失败/skipped | 成功率 | duration p95 | 最近错误 |",
        "|---|---|---:|---:|---:|---:|---|",
    ]

    for stats in sorted(stats_by_id.values(), key=lambda item: (item.failed == 0, item.job_id)):
        marker = "❗ " if stats.consecutive_failures >= 3 else ""
        flags = f" [{', '.join(sorted(stats.flags))}]" if stats.flags else ""
        latest_error = stats.latest_error or "-"
        counts = f"{stats.success}/{stats.failed}/{stats.skipped}"
        if stats.auxiliary_failures:
            counts = f"{counts} (+{stats.auxiliary_failures} auxiliary)"
        lines.append(
            "| "
            + " | ".join(
                [
                    escape_markdown_cell(f"{marker}{stats.job_id}"),
                    escape_markdown_cell(stats.job_type),
                    str(stats.runs),
                    counts,
                    stats.success_rate,
                    format_duration(stats.p95_duration_ms),
                    escape_markdown_cell(f"{latest_error}{flags}"),
                ]
            )
            + " |"
        )

    alerts = [s for s in stats_by_id.values() if s.consecutive_failures >= 3]
    flagged = [s for s in stats_by_id.values() if s.flags]
    lines.extend([
        "",
        f"- 连续失败 ≥3：{len(alerts)} 个",
        f"- 重点关注标记：{len(flagged)} 个（Feishu target / payload.kind / QMT）",
    ])
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate an Hermes cron health report.")
    parser.add_argument("--window-hours", type=int, default=DEFAULT_WINDOW_HOURS)
    parser.add_argument("--cron-dir", type=Path, default=None, help="Override cron directory")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cron_dir = args.cron_dir.expanduser() if args.cron_dir else hermes_home() / "cron"
    now = datetime.now(timezone.utc)
    cutoff_ms = int((now - timedelta(hours=args.window_hours)).timestamp() * MS_PER_SECOND)

    # SQLite primary, JSON file fallback
    import sqlite3 as _sqlite3  # noqa: F811
    _STATE_DB = Path.home() / ".hermes" / "state" / "hermes.sqlite"
    jobs_data = None
    if _STATE_DB.exists():
        try:
            conn = _sqlite3.connect(str(_STATE_DB)); conn.row_factory = _sqlite3.Row
            rows = conn.cursor().execute("SELECT job_json FROM cron_jobs ORDER BY sort_order, job_id").fetchall()
            conn.close()
            jobs_data = {"jobs": [json.loads(r["job_json"]) for r in rows]}
        except Exception:
            pass
    if jobs_data is None:
        for name in ("jobs.json", "jobs.json.migrated"):
            p = cron_dir / name
            if p.exists():
                jobs_data = load_json(p)
                break
    if jobs_data is None:
        print("No cron data found (SQLite and JSON both unavailable)", file=sys.stderr)
        return 1
    jobs = iter_jobs(jobs_data)
    stats_by_id = build_stats(jobs, cron_dir / "runs", cutoff_ms)
    print(render_report(stats_by_id, datetime.now().astimezone()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
