#!/usr/bin/env python3
"""Hermes scaffold helpers for local autoresearch runs."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_COMMIT = "228791fb499afffb54b46200aca536f79142f117"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
SAFE_RUN_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")
COMPILE_PLAN_RE = re.compile(
    r"\[compile-plan\]\s+run_id=(?P<run_id>\S+)\s+path=(?P<path>\S+)\s+"
    r"total=(?P<total>\d+)\s+done=(?P<done>\d+)\s+failed=(?P<failed>\d+)\s+"
    r"pending=(?P<pending>\d+)\s+max_jobs=(?P<max_jobs>\S+)"
)
DEFAULT_WIKI_COMPILE_TASK = "wiki-compile-plan"
DEFAULT_WIKI_SWEEP_LIMITS = "100,150,200"
DEFAULT_WIKI_SWEEP_OFFSETS = "0"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create local Hermes autoresearch run scaffolds."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_run = subparsers.add_parser(
        "init-run",
        help="create run/autoresearch/<task>/<timestamp>/manifest.json",
    )
    init_run.add_argument(
        "--task",
        required=True,
        help="short lowercase slug, e.g. routing-eval",
    )

    eval_wiki = subparsers.add_parser(
        "eval-wiki-compile",
        help="run a bounded wiki compile --plan-only evaluation and record metrics",
    )
    eval_wiki.add_argument(
        "--domain",
        default="finance",
        choices=("ai", "finance", "reading"),
        help="wiki domain to evaluate",
    )
    eval_wiki.add_argument(
        "--limit",
        type=int,
        default=20,
        help="maximum raw files selected for the plan; default 20",
    )
    eval_wiki.add_argument(
        "--offset",
        type=int,
        default=0,
        help="skip the first N selected raw files; default 0",
    )
    eval_wiki.add_argument(
        "--task",
        default=DEFAULT_WIKI_COMPILE_TASK,
        help=f"autoresearch task slug; default {DEFAULT_WIKI_COMPILE_TASK}",
    )
    eval_wiki.add_argument(
        "--new-run",
        action="store_true",
        help="create a fresh run directory instead of reusing the latest task run",
    )
    eval_wiki.add_argument(
        "--timeout-seconds",
        type=int,
        default=300,
        help="subprocess timeout for the bounded plan-only command; default 300",
    )
    eval_wiki.add_argument(
        "--tail-chars",
        type=int,
        default=4000,
        help="characters to keep from stdout/stderr in metrics; full streams are saved to files",
    )
    eval_wiki.add_argument(
        "--min-selected-jobs",
        type=int,
        default=1,
        help="minimum selected jobs required for a valid eval result; default 1",
    )

    sweep = subparsers.add_parser(
        "run-wiki-compile-sweep",
        help="run a bounded autonomous parameter sweep over wiki compile plan-only evals",
    )
    sweep.add_argument(
        "--domain",
        default="finance",
        choices=("ai", "finance", "reading"),
        help="wiki domain to evaluate",
    )
    sweep.add_argument(
        "--task",
        default=DEFAULT_WIKI_COMPILE_TASK,
        help=f"autoresearch task slug; default {DEFAULT_WIKI_COMPILE_TASK}",
    )
    sweep.add_argument(
        "--limits",
        default=DEFAULT_WIKI_SWEEP_LIMITS,
        help="comma-separated non-negative limits, e.g. 20,50",
    )
    sweep.add_argument(
        "--offsets",
        default=DEFAULT_WIKI_SWEEP_OFFSETS,
        help="comma-separated non-negative offsets, e.g. 0,500",
    )
    sweep.add_argument(
        "--max-experiments",
        type=int,
        default=4,
        help="maximum candidate combinations to run; default 4",
    )
    sweep.add_argument(
        "--timeout-seconds",
        type=int,
        default=300,
        help="subprocess timeout per bounded plan-only command; default 300",
    )
    sweep.add_argument(
        "--tail-chars",
        type=int,
        default=1000,
        help="characters to keep from stdout/stderr in metrics; full streams are saved to files",
    )
    sweep.add_argument(
        "--min-selected-jobs",
        type=int,
        default=1,
        help="minimum selected jobs required for a successful candidate to be valid; default 1",
    )
    sweep.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="repeat each candidate 1..5 times and rank by median normalized score; default 1",
    )
    sweep.add_argument(
        "--no-stop-invalid-repeats",
        action="store_true",
        help="run all repeats even after a repeat is below --min-selected-jobs",
    )
    sweep.add_argument(
        "--max-overlap-ratio",
        type=float,
        default=0.8,
        help="discard candidates whose selected set overlaps >= this ratio with any previous; default 0.8",
    )
    sweep.add_argument(
        "--no-dedup",
        action="store_true",
        help="disable candidate dedup and overlap detection",
    )

    return parser.parse_args()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def validate_slug(slug: str) -> str:
    if not SLUG_RE.fullmatch(slug):
        raise SystemExit(
            "--task must match ^[a-z0-9][a-z0-9._-]{0,79}$"
        )
    return slug


def validate_non_negative(value: int, *, name: str) -> int:
    if value < 0:
        raise SystemExit(f"{name} must be >= 0")
    return value


def validate_positive(value: int, *, name: str) -> int:
    if value <= 0:
        raise SystemExit(f"{name} must be > 0")
    return value


def validate_int_range(value: int, *, name: str, minimum: int, maximum: int) -> int:
    if value < minimum or value > maximum:
        raise SystemExit(f"{name} must be between {minimum} and {maximum}")
    return value


def parse_non_negative_csv(value: str, *, name: str) -> list[int]:
    items: list[int] = []
    for raw_item in value.split(","):
        raw_item = raw_item.strip()
        if not raw_item:
            raise SystemExit(f"{name} must not contain empty items")
        try:
            parsed = int(raw_item)
        except ValueError as exc:
            raise SystemExit(f"{name} must contain integers") from exc
        items.append(validate_non_negative(parsed, name=name))
    if not items:
        raise SystemExit(f"{name} must contain at least one integer")
    return items


def init_run(task: str, *, phase: str = "scaffold-only") -> Path:
    task = validate_slug(task)
    created_at = utc_now()
    timestamp = created_at.strftime("%Y%m%dT%H%M%SZ")
    run_dir = WORKSPACE_ROOT / "run" / "autoresearch" / task / timestamp
    run_dir.mkdir(parents=True, exist_ok=False)

    metrics_path = run_dir / "metrics.jsonl"
    metrics_path.touch()

    manifest = {
        "schema_version": 1,
        "task": task,
        "created_at": created_at.isoformat(),
        "upstream": {
            "source": "https://github.com/karpathy/autoresearch",
            "commit": UPSTREAM_COMMIT,
            "path": "ai/autoresearch/upstream",
        },
        "paths": {
            "run_dir": run_dir.relative_to(WORKSPACE_ROOT).as_posix(),
            "metrics_jsonl": metrics_path.relative_to(WORKSPACE_ROOT).as_posix(),
        },
        "touched_snapshot": {
            "status": "empty",
            "files": [],
        },
        "phase": phase,
        "notes": [
            "No provider keys were read.",
            "No model calls or training runs were started.",
            "No wiki files were modified.",
        ],
    }
    manifest_path = run_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    return manifest_path


def task_run_root(task: str) -> Path:
    return WORKSPACE_ROOT / "run" / "autoresearch" / validate_slug(task)


def latest_run_dir(task: str) -> Path | None:
    root = task_run_root(task)
    if not root.exists():
        return None
    candidates = [
        path
        for path in root.iterdir()
        if path.is_dir() and (path / "manifest.json").exists()
    ]
    if not candidates:
        return None
    return sorted(candidates, key=lambda path: path.name)[-1]


def ensure_run_dir(task: str, *, new_run: bool) -> Path:
    if not new_run:
        existing = latest_run_dir(task)
        if existing is not None:
            return existing
    return init_run(task).parent


def workspace_relative(path: Path) -> str:
    try:
        return path.relative_to(WORKSPACE_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def safe_compile_run_id(
    task: str,
    run_dir: Path,
    domain: str,
    limit: int,
    offset: int,
    created_at: datetime,
) -> str:
    timestamp = created_at.strftime("%Y%m%dT%H%M%SZ")
    raw = f"autoresearch-{task}-{run_dir.name}-{timestamp}-{domain}-limit{limit}-offset{offset}"
    run_id = SAFE_RUN_ID_RE.sub("-", raw).strip(".-")
    if len(run_id) <= 120:
        return run_id
    digest = hashlib.sha1(run_id.encode("utf-8")).hexdigest()[:12]
    return f"{run_id[:107]}-{digest}"


def unique_eval_stem(run_dir: Path, domain: str, limit: int, offset: int, created_at: datetime) -> str:
    base = f"eval-{created_at.strftime('%Y%m%dT%H%M%SZ')}-{domain}-limit{limit}-offset{offset}"
    stem = base
    counter = 2
    while (run_dir / f"{stem}.stdout.txt").exists() or (run_dir / f"{stem}.stderr.txt").exists():
        stem = f"{base}-{counter}"
        counter += 1
    return stem


def tail_text(value: str, limit: int) -> str:
    if limit <= 0:
        return ""
    return value[-limit:]


def parse_compile_plan_summary(stdout: str, stderr: str) -> dict[str, Any]:
    for line in [*stdout.splitlines(), *stderr.splitlines()]:
        match = COMPILE_PLAN_RE.search(line)
        if not match:
            continue
        payload: dict[str, Any] = match.groupdict()
        for key in ("total", "done", "failed", "pending"):
            payload[key] = int(payload[key])
        return payload
    return {}


def parse_cli_json(stdout: str) -> dict[str, Any]:
    lines = stdout.splitlines()
    for idx, line in enumerate(lines):
        if not line.lstrip().startswith("{"):
            continue
        candidate = "\n".join(lines[idx:])
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return {}


def append_metric(run_dir: Path, metric: dict[str, Any]) -> Path:
    metrics_path = run_dir / "metrics.jsonl"
    with metrics_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(metric, ensure_ascii=False, sort_keys=True) + "\n")
    return metrics_path


def build_wiki_compile_command(domain: str, limit: int, offset: int, compile_run_id: str) -> list[str]:
    return [
        "python3",
        "-m",
        "skills.rainevo.cli",
        "wiki",
        "compile",
        "--domain",
        domain,
        "--dry-run",
        "--plan-only",
        "--limit",
        str(limit),
        "--offset",
        str(offset),
        "--run-id",
        compile_run_id,
        "--peak-behavior",
        "normal",
        "--inter-file-delay",
        "0",
    ]


def move_if_ours(source: Path, destination_dir: Path, *, compile_run_id: str) -> str | None:
    if source.name != f"{compile_run_id}.json":
        return None
    if not source.exists() or not source.is_file():
        return None
    try:
        resolved = source.resolve()
        state_root = (WORKSPACE_ROOT / "state").resolve()
        resolved.relative_to(state_root)
    except ValueError:
        return None
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / source.name
    if destination.exists():
        stem = source.stem
        counter = 2
        while destination.exists():
            destination = destination_dir / f"{stem}-{counter}{source.suffix}"
            counter += 1
    shutil.move(str(source), str(destination))
    return workspace_relative(destination)


def relocate_state_artifacts(run_dir: Path, metric: dict[str, Any]) -> None:
    compile_run_id = str(metric.get("compile_run_id") or "")
    if not compile_run_id:
        return
    relocated: dict[str, str] = {}

    plan_path_raw = str(metric.get("plan_summary", {}).get("path") or "")
    if plan_path_raw:
        moved_plan = move_if_ours(
            Path(plan_path_raw),
            run_dir / "state-artifacts" / "compile_plans",
            compile_run_id=compile_run_id,
        )
        if moved_plan:
            relocated["compile_plan"] = moved_plan

    cli_payload = metric.get("cli_payload")
    if isinstance(cli_payload, dict):
        domain_payload = cli_payload.get(metric.get("domain"))
        if isinstance(domain_payload, dict):
            report_path_raw = str(domain_payload.get("run_report") or "")
            if report_path_raw:
                moved_report = move_if_ours(
                    WORKSPACE_ROOT / report_path_raw,
                    run_dir / "state-artifacts" / "run_reports",
                    compile_run_id=compile_run_id,
                )
                if moved_report:
                    relocated["run_report"] = moved_report
    if relocated:
        metric["relocated_state_artifacts"] = relocated
        metric["guard"]["state_artifacts"] = "relocated_to_run_dir"


def run_wiki_compile_eval(
    *,
    task: str,
    domain: str,
    limit: int,
    offset: int,
    timeout_seconds: int,
    tail_chars: int,
    run_dir: Path,
) -> dict[str, Any]:
    created_at = utc_now()
    compile_run_id = safe_compile_run_id(task, run_dir, domain, limit, offset, created_at)
    eval_stem = unique_eval_stem(run_dir, domain, limit, offset, created_at)
    stdout_path = run_dir / f"{eval_stem}.stdout.txt"
    stderr_path = run_dir / f"{eval_stem}.stderr.txt"
    command = build_wiki_compile_command(domain, limit, offset, compile_run_id)

    started = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(
            command,
            cwd=WORKSPACE_ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_seconds if timeout_seconds > 0 else None,
        )
        stdout = proc.stdout
        stderr = proc.stderr
        exit_code = int(proc.returncode)
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        stderr = f"{stderr}\n[TIMEOUT] exceeded {timeout_seconds}s\n"
        exit_code = 124
    elapsed_seconds = round(time.monotonic() - started, 3)

    stdout_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")
    plan_summary = parse_compile_plan_summary(stdout, stderr)
    cli_payload = parse_cli_json(stdout)
    metric = {
        "schema_version": 1,
        "event": "wiki_compile_plan_eval",
        "created_at": created_at.isoformat(),
        "task": task,
        "autoresearch_run_id": run_dir.name,
        "run_dir": workspace_relative(run_dir),
        "manifest": workspace_relative(run_dir / "manifest.json"),
        "domain": domain,
        "limit": limit,
        "offset": offset,
        "command": command,
        "compile_run_id": compile_run_id,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "elapsed_seconds": elapsed_seconds,
        "stdout_path": workspace_relative(stdout_path),
        "stderr_path": workspace_relative(stderr_path),
        "stdout_tail": tail_text(stdout, tail_chars),
        "stderr_tail": tail_text(stderr, tail_chars),
        "plan_summary": plan_summary,
        "cli_payload": cli_payload,
        "selected_jobs": plan_summary.get("total"),
        "pending_jobs": plan_summary.get("pending"),
        "guard": {
            "mode": "dry-run plan-only",
            "provider_calls": "not_requested",
            "raw_writes": "not_requested",
            "compiled_writes": "not_requested",
        },
    }
    relocate_state_artifacts(run_dir, metric)
    return metric


def score_metric(metric: dict[str, Any]) -> float | None:
    if int(metric.get("exit_code") or 0) != 0:
        return None
    selected_count = selected_jobs_count(metric)
    return round(float(metric["elapsed_seconds"]) / max(selected_count, 1), 6)


def selected_jobs_count(metric: dict[str, Any]) -> int:
    selected_jobs = metric.get("selected_jobs")
    try:
        return int(selected_jobs)
    except (TypeError, ValueError):
        return 0


def classify_eval_metric(metric: dict[str, Any], *, min_selected_jobs: int) -> tuple[str, str]:
    if int(metric.get("exit_code") or 0) != 0:
        return ("crash", f"exit_code {metric.get('exit_code')}")
    selected_jobs = selected_jobs_count(metric)
    if selected_jobs < min_selected_jobs:
        return (
            "invalid",
            f"selected_jobs {selected_jobs} below min_selected_jobs {min_selected_jobs}",
        )
    return ("baseline", "successful eval met min_selected_jobs")


def rank_key(metric: dict[str, Any]) -> tuple[float, int, int]:
    score = metric.get("normalized_score")
    if score is None:
        return (float("inf"), int(metric.get("limit") or 0), int(metric.get("offset") or 0))
    return (float(score), int(metric.get("limit") or 0), int(metric.get("offset") or 0))


def median_float(values: list[float]) -> float | None:
    if not values:
        return None
    return round(float(median(values)), 6)


def median_int(values: list[int]) -> int | None:
    if not values:
        return None
    return int(median(values))



def extract_selected_set_from_metric(metric: dict[str, Any], run_dir: Path) -> list[str]:
    """Extract a sorted list of raw_path identifiers from the first valid repeat's compile plan.

    Tries relocated state artifacts first, then falls back to cli_payload plan_path.
    Returns an empty list if no plan can be found.
    """
    # For sweep metrics, look in repeats
    repeats = metric.get("repeats")
    if isinstance(repeats, list) and repeats:
        # Use the first valid repeat
        for rep in repeats:
            relocated = rep.get("relocated_state_artifacts", {})
            if not isinstance(relocated, dict):
                relocated = {}
            plan_rel = relocated.get("compile_plan")
            if plan_rel:
                plan_abs = WORKSPACE_ROOT / plan_rel
                try:
                    plan_data = json.loads(plan_abs.read_text(encoding="utf-8"))
                    jobs = plan_data.get("jobs", [])
                    if isinstance(jobs, list) and jobs:
                        return sorted(job.get("raw_path", "") for job in jobs if job.get("raw_path"))
                except (json.JSONDecodeError, OSError):
                    pass
        return []

    # For single eval metrics
    relocated = metric.get("relocated_state_artifacts", {})
    if not isinstance(relocated, dict):
        relocated = {}
    plan_rel = relocated.get("compile_plan")
    if plan_rel:
        plan_abs = WORKSPACE_ROOT / plan_rel
        try:
            plan_data = json.loads(plan_abs.read_text(encoding="utf-8"))
            jobs = plan_data.get("jobs", [])
            if isinstance(jobs, list) and jobs:
                return sorted(job.get("raw_path", "") for job in jobs if job.get("raw_path"))
        except (json.JSONDecodeError, OSError):
            pass

    # Fallback: try plan_path from cli_payload
    cli_payload = metric.get("cli_payload")
    if isinstance(cli_payload, dict):
        domain = metric.get("domain", "finance")
        domain_payload = cli_payload.get(domain)
        if isinstance(domain_payload, dict):
            plan_path_raw = str(domain_payload.get("plan_path") or "")
            if plan_path_raw:
                try:
                    plan_data = json.loads(Path(plan_path_raw).read_text(encoding="utf-8"))
                    jobs = plan_data.get("jobs", [])
                    if isinstance(jobs, list) and jobs:
                        return sorted(job.get("raw_path", "") for job in jobs if job.get("raw_path"))
                except (json.JSONDecodeError, OSError):
                    pass

    return []


def compute_selected_set_hash(selected_set: list[str]) -> str:
    """Compute a stable SHA-256 hash of a sorted selected file set."""
    canonical = "\n".join(selected_set)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def check_overlap(
    current_set: list[str],
    previous_sets: list[dict[str, Any]],
    *,
    max_overlap_ratio: float = 0.8,
) -> tuple[str, str, float]:
    """Compare current selected set against all previously seen sets.

    Returns (status, match_key, overlap_ratio) where:
      status: 'duplicate' | 'overlap_discard' | 'ok'
      match_key: the experiment_index of the matching previous set (or '')
      overlap_ratio: Jaccard-like overlap (intersection / union) in [0, 1]
    """
    current_set_obj = set(current_set)
    if not current_set_obj:
        return ("ok", "", 0.0)

    best_ratio = 0.0
    best_key = ""

    for prev_info in previous_sets:
        prev_set_obj = set(prev_info.get("selected_set", []))
        if not prev_set_obj:
            continue

        intersection = current_set_obj & prev_set_obj
        union = current_set_obj | prev_set_obj
        ratio = len(intersection) / len(union) if union else 0.0

        if ratio > best_ratio:
            best_ratio = ratio
            best_key = str(prev_info.get("experiment_index", ""))

    if best_ratio >= 1.0:
        return ("duplicate", best_key, round(best_ratio, 4))
    elif best_ratio >= max_overlap_ratio:
        return ("overlap_discard", best_key, round(best_ratio, 4))
    else:
        return ("ok", "", round(best_ratio, 4))


def best_candidate_summary(metric: dict[str, Any] | None) -> dict[str, Any] | None:
    if metric is None:
        return None
    repeat_compile_run_ids = [
        repeat["compile_run_id"]
        for repeat in metric.get("repeats", [])
        if isinstance(repeat, dict) and repeat.get("compile_run_id")
    ]
    return {
        "domain": metric.get("domain"),
        "limit": metric.get("limit"),
        "offset": metric.get("offset"),
        "status": metric.get("status"),
        "normalized_score": metric.get("normalized_score"),
        "median_normalized_score": metric.get("median_normalized_score"),
        "elapsed_seconds": metric.get("median_elapsed", metric.get("elapsed_seconds")),
        "median_elapsed": metric.get("median_elapsed"),
        "selected_jobs": metric.get("selected_jobs"),
        "median_selected_jobs": metric.get("median_selected_jobs"),
        "valid_repeat_count": metric.get("valid_repeat_count"),
        "crash_count": metric.get("crash_count"),
        "planned_repeats": metric.get("planned_repeats"),
        "executed_repeats": metric.get("executed_repeats"),
        "stopped_early": metric.get("stopped_early"),
        "compile_run_ids": repeat_compile_run_ids,
    }


def eval_wiki_compile(args: argparse.Namespace) -> int:
    task = validate_slug(args.task)
    limit = validate_non_negative(args.limit, name="--limit")
    offset = validate_non_negative(args.offset, name="--offset")
    timeout_seconds = validate_non_negative(args.timeout_seconds, name="--timeout-seconds")
    tail_chars = validate_non_negative(args.tail_chars, name="--tail-chars")
    min_selected_jobs = validate_non_negative(args.min_selected_jobs, name="--min-selected-jobs")
    run_dir = ensure_run_dir(task, new_run=args.new_run)

    metric = run_wiki_compile_eval(
        task=task,
        domain=args.domain,
        limit=limit,
        offset=offset,
        timeout_seconds=timeout_seconds,
        tail_chars=tail_chars,
        run_dir=run_dir,
    )
    metric["status"], metric["decision_reason"] = classify_eval_metric(
        metric,
        min_selected_jobs=min_selected_jobs,
    )
    metric["normalized_score"] = (
        score_metric(metric) if metric["status"] == "baseline" else None
    )
    metric["budget"] = {
        "min_selected_jobs": min_selected_jobs,
        "timeout_seconds": timeout_seconds,
    }
    metric["score_note"] = (
        "elapsed_seconds / max(selected_jobs, 1) for valid baseline results only; "
        "invalid evals do not receive normalized_score"
    )
    metrics_path = append_metric(run_dir, metric)

    summary = {
        "run_dir": workspace_relative(run_dir),
        "metrics_jsonl": workspace_relative(metrics_path),
        "status": metric["status"],
        "decision_reason": metric["decision_reason"],
        "exit_code": metric["exit_code"],
        "elapsed_seconds": metric["elapsed_seconds"],
        "normalized_score": metric["normalized_score"],
        "min_selected_jobs": min_selected_jobs,
        "compile_run_id": metric["compile_run_id"],
        "plan_summary": metric["plan_summary"],
        "stdout_path": metric["stdout_path"],
        "stderr_path": metric["stderr_path"],
        "relocated_state_artifacts": metric.get("relocated_state_artifacts", {}),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(metric["exit_code"])


def run_wiki_compile_sweep(args: argparse.Namespace) -> int:
    task = validate_slug(args.task)
    limits = parse_non_negative_csv(args.limits, name="--limits")
    offsets = parse_non_negative_csv(args.offsets, name="--offsets")
    max_experiments = validate_positive(args.max_experiments, name="--max-experiments")
    timeout_seconds = validate_non_negative(args.timeout_seconds, name="--timeout-seconds")
    tail_chars = validate_non_negative(args.tail_chars, name="--tail-chars")
    min_selected_jobs = validate_non_negative(args.min_selected_jobs, name="--min-selected-jobs")
    repeats = validate_int_range(args.repeats, name="--repeats", minimum=1, maximum=5)
    stop_invalid_repeats = not args.no_stop_invalid_repeats
    max_overlap_ratio = float(args.max_overlap_ratio)
    dedup_enabled = not args.no_dedup
    if max_overlap_ratio <= 0 or max_overlap_ratio > 1:
        raise SystemExit(f"--max-overlap-ratio must be between 0 (exclusive) and 1 (inclusive), got {max_overlap_ratio}")

    candidates = [
        {"domain": args.domain, "limit": limit, "offset": offset}
        for limit in limits
        for offset in offsets
    ][:max_experiments]
    if not candidates:
        raise SystemExit("no candidate experiments selected")

    run_dir = init_run(task, phase="phase-a-parameter-sweep").parent
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["budget"] = {
        "max_experiments": max_experiments,
        "selected_experiments": len(candidates),
        "timeout_seconds_per_experiment": timeout_seconds,
        "min_selected_jobs": min_selected_jobs,
        "repeats": repeats,
        "stop_invalid_repeats": stop_invalid_repeats,
        "dedup_enabled": dedup_enabled,
        "max_overlap_ratio": max_overlap_ratio,
    }
    manifest["allowed_write_set"] = [
        workspace_relative(run_dir),
        "state/compile_plans/<autoresearch-run-id>.json transient; relocated after each eval",
        "state/run_reports/<autoresearch-run-id>.json transient; relocated after each eval",
    ]
    manifest["sweep_candidates"] = candidates
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

    best: dict[str, Any] | None = None
    status_counts = {"baseline": 0, "keep": 0, "discard": 0, "invalid": 0, "crash": 0, "duplicate": 0, "overlap_discard": 0}
    experiments: list[dict[str, Any]] = []
    # Dedup tracking: list of {experiment_index, selected_set, selected_set_hash}
    seen_selected_sets: list[dict[str, Any]] = []

    for index, candidate in enumerate(candidates, start=1):
        # --- Dedup pre-check: run a single eval to get the selected set before full repeats ---
        dedup_status = None
        dedup_match_experiment = ""
        dedup_overlap_ratio = 0.0
        dedup_preview_metric = None

        if dedup_enabled:
            try:
                dedup_preview_metric = run_wiki_compile_eval(
                    task=task,
                    domain=args.domain,
                    limit=int(candidate["limit"]),
                    offset=int(candidate["offset"]),
                    timeout_seconds=timeout_seconds,
                    tail_chars=tail_chars,
                    run_dir=run_dir,
                )
                selected_set = extract_selected_set_from_metric(dedup_preview_metric, run_dir)
                selected_set_hash = compute_selected_set_hash(selected_set) if selected_set else ""

                if selected_set_hash and seen_selected_sets:
                    overlap_result = check_overlap(selected_set, seen_selected_sets, max_overlap_ratio=max_overlap_ratio)
                    dedup_status = overlap_result[0]
                    dedup_match_experiment = overlap_result[1]
                    dedup_overlap_ratio = overlap_result[2]

                    if dedup_status in ("duplicate", "overlap_discard"):
                        # Build a skip metric and skip this candidate entirely
                        skip_metric = {
                            "schema_version": 1,
                            "event": "wiki_compile_plan_candidate_summary",
                            "created_at": utc_now().isoformat(),
                            "task": task,
                            "autoresearch_run_id": run_dir.name,
                            "run_dir": workspace_relative(run_dir),
                            "manifest": workspace_relative(run_dir / "manifest.json"),
                            "experiment_index": index,
                            "candidate": candidate,
                            "domain": args.domain,
                            "limit": int(candidate["limit"]),
                            "offset": int(candidate["offset"]),
                            "status": dedup_status,
                            "decision_reason": (
                                f"selected_set {dedup_status} with experiment #{dedup_match_experiment} "
                                f"(overlap_ratio={dedup_overlap_ratio})"
                            ),
                            "selected_set_hash": selected_set_hash,
                            "overlap_with_experiment": dedup_match_experiment,
                            "overlap_ratio": dedup_overlap_ratio,
                            "selected_set_size": len(selected_set),
                            "repeat_count": 0,
                            "planned_repeats": 0,
                            "executed_repeats": 0,
                            "stopped_early": True,
                            "stop_reason": f"dedup {dedup_status} — skipping repeats",
                            "valid_repeat_count": 0,
                            "crash_count": 0,
                            "invalid_repeat_count": 0,
                            "median_elapsed": None,
                            "median_normalized_score": None,
                            "median_selected_jobs": None,
                            "selected_jobs": None,
                            "normalized_score": None,
                            "repeats": [],
                            "budget": manifest["budget"],
                        }
                        skip_metric["score_note"] = (
                            "candidate skipped due to selected-set dedup; no repeats were executed"
                        )
                        status_counts[dedup_status] += 1
                        metrics_path = append_metric(run_dir, skip_metric)
                        experiments.append(skip_metric)
                        continue
            except Exception as dedup_exc:
                # If dedup preview fails, log and fall through to normal execution
                dedup_preview_metric = None

        repeat_metrics: list[dict[str, Any]] = []
        stopped_early = False
        stop_reason = None

        # If we already ran a dedup preview eval, use it as repeat 1
        if dedup_preview_metric is not None:
            dedup_preview_metric["normalized_score"] = score_metric(dedup_preview_metric)
            repeat_metrics.append(dedup_preview_metric)
            start_repeat = 2
        else:
            start_repeat = 1

        for repeat_index in range(start_repeat, repeats + 1):
            repeat_metric = run_wiki_compile_eval(
                task=task,
                domain=args.domain,
                limit=int(candidate["limit"]),
                offset=int(candidate["offset"]),
                timeout_seconds=timeout_seconds,
                tail_chars=tail_chars,
                run_dir=run_dir,
            )
            repeat_metric["normalized_score"] = score_metric(repeat_metric)
            repeat_metrics.append(repeat_metric)
            if (
                stop_invalid_repeats
                and int(repeat_metric["exit_code"]) == 0
                and selected_jobs_count(repeat_metric) < min_selected_jobs
            ):
                stopped_early = repeat_index < repeats
                stop_reason = (
                    f"repeat {repeat_index} selected_jobs {selected_jobs_count(repeat_metric)} "
                    f"below min_selected_jobs {min_selected_jobs}"
                )
                break

        compact_repeats = [
            {
                "repeat_index": repeat_index,
                "exit_code": repeat_metric["exit_code"],
                "timed_out": repeat_metric["timed_out"],
                "elapsed_seconds": repeat_metric["elapsed_seconds"],
                "selected_jobs": repeat_metric.get("selected_jobs"),
                "pending_jobs": repeat_metric.get("pending_jobs"),
                "normalized_score": repeat_metric.get("normalized_score"),
                "compile_run_id": repeat_metric["compile_run_id"],
                "stdout_path": repeat_metric["stdout_path"],
                "stderr_path": repeat_metric["stderr_path"],
                "relocated_state_artifacts": repeat_metric.get("relocated_state_artifacts", {}),
            }
            for repeat_index, repeat_metric in enumerate(repeat_metrics, start=1)
        ]
        # Extract selected set from first valid repeat for dedup tracking
        first_valid_repeat = None
        selected_set: list[str] = []
        selected_set_hash = ""
        for rm in repeat_metrics:
            if int(rm["exit_code"]) == 0 and selected_jobs_count(rm) >= min_selected_jobs:
                first_valid_repeat = rm
                break
        if first_valid_repeat is not None:
            selected_set = extract_selected_set_from_metric(first_valid_repeat, run_dir)
            if selected_set:
                selected_set_hash = compute_selected_set_hash(selected_set)
                if dedup_enabled:
                    seen_selected_sets.append({
                        "experiment_index": index,
                        "selected_set": selected_set,
                        "selected_set_hash": selected_set_hash,
                    })

        valid_repeats = [
            repeat_metric
            for repeat_metric in repeat_metrics
            if int(repeat_metric["exit_code"]) == 0
            and selected_jobs_count(repeat_metric) >= min_selected_jobs
            and repeat_metric.get("normalized_score") is not None
        ]
        crash_count = sum(1 for repeat_metric in repeat_metrics if int(repeat_metric["exit_code"]) != 0)
        invalid_repeat_count = sum(
            1
            for repeat_metric in repeat_metrics
            if int(repeat_metric["exit_code"]) == 0
            and selected_jobs_count(repeat_metric) < min_selected_jobs
        )
        median_elapsed = median_float([float(repeat_metric["elapsed_seconds"]) for repeat_metric in valid_repeats])
        median_normalized_score = median_float([float(repeat_metric["normalized_score"]) for repeat_metric in valid_repeats])
        median_selected_jobs = median_int([selected_jobs_count(repeat_metric) for repeat_metric in valid_repeats])

        metric = {
            "schema_version": 1,
            "event": "wiki_compile_plan_candidate_summary",
            "created_at": utc_now().isoformat(),
            "task": task,
            "autoresearch_run_id": run_dir.name,
            "run_dir": workspace_relative(run_dir),
            "manifest": workspace_relative(run_dir / "manifest.json"),
            "experiment_index": index,
            "candidate": candidate,
            "domain": args.domain,
            "limit": int(candidate["limit"]),
            "offset": int(candidate["offset"]),
            "repeat_count": len(repeat_metrics),
            "planned_repeats": repeats,
            "executed_repeats": len(repeat_metrics),
            "stopped_early": stopped_early,
            "stop_reason": stop_reason,
            "valid_repeat_count": len(valid_repeats),
            "crash_count": crash_count,
            "invalid_repeat_count": invalid_repeat_count,
            "median_elapsed": median_elapsed,
            "median_normalized_score": median_normalized_score,
            "median_selected_jobs": median_selected_jobs,
            "selected_jobs": median_selected_jobs,
            "normalized_score": median_normalized_score,
            "selected_set_hash": selected_set_hash,
            "overlap_with_experiment": dedup_match_experiment if dedup_status else "",
            "overlap_ratio": dedup_overlap_ratio if dedup_status else None,
            "selected_set_size": len(selected_set),
            "repeats": compact_repeats,
            "budget": {
                "max_experiments": max_experiments,
                "selected_experiments": len(candidates),
                "timeout_seconds": timeout_seconds,
                "min_selected_jobs": min_selected_jobs,
                "repeats": repeats,
                "stop_invalid_repeats": stop_invalid_repeats,
            },
        }
        metric["score_note"] = (
            "median of repeat normalized scores; each repeat uses elapsed_seconds / max(selected_jobs, 1); "
            "compare different limits as normalized telemetry, not an absolute quality claim"
        )

        if crash_count > 0:
            metric["status"] = "crash"
            metric["decision_reason"] = f"{crash_count} repeat(s) had non-zero exit_code"
        elif not valid_repeats:
            metric["status"] = "invalid"
            metric["decision_reason"] = (
                f"no valid repeats; invalid_repeat_count={invalid_repeat_count} min_selected_jobs={min_selected_jobs}"
            )
        elif best is None:
            metric["status"] = "baseline"
            metric["decision_reason"] = "first_valid_successful_candidate"
            best = metric
        elif rank_key(metric) < rank_key(best):
            metric["status"] = "keep"
            metric["decision_reason"] = "rank_beats_current_best"
            best = metric
        else:
            metric["status"] = "discard"
            metric["decision_reason"] = "rank_does_not_beat_current_best"

        status_counts[str(metric["status"])] += 1
        metrics_path = append_metric(run_dir, metric)
        experiments.append(metric)

    summary = {
        "status": "no_valid_candidate" if best is None else "completed",
        "run_dir": workspace_relative(run_dir),
        "metrics_jsonl": workspace_relative(metrics_path),
        "status_counts": status_counts,
        "best_candidate": best_candidate_summary(best),
        "experiments": [
            {
                "index": metric["experiment_index"],
                "candidate": metric["candidate"],
                "status": metric["status"],
                "valid_repeat_count": metric["valid_repeat_count"],
                "crash_count": metric["crash_count"],
                "invalid_repeat_count": metric["invalid_repeat_count"],
                "planned_repeats": metric["planned_repeats"],
                "executed_repeats": metric["executed_repeats"],
                "stopped_early": metric["stopped_early"],
                "median_elapsed": metric["median_elapsed"],
                "median_normalized_score": metric["median_normalized_score"],
                "selected_jobs": metric.get("selected_jobs"),
                "normalized_score": metric.get("normalized_score"),
                "decision_reason": metric.get("decision_reason"),
                "selected_set_hash": metric.get("selected_set_hash", ""),
                "overlap_with_experiment": metric.get("overlap_with_experiment", ""),
                "overlap_ratio": metric.get("overlap_ratio"),
                "selected_set_size": metric.get("selected_set_size", 0),
            }
            for metric in experiments
        ],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if status_counts["crash"] > 0 or best is None:
        return 1
    return 0


def main() -> None:
    args = parse_args()
    if args.command == "init-run":
        manifest_path = init_run(args.task)
        print(manifest_path.relative_to(WORKSPACE_ROOT).as_posix())
    elif args.command == "eval-wiki-compile":
        raise SystemExit(eval_wiki_compile(args))
    elif args.command == "run-wiki-compile-sweep":
        raise SystemExit(run_wiki_compile_sweep(args))


if __name__ == "__main__":
    main()
