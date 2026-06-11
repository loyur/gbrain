#!/usr/bin/env python3
"""Memory orchestration entrypoint for startup recall and scheduled maintenance."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypedDict

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]

for _p in (str(_WORKSPACE_ROOT), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from paths import WORKSPACE_ROOT  # noqa: E402

DEFAULT_STARTUP_QUERY = "今天的关键任务、风险和持仓管理"
WIKI_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw"
RECALL_LOG_DIR = WORKSPACE_ROOT / "memory" / ".recall-log"
PENDING_FUSION_QUEUE = WORKSPACE_ROOT / "state" / "rainevo" / "pending_fusion_write.jsonl"
REGRESSION_GATE_LOG = WORKSPACE_ROOT / "state" / "rainevo" / "regression_gate.jsonl"

FUSION_QUEUE_MAX_ITEMS = 100
ZOMBIE_RETRY_THRESHOLD = 3
RECALL_LOG_STALE_HOURS = 24
RECALL_PROBE_TOKENS = [DEFAULT_STARTUP_QUERY, "关键任务", "风险", "持仓管理"]


class RegressionCheck(TypedDict, total=False):
    check_name: str
    status: str
    details: str
    timestamp: str
    affected_items: int


class RegressionGateResult(TypedDict, total=False):
    overall_verdict: str
    checks: list[RegressionCheck]
    summary: str
    blocked_operations: list[str]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_subprocess(label: str, cmd: list[str]) -> subprocess.CompletedProcess[str]:
    print(f"[RUN] {label}: {' '.join(cmd)}")
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=str(WORKSPACE_ROOT),
        check=False,
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")

    if result.returncode == 0:
        print(f"[OK] {label}")
    else:
        print(f"[FAIL] {label} rc={result.returncode}", file=sys.stderr)
    return result


def _run_command(label: str, cmd: list[str]) -> int:
    return int(_run_subprocess(label, cmd).returncode)


def _iter_jsonl_records(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not path.exists():
        return records

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return records

    for line in lines:
        raw = line.strip()
        if not raw:
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _append_jsonl_record(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _make_check(check_name: str, status: str, details: str, affected_items: int = 0) -> RegressionCheck:
    return RegressionCheck(
        check_name=check_name,
        status=status,
        details=details,
        timestamp=_now_iso(),
        affected_items=int(affected_items),
    )


def _compiled_dirs() -> list[Path]:
    compiled_dirs: list[Path] = []
    if not WIKI_ROOT.exists():
        return compiled_dirs

    for name in sorted(os.listdir(WIKI_ROOT)):
        domain_dir = WIKI_ROOT / name
        compiled_dir = domain_dir / "compiled"
        if domain_dir.is_dir() and compiled_dir.is_dir():
            compiled_dirs.append(compiled_dir)
    return compiled_dirs


def _compiled_files() -> list[Path]:
    files: list[Path] = []
    for compiled_dir in _compiled_dirs():
        for name in sorted(os.listdir(compiled_dir)):
            file_path = compiled_dir / name
            if file_path.is_file():
                files.append(file_path)
    return files


def _check_wiki_integrity() -> RegressionCheck:
    compiled_dirs = _compiled_dirs()
    compiled_files = _compiled_files()

    if not compiled_dirs:
        return _make_check(
            "wiki_integrity",
            "fail",
            f"No wiki compiled directories found under {WIKI_ROOT}",
            0,
        )

    if not compiled_files:
        return _make_check(
            "wiki_integrity",
            "fail",
            f"Wiki compiled directories exist but contain no files under {WIKI_ROOT}",
            0,
        )

    empty_dirs = [str(path.relative_to(WIKI_ROOT)) for path in compiled_dirs if not os.listdir(path)]
    if empty_dirs:
        return _make_check(
            "wiki_integrity",
            "warn",
            f"Compiled files={len(compiled_files)} across {len(compiled_dirs)} dirs, but empty compiled dirs remain: {', '.join(empty_dirs)}",
            len(empty_dirs),
        )

    return _make_check(
        "wiki_integrity",
        "pass",
        f"Compiled wiki healthy: {len(compiled_files)} files across {len(compiled_dirs)} compiled dirs",
        len(compiled_files),
    )


def _check_fusion_queue_health() -> RegressionCheck:
    records = _iter_jsonl_records(PENDING_FUSION_QUEUE)
    if not PENDING_FUSION_QUEUE.exists():
        return _make_check(
            "fusion_queue_health",
            "pass",
            f"Fusion queue file absent, treated as empty: {PENDING_FUSION_QUEUE}",
            0,
        )

    zombies: list[str] = []
    for record in records:
        retry_count = int(record.get("retry_count") or 0)
        last_error = record.get("last_error")
        has_last_error = bool(last_error)
        if retry_count >= ZOMBIE_RETRY_THRESHOLD and not has_last_error:
            zombies.append(str(record.get("source_memory_id") or "<unknown>"))

    failure_reasons: list[str] = []
    if len(records) > FUSION_QUEUE_MAX_ITEMS:
        failure_reasons.append(
            f"queue backlog {len(records)} exceeds limit {FUSION_QUEUE_MAX_ITEMS}"
        )
    if zombies:
        failure_reasons.append(
            f"zombie entries={len(zombies)} (retry_count>={ZOMBIE_RETRY_THRESHOLD} without last_error)"
        )

    if failure_reasons:
        return _make_check(
            "fusion_queue_health",
            "fail",
            "; ".join(failure_reasons),
            max(len(records), len(zombies)),
        )

    return _make_check(
        "fusion_queue_health",
        "pass",
        f"Fusion queue healthy: {len(records)} pending entries, 0 zombie entries",
        len(records),
    )


def _check_recall_availability() -> RegressionCheck:
    compiled_files = _compiled_files()
    probe_hits = 0
    for path in compiled_files:
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        if any(token and token in text for token in RECALL_PROBE_TOKENS):
            probe_hits += 1

    if not RECALL_LOG_DIR.exists():
        return _make_check(
            "recall_availability",
            "fail",
            f"Recall log directory missing: {RECALL_LOG_DIR}",
            0,
        )

    now = datetime.now(timezone.utc)
    recent_logs: list[Path] = []
    valid_recent_records = 0
    cutoff = now - timedelta(hours=RECALL_LOG_STALE_HOURS)

    for log_path in sorted(RECALL_LOG_DIR.glob("recall-*.jsonl")):
        modified_at = datetime.fromtimestamp(log_path.stat().st_mtime, tz=timezone.utc)
        if modified_at < cutoff:
            continue
        recent_logs.append(log_path)
        for entry in _iter_jsonl_records(log_path):
            if entry.get("source_memory_id") and entry.get("query_hash"):
                valid_recent_records += 1

    if not recent_logs or valid_recent_records == 0:
        return _make_check(
            "recall_availability",
            "fail",
            f"Recall logs missing fresh activity in last {RECALL_LOG_STALE_HOURS}h or no valid result records were found",
            0,
        )

    if probe_hits == 0:
        return _make_check(
            "recall_availability",
            "warn",
            f"Recent recall logs exist ({len(recent_logs)} files, {valid_recent_records} records), but fixed probe tokens {RECALL_PROBE_TOKENS[1:]} had 0 hits in compiled wiki",
            0,
        )

    return _make_check(
        "recall_availability",
        "pass",
        f"Recall looks available: {len(recent_logs)} recent logs, {valid_recent_records} valid records, fixed probe hits={probe_hits}",
        valid_recent_records,
    )


def _persist_regression_gate_result(operation: str, result: RegressionGateResult) -> None:
    record: dict[str, Any] = {
        "operation": operation,
        "recorded_at": _now_iso(),
        **result,
    }
    _append_jsonl_record(REGRESSION_GATE_LOG, record)


def _run_regression_gate(operation: str) -> RegressionGateResult:
    checks: list[RegressionCheck] = []

    if operation in {"startup-recall", "distill-weekly"}:
        checks.append(_check_wiki_integrity())
        checks.append(_check_fusion_queue_health())
    if operation == "distill-weekly":
        checks.append(_check_recall_availability())

    fail_count = sum(1 for item in checks if item.get("status") == "fail")
    warn_count = sum(1 for item in checks if item.get("status") == "warn")
    pass_count = sum(1 for item in checks if item.get("status") == "pass")

    if fail_count:
        overall_verdict = "fail"
    elif warn_count:
        overall_verdict = "warn"
    else:
        overall_verdict = "pass"

    blocked_operations: list[str] = []
    summary = (
        f"Regression gate for {operation}: {overall_verdict.upper()} "
        f"(pass={pass_count}, warn={warn_count}, fail={fail_count})"
    )

    result = RegressionGateResult(
        overall_verdict=overall_verdict,
        checks=checks,
        summary=summary,
        blocked_operations=blocked_operations,
    )
    _persist_regression_gate_result(operation, result)

    if overall_verdict == "pass":
        print(f"[OK] {summary}")
    elif overall_verdict == "warn":
        print(f"[WARN] {summary}", file=sys.stderr)
    else:
        print(f"[FAIL] {summary}", file=sys.stderr)

    for check in checks:
        status = str(check.get("status", "unknown")).upper()
        print(f"[REGRESSION:{status}] {check.get('check_name')}: {check.get('details')}")

    return result


def startup_recall(
    query: str,
    limit: int,
    user_id: str,
    mode: str,
    kind: str,
    *,
    run_regression_gate: bool,
) -> int:
    fusion_recall_script = WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / "memory_consolidation" / "fusion_recall.py"
    cmd = [
        sys.executable,
        str(fusion_recall_script),
        "recall",
        query,
        "--limit",
        str(limit),
        "--user-id",
        user_id,
        "--mode",
        mode,
        "--kind",
        kind,
    ]
    rc = _run_command("startup-recall", cmd)
    if rc == 0 and run_regression_gate:
        _run_regression_gate("startup-recall")
    return rc


def _latest_distill_inbox_date() -> str | None:
    inbox_dir = WORKSPACE_ROOT / "memory" / "knowledge" / "investment" / "_distill" / "inbox"
    if not inbox_dir.exists():
        return None

    dates: list[str] = []
    for path in inbox_dir.glob("*.jsonl"):
        stem = path.stem.strip()
        if len(stem) == 8 and stem.isdigit():
            dates.append(stem)

    if not dates:
        return None
    return sorted(dates)[-1]


def distill_weekly() -> int:
    primary_script = WORKSPACE_ROOT / "scripts" / "distill_weekly.py"
    if primary_script.exists():
        rc = _run_command("distill-weekly(primary)", [sys.executable, str(primary_script)])
        if rc == 0:
            _run_regression_gate("distill-weekly")
        return rc

    print(
        "[WARN] primary weekly distill entrypoint missing: "
        f"{primary_script}; trying explicit fallback flow.",
        file=sys.stderr,
    )

    fallback_script = WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / "distill_weekly_wiki.py"
    if fallback_script.exists():
        inbox_date = _latest_distill_inbox_date()
        if inbox_date:
            rc = _run_command(
                "distill-weekly(fallback:distill_weekly_wiki)",
                [sys.executable, str(fallback_script), "--date", inbox_date],
            )
            if rc == 0:
                print(f"[INFO] fallback distill completed using inbox date {inbox_date}")
                _run_regression_gate("distill-weekly")
            return rc

    print(
        "[ERROR] distill-weekly unavailable: scripts/distill_weekly.py is missing and no runnable "
        "fallback inbox was found for scripts/distill_weekly_wiki.py. "
        "Action: restore scripts/distill_weekly.py, or prepare memory/knowledge/investment/_distill/inbox/YYYYMMDD.jsonl "
        "and rerun `memory_orchestrator.py distill-weekly`.",
        file=sys.stderr,
    )
    return 4


def prune(*, execute: bool, max_age_days: int, recall_threshold: float, limit: int) -> int:
    payload = {
        "job": "prune",
        "ok": True,
        "skipped": True,
        "retired": True,
        "execute_requested": bool(execute),
        "max_age_days": max_age_days,
        "recall_threshold": recall_threshold,
        "limit": limit,
        "note": "ontology prune retired; no data changed",
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Memory orchestration entrypoint")
    subparsers = parser.add_subparsers(dest="command")

    startup_parser = subparsers.add_parser("startup-recall", help="Run startup fusion recall")
    startup_parser.add_argument("--query", default=DEFAULT_STARTUP_QUERY)
    startup_parser.add_argument("--limit", type=int, default=8)
    startup_parser.add_argument("--user-id", default="shared")
    startup_parser.add_argument(
        "--mode",
        default="hybrid",
        choices=["memory-first", "graph-first", "hybrid"],
    )
    startup_parser.add_argument(
        "--kind",
        default="all",
        choices=["all", "ai_memory", "doc_chunk"],
    )
    startup_parser.add_argument(
        "--run-regression-gate",
        action="store_true",
        help="Optionally run regression gate after startup recall (warn/fail never blocks startup)",
    )

    subparsers.add_parser("distill-weekly", help="Run weekly distill (with explicit fallback if needed)")

    prune_parser = subparsers.add_parser("prune", help="Retired ontology prune compatibility no-op")
    prune_mode = prune_parser.add_mutually_exclusive_group()
    prune_mode.add_argument("--dry-run", action="store_true", help="Preview prune candidates")
    prune_mode.add_argument("--execute", action="store_true", help="Actually delete prune candidates")
    prune_parser.add_argument("--max-age-days", type=int, default=30)
    prune_parser.add_argument("--recall-threshold", type=float, default=0.1)
    prune_parser.add_argument("--limit", type=int, default=50)

    args = parser.parse_args()
    if args.command == "startup-recall":
        return startup_recall(
            query=args.query,
            limit=args.limit,
            user_id=args.user_id,
            mode=args.mode,
            kind=args.kind,
            run_regression_gate=bool(args.run_regression_gate),
        )
    if args.command == "distill-weekly":
        return distill_weekly()
    if args.command == "prune":
        execute = bool(args.execute and not args.dry_run)
        return prune(
            execute=execute,
            max_age_days=args.max_age_days,
            recall_threshold=args.recall_threshold,
            limit=args.limit,
        )

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
