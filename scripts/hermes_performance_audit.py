#!/usr/bin/env python3
"""Hermes cron performance audit.

Scans ~/.hermes/cron/runs/*.jsonl and produces a Markdown report with:
- overall success/failure/timeout stats
- duration distribution
- slowest jobs
- failure hotspots
- enabled-job coverage within a time window
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore


OK_STATUSES = {"ok", "success"}
FAIL_STATUSES = {"error", "failed", "fail"}
TIMEOUT_HINTS = ("timeout", "timed out")


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    vals = sorted(values)
    rank = (len(vals) - 1) * p
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return vals[lo]
    return vals[lo] + (vals[hi] - vals[lo]) * (rank - lo)


def fmt_ms(ms: float) -> str:
    sec = ms / 1000.0
    if sec < 60:
        return f"{sec:.1f}s"
    mins = sec / 60.0
    if mins < 60:
        return f"{mins:.1f}m"
    return f"{mins / 60.0:.2f}h"


def classify_status(event: dict[str, Any]) -> str:
    status = str(event.get("status", "")).lower()
    if status in OK_STATUSES:
        return "ok"
    err = str(event.get("error", "")).lower()
    summary = str(event.get("summary", "")).lower()
    if status == "timeout" or any(h in err for h in TIMEOUT_HINTS) or any(
        h in summary for h in TIMEOUT_HINTS
    ):
        return "timeout"
    if status in FAIL_STATUSES or status:
        return "error"
    return "unknown"


def read_jobs_index(jobs_file: Path) -> dict[str, dict[str, Any]]:
    if not jobs_file.exists():
        return {}
    data = json.loads(jobs_file.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for job in data.get("jobs", []):
        jid = str(job.get("id", "")).strip()
        if not jid:
            continue
        out[jid] = job
    return out


def parse_run_events(
    runs_dir: Path, window_start_ms: int
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    events: list[dict[str, Any]] = []
    counters = {"files": 0, "lines": 0, "json_errors": 0}
    for path in sorted(runs_dir.glob("*.jsonl")):
        counters["files"] += 1
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                counters["lines"] += 1
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    counters["json_errors"] += 1
                    continue
                if rec.get("action") != "finished":
                    continue
                ts = int(rec.get("runAtMs") or rec.get("ts") or 0)
                if ts < window_start_ms:
                    continue
                rec["_source_file"] = path.name
                events.append(rec)
    return events, counters


def build_report(
    events: list[dict[str, Any]],
    jobs_index: dict[str, dict[str, Any]],
    now: dt.datetime,
    days: int,
    counters: dict[str, int],
) -> str:
    total = len(events)
    statuses = Counter(classify_status(e) for e in events)
    durations = [float(e["durationMs"]) for e in events if isinstance(e.get("durationMs"), (int, float))]
    p50 = percentile(durations, 0.5)
    p90 = percentile(durations, 0.9)
    p95 = percentile(durations, 0.95)

    by_job: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in events:
        jid = str(e.get("jobId") or Path(e.get("_source_file", "")).stem)
        by_job[jid].append(e)

    job_rows: list[dict[str, Any]] = []
    failure_reasons: Counter[str] = Counter()
    for jid, rows in by_job.items():
        durs = [float(r["durationMs"]) for r in rows if isinstance(r.get("durationMs"), (int, float))]
        sc = Counter(classify_status(r) for r in rows)
        job_name = str(jobs_index.get(jid, {}).get("name") or jid)
        for r in rows:
            cls = classify_status(r)
            if cls in {"error", "timeout"}:
                reason = str(r.get("error") or r.get("summary") or "unknown").split("\n")[0][:140]
                failure_reasons[reason] += 1
        job_rows.append(
            {
                "jobId": jid,
                "name": job_name,
                "runs": len(rows),
                "ok": sc["ok"],
                "error": sc["error"],
                "timeout": sc["timeout"],
                "error_rate": (sc["error"] + sc["timeout"]) / len(rows),
                "avg_ms": mean(durs) if durs else 0.0,
                "p95_ms": percentile(durs, 0.95) if durs else 0.0,
                "max_ms": max(durs) if durs else 0.0,
            }
        )

    slow_top = sorted(job_rows, key=lambda x: (x["p95_ms"], x["avg_ms"]), reverse=True)[:10]
    unstable_top = sorted(job_rows, key=lambda x: (x["error_rate"], x["runs"]), reverse=True)[:10]

    enabled_jobs = {
        jid: j
        for jid, j in jobs_index.items()
        if bool(j.get("enabled", False))
    }
    active_job_ids = set(by_job.keys())
    missing_enabled = []
    for jid, j in enabled_jobs.items():
        if jid not in active_job_ids:
            missing_enabled.append((jid, str(j.get("name", jid))))
    missing_enabled.sort(key=lambda x: x[1].lower())

    lines: list[str] = []
    lines.append(f"# Hermes Performance Audit ({now.strftime('%Y-%m-%d %H:%M:%S %Z')})")
    lines.append("")
    lines.append(f"- Window: last **{days}** days")
    lines.append(f"- Finished runs analyzed: **{total}**")
    lines.append(f"- Source files: **{counters['files']}** (`cron/runs/*.jsonl`)")
    lines.append(f"- Parsed lines: **{counters['lines']}** (JSON errors: **{counters['json_errors']}**)")
    lines.append("")
    lines.append("## Overall Health")
    lines.append("")
    lines.append(f"- OK: **{statuses['ok']}**")
    lines.append(f"- Error: **{statuses['error']}**")
    lines.append(f"- Timeout: **{statuses['timeout']}**")
    lines.append(f"- Unknown: **{statuses['unknown']}**")
    if total:
        lines.append(f"- Success rate: **{statuses['ok'] / total * 100:.1f}%**")
    if durations:
        lines.append(f"- Duration median (P50): **{fmt_ms(p50)}**")
        lines.append(f"- Duration P90: **{fmt_ms(p90)}**")
        lines.append(f"- Duration P95: **{fmt_ms(p95)}**")
    lines.append("")
    lines.append("## Slowest Jobs (by P95)")
    lines.append("")
    lines.append("| Job | Runs | Error% | Avg | P95 | Max |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for r in slow_top:
        lines.append(
            f"| {r['name']} (`{r['jobId']}`) | {r['runs']} | {r['error_rate']*100:.1f}% | {fmt_ms(r['avg_ms'])} | {fmt_ms(r['p95_ms'])} | {fmt_ms(r['max_ms'])} |"
        )
    lines.append("")
    lines.append("## Failure Hotspots")
    lines.append("")
    lines.append("| Job | Runs | Errors | Timeouts | Error% |")
    lines.append("|---|---:|---:|---:|---:|")
    for r in unstable_top:
        lines.append(
            f"| {r['name']} (`{r['jobId']}`) | {r['runs']} | {r['error']} | {r['timeout']} | {r['error_rate']*100:.1f}% |"
        )
    lines.append("")
    lines.append("Top failure reasons:")
    if failure_reasons:
        for reason, cnt in failure_reasons.most_common(8):
            lines.append(f"- {cnt}x {reason}")
    else:
        lines.append("- None in selected window.")
    lines.append("")
    lines.append("## Enabled Jobs Without Runs In Window")
    lines.append("")
    if missing_enabled:
        for jid, name in missing_enabled[:30]:
            lines.append(f"- {name} (`{jid}`)")
        if len(missing_enabled) > 30:
            lines.append(f"- ... and {len(missing_enabled)-30} more")
    else:
        lines.append("- None.")
    lines.append("")

    lines.append("## Optimization Suggestions")
    lines.append("")
    suggestions: list[str] = []
    if p95 > 5 * 60 * 1000:
        suggestions.append(
            "P95 run duration is above 5 minutes: split long workflows into smaller cron jobs and isolate slow external calls."
        )
    noisy = [r for r in unstable_top if r["runs"] >= 3 and r["error_rate"] >= 0.2]
    if noisy:
        suggestions.append(
            "Some jobs have >=20% error/timeout rates: add retry/backoff and explicit dependency prechecks before main execution."
        )
    if missing_enabled:
        suggestions.append(
            "There are enabled jobs with no runs in the window: verify schedule timezone/expr and check whether jobs are effectively disabled by conditions."
        )
    if not suggestions:
        suggestions.append(
            "Health is generally stable in the selected window. Focus on top 1-2 slow jobs for incremental wins (cache, incremental updates, reduced payload)."
        )
    for i, s in enumerate(suggestions, 1):
        lines.append(f"{i}. {s}")
    lines.append("")
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate Hermes cron performance audit report.")
    p.add_argument("--runs-dir", default="/Users/loyuruan/.hermes/cron/runs", help="Path to cron runs directory.")
    p.add_argument("--jobs-file", default="/Users/loyuruan/.hermes/cron/jobs.json", help="Path to cron jobs.json.")
    p.add_argument("--days", type=int, default=7, help="Lookback window in days.")
    p.add_argument("--tz", default="Asia/Shanghai", help="Timezone for report timestamps.")
    p.add_argument(
        "--output",
        default="",
        help="Output markdown file path. Defaults to ~/.hermes/memory/hermes-performance-audit-YYYY-MM-DD.md",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    tz = ZoneInfo(args.tz) if ZoneInfo else None
    now = dt.datetime.now(tz=tz)
    runs_dir = Path(args.runs_dir)
    jobs_file = Path(args.jobs_file)

    window_start = now - dt.timedelta(days=args.days)
    window_start_ms = int(window_start.timestamp() * 1000)

    jobs_index = read_jobs_index(jobs_file)
    events, counters = parse_run_events(runs_dir, window_start_ms)

    report = build_report(events, jobs_index, now, args.days, counters)

    if args.output:
        output = Path(args.output)
    else:
        output = Path(f"/Users/loyuruan/.hermes/memory/hermes-performance-audit-{now:%Y-%m-%d}.md")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report + "\n", encoding="utf-8")

    print(str(output))
    print(f"runs={len(events)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
