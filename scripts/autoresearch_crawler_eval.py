#!/usr/bin/env python3
"""Bounded eval framework for crawler-8b preprocessing parameters.

Extends the autoresearch pattern (scripts/autoresearch_hermes.py) to the
crawler preprocessing pipeline. Runs bounded parameter sweeps over:
  - SF_CRAWLER_PREPROCESS_MAX_CHARS (input truncation)
  - SF_CRAWLER_PREPROCESS_MAX_TOKENS (output length budget)
  - SF_CRAWLER_PREPROCESS_TIMEOUT (backend timeout)
  - SF_CRAWLER_PREPROCESS_BACKEND (mlx vs llama vs remote)

Measures: latency, success_rate, quality_score (relevance+category_valid),
          cost proxy (token budget), and end-to-end pipeline throughput.

Safety: dry-run only, no production crontab changes, no DB writes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")


# ─── Helpers ──────────────────────────────────────────────────────────────────

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def validate_slug(slug: str) -> str:
    if not SLUG_RE.fullmatch(slug):
        raise SystemExit(f"--task must match ^[a-z0-9][a-z0-9._-]{{0,79}}$, got: {slug!r}")
    return slug


def parse_non_negative_csv(value: str, *, name: str) -> list[int]:
    items: list[int] = []
    for raw in value.split(","):
        raw = raw.strip()
        if not raw:
            raise SystemExit(f"{name} must not contain empty items")
        v = int(raw)
        if v < 0:
            raise SystemExit(f"{name} must be >= 0, got {v}")
        items.append(v)
    if not items:
        raise SystemExit(f"{name} must contain at least one item")
    return items


def workspace_relative(p: Path) -> str:
    try:
        return p.relative_to(WORKSPACE_ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def init_run(task: str, *, phase: str = "scaffold-only") -> Path:
    task = validate_slug(task)
    created_at = utc_now()
    ts = created_at.strftime("%Y%m%dT%H%M%SZ")
    run_dir = WORKSPACE_ROOT / "run" / "autoresearch" / task / ts
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "metrics.jsonl").touch()
    manifest = {
        "schema_version": 1,
        "task": task,
        "created_at": created_at.isoformat(),
        "phase": phase,
        "paths": {
            "run_dir": workspace_relative(run_dir),
            "metrics_jsonl": workspace_relative(run_dir / "metrics.jsonl"),
        },
        "notes": [
            "No production crontab changes.",
            "No DB writes — bounded eval only.",
            "No model weights modified.",
        ],
    }
    mp = run_dir / "manifest.json"
    mp.write_text(json.dumps(manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    return run_dir


def append_metric(run_dir: Path, metric: dict[str, Any]) -> Path:
    p = run_dir / "metrics.jsonl"
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(metric, ensure_ascii=False, sort_keys=True) + "\n")
    return p


# ─── Eval logic ───────────────────────────────────────────────────────────────

VALID_CATEGORIES = {
    "市场热点", "行业资讯", "政策宏观", "公司公告", "科技",
    "金融", "研报摘要", "宏观经济", "个股分析", "交易策略", "其他",
}
VALID_SENTIMENTS = {"positive", "neutral_positive", "neutral", "neutral_negative", "negative"}


def quality_score(result: dict[str, Any]) -> float:
    """Score 0-100 based on preprocess output quality."""
    if not result or not isinstance(result, dict):
        return 0.0
    score = 0.0
    # Category validity (30 points)
    cat = result.get("category", "")
    if cat and cat in VALID_CATEGORIES:
        score += 30.0
    # Summary quality (25 points): present and within bounds
    summary = result.get("summary", "")
    if summary and 20 <= len(summary) <= 120:
        score += 25.0
    elif summary and len(summary) > 0:
        score += 10.0  # partial credit
    # Keywords (15 points)
    kw = result.get("keywords", [])
    if isinstance(kw, list) and 2 <= len(kw) <= 6:
        score += 15.0
    elif isinstance(kw, list) and len(kw) > 0:
        score += 7.5
    # Relevance (15 points)
    rel = result.get("relevance")
    if isinstance(rel, int) and 1 <= rel <= 5:
        score += 15.0
    # Sentiment (15 points)
    sent = result.get("sentiment", "")
    if sent in VALID_SENTIMENTS:
        score += 15.0
    return round(score, 1)


def build_env_overrides(candidate: dict[str, Any]) -> dict[str, str]:
    """Build environment variable overrides for a candidate config."""
    env = {}
    if "max_chars" in candidate:
        env["SF_CRAWLER_PREPROCESS_MAX_CHARS"] = str(candidate["max_chars"])
    if "max_tokens" in candidate:
        env["SF_CRAWLER_PREPROCESS_MAX_TOKENS"] = str(candidate["max_tokens"])
    if "timeout" in candidate:
        env["SF_CRAWLER_PREPROCESS_TIMEOUT"] = str(candidate["timeout"])
    if "backend" in candidate:
        env["SF_CRAWLER_PREPROCESS_BACKEND"] = candidate["backend"]
    env["SF_CRAWLER_PREPROCESS_ENABLED"] = "1"
    return env


def load_sample_payload(sample_path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(sample_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def run_single_eval(
    *,
    sample_path: Path,
    candidate: dict[str, Any],
    backend: str,
    run_dir: Path,
    index: int,
    tail_chars: int = 2000,
) -> dict[str, Any]:
    """Run one preprocess evaluation with localmodel_assist.py."""
    env_overrides = build_env_overrides(candidate)
    env = os.environ.copy()
    env.update(env_overrides)

    # Build command
    cmd = [
        sys.executable,
        "scripts/localmodel_assist.py",
        "--task",
        "crawler-news",
        "--input-json",
        str(sample_path),
    ]

    sample_payload = load_sample_payload(sample_path)
    created_at = utc_now()
    eval_stem = f"eval-{created_at.strftime('%Y%m%dT%H%M%SZ')}-exp{index}"
    stdout_path = run_dir / f"{eval_stem}.stdout.txt"
    stderr_path = run_dir / f"{eval_stem}.stderr.txt"

    started = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(WORKSPACE_ROOT),
            capture_output=True,
            text=True,
            check=False,
            env=env,
            timeout=candidate.get("timeout", 75) + 30,  # add buffer
        )
        stdout, stderr, exit_code = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (exc.stdout or "").decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = (exc.stderr or "").decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        stderr += f"\n[TIMEOUT] exceeded {candidate.get('timeout', 75) + 30}s\n"
        exit_code = 124

    elapsed = round(time.monotonic() - started, 3)
    stdout_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")

    # Parse result
    payload = None
    ok = False
    if exit_code == 0 and stdout:
        try:
            # Find JSON in output
            lines = stdout.splitlines()
            for i, line in enumerate(lines):
                if line.strip().startswith("{"):
                    candidate_json = "\n".join(lines[i:])
                    try:
                        payload = json.loads(candidate_json)
                        ok = payload.get("ok", False)
                        break
                    except json.JSONDecodeError:
                        continue
        except Exception:
            pass

    preprocess_payload = payload.get("payload") if payload and ok else None
    qs = quality_score(preprocess_payload) if preprocess_payload else 0.0

    metric = {
        "schema_version": 1,
        "event": "crawler_preprocess_eval",
        "created_at": created_at.isoformat(),
        "experiment_index": index,
        "candidate": candidate,
        "backend": backend,
        "sample_id": sample_path.stem.removeprefix("sample_"),
        "sample_source": sample_payload.get("source", ""),
        "sample_category": sample_payload.get("category", ""),
        "sample_title_chars": len(str(sample_payload.get("title") or "")),
        "sample_content_chars": len(str(sample_payload.get("content") or "")),
        "sample_quality": "title_only"
        if not str(sample_payload.get("content") or "").strip() and str(sample_payload.get("title") or "").strip()
        else "normal",
        "exit_code": exit_code,
        "timed_out": timed_out,
        "elapsed_seconds": elapsed,
        "ok": ok,
        "quality_score": qs,
        "payload_sample": preprocess_payload,
        "stdout_path": workspace_relative(stdout_path),
        "stderr_path": workspace_relative(stderr_path),
        "stdout_tail": stdout[-tail_chars:] if stdout else "",
        "stderr_tail": stderr[-tail_chars:] if stderr else "",
        "guard": {
            "mode": "dry-run eval",
            "db_writes": False,
            "crontab_changes": False,
        },
    }
    return metric


def run_batch_eval(
    *,
    candidates: list[dict[str, Any]],
    backend: str,
    sample_ids: list[int],
    task: str,
    run_dir: Path,
    tail_chars: int = 2000,
) -> list[dict[str, Any]]:
    """Run eval for all candidates against all sample news items."""
    all_metrics: list[dict[str, Any]] = []

    # Build sample JSONL file with selected news items
    sample_dir = run_dir / "samples"
    sample_dir.mkdir(parents=True, exist_ok=True)

    for ci, candidate in enumerate(candidates, start=1):
        batch_metrics = []
        batch_times = []
        batch_qs = []
        batch_ok = 0
        source_groups: dict[str, dict[str, Any]] = {}

        for ni, news_id in enumerate(sample_ids):
            # Build input JSON for this news item
            sample_file = sample_dir / f"sample_{news_id}.json"
            # We'll create samples on-demand from DB
            if not sample_file.exists():
                continue

            m = run_single_eval(
                sample_path=sample_file,
                candidate=candidate,
                backend=backend,
                run_dir=run_dir,
                index=f"{ci}-{ni}",
                tail_chars=tail_chars,
            )
            batch_metrics.append(m)
            batch_times.append(m["elapsed_seconds"])
            source_key = str(m.get("sample_source") or "unknown")
            group = source_groups.setdefault(
                source_key,
                {
                    "total_runs": 0,
                    "success_count": 0,
                    "elapsed_seconds": [],
                    "quality_scores": [],
                    "title_only_runs": 0,
                },
            )
            group["total_runs"] += 1
            group["elapsed_seconds"].append(m["elapsed_seconds"])
            if m.get("sample_quality") == "title_only":
                group["title_only_runs"] += 1
            if m["ok"]:
                batch_ok += 1
                batch_qs.append(m["quality_score"])
                group["success_count"] += 1
                group["quality_scores"].append(m["quality_score"])

        # Aggregate
        med_time = round(median(batch_times), 3) if batch_times else None
        med_qs = round(median(batch_qs), 1) if batch_qs else None
        success_rate = round(batch_ok / max(len(sample_ids), 1), 4)
        by_source = {}
        for source, group in sorted(source_groups.items()):
            elapsed_values = group["elapsed_seconds"]
            quality_values = group["quality_scores"]
            total_runs = group["total_runs"]
            by_source[source] = {
                "total_runs": total_runs,
                "success_count": group["success_count"],
                "success_rate": round(group["success_count"] / max(total_runs, 1), 4),
                "median_elapsed_seconds": round(median(elapsed_values), 3) if elapsed_values else None,
                "median_quality_score": round(median(quality_values), 1) if quality_values else None,
                "title_only_runs": group["title_only_runs"],
            }

        summary = {
            "schema_version": 1,
            "event": "crawler_preprocess_candidate_summary",
            "created_at": utc_now().isoformat(),
            "experiment_index": ci,
            "candidate": candidate,
            "backend": backend,
            "total_runs": len(batch_metrics),
            "success_count": batch_ok,
            "success_rate": success_rate,
            "median_elapsed_seconds": med_time,
            "median_quality_score": med_qs,
            "by_source": by_source,
            "individual_metrics": batch_metrics,
            "score_note": "Lower latency + higher quality + higher success = better; composite score = quality * success / latency",
        }

        # Compute composite score for ranking
        if med_time and med_time > 0 and med_qs is not None:
            summary["composite_score"] = round(med_qs * success_rate / med_time, 6)
        else:
            summary["composite_score"] = None

        if med_time is None:
            summary["status"] = "no_runs"
        elif success_rate == 0:
            summary["status"] = "all_failed"
        else:
            summary["status"] = "valid"

        append_metric(run_dir, summary)
        all_metrics.append(summary)

    return all_metrics


# ─── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Bounded eval for crawler-8b preprocessing parameters.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # Init run
    init_p = sub.add_parser("init-run", help="Create eval run directory")
    init_p.add_argument("--task", required=True)

    # Single eval
    single_p = sub.add_parser("eval-single", help="Run one parameter combo eval")
    single_p.add_argument("--task", default="crawler-preprocess-eval")
    single_p.add_argument("--backend", default="mlx", choices=["mlx", "llama"])
    single_p.add_argument("--max-chars", type=int, default=1600)
    single_p.add_argument("--max-tokens", type=int, default=300)
    single_p.add_argument("--timeout", type=int, default=75)
    single_p.add_argument("--sample-id", type=int, help="Single news_id to eval")
    single_p.add_argument("--include-title-only", action="store_true",
                          help="Allow title-only/empty-content rows in sample selection")
    single_p.add_argument("--new-run", action="store_true")
    single_p.add_argument("--tail-chars", type=int, default=2000)

    # Sweep
    sweep_p = sub.add_parser("sweep", help="Run bounded parameter sweep")
    sweep_p.add_argument("--task", default="crawler-preprocess-eval")
    sweep_p.add_argument("--backend", default="mlx", choices=["mlx", "llama", "both"])
    sweep_p.add_argument(
        "--max-chars", default="800,1200,1600,2400",
        help="Comma-separated max_chars values to test",
    )
    sweep_p.add_argument(
        "--max-tokens", default="200,300,400,500",
        help="Comma-separated max_tokens values to test",
    )
    sweep_p.add_argument(
        "--timeouts", default="45,75,120",
        help="Comma-separated timeout values to test",
    )
    sweep_p.add_argument("--max-experiments", type=int, default=9,
                         help="Max candidate combos to run")
    sweep_p.add_argument("--sample-limit", type=int, default=5,
                         help="Number of news items to eval per candidate")
    sweep_p.add_argument("--include-title-only", action="store_true",
                         help="Allow title-only/empty-content rows in sample selection")
    sweep_p.add_argument("--tail-chars", type=int, default=2000)
    sweep_p.add_argument("--new-run", action="store_true")

    return parser.parse_args()


def get_latest_run_dir(task: str) -> Path | None:
    root = WORKSPACE_ROOT / "run" / "autoresearch" / validate_slug(task)
    if not root.exists():
        return None
    candidates = [p for p in root.iterdir() if p.is_dir() and (p / "manifest.json").exists()]
    return sorted(candidates, key=lambda p: p.name)[-1] if candidates else None


def ensure_run_dir(task: str, *, new_run: bool) -> Path:
    if not new_run:
        existing = get_latest_run_dir(task)
        if existing:
            return existing
    return init_run(task)


def load_sample_news(limit: int, *, include_title_only: bool = False) -> list[dict[str, Any]]:
    """Load sample news items from DB for eval."""
    from skills.SupremeFormless.core.settings import get_db_url, load_project_env
    load_project_env()
    import psycopg
    items = []
    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            content_clause = """
                content IS NOT NULL
                AND LENGTH(content) BETWEEN 100 AND 5000
            """
            if include_title_only:
                content_clause = f"""
                    ({content_clause})
                    OR (
                        COALESCE(content, '') = ''
                        AND title IS NOT NULL
                        AND LENGTH(title) >= 8
                    )
                """
            cur.execute(f"""
                SELECT id, title, content, source, category
                FROM news_data
                WHERE ({content_clause})
                  AND extended_fields->>'llm_preprocess' IS NOT NULL
                ORDER BY id DESC
                LIMIT %s
            """, (limit * 2,))  # Get extra to have options
            for row in cur.fetchall():
                items.append({
                    "id": int(row[0]),
                    "title": row[1] or "",
                    "content": row[2] or "",
                    "source": row[3] or "",
                    "category": row[4] or "",
                })
    return items


def main() -> int:
    args = parse_args()

    if args.command == "init-run":
        run_dir = init_run(args.task)
        print(workspace_relative(run_dir / "manifest.json"))
        return 0

    if args.command == "eval-single":
        task = validate_slug(args.task)
        run_dir = ensure_run_dir(task, new_run=args.new_run)
        candidate = {
            "max_chars": args.max_chars,
            "max_tokens": args.max_tokens,
            "timeout": args.timeout,
            "backend": args.backend,
        }
        # Load sample
        samples = load_sample_news(1, include_title_only=args.include_title_only)
        if not samples:
            print(json.dumps({"error": "No sample news items found"}, indent=2))
            return 1
        sample = samples[0] if args.sample_id is None else None
        if args.sample_id is not None:
            sample = next((s for s in samples if s["id"] == args.sample_id), None)
            if not sample:
                # Load specific item
                from skills.SupremeFormless.core.settings import get_db_url, load_project_env
                load_project_env()
                import psycopg
                with psycopg.connect(get_db_url()) as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT id, title, content, source, category FROM news_data WHERE id = %s", (args.sample_id,))
                        row = cur.fetchone()
                        if row:
                            sample = {"id": int(row[0]), "title": row[1] or "", "content": row[2] or "", "source": row[3] or "", "category": row[4] or ""}
        if not sample:
            print(json.dumps({"error": "Sample news item not found"}, indent=2))
            return 1

        # Write sample file
        sample_dir = run_dir / "samples"
        sample_dir.mkdir(parents=True, exist_ok=True)
        sample_file = sample_dir / f"sample_{sample['id']}.json"
        input_data = {
            "msg_id": f"eval:{sample['id']}",
            "source": sample["source"],
            "title": sample["title"],
            "content": sample["content"],
            "url": "",
            "category": sample["category"],
            "stock_codes": [],
            "extra": {},
        }
        sample_file.write_text(json.dumps(input_data, ensure_ascii=False), encoding="utf-8")

        metric = run_single_eval(
            sample_path=sample_file,
            candidate=candidate,
            backend=args.backend,
            run_dir=run_dir,
            index=1,
            tail_chars=args.tail_chars,
        )
        append_metric(run_dir, metric)

        summary = {
            "status": "success" if metric["ok"] else "failed",
            "run_dir": workspace_relative(run_dir),
            "exit_code": metric["exit_code"],
            "elapsed_seconds": metric["elapsed_seconds"],
            "quality_score": metric["quality_score"],
            "candidate": candidate,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if metric["ok"] else 1

    if args.command == "sweep":
        task = validate_slug(args.task)
        run_dir = init_run(task, phase="phase-a-crawler-sweep")

        max_chars = parse_non_negative_csv(args.max_chars, name="--max-chars")
        max_tokens = parse_non_negative_csv(args.max_tokens, name="--max-tokens")
        timeouts = parse_non_negative_csv(args.timeouts, name="--timeouts")

        backends = [args.backend] if args.backend != "both" else ["mlx", "llama"]

        # Generate candidate combos
        candidates = []
        for mc in max_chars:
            for mt in max_tokens:
                for to in timeouts:
                    for be in backends:
                        candidates.append({
                            "max_chars": mc,
                            "max_tokens": mt,
                            "timeout": to,
                            "backend": be,
                        })
                        if len(candidates) >= args.max_experiments:
                            break
                    if len(candidates) >= args.max_experiments:
                        break
                if len(candidates) >= args.max_experiments:
                    break
            if len(candidates) >= args.max_experiments:
                break

        print(f"Running sweep: {len(candidates)} candidates, backend(s)={backends}")

        # Update manifest
        manifest_path = run_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["sweep_candidates"] = candidates
        manifest["budget"] = {
            "max_experiments": args.max_experiments,
            "selected": len(candidates),
            "sample_limit": args.sample_limit,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

        # Load sample news items
        samples = load_sample_news(args.sample_limit, include_title_only=args.include_title_only)
        if not samples:
            print(json.dumps({"error": "No sample news items with llm_preprocess found"}, indent=2))
            return 1

        sample_dir = run_dir / "samples"
        sample_dir.mkdir(parents=True, exist_ok=True)
        sample_ids = []
        for s in samples:
            sf = sample_dir / f"sample_{s['id']}.json"
            input_data = {
                "msg_id": f"eval:{s['id']}",
                "source": s["source"],
                "title": s["title"],
                "content": s["content"],
                "url": "",
                "category": s["category"],
                "stock_codes": [],
                "extra": {},
            }
            sf.write_text(json.dumps(input_data, ensure_ascii=False), encoding="utf-8")
            sample_ids.append(s["id"])

        print(f"Loaded {len(samples)} sample news items")

        # Run batch eval per backend
        all_summaries = []
        for be in backends:
            be_candidates = [c for c in candidates if c["backend"] == be]
            if not be_candidates:
                continue
            print(f"\n--- Evaluating backend: {be} ({len(be_candidates)} candidates) ---")
            batch = run_batch_eval(
                candidates=be_candidates,
                backend=be,
                sample_ids=sample_ids,
                task=task,
                run_dir=run_dir,
                tail_chars=args.tail_chars,
            )
            all_summaries.extend(batch)

        # Find best
        valid = [s for s in all_summaries if s["status"] == "valid" and s.get("composite_score") is not None]
        best = max(valid, key=lambda s: s["composite_score"]) if valid else None

        summary = {
            "status": "completed" if best else "no_valid_candidate",
            "run_dir": workspace_relative(run_dir),
            "metrics_jsonl": workspace_relative(run_dir / "metrics.jsonl"),
            "total_candidates": len(candidates),
            "valid_candidates": len(valid),
            "best_candidate": {
                "candidate": best["candidate"],
                "composite_score": best["composite_score"],
                "median_quality_score": best.get("median_quality_score"),
                "median_elapsed_seconds": best.get("median_elapsed_seconds"),
                "success_rate": best.get("success_rate"),
            } if best else None,
            "all_candidates": [
                {
                    "index": s["experiment_index"],
                    "candidate": s["candidate"],
                    "status": s["status"],
                    "composite_score": s.get("composite_score"),
                    "median_quality_score": s.get("median_quality_score"),
                    "median_elapsed_seconds": s.get("median_elapsed_seconds"),
                    "success_rate": s.get("success_rate"),
                }
                for s in all_summaries
            ],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if best else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
