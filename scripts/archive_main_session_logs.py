#!/usr/bin/env python3
"""Archive old agent session logs and trajectory files after AI Wiki intake.

This complements session_archive_weekly.py. The weekly archive only sees
standard done/failed transcript files recorded in sessions.json; agent session
directories also accumulate orphaned trajectory, reset, deleted, backup, and
checkpoint files. This script extracts a compact manifest into AI Wiki raw,
optionally compiles/indexes that raw note, then gzip-archives and removes old
source files once a per-agent threshold is reached.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


WORKSPACE = Path("/Users/loyuruan/.hermes")
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from skills.rainevo.wiki_manager.size_gate import assert_no_compiled_oversize, configured_max_bytes

AGENTS_ROOT = Path("/Users/loyuruan/.hermes/agents")
DEFAULT_AGENTS = ["main"]
RAW_DIR = WORKSPACE / "skills/rainevo/memory/MacClaw/ai/raw/记忆系统/session-log-retention"
ARCHIVE_ROOT = Path("/Users/loyuruan/.hermes/archives/main_session_logs")
STATE_DIR = WORKSPACE / "state/main_session_log_retention"
CST = timezone(timedelta(hours=8))
MB = 1024 * 1024

DEFAULT_TRIGGER_DIR_MB = 100
DEFAULT_TRIGGER_OLD_MB = 30
DEFAULT_TRIGGER_FILE_COUNT = 800
DEFAULT_TRIGGER_BIG_FILE_MB = 12

MESSAGE_LIMIT = 4
MAX_SCAN_LINES = 4000
MAX_SCAN_BYTES = 2 * 1024 * 1024

TEXT_PATH_RE = re.compile(r"(/Users/loyuruan/\.hermes/[A-Za-z0-9_./@+,\-=()]+|(?:skills|scripts|rules|cron|state|logs)/[A-Za-z0-9_./@+,\-=()]+)")
ERROR_RE = re.compile(r"(error|failed|timeout|locked|abort|exception|报错|失败|超时|锁)", re.I)


@dataclass(frozen=True)
class Candidate:
    agent: str
    path: Path
    kind: str
    session_id: str
    size: int
    mtime: datetime
    source_hash: str


@dataclass
class Extracted:
    candidate: Candidate
    first_user: str = ""
    assistant_tail: list[str] | None = None
    errors: list[str] | None = None
    paths: list[str] | None = None
    line_count: int = 0


@dataclass(frozen=True)
class AgentTarget:
    agent: str
    sessions_dir: Path


@dataclass(frozen=True)
class AgentMetrics:
    agent: str
    sessions_dir: Path
    total_bytes: int
    file_count: int
    candidate_bytes: int
    candidate_count: int
    max_file_bytes: int
    triggered: bool
    trigger_reasons: tuple[str, ...]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def classify(path: Path) -> str | None:
    name = path.name
    if name in {"sessions.json", ".usage-cost-cache.json"} or name.endswith(".lock"):
        return None
    if name.endswith(".trajectory.jsonl"):
        return "trajectory"
    if name.endswith(".trajectory-path.json"):
        return "trajectory_path"
    if ".jsonl.reset." in name:
        return "reset"
    if ".jsonl.deleted." in name:
        return "deleted"
    if ".jsonl.bak" in name or ".bak-" in name or ".backup." in name:
        return "backup"
    if ".checkpoint." in name:
        return "checkpoint"
    if name.endswith(".jsonl"):
        return "transcript"
    return None


def session_id_for(path: Path) -> str:
    name = path.name
    for marker in (
        ".trajectory.jsonl",
        ".trajectory-path.json",
        ".jsonl.reset.",
        ".jsonl.deleted.",
        ".jsonl.bak",
        ".checkpoint.",
        ".jsonl",
        ".bak-",
        ".backup.",
    ):
        if marker in name:
            return name.split(marker, 1)[0]
    return path.stem


def retention_cutoff(kind: str, run_dt: datetime, args: argparse.Namespace) -> datetime:
    keep_days = args.transcript_keep_days if kind == "transcript" else args.trajectory_keep_days
    return run_dt - timedelta(days=keep_days)


def discover_for_target(target: AgentTarget, run_dt: datetime, args: argparse.Namespace) -> tuple[list[Candidate], dict[str, int]]:
    candidates: list[Candidate] = []
    total_bytes = 0
    file_count = 0
    max_file_bytes = 0
    if not target.sessions_dir.exists():
        return candidates, {"total_bytes": 0, "file_count": 0, "max_file_bytes": 0}
    for path in sorted(target.sessions_dir.iterdir()):
        if not path.is_file():
            continue
        stat = path.stat()
        file_count += 1
        total_bytes += stat.st_size
        max_file_bytes = max(max_file_bytes, stat.st_size)
        kind = classify(path)
        if not kind:
            continue
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        if mtime >= retention_cutoff(kind, run_dt, args):
            continue
        lock = path.with_name(f"{session_id_for(path)}.jsonl.lock")
        if lock.exists():
            continue
        candidates.append(
            Candidate(
                agent=target.agent,
                path=path,
                kind=kind,
                session_id=session_id_for(path),
                size=stat.st_size,
                mtime=mtime,
                source_hash=sha256_file(path),
            )
        )
    return candidates, {"total_bytes": total_bytes, "file_count": file_count, "max_file_bytes": max_file_bytes}


def threshold_bytes(mb: int) -> int:
    return mb * MB


def evaluate_target(args: argparse.Namespace, target: AgentTarget, run_dt: datetime) -> tuple[AgentMetrics, list[Candidate]]:
    candidates, stats = discover_for_target(target, run_dt, args)
    candidate_bytes = sum(candidate.size for candidate in candidates)
    reasons: list[str] = []
    if args.force:
        reasons.append("force")
    if args.trigger_dir_mb and stats["total_bytes"] >= threshold_bytes(args.trigger_dir_mb):
        reasons.append(f"dir>={args.trigger_dir_mb}MB")
    if args.trigger_old_mb and candidate_bytes >= threshold_bytes(args.trigger_old_mb):
        reasons.append(f"old>={args.trigger_old_mb}MB")
    if args.trigger_file_count and stats["file_count"] >= args.trigger_file_count:
        reasons.append(f"files>={args.trigger_file_count}")
    if args.trigger_big_file_mb and stats["max_file_bytes"] >= threshold_bytes(args.trigger_big_file_mb):
        reasons.append(f"single>={args.trigger_big_file_mb}MB")
    metrics = AgentMetrics(
        agent=target.agent,
        sessions_dir=target.sessions_dir,
        total_bytes=stats["total_bytes"],
        file_count=stats["file_count"],
        candidate_bytes=candidate_bytes,
        candidate_count=len(candidates),
        max_file_bytes=stats["max_file_bytes"],
        triggered=bool(reasons),
        trigger_reasons=tuple(reasons),
    )
    if not metrics.triggered:
        candidates = []
    return metrics, candidates


def resolve_targets(args: argparse.Namespace) -> list[AgentTarget]:
    if args.sessions_dir:
        agent = args.agent or args.sessions_dir.parent.name
        return [AgentTarget(agent=agent, sessions_dir=args.sessions_dir)]
    return [AgentTarget(agent=agent, sessions_dir=AGENTS_ROOT / agent / "sessions") for agent in args.agents]


def compact(text: str, limit: int = 360) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    keep = max(30, (limit - 15) // 2)
    return f"{text[:keep]} ... {text[-keep:]}"


def content_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("content"), str):
                    parts.append(item["content"])
        return "\n".join(parts)
    if isinstance(value, dict):
        for key in ("text", "content", "message"):
            if isinstance(value.get(key), str):
                return value[key]
    return ""


def extract(candidate: Candidate) -> Extracted:
    result = Extracted(candidate=candidate, assistant_tail=[], errors=[], paths=[])
    if candidate.path.suffix not in {".jsonl", ".json"} and ".jsonl" not in candidate.path.name:
        return result

    bytes_seen = 0
    path_hits: set[str] = set()
    with candidate.path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            bytes_seen += len(raw.encode("utf-8", errors="ignore"))
            if result.line_count >= MAX_SCAN_LINES or bytes_seen >= MAX_SCAN_BYTES:
                break
            result.line_count += 1
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                if ERROR_RE.search(raw):
                    result.errors.append(compact(raw, 240))
                continue

            msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj
            role = str(msg.get("role") or obj.get("role") or "")
            text = content_text(msg.get("content") if isinstance(msg, dict) else obj.get("content"))
            if not text:
                text = content_text(obj.get("text"))
            if not text:
                continue
            text = compact(text, 700)
            if role == "user" and not result.first_user:
                result.first_user = text
            elif role == "assistant":
                result.assistant_tail.append(text)
                result.assistant_tail = result.assistant_tail[-MESSAGE_LIMIT:]
            if ERROR_RE.search(text):
                result.errors.append(compact(text, 260))
                result.errors = result.errors[:MESSAGE_LIMIT]
            for hit in TEXT_PATH_RE.findall(text):
                path_hits.add(hit.replace("/Users/loyuruan/.hermes/", ""))

    result.paths = sorted(path_hits)[:10]
    return result


def raw_path(run_dt: datetime) -> Path:
    stamp = run_dt.astimezone(CST).strftime("%Y%m%dT%H%M%S%z")
    return RAW_DIR / f"agent-session-log-retention-{stamp}.md"


def render_raw(extracted: list[Extracted], metrics: list[AgentMetrics], run_dt: datetime, args: argparse.Namespace) -> str:
    today = run_dt.astimezone(CST).date().isoformat()
    sources = "\n".join(f'  - "agent-session-log:{item.candidate.agent}:{item.candidate.session_id}:{item.candidate.kind}"' for item in extracted)
    counts = Counter(item.candidate.kind for item in extracted)
    by_agent = Counter(item.candidate.agent for item in extracted)
    total_size = sum(item.candidate.size for item in extracted)
    lines = [
        "---",
        f'title: "Agent Session Log Retention {today}"',
        'type: "source-summary"',
        'domain: "ai"',
        'category: "记忆系统"',
        "sources:",
        sources or '  - "agent-session-log:none"',
        "provenance:",
        '  workflow: "archive_main_session_logs"',
        '  source_root: "~/.hermes/agents/*/sessions"',
        f"  keep_days: {args.keep_days}",
        f"  transcript_keep_days: {args.transcript_keep_days}",
        f"  trajectory_keep_days: {args.trajectory_keep_days}",
        f"  file_count: {len(extracted)}",
        f"  total_bytes: {total_size}",
        f'  generated_at: "{run_dt.isoformat()}"',
        f'created: "{today}"',
        f'updated: "{today}"',
        'status: "raw"',
        'confidence: "medium"',
        'generated_by: "archive_main_session_logs.py"',
        "tags:",
        "  - ai",
        "  - session-log-retention",
        "  - operations",
        "  - memory",
        "---",
        "",
        f"# Agent Session Log Retention {today}",
        "",
        "## Summary",
        f"- Retention target: keep transcripts from the last {args.transcript_keep_days} days and trajectory/runtime files from the last {args.trajectory_keep_days} days in active sessions directories.",
        f"- Archived file count: {len(extracted)}.",
        f"- Archived byte total: {total_size}.",
        "- Archived agents: " + ", ".join(f"{agent}={count}" for agent, count in sorted(by_agent.items())),
        "- File types: " + ", ".join(f"{kind}={count}" for kind, count in sorted(counts.items())),
        "",
        "## Trigger Metrics",
    ]
    for metric in metrics:
        lines.append(
            f"- {metric.agent}: triggered={str(metric.triggered).lower()}; reasons={','.join(metric.trigger_reasons) or 'none'}; "
            f"dir_bytes={metric.total_bytes}; file_count={metric.file_count}; old_candidate_bytes={metric.candidate_bytes}; "
            f"old_candidate_count={metric.candidate_count}; max_file_bytes={metric.max_file_bytes}"
        )
    lines.extend(
        [
        "",
        "## Extracted Signals",
        ]
    )
    for item in extracted:
        c = item.candidate
        lines.extend(
            [
                f"### {c.agent}/{c.session_id} ({c.kind})",
                f"- Source file: `{c.path}`",
                f"- Mtime: `{c.mtime.astimezone(CST).isoformat()}`; size: `{c.size}`; sha256: `{c.source_hash[:16]}`",
                f"- First user: {item.first_user or 'not extracted'}",
                f"- Assistant tail: {compact(' / '.join(item.assistant_tail or []), 700) or 'not extracted'}",
                f"- Errors: {compact(' / '.join(item.errors or []), 500) or 'none extracted'}",
                f"- Paths: {', '.join(f'`{p}`' for p in (item.paths or [])) or 'none extracted'}",
                "",
            ]
        )
    return "\n".join(lines)


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_path = Path(tmp.name)
    tmp_path.replace(path)


def enforce_raw_size_budget(text: str, *, max_bytes: int | None = None) -> str:
    limit = max_bytes or configured_max_bytes()
    if len(text.encode("utf-8")) <= limit:
        return text
    notice = (
        "\n\n## 体积截断说明\n\n"
        "本次 session retention 摘要超过 50KB，已保留头部指标和前部关键条目；"
        "完整原文仅保存在 vault 外 gzip 归档。\n"
    )
    budget = max(1024, limit - len(notice.encode("utf-8")) - 1024)
    kept: list[str] = []
    used = 0
    for line in text.splitlines():
        encoded = (line + "\n").encode("utf-8")
        if used + len(encoded) > budget:
            break
        kept.append(line)
        used += len(encoded)
    return "\n".join(kept).rstrip() + notice


def archive_path(candidate: Candidate, run_dt: datetime) -> Path:
    day = run_dt.astimezone(CST).strftime("%Y-%m-%d")
    return ARCHIVE_ROOT / day / candidate.agent / candidate.kind / f"{candidate.path.name}.gz"


def gzip_verify_copy(source: Path, destination: Path, expected_hash: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    try:
        with source.open("rb") as src, gzip.open(tmp, "wb", compresslevel=9) as dst:
            shutil.copyfileobj(src, dst)
        h = hashlib.sha256()
        with gzip.open(tmp, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest() != expected_hash:
            raise RuntimeError(f"gzip verification failed for {source}")
        tmp.replace(destination)
    finally:
        if tmp.exists():
            tmp.unlink()


def append_ledger(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def is_wiki_compile_command(command: list[str]) -> bool:
    return any(str(arg).strip().lower() in {"compile", "pipeline"} for arg in command)


def run_wiki_pipeline(raw_file: Path) -> list[dict[str, Any]]:
    commands = [
        [sys.executable, "-m", "skills.rainevo.wiki_manager", "compile", "--domain", "ai", "--raw-dir", str(raw_file.parent), "--peak-behavior", "normal"],
        [sys.executable, "-m", "skills.rainevo.wiki_manager", "lint", "--domain", "ai"],
        [sys.executable, "-m", "skills.rainevo.wiki_manager", "build-index", "--domain", "ai"],
    ]
    results: list[dict[str, Any]] = []
    for command in commands:
        proc = subprocess.run(command, cwd=str(WORKSPACE), capture_output=True, text=True, check=False)
        results.append(
            {
                "command": command,
                "returncode": proc.returncode,
                "stdout_tail": compact(proc.stdout or "", 1200),
                "stderr_tail": compact(proc.stderr or "", 1200),
            }
        )
        if proc.stdout:
            print(proc.stdout)
        if proc.stderr:
            print(proc.stderr, file=sys.stderr)
        if proc.returncode != 0:
            raise RuntimeError(f"wiki pipeline failed: {' '.join(command)}")
        if is_wiki_compile_command(command):
            assert_no_compiled_oversize(WORKSPACE / "skills/rainevo/memory/MacClaw/ai/compiled")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Archive agent session log and trajectory files older than the retention window once thresholds are reached.")
    parser.add_argument("--keep-days", type=int, default=3, help="Fallback retention window for all kinds unless per-kind windows are set.")
    parser.add_argument("--transcript-keep-days", type=int, help="Retention window for transcript JSONL files. Defaults to --keep-days.")
    parser.add_argument("--trajectory-keep-days", type=int, help="Retention window for trajectory, reset, deleted, backup, and checkpoint files. Defaults to --keep-days.")
    parser.add_argument("--agents", nargs="+", default=DEFAULT_AGENTS, help="Agent ids to scan when --sessions-dir is not set.")
    parser.add_argument("--agent", help="Agent id label for a custom --sessions-dir.")
    parser.add_argument("--sessions-dir", type=Path)
    parser.add_argument("--trigger-dir-mb", type=int, default=DEFAULT_TRIGGER_DIR_MB, help="Trigger when an agent sessions dir reaches this size; 0 disables.")
    parser.add_argument("--trigger-old-mb", type=int, default=DEFAULT_TRIGGER_OLD_MB, help="Trigger when old archive candidates reach this size; 0 disables.")
    parser.add_argument("--trigger-file-count", type=int, default=DEFAULT_TRIGGER_FILE_COUNT, help="Trigger when an agent sessions dir reaches this file count; 0 disables.")
    parser.add_argument("--trigger-big-file-mb", type=int, default=DEFAULT_TRIGGER_BIG_FILE_MB, help="Trigger when the largest file reaches this size; 0 disables.")
    parser.add_argument("--force", action="store_true", help="Ignore threshold checks and archive all old candidates.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--compile", action="store_true", help="Compile/lint/index the generated AI Wiki raw note before deleting sources.")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)

    if args.apply and args.dry_run:
        parser.error("--apply and --dry-run are mutually exclusive")
    if not args.apply and not args.dry_run:
        parser.error("choose --dry-run or --apply")
    if args.transcript_keep_days is None:
        args.transcript_keep_days = args.keep_days
    if args.trajectory_keep_days is None:
        args.trajectory_keep_days = args.keep_days
    if args.transcript_keep_days < 0 or args.trajectory_keep_days < 0 or args.keep_days < 0:
        parser.error("retention days must be non-negative")

    run_dt = utc_now()
    targets = resolve_targets(args)
    metrics: list[AgentMetrics] = []
    candidates: list[Candidate] = []
    for target in targets:
        metric, target_candidates = evaluate_target(args, target, run_dt)
        metrics.append(metric)
        candidates.extend(target_candidates)
    if args.limit:
        candidates = candidates[: args.limit]
    extracted = [extract(candidate) for candidate in candidates]
    total_size = sum(item.candidate.size for item in extracted)
    print(json.dumps({
        "dry_run": args.dry_run,
        "apply": args.apply,
        "compile": args.compile,
        "keep_days": args.keep_days,
        "transcript_keep_days": args.transcript_keep_days,
        "trajectory_keep_days": args.trajectory_keep_days,
        "thresholds": {
            "trigger_dir_mb": args.trigger_dir_mb,
            "trigger_old_mb": args.trigger_old_mb,
            "trigger_file_count": args.trigger_file_count,
            "trigger_big_file_mb": args.trigger_big_file_mb,
            "force": args.force,
        },
        "metrics": [
            {
                "agent": metric.agent,
                "sessions_dir": str(metric.sessions_dir),
                "total_bytes": metric.total_bytes,
                "file_count": metric.file_count,
                "candidate_bytes": metric.candidate_bytes,
                "candidate_count": metric.candidate_count,
                "max_file_bytes": metric.max_file_bytes,
                "triggered": metric.triggered,
                "trigger_reasons": list(metric.trigger_reasons),
            }
            for metric in metrics
        ],
        "candidate_count": len(extracted),
        "total_bytes": total_size,
        "by_agent": dict(sorted(Counter(item.candidate.agent for item in extracted).items())),
        "by_kind": dict(sorted(Counter(item.candidate.kind for item in extracted).items())),
    }, ensure_ascii=False, indent=2))

    if args.dry_run:
        for item in extracted[:20]:
            c = item.candidate
            print(f"- {c.agent} {c.kind} {c.path.name} size={c.size} mtime={c.mtime.astimezone(CST).isoformat()}")
        if len(extracted) > 20:
            print(f"... {len(extracted) - 20} more")
        return 0

    if not extracted:
        print(json.dumps({"raw_file": None, "archived": 0, "deleted_originals": 0}, ensure_ascii=False, indent=2))
        return 0

    raw_file = raw_path(run_dt)
    atomic_write(raw_file, enforce_raw_size_budget(render_raw(extracted, metrics, run_dt, args)))
    print(f"[WRITE] {raw_file}")

    pipeline_results: list[dict[str, Any]] = []
    if args.compile:
        pipeline_results = run_wiki_pipeline(raw_file)

    archived = 0
    ledger = STATE_DIR / "processed.jsonl"
    for item in extracted:
        c = item.candidate
        dest = archive_path(c, run_dt)
        gzip_verify_copy(c.path, dest, c.source_hash)
        c.path.unlink()
        archived += 1
        append_ledger(
            ledger,
            {
                "ts": run_dt.isoformat(),
                "source": str(c.path),
                "archive": str(dest),
                "agent": c.agent,
                "kind": c.kind,
                "session_id": c.session_id,
                "size": c.size,
                "mtime": c.mtime.isoformat(),
                "sha256": c.source_hash,
                "raw_file": str(raw_file),
                "compiled": bool(args.compile),
            },
        )

    if pipeline_results:
        append_ledger(STATE_DIR / "pipeline.jsonl", {"ts": run_dt.isoformat(), "raw_file": str(raw_file), "results": pipeline_results})
    print(json.dumps({"raw_file": str(raw_file), "archived": archived, "deleted_originals": archived}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
