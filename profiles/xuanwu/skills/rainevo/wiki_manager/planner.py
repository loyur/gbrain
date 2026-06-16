from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._shared import WORKSPACE_ROOT, ensure_dir


PLAN_VERSION = 1
VALID_STATUSES = {"pending", "running", "done", "failed", "skipped"}


@dataclass
class CompileJob:
    job_id: str
    raw_path: str
    domain: str
    category: str
    priority: int  # 0=高（新文件）1=中 2=低
    status: str  # pending/running/done/failed/skipped
    compiled_path: str | None
    error: str | None
    started_at: str | None
    finished_at: str | None
    attempts: int = 0
    max_attempts: int = 3
    target_candidates: list[dict[str, Any]] | None = None
    pending_reason: str | None = None


class CompilePlanner:
    """生成编译任务计划，支持断点续跑。"""

    def __init__(self, state_dir: str | Path | None = None) -> None:
        self.state_dir = Path(state_dir) if state_dir else WORKSPACE_ROOT / "state" / "compile_plans"

    def create_plan(
        self,
        pending_sources: list[Any],
        *,
        domain: str,
        max_jobs: int = 0,
        priority_order: list[str] | None = None,
    ) -> list[CompileJob]:
        """生成 job plan，按优先级排序。

        ``max_jobs`` is accepted for CLI compatibility. It controls execution
        windows in ``compile_domain``; plans intentionally keep all pending jobs
        so later ``--resume`` runs can continue the same plan.
        """
        category_order = {name: idx for idx, name in enumerate(priority_order or [])}
        jobs: list[CompileJob] = []
        for idx, source in enumerate(pending_sources):
            item = self._coerce_source(source, domain)
            raw_path = item["raw_path"]
            category = item["category"]
            priority = int(item["priority"])
            job_id = item.get("job_id") or self._job_id(domain, raw_path, idx)
            jobs.append(
                CompileJob(
                    job_id=job_id,
                    raw_path=raw_path,
                    domain=domain,
                    category=category,
                    priority=priority,
                    status="pending",
                    compiled_path=item.get("compiled_path"),
                    error=None,
                    started_at=None,
                    finished_at=None,
                    target_candidates=item.get("target_candidates"),
                    pending_reason=item.get("pending_reason"),
                )
            )

        return sorted(
            jobs,
            key=lambda job: (
                job.priority,
                category_order.get(job.category, len(category_order)),
                job.category,
                job.raw_path,
            ),
        )

    def save_plan(self, plan: list[CompileJob], run_id: str) -> None:
        """持久化 plan 到 state/compile_plans/{run_id}.json。"""
        path = self.plan_path(run_id)
        ensure_dir(path.parent)
        payload = {
            "version": PLAN_VERSION,
            "run_id": run_id,
            "updated_at": self._now(),
            "jobs": [asdict(job) for job in plan],
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    def load_plan(self, run_id: str) -> list[CompileJob]:
        """加载已有 plan。"""
        path = self.plan_path(run_id)
        payload = json.loads(path.read_text(encoding="utf-8"))
        raw_jobs = payload.get("jobs") if isinstance(payload, dict) else payload
        if not isinstance(raw_jobs, list):
            raise ValueError(f"compile plan {run_id!r} has invalid jobs payload")
        return [self._coerce_job(item) for item in raw_jobs]

    def get_next_pending(self, plan: list[CompileJob]) -> CompileJob | None:
        """获取下一个 pending job。"""
        return next((job for job in plan if job.status == "pending"), None)

    def mark_running(self, job: CompileJob) -> None:
        job.status = "running"
        job.started_at = self._now()
        job.finished_at = None
        job.error = None

    def mark_done(self, job: CompileJob, compiled_path: str) -> None:
        job.status = "done"
        job.compiled_path = compiled_path
        job.error = None
        job.finished_at = self._now()

    def mark_failed(self, job: CompileJob, error: str) -> None:
        """失败时增加 attempts，未超 max_attempts 则重置为 pending。"""
        job.attempts += 1
        job.error = error
        job.finished_at = self._now()
        if job.attempts < job.max_attempts:
            job.status = "pending"
        else:
            job.status = "failed"

    def mark_skipped(self, job: CompileJob, reason: str) -> None:
        job.status = "skipped"
        job.error = reason
        job.finished_at = self._now()

    def summary(self, plan: list[CompileJob]) -> dict[str, int]:
        """返回 {total, done, failed, pending, running}。"""
        result = {"total": len(plan), "done": 0, "failed": 0, "pending": 0, "running": 0, "skipped": 0}
        for job in plan:
            if job.status in result:
                result[job.status] += 1
        return result

    def plan_path(self, run_id: str) -> Path:
        if not run_id or any(part in run_id for part in ("/", "\\")):
            raise ValueError("run_id must be a non-empty file name")
        return self.state_dir / f"{run_id}.json"

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    @staticmethod
    def _job_id(domain: str, raw_path: str, idx: int) -> str:
        digest = hashlib.sha1(f"{domain}:{raw_path}".encode("utf-8")).hexdigest()[:12]
        return f"{idx + 1:05d}-{digest}"

    @staticmethod
    def _coerce_source(source: Any, domain: str) -> dict[str, Any]:
        if isinstance(source, dict):
            raw_path = str(source.get("raw_path") or source.get("raw") or "").strip()
            if not raw_path:
                raise ValueError("pending source missing raw_path")
            return {
                "raw_path": raw_path,
                "category": str(source.get("category") or "未分类").strip() or "未分类",
                "priority": int(source.get("priority", 1)),
                "compiled_path": source.get("compiled_path"),
                "job_id": source.get("job_id"),
                "target_candidates": source.get("target_candidates"),
                "pending_reason": source.get("pending_reason"),
            }
        raw_path = str(source).strip()
        if not raw_path:
            raise ValueError("pending source missing raw_path")
        return {"raw_path": raw_path, "category": "未分类", "priority": 1, "compiled_path": None}

    @staticmethod
    def _coerce_job(item: Any) -> CompileJob:
        if not isinstance(item, dict):
            raise ValueError("compile plan job must be an object")
        data = dict(item)
        status = str(data.get("status") or "pending")
        if status == "running":
            status = "pending"
        if status not in VALID_STATUSES:
            status = "pending"
        data["status"] = status
        data.setdefault("compiled_path", None)
        data.setdefault("error", None)
        data.setdefault("started_at", None)
        data.setdefault("finished_at", None)
        data.setdefault("attempts", 0)
        data.setdefault("max_attempts", 3)
        data.setdefault("target_candidates", None)
        data.setdefault("pending_reason", None)
        return CompileJob(**data)
