#!/usr/bin/env python3
"""Route incremental wiki compile jobs by difficulty, then run bounded compiles."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence


def _find_workspace_root(start: Path) -> Path:
    """向上查找含 skills/rainevo + scripts 的 workspace root。
    适配脚本在不同目录层级的位置（曾从 scripts/ 迁到 skills/rainevo/scripts/）。"""
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    return Path(__file__).resolve().parents[3]

WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
WIKI_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki"
PLAN_ROOT = WORKSPACE_ROOT / "state/compile_plans"
LOCK_ROOT = WORKSPACE_ROOT / "run/locks"
VALID_DOMAINS = ("ai", "finance", "reading")
VALID_TIERS = ("parallel", "high")
TIER_RANK = {"parallel": 0, "high": 1}
# Top N% hardest jobs go to 玄武 (DeepSeek); rest goes to GLM (glm-5-turbo) parallel
HIGH_TIER_PERCENT = 10
# Absolute score floor for high tier: a job in the top N% is only routed to the
# (slower, costlier) 玄武 tier when its difficulty score is at least this high.
# Without it, a batch of uniformly-easy jobs still forces ~10% onto 玄武.
# Calibrated against score_job_difficulty: 50 ≈ a mid-size raw + one risk marker
# or a moderately large existing compiled page; below this, parallel is enough.
HIGH_TIER_MIN_SCORE = 50
PLAN_VERSION = 1
LOCK_STALE_SECONDS = 6 * 60 * 60


@dataclass(frozen=True)
class SourceConfig:
    label: str
    raw_dir: Path | None = None
    category: str | None = None


@dataclass(frozen=True)
class TierConfig:
    label: str
    model_chain: str
    max_jobs: int
    timeout_seconds: int
    workers: int = 1
    batch_size: int = 1
    inter_file_delay: float = 1.0
    parallel_models: tuple[str, ...] = ()
    parallel_timeout_seconds: int = 240


TIERS: dict[str, TierConfig] = {
    "parallel": TierConfig(
        label="glm",
        # 中低难度只走 glm-5-turbo（deepseek 不再参与竞速，避免抢高难度配额）。
        model_chain="zai/glm-5-turbo",
        max_jobs=6,
        timeout_seconds=2400,
    ),
    "high": TierConfig(
        label="deepseek",
        # 高难度走 deepseek-v4-flash。
        model_chain="deepseek/deepseek-v4-flash",
        max_jobs=2,
        timeout_seconds=2400,
        inter_file_delay=2.0,
    ),
}
# Owner agent for compiled wiki pages
WIKI_COMPILE_OWNER = "xuanwu"


NOTE_SOURCES_BY_DOMAIN: dict[str, tuple[SourceConfig, ...]] = {
    "finance": (
        SourceConfig("note-stock", WIKI_ROOT / "note/个股", "个股分析"),
        SourceConfig("note-industry", WIKI_ROOT / "note/行业", "行业基本面研究"),
        SourceConfig("note-investment", WIKI_ROOT / "note/投资笔记", "投资复盘"),
    ),
}


class DirLock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.info_path = path / "owner.json"
        self.acquired = False

    def __enter__(self) -> "DirLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._break_stale_lock()
        try:
            self.path.mkdir()
        except FileExistsError as exc:
            raise RuntimeError(f"lock already held: {self.path}") from exc
        self.acquired = True
        self.info_path.write_text(
            json.dumps({"pid": os.getpid(), "created_at": datetime.now().isoformat()}, ensure_ascii=False),
            encoding="utf-8",
        )
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()

    def release(self) -> None:
        if not self.acquired:
            return
        try:
            self.info_path.unlink(missing_ok=True)
            self.path.rmdir()
        except OSError:
            pass
        self.acquired = False

    def _break_stale_lock(self) -> None:
        if not self.path.exists():
            return
        stale = False
        pid = 0
        try:
            payload = json.loads(self.info_path.read_text(encoding="utf-8"))
            pid = int(payload.get("pid") or 0)
        except Exception:
            stale = True
        if pid:
            try:
                os.kill(pid, 0)
            except OSError:
                stale = True
        try:
            if datetime.now().timestamp() - self.path.stat().st_mtime > LOCK_STALE_SECONDS:
                stale = True
        except OSError:
            stale = True
        if stale:
            try:
                self.info_path.unlink(missing_ok=True)
                self.path.rmdir()
                print(f"[wiki_compile_router] removed stale lock: {self.path}", file=sys.stderr)
            except OSError:
                pass


def parse_domains(value: str) -> list[str]:
    if value == "all":
        return list(VALID_DOMAINS)
    domains = [item.strip() for item in value.split(",") if item.strip()]
    invalid = [item for item in domains if item not in VALID_DOMAINS]
    if invalid:
        raise argparse.ArgumentTypeError(f"invalid domain(s): {', '.join(invalid)}")
    return domains


def parse_tiers(value: str) -> list[str]:
    if value == "all":
        return list(VALID_TIERS)
    tiers = [item.strip() for item in value.split(",") if item.strip()]
    invalid = [item for item in tiers if item not in VALID_TIERS]
    if invalid:
        raise argparse.ArgumentTypeError(f"invalid tier(s): {', '.join(invalid)}")
    return tiers


def sources_for_domain(domain: str, include_note: bool) -> list[SourceConfig]:
    sources = [SourceConfig("raw")]
    # concept-stock：wiki_classification.yaml v1.11.0 声明的 macraw 目录，走 concept-or-stock 编译路由。
    # daily-info：原注释说明有独立子命令编译路径，现已纳入 finance 域增量扫描（Phase 2a）。
    if domain == "finance":
        concept_stock_dir = WORKSPACE_ROOT / "skills/rainevo/memory/macraw/finance/concept-stock"
        if concept_stock_dir.exists():
            sources.append(SourceConfig("concept-stock", concept_stock_dir))
        daily_info_dir = WORKSPACE_ROOT / "skills/rainevo/memory/macraw/finance/daily-info"
        if daily_info_dir.exists():
            sources.append(SourceConfig("daily-info", daily_info_dir))
    if include_note:
        for source in NOTE_SOURCES_BY_DOMAIN.get(domain, ()):
            if source.raw_dir is not None and source.raw_dir.exists():
                sources.append(source)
    return sources


def resolve_raw_path(raw_ref: str, source: SourceConfig) -> Path:
    raw_path = Path(raw_ref)
    candidates: list[Path] = []
    if raw_path.is_absolute():
        candidates.append(raw_path)
    else:
        candidates.extend([WIKI_ROOT / raw_path, WORKSPACE_ROOT / raw_path])
        if source.raw_dir is not None:
            candidates.append(source.raw_dir / raw_path)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0] if candidates else raw_path


def raw_size(job: dict[str, Any], source: SourceConfig) -> int:
    path = resolve_raw_path(str(job.get("raw_path") or ""), source)
    try:
        return path.stat().st_size
    except OSError:
        return 0


def compiled_size(job: dict[str, Any]) -> int:
    """Return the existing compiled file size, or 0 if not yet compiled."""
    compiled_ref = str(job.get("compiled_path") or "").strip()
    if not compiled_ref:
        return 0
    compiled_path = Path(compiled_ref)
    if not compiled_path.is_absolute():
        compiled_path = WIKI_ROOT / compiled_path
    try:
        return compiled_path.stat().st_size
    except OSError:
        return 0


CLOUD_ROUTE_THRESHOLD = 200 * 1024  # 200KB: files with compiled output above this get cloud model


def score_job_difficulty(job: dict[str, Any], *, domain: str, source: SourceConfig) -> float:
    """Score job difficulty from 0 (easiest) to 100 (hardest).

    Factors: raw_size, compiled_size, pending_reason, domain, note source,
    risk markers in path/category.
    """
    raw_ref = str(job.get("raw_path") or "")
    size = raw_size(job, source)
    existing = compiled_size(job)
    category = str(job.get("category") or source.category or "")

    score = 0.0

    # Raw size: log-scale, caps at 50 points
    if size > 0:
        import math
        score += min(50, math.log2(max(size, 1)) * 4)

    # Compiled size: existing large compiles are harder
    if existing > CLOUD_ROUTE_THRESHOLD:
        score += 30
    elif existing > 50_000:
        score += 15

    # Pending reason = definitely high
    if job.get("pending_reason"):
        score += 40

    # Note sources are complex
    if source.label.startswith("note-"):
        score += 25

    # Domain complexity
    if domain not in {"ai", "reading"}:
        score += 5

    # Risk markers
    risk_markers = ("LITE", ".US", "美股", "港股", "宏观", "行业", "投资复盘", "市场热点")
    if any(marker in raw_ref or marker in category for marker in risk_markers):
        score += 20

    # Very large files
    if size >= 50_000:
        score += 15
    elif size >= 32_000:
        score += 10

    return min(100, score)


def classify_job(job: dict[str, Any], *, domain: str, source: SourceConfig) -> str:
    """Legacy classifier — now delegates to score-based routing.

    Kept for backward compatibility with direct callers.
    Returns 'parallel' or 'high'.
    """
    existing_compiled = compiled_size(job)
    if existing_compiled > CLOUD_ROUTE_THRESHOLD:
        return "high"
    if job.get("pending_reason"):
        return "high"
    return "parallel"


def route_target_key(job: dict[str, Any], *, domain: str, source: SourceConfig) -> str:
    targets = job.get("target_candidates") if isinstance(job.get("target_candidates"), list) else []
    for target in targets:
        if not isinstance(target, dict):
            continue
        target_path = str(target.get("target_path") or "").strip()
        if target_path:
            return f"{domain}:{source.label}:target:{target_path}"
        stock_code = str(target.get("stock_code") or "").strip()
        if stock_code:
            return f"{domain}:{source.label}:stock:{stock_code}"
    compiled_path = str(job.get("compiled_path") or "").strip()
    if compiled_path:
        return f"{domain}:{source.label}:compiled:{compiled_path}"
    return f"{domain}:{source.label}:raw:{job.get('raw_path')}"


def classify_jobs_batch(
    job_groups: list[list[dict[str, Any]]],
    *,
    domain: str,
    source: SourceConfig,
) -> list[str]:
    """Batch-classify job groups into 2 tiers: parallel (90%) or high (10%).

    Scores all groups by difficulty, routes top HIGH_TIER_PERCENT% to high tier
    (玄武 DeepSeek), and the rest to parallel tier (GLM glm-5-turbo).
    """
    if not job_groups:
        return []

    # Score every group
    scored: list[tuple[int, float]] = []
    for idx, group in enumerate(job_groups):
        # Score the hardest job in each group
        max_score = max(
            (score_job_difficulty(job, domain=domain, source=source) for job in group),
            default=0,
        )
        scored.append((idx, max_score))

    # Sort by difficulty descending
    scored.sort(key=lambda x: x[1], reverse=True)

    # Top HIGH_TIER_PERCENT% are *candidates* for high tier, but only those that
    # also clear HIGH_TIER_MIN_SCORE actually go to 玄武. This prevents routing
    # easy jobs to the slower/costlier tier just to fill a percentile quota.
    high_count = max(1, int(len(scored) * HIGH_TIER_PERCENT / 100))
    tiers = ["parallel"] * len(job_groups)
    high_actual = 0
    for idx, score in scored[:high_count]:
        if score >= HIGH_TIER_MIN_SCORE:
            tiers[idx] = "high"
            high_actual += 1

    print(f"[wiki_compile_router] scored {len(scored)} groups: "
          f"parallel={tiers.count('parallel')} high={tiers.count('high')} "
          f"(top {HIGH_TIER_PERCENT}% candidates, {high_actual} cleared "
          f"min_score={HIGH_TIER_MIN_SCORE} → 玄武)",
          file=sys.stderr)

    return tiers


def route_jobs_by_difficulty(
    jobs: list[dict[str, Any]],
    *,
    domain: str,
    source: SourceConfig,
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for job in jobs:
        grouped.setdefault(route_target_key(job, domain=domain, source=source), []).append(job)

    group_list = list(grouped.values())
    routed: dict[str, list[dict[str, Any]]] = {tier: [] for tier in VALID_TIERS}

    # Always use score-based routing: top 10% hardest → high, rest → parallel
    tiers = classify_jobs_batch(group_list, domain=domain, source=source)
    for tier, group_jobs in zip(tiers, group_list):
        routed[tier].extend(group_jobs)
    return routed


def run_scan(
    *,
    domain: str,
    source: SourceConfig,
    run_id: str,
    since: str | None,
    timeout_seconds: int,
) -> dict[str, Any]:
    cmd = [
        sys.executable,
        "-m",
        "skills.rainevo.wiki_manager",
        "compile",
        "--domain",
        domain,
        "--run-id",
        run_id,
        "--max-jobs",
        "999999",
        "--workers",
        "1",
        "--batch-size",
        "1",
        "--peak-behavior",
        "normal",
        "--inter-file-delay",
        "0",
        "--plan-only",
    ]
    if source.raw_dir is not None:
        cmd.extend(["--raw-dir", str(source.raw_dir)])
    if source.category is not None:
        cmd.extend(["--category", source.category])
    if since:
        cmd.extend(["--since", since])

    try:
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "domain": domain,
            "source": source.label,
            "run_id": run_id,
            "returncode": 124,
            "stdout_tail": (exc.stdout or "")[-4000:] if isinstance(exc.stdout, str) else "",
            "stderr_tail": f"scan timed out after {timeout_seconds}s",
            "jobs": [],
            "plan_path": str(PLAN_ROOT / f"{run_id}.json"),
        }
    plan_path = PLAN_ROOT / f"{run_id}.json"
    jobs: list[dict[str, Any]] = []
    if plan_path.exists():
        try:
            payload = json.loads(plan_path.read_text(encoding="utf-8"))
            raw_jobs = payload.get("jobs", [])
            if isinstance(raw_jobs, list):
                jobs = [dict(item) for item in raw_jobs if isinstance(item, dict)]
        except (json.JSONDecodeError, OSError) as exc:
            return {
                "domain": domain,
                "source": source.label,
                "run_id": run_id,
                "returncode": 2,
                "stdout_tail": proc.stdout[-4000:],
                "stderr_tail": f"failed to read scan plan {plan_path}: {exc}",
                "jobs": [],
                "plan_path": str(plan_path),
            }
    return {
        "domain": domain,
        "source": source.label,
        "run_id": run_id,
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout[-4000:],
        "stderr_tail": proc.stderr[-2000:],
        "jobs": jobs,
        "plan_path": str(plan_path),
    }


def reset_job_for_route(job: dict[str, Any], idx: int, tier: str) -> dict[str, Any]:
    routed = dict(job)
    original_id = str(routed.get("job_id") or f"{idx:05d}")
    routed["job_id"] = f"{idx:05d}-{tier}-{original_id.split('-')[-1]}"
    routed["status"] = "pending"
    routed["attempts"] = 0
    routed["error"] = None
    routed["started_at"] = None
    routed["finished_at"] = None
    routed.setdefault("max_attempts", 3)
    return routed


def save_route_plan(run_id: str, jobs: list[dict[str, Any]], tier: str) -> Path:
    PLAN_ROOT.mkdir(parents=True, exist_ok=True)
    routed_jobs = [reset_job_for_route(job, idx, tier) for idx, job in enumerate(jobs, 1)]
    payload = {
        "version": PLAN_VERSION,
        "run_id": run_id,
        "owner": WIKI_COMPILE_OWNER,
        "updated_at": datetime.now().replace(microsecond=0).astimezone().isoformat(),
        "jobs": routed_jobs,
    }
    path = PLAN_ROOT / f"{run_id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def run_route_plan(
    *,
    tier: str,
    cfg: TierConfig,
    domain: str,
    run_id: str,
    max_jobs: int,
    dry_run: bool,
) -> dict[str, Any]:
    cmd = [
        sys.executable,
        "-m",
        "skills.rainevo.wiki_manager",
        "compile",
        "--domain",
        domain,
        "--resume",
        run_id,
        "--max-jobs",
        str(max_jobs),
        "--workers",
        str(cfg.workers),
        "--batch-size",
        str(cfg.batch_size),
        "--peak-behavior",
        "normal",
        "--inter-file-delay",
        str(cfg.inter_file_delay),
    ]
    if dry_run:
        cmd.append("--dry-run")

    env = os.environ.copy()
    env["WIKI_COMPILE_MODEL_CHAIN"] = cfg.model_chain
    env["_WIKI_COMPILE_MODEL_CHAIN"] = cfg.model_chain
    if cfg.parallel_models:
        env["WIKI_COMPILE_PARALLEL_MODELS"] = ",".join(cfg.parallel_models)
        env["WIKI_COMPILE_PARALLEL_TIMEOUT_SECONDS"] = str(cfg.parallel_timeout_seconds)

    try:
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=cfg.timeout_seconds,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "tier": tier,
            "domain": domain,
            "run_id": run_id,
            "returncode": 124,
            "stdout_tail": (exc.stdout or "")[-5000:] if isinstance(exc.stdout, str) else "",
            "stderr_tail": f"route compile timed out after {cfg.timeout_seconds}s",
            "command": cmd,
        }
    return {
        "tier": tier,
        "domain": domain,
        "run_id": run_id,
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout[-5000:],
        "stderr_tail": proc.stderr[-3000:],
        "command": cmd,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domains", type=parse_domains, default=list(VALID_DOMAINS))
    parser.add_argument("--tiers", type=parse_tiers, default=list(VALID_TIERS))
    parser.add_argument("--since", help="ISO8601 lower bound for source mtime")
    parser.add_argument("--scan-timeout-seconds", type=int, default=300)
    parser.add_argument("--max-parallel", type=int, help="Max jobs for parallel tier (GLM glm-5-turbo)")
    parser.add_argument("--max-high", type=int, help="Max jobs for high tier (玄武 DeepSeek)")
    parser.add_argument("--parallelism", type=int, default=3)
    parser.add_argument("--include-note", dest="include_note", action="store_true", default=True)
    parser.add_argument("--no-note", dest="include_note", action="store_false")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    run_stamp = datetime.now().strftime("%Y%m%d-%H%M")
    lock_path = LOCK_ROOT / "wiki-compile-router.lock"

    try:
        lock = DirLock(lock_path)
        lock.__enter__()
    except RuntimeError as exc:
        payload = {"ok": True, "skipped": True, "reason": str(exc)}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else json.dumps(payload, ensure_ascii=False))
        return 0

    try:
        scans: list[dict[str, Any]] = []
        routed: dict[str, dict[tuple[str, str], list[dict[str, Any]]]] = {tier: {} for tier in TIERS}
        for domain in args.domains:
            for source in sources_for_domain(domain, args.include_note):
                scan_id = f"wiki-route-scan-{domain}-{source.label}-{run_stamp}"
                scan = run_scan(
                    domain=domain,
                    source=source,
                    run_id=scan_id,
                    since=args.since,
                    timeout_seconds=args.scan_timeout_seconds,
                )
                jobs = scan.pop("jobs")
                scans.append({**scan, "job_count": len(jobs)})
                for tier, routed_jobs in route_jobs_by_difficulty(
                    jobs, domain=domain, source=source
                ).items():
                    if routed_jobs:
                        routed[tier].setdefault((domain, source.label), []).extend(routed_jobs)

        compile_tasks: list[tuple[str, TierConfig, str, str, int]] = []
        route_plans: list[dict[str, Any]] = []
        max_overrides = {
            "parallel": args.max_parallel,
            "high": args.max_high,
        }
        for tier in args.tiers:
            cfg = TIERS[tier]
            per_source_max = max_overrides[tier] or cfg.max_jobs
            for (domain, source_label), jobs in sorted(routed[tier].items()):
                route_id = f"wiki-route-{tier}-{domain}-{source_label}-{run_stamp}"
                path = save_route_plan(route_id, jobs, tier)
                plan_record = {
                    "tier": tier,
                    "label": cfg.label,
                    "domain": domain,
                    "source": source_label,
                    "run_id": route_id,
                    "plan_path": str(path),
                    "job_count": len(jobs),
                    "max_jobs": min(per_source_max, len(jobs)),
                }
                route_plans.append(plan_record)
                if args.plan_only or not jobs:
                    continue
                compile_tasks.append((tier, cfg, domain, route_id, min(per_source_max, len(jobs))))

        compile_results: list[dict[str, Any]] = []
        if compile_tasks:
            max_workers = max(1, min(args.parallelism, len(compile_tasks)))
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_map = {
                    executor.submit(
                        run_route_plan,
                        tier=tier,
                        cfg=cfg,
                        domain=domain,
                        run_id=route_id,
                        max_jobs=max_jobs,
                        dry_run=args.dry_run,
                    ): (tier, domain, route_id)
                    for tier, cfg, domain, route_id, max_jobs in compile_tasks
                }
                for future in concurrent.futures.as_completed(future_map):
                    tier, domain, route_id = future_map[future]
                    try:
                        compile_results.append(future.result())
                    except Exception as exc:
                        compile_results.append(
                            {
                                "tier": tier,
                                "domain": domain,
                                "run_id": route_id,
                                "returncode": 125,
                                "stdout_tail": "",
                                "stderr_tail": f"route compile crashed: {exc}",
                                "command": [],
                            }
                        )

        _ROUTE_OK_RETURN_CODES = frozenset({0, 1})
        ok = all(item.get("returncode") in _ROUTE_OK_RETURN_CODES for item in scans) and all(
            item.get("returncode") in _ROUTE_OK_RETURN_CODES for item in compile_results
        )
        payload = {
            "ok": ok,
            "run_stamp": run_stamp,
            "domains": args.domains,
            "tiers": args.tiers,
            "include_note": args.include_note,
            "plan_only": args.plan_only,
            "dry_run": args.dry_run,
            "parallelism": args.parallelism,
            "scans": scans,
            "route_plans": route_plans,
            "results": compile_results,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else json.dumps(payload, ensure_ascii=False))
        return 0 if ok else 1
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
