#!/usr/bin/env python3
"""Collect bounded routing-reflection evidence for the daily Hermes cron.

This script keeps the daily routing review cheap: it gathers structured cron
and config evidence locally, writes a compact report, and leaves only a small
summary for the LLM to interpret.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import cron_health_report


def run_command(cmd: list[str], timeout: int = 20) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout", "cmd": cmd}
    return {
        "ok": completed.returncode == 0,
        "returncode": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip(),
        "cmd": cmd,
    }


def hermes_home() -> Path:
    return Path.home() / ".hermes"


def load_jobs(cron_dir: Path) -> list[dict[str, Any]]:
    # Try SQLite first
    _state_db = Path.home() / ".hermes" / "state" / "hermes.sqlite"
    if _state_db.exists():
        try:
            import sqlite3
            conn = sqlite3.connect(str(_state_db)); conn.row_factory = sqlite3.Row
            rows = conn.cursor().execute("SELECT job_json FROM cron_jobs ORDER BY sort_order, job_id").fetchall()
            conn.close()
            return [json.loads(r["job_json"]) for r in rows]
        except Exception:
            pass
    # Fallback to JSON file
    for name in ("jobs.json", "jobs.json.migrated"):
        p = cron_dir / name
        if p.exists():
            data = cron_health_report.load_json(p)
            return cron_health_report.iter_jobs(data)
    return []


def summarize_cron(jobs: list[dict[str, Any]], cron_dir: Path, window_hours: int) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    cutoff_ms = int((now - timedelta(hours=window_hours)).timestamp() * 1000)
    stats_by_id = cron_health_report.build_stats(jobs, cron_dir / "runs", cutoff_ms)
    names = {str(job.get("id")): str(job.get("name") or job.get("id")) for job in jobs}
    agents = {str(job.get("id")): str(job.get("agentId") or "-") for job in jobs}

    problems = []
    for job_id, stats in stats_by_id.items():
        if stats.failed or stats.consecutive_failures or stats.latest_error:
            problems.append(
                {
                    "id": job_id,
                    "name": names.get(job_id, job_id),
                    "agentId": agents.get(job_id, "-"),
                    "runs": stats.runs,
                    "success": stats.success,
                    "failed": stats.failed,
                    "skipped": stats.skipped,
                    "successRate": stats.success_rate,
                    "consecutiveFailures": stats.consecutive_failures,
                    "p95Duration": cron_health_report.format_duration(stats.p95_duration_ms),
                    "latestError": stats.latest_error[:240],
                    "flags": sorted(stats.flags),
                }
            )

    problems.sort(key=lambda item: (item["consecutiveFailures"], item["failed"], item["runs"]), reverse=True)
    return {
        "windowHours": window_hours,
        "totalJobs": len(jobs),
        "enabledJobs": sum(1 for job in jobs if job.get("enabled", True)),
        "agentCounts": dict(Counter(str(job.get("agentId") or "-") for job in jobs)),
        "problemJobs": problems[:8],
        "consecutiveFailureJobs": sum(1 for item in problems if item["consecutiveFailures"] >= 3),
    }


def build_report(summary: dict[str, Any]) -> str:
    cron = summary["cron"]
    lines = [
        f"# 每日路由复盘证据 {summary['generatedAt']}",
        "",
        "## Cron 摘要",
        f"- 统计窗口：{cron['windowHours']}h",
        f"- Jobs：{cron['enabledJobs']}/{cron['totalJobs']} enabled",
        f"- 连续失败 >=3：{cron['consecutiveFailureJobs']}",
        f"- Agent 分布：{json.dumps(cron['agentCounts'], ensure_ascii=False, sort_keys=True)}",
        "",
        "## 异常任务",
    ]
    if cron["problemJobs"]:
        for item in cron["problemJobs"]:
            lines.append(
                "- "
                f"{item['name']} ({item['id'][:8]}, {item['agentId']}): "
                f"{item['success']}/{item['failed']}/{item['skipped']} ok/fail/skip, "
                f"p95={item['p95Duration']}, latest={item['latestError'] or '-'}"
            )
    else:
        lines.append("- 无异常任务")

    lines.extend(
        [
            "",
            "## 配置一致性",
            f"- agents_consistency_check：{summary['agentsConsistency'].get('status', 'unknown')}",
            "",
            "## Health",
            "```text",
            summary["health"].get("stdout") or summary["health"].get("stderr") or "-",
            "```",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect compact routing-reflection evidence.")
    parser.add_argument("--window-hours", type=int, default=24)
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument("--report-dir", type=Path, default=Path("memory/logs"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cron_dir = hermes_home() / "cron"
    jobs = load_jobs(cron_dir)
    agents_check = run_command(["python3", "scripts/agents_consistency_check.py", "--json"])
    agents_status = "ok"
    if not agents_check["ok"]:
        agents_status = f"failed: {agents_check.get('stderr') or agents_check.get('stdout')}"
    else:
        try:
            parsed = json.loads(agents_check["stdout"])
            summary = parsed.get("summary", {})
            agents_status = f"errors={summary.get('errors', '?')} warnings={summary.get('warnings', '?')}"
        except json.JSONDecodeError:
            agents_status = "ok-unparsed"

    summary: dict[str, Any] = {
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "cron": summarize_cron(jobs, cron_dir, args.window_hours),
        "agentsConsistency": {"status": agents_status},
        "health": run_command(["hermes", "doctor"], timeout=30),
    }

    report_path = None
    if args.write_report:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        report_path = args.report_dir / f"routing-reflection-{datetime.now().strftime('%Y%m%d')}.md"
        report_path.write_text(build_report(summary), encoding="utf-8")
        summary["reportPath"] = str(report_path)

    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    if report_path:
        print(f"REPORT_PATH={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
