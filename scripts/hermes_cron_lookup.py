#!/usr/bin/env python3
"""Read-only lookup for Hermes cron jobs, state, and recent runs.

Data sources (authoritative, verified 2026-06-20):
  - 任务定义 + 运行状态: cron/jobs.json
      顶层 {"jobs": [...], "updated_at": ...}，每个 job 自带下划线状态字段:
        last_run_at  (ISO 8601 字符串)   next_run_at (ISO 8601 字符串)
        last_status  (ok / error / ...)  last_error  (字符串或 null)
  - 运行历史: cron/output/{jid}/*.md
      每次运行一个 markdown 文件，文件名 = 运行时刻 (YYYY-MM-DD_HH-MM-SS.md)。
      成功运行内容为 "Status: silent (empty output)"；失败为 "Status: script failed" + 错误体。

历史兼容（这些数据源已不存在，但保留 fallback 以防旧环境）:
  - cron/jobs-state.json   (驼峰毫秒字段 lastRunAtMs 等)
  - cron/runs/{jid}.jsonl  (事件流)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# 路径与加载
# ---------------------------------------------------------------------------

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
        # 文件损坏不要让整个查询崩掉：有 default 就回退，否则报错退出
        if default is not None:
            sys.stderr.write(f"warning: invalid JSON in {path}: {exc}\n")
            return default
        raise SystemExit(f"invalid JSON in {path}: {exc}") from exc


def load_cron_jobs(cron_dir: Path, *, source_label: str | None = None) -> tuple[list[dict[str, Any]], str]:
    """加载 Hermes cron jobs，返回 (jobs_list, source_label)。"""
    primary = cron_dir / "jobs.json"
    if primary.exists():
        data = load_json(primary)
        return iter_jobs(data), source_label or "~/.hermes/cron/jobs.json"
    raise SystemExit("Hermes cron jobs not found — ~/.hermes/cron/jobs.json is missing")


def iter_jobs(data: Any) -> list[dict[str, Any]]:
    """从 jobs.json 顶层提取 job 列表，兼容 list / dict 两种 jobs 字段形态。"""
    if isinstance(data, list):
        container = data
    elif isinstance(data, dict):
        container = data.get("jobs", [])
    else:
        return []

    if isinstance(container, list):
        return [job for job in container if isinstance(job, dict)]
    if isinstance(container, dict):
        # 旧格式: {"jobs": {"id": {...}}}
        return [job for job in container.values() if isinstance(job, dict)]
    return []


# ---------------------------------------------------------------------------
# job 字段提取（同时支持下划线 ISO 字段与驼峰毫秒字段）
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 时间格式化（兼容 ISO 字符串、毫秒时间戳、秒时间戳）
# ---------------------------------------------------------------------------

_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T")


def format_time(value: Any) -> str:
    """把任意时间表示规范成本地 ISO 字符串。支持 None/空/ISO/毫秒/秒。"""
    if value is None:
        return "-"
    if isinstance(value, str):
        s = value.strip()
        if not s or s in ("-", "null"):
            return "-"
        # 已经是 ISO 字符串：解析后重新格式化，保证可排序、可读
        if _ISO_RE.match(s):
            return _normalize_iso(s)
        # 纯数字字符串当时间戳
        if s.isdigit():
            return format_ms(int(s))
        return s
    if isinstance(value, (int, float)):
        return format_ms(value)
    return str(value)


def _normalize_iso(s: str) -> str:
    try:
        # fromisoformat 支持 "+08:00"；不支持 Z 结尾，统一替换
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone().isoformat(timespec="seconds")
    except ValueError:
        return s


def format_ms(ms: Any) -> str:
    if not isinstance(ms, (int, float)) or ms <= 0:
        return "-"
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 状态提取：优先 job 自身的下划线字段，其次 jobs-state.json overlay
# ---------------------------------------------------------------------------

def first_present(job: dict[str, Any], state: dict[str, Any], *keys: str) -> Any:
    """从 job 自身或 state overlay 里取第一个非空值。"""
    for src in (job, state):
        for key in keys:
            value = src.get(key)
            if value not in (None, "", []):
                return value
    return None


def state_for(job: dict[str, Any], state_data: Any, jid: str) -> dict[str, Any]:
    """合并 job 内嵌状态与 jobs-state.json overlay（若存在）。"""
    merged: dict[str, Any] = {}

    # 1) jobs-state.json overlay（驼峰毫秒字段，旧格式，可能不存在）
    if isinstance(state_data, dict):
        jobs = state_data.get("jobs")
        entry: Any = None
        if isinstance(jobs, dict):
            entry = jobs.get(jid)
        elif entry is None:
            entry = state_data.get(jid)
        if isinstance(entry, dict):
            state_blob = entry.get("state")
            merged.update(state_blob if isinstance(state_blob, dict) else entry)

    # 2) job 内嵌状态（下划线 ISO 字段，当前权威格式）覆盖 overlay
    embedded = job.get("state")
    if isinstance(embedded, dict) and embedded:
        merged.update(embedded)

    return merged


def latest_status(job: dict[str, Any], state: dict[str, Any]) -> str:
    value = first_present(job, state, "last_status", "lastStatus", "status", "state")
    if value in (None, "", "scheduled", "running", "idle"):
        # state 字段（如 "scheduled"）不是运行结果，区分对待：
        # 仅当没有真正的 last_status 时，回退显示运行态
        real = first_present(job, state, "last_status", "lastStatus", "status")
        if real:
            return str(real)
        return "-" if value in (None, "") else f"~{value}"
    return str(value)


def latest_error(job: dict[str, Any], state: dict[str, Any]) -> str:
    value = first_present(job, state, "last_error", "lastError", "error", "deliveryError")
    if not value:
        return ""
    text = str(value)
    # last_error 可能是多行（含 stdout/duration），只取首段摘要
    first_line = text.splitlines()[0].strip()
    return first_line[:200]


def _status_from_latest_run(output_dir: Path, jid: str) -> str | None:
    """Read the most recent cron/output/{jid}/*.md and return its parsed status.

    Returns None when no run file exists.  The output md is the actual run
    artifact (written by the cron script), so it's more trustworthy than the
    last_status field in jobs.json, which the scheduler records from exit code
    alone — and no_agent scripts always exit 0 even on failure (they emit a
    status=failed summary instead), so jobs.json wrongly shows "ok".
    """
    job_out = output_dir / jid
    if not job_out.is_dir():
        return None
    try:
        files = [f for f in job_out.iterdir() if f.is_file() and f.suffix == ".md"]
    except OSError:
        return None
    # Pick the latest by filename stamp (YYYY-MM-DD_HH-MM-SS.md sorts lexically).
    files.sort(key=lambda p: _parse_run_filename(p.name) or "", reverse=True)
    for f in files:
        info = _parse_run_md(f)
        status = info.get("status")
        if status:
            return status
    return None


def job_record(job: dict[str], state_data: Any, output_dir: Path | None = None) -> dict[str, Any]:
    jid = job_id(job)
    state = state_for(job, state_data, jid)
    status = latest_status(job, state)
    # jobs.json's last_status is unreliable for no_agent jobs (they exit 0 even
    # on failure). When the latest output md disagrees, prefer the md.
    if output_dir is not None:
        run_status = _status_from_latest_run(output_dir, jid)
        if run_status and run_status != status:
            status = run_status
    return {
        "runner": "hermes-cron",
        "id": jid,
        "enabled": bool(job.get("enabled", False)),
        "agent": job_agent(job),
        "schedule": job_schedule(job),
        "nextRunAt": first_present(job, state, "next_run_at", "nextRunAt", "nextRunAtMs"),
        "lastRunAt": first_present(job, state, "last_run_at", "lastRunAt", "lastRunAtMs"),
        "lastStatus": status,
        "lastError": latest_error(job, state),
        "name": str(job.get("name") or job.get("label") or ""),
        "source": str(job.get("_source") or "~/.hermes/cron/jobs.json"),
    }


# ---------------------------------------------------------------------------
# 运行历史：解析 cron/output/{jid}/*.md
# ---------------------------------------------------------------------------

_RUN_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[_T](\d{2}-\d{2}-\d{2})\.md$")


def _parse_run_filename(name: str) -> str | None:
    """2026-06-20_20-04-46.md -> '2026-06-20 20:04:46'（用于排序与展示）。"""
    m = _RUN_FILE_RE.match(name)
    if not m:
        return None
    return f"{m.group(1)} {m.group(2).replace('-', ':')}"


def _parse_run_md(path: Path) -> dict[str, str]:
    """从 output markdown 抽取 status / mode / 错误首行。失败时尽量降级。"""
    info: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return info

    # Status appears in two formats:
    #   (a) agent-type runs: "**Status:** silent (empty output)" / "script failed"
    #   (b) no_agent scripts: "status=failed" / "status=ok" (key=value, before
    #       the "--- output_tail ---" block).  Only present when the script
    #       actually wrote a failure summary; silent-success runs emit nothing.
    m = re.search(r"\*\*Status:\*\*\s*(.+)", text)
    if m:
        raw = m.group(1).strip()
        if raw.startswith("silent"):
            info["status"] = "ok"
        elif "fail" in raw.lower() or "error" in raw.lower():
            info["status"] = "error"
        else:
            info["status"] = raw.split()[0] if raw else "-"
    else:
        m = re.search(r"(?m)^status=(\S+)", text)
        if m:
            raw = m.group(1).strip().strip("`\",")
            if "fail" in raw.lower() or raw.lower() in {"error", "err"}:
                info["status"] = "error"
            else:
                info["status"] = raw or "-"
        else:
            info["status"] = "ok"  # 无显式状态的成功输出

    m = re.search(r"\*\*Mode:\*\*\s*(.+)", text)
    if m:
        info["mode"] = m.group(1).strip()

    # 失败时提取首条有意义错误行（"Script exited with code N" 或 output_tail 首行）
    if info["status"] == "error":
        m = re.search(r"Script exited with code \d+", text)
        if m:
            info["error"] = m.group(0)
        else:
            tail = re.search(r"---+\s*output_tail\s*-+\s*\n(.+)", text)
            if tail:
                info["error"] = tail.group(1).strip().splitlines()[0][:160]
    return info


def load_runs(output_dir: Path, jid: str, tail: int) -> list[dict[str, Any]]:
    """读取 cron/output/{jid}/ 下最近 tail 次运行，按时间倒序。"""
    job_out = output_dir / jid
    if not job_out.is_dir():
        return []

    entries: list[tuple[str, Path]] = []
    try:
        for name in job_out.iterdir():
            if name.is_file() and name.suffix == ".md":
                stamp = _parse_run_filename(name.name)
                if stamp:
                    entries.append((stamp, name))
    except OSError:
        return []

    # 文件名时间戳字典序 == 运行时间序；倒序后取最近 tail 条
    entries.sort(key=lambda pair: pair[0], reverse=True)
    runs: list[dict[str, Any]] = []
    for stamp, path in entries[: max(tail, 0)]:
        meta = _parse_run_md(path)
        runs.append(
            {
                "runAt": stamp,
                "status": meta.get("status", "-"),
                "mode": meta.get("mode", "-"),
                "error": meta.get("error", ""),
                "file": str(path),
            }
        )
    return runs


def run_record_from_md(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "runAt": entry.get("runAt", "-"),
        "status": entry.get("status", "-"),
        "mode": entry.get("mode", "-"),
        "error": entry.get("error", ""),
        "file": entry.get("file", ""),
    }


# ---------------------------------------------------------------------------
# 列表过滤 / 排序 / 输出
# ---------------------------------------------------------------------------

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
    if args.status:
        wanted_status = args.status.lower()
        result = [
            record
            for record in result
            if wanted_status in str(record.get("lastStatus", "")).lower()
        ]
    return result


def _fmt_record_value(record: dict[str, Any], key: str) -> str:
    value = record.get(key, "-")
    if key in ("nextRunAt", "lastRunAt"):
        return format_time(value)
    if key == "lastStatus":
        return str(record.get("lastStatus") or "-")
    return str(value)


def print_jobs(records: list[dict[str, Any]]) -> None:
    if not records:
        print("no matching cron jobs")
        return
    print("runner\tid\tenabled\tagent\tschedule\tnextRunAt\tlastRunAt\tlastStatus\tname")
    for record in records:
        print(
            "\t".join(
                _fmt_record_value(record, key)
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


# ---------------------------------------------------------------------------
# system crontab
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 历史 overlay（保留扩展点，当前无 live 数据源）
# ---------------------------------------------------------------------------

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


def print_runs(records: list[dict[str, Any]]) -> None:
    if not records:
        print("no run history")
        return
    print("runAt\tstatus\tmode\terror")
    for record in records:
        print(
            "\t".join(
                str(record[key])
                for key in ("runAt", "status", "mode", "error")
            )
        )


def print_runs_verbose(records: list[dict[str, Any]]) -> None:
    """人类友好版历史输出，带文件路径。"""
    if not records:
        print("no run history")
        return
    for i, record in enumerate(records):
        marker = "✗" if record.get("status") == "error" else "·"
        print(f"[{i+1}] {marker} {record.get('runAt', '-')}  status={record.get('status', '-')}")
        if record.get("mode") and record["mode"] != "-":
            print(f"    mode:   {record['mode']}")
        if record.get("error"):
            print(f"    error:  {record['error']}")
        if record.get("file"):
            print(f"    file:   {record['file']}")


# ---------------------------------------------------------------------------
# 排序键
# ---------------------------------------------------------------------------

def _sort_key(field: str):
    """生成按指定字段排序的 key 函数，空值兜底。"""
    if field in ("lastRunAt", "nextRunAt"):
        return lambda r: format_time(r.get(field)) or ""
    return lambda r: str(r.get(field) or "")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Look up Hermes cron jobs from disk.")
    parser.add_argument("--cron-dir", type=Path, default=None, help="Override ~/.hermes/cron")
    parser.add_argument("--id", action="append", help="Exact job id. Can be repeated.")
    parser.add_argument("--grep", help="Case-insensitive search over id/name/comment/payload/agent")
    parser.add_argument("--enabled", action="store_true", help="Show only enabled jobs")
    parser.add_argument("--next", type=int, nargs="?", const=20, help="Show next N jobs by nextRunAt")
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
    parser.add_argument("--status", help="Filter by last status substring (e.g. error, ok)")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of tab-separated text")
    parser.add_argument(
        "--sort",
        choices=("lastRunAt", "agent", "name", "id", "nextRunAt"),
        default=None,
        help="Sort output by field (ascending) — ignored in --json and --next modes",
    )
    parser.add_argument("--group", action="store_true", help="Group output by agent field (ignored in --json mode)")
    return parser


def _show_runs(args: argparse.Namespace, cron_dir: Path) -> int:
    """处理 --runs：从 cron/output/{jid}/*.md 读取历史。"""
    runs = load_runs(cron_dir / "output", args.runs, args.tail)
    records = [run_record_from_md(r) for r in runs]
    if args.json:
        print(json.dumps({"jobId": args.runs, "runs": records}, ensure_ascii=False, indent=2))
    else:
        print_runs_verbose(records)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cron_dir = args.cron_dir.expanduser() if args.cron_dir else hermes_home() / "cron"
    jobs, source_label = load_cron_jobs(cron_dir, source_label=None)
    # jobs-state.json 是旧格式 overlay，可能不存在；缺失时返回空 dict 不影响主流程
    state_data = load_json(cron_dir / "jobs-state.json", default={})

    if args.runs:
        return _show_runs(args, cron_dir)

    jobs = apply_live_overlay(jobs, load_live_jobs_overlay())
    for job in jobs:
        job.setdefault("_source", source_label)
    records = [job_record(job, state_data, cron_dir / "output") for job in jobs]
    if args.include_crontab:
        crontab_text = read_system_crontab(args.crontab_file)
        source = str(args.crontab_file) if args.crontab_file else "crontab -l"
        records.extend(parse_crontab_records(crontab_text, source=source))
    records = filter_records(records, args)

    if args.next is not None:
        with_next = [record for record in records if format_time(record.get("nextRunAt")) != "-"]
        if with_next:
            records = sorted(with_next, key=lambda r: format_time(r.get("nextRunAt")))[: args.next]
        else:
            records = records[: args.next]
    elif args.sort and not args.json:
        records = sorted(records, key=_sort_key(args.sort))

    if args.json:
        # JSON 输出前把时间字段也规范化
        for record in records:
            for key in ("nextRunAt", "lastRunAt"):
                record[key] = format_time(record.get(key))
        print(json.dumps({"jobs": records}, ensure_ascii=False, indent=2))
    elif args.group:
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
