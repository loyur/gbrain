from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class RunReport:
    run_id: str
    domain: str
    started_at: str
    finished_at: str
    duration_seconds: float

    # Compile stats
    total_sources: int
    compiled_count: int
    failed_count: int
    skipped_count: int

    # LLM stats
    fallback_summary: dict[str, Any]

    # Quality stats
    quality_summary: dict[str, Any]

    # Artifacts
    compiled_files: list[str]
    failed_files: list[dict[str, Any]]

    # Peak-hour behavior (e.g. "deferred" when compile was skipped during peak window).
    # Empty string means normal (non-peak) run. Lets run reports self-explain why
    # skipped_count == total_sources instead of looking like a stall.
    # Placed last (has default) to satisfy dataclass field ordering.
    peak: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def save(self, state_dir: Path) -> Path:
        """Save to state/run_reports/{run_id}.json."""
        if not self.run_id or any(part in self.run_id for part in ("/", "\\")):
            raise ValueError("run_id must be a non-empty file name")
        report_dir = Path(state_dir) / "run_reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        path = report_dir / f"{self.run_id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(path)
        return path

    @classmethod
    def load(cls, path: Path) -> "RunReport":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"run report {path} must be a JSON object")
        return cls(
            run_id=str(payload.get("run_id") or ""),
            domain=str(payload.get("domain") or ""),
            started_at=str(payload.get("started_at") or ""),
            finished_at=str(payload.get("finished_at") or ""),
            duration_seconds=float(payload.get("duration_seconds") or 0.0),
            total_sources=int(payload.get("total_sources") or 0),
            compiled_count=int(payload.get("compiled_count") or 0),
            failed_count=int(payload.get("failed_count") or 0),
            skipped_count=int(payload.get("skipped_count") or 0),
            peak=str(payload.get("peak") or ""),
            fallback_summary=_dict(payload.get("fallback_summary")),
            quality_summary=_dict(payload.get("quality_summary")),
            compiled_files=_str_list(payload.get("compiled_files")),
            failed_files=_dict_list(payload.get("failed_files")),
        )

    @classmethod
    def latest(cls, state_dir: Path, domain: str) -> Optional["RunReport"]:
        """Load the latest run report for a domain."""
        report_dir = Path(state_dir) / "run_reports"
        if not report_dir.exists():
            return None

        reports: list[RunReport] = []
        for path in sorted(report_dir.glob("*.json")):
            try:
                report = cls.load(path)
            except Exception:
                continue
            if report.domain == domain:
                reports.append(report)
        if not reports:
            return None
        return max(reports, key=lambda item: (item.finished_at, item.run_id))


def build_quality_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    total = 0
    passed = 0
    failed = 0
    missing = 0
    scores: list[float] = []
    failed_files: list[dict[str, Any]] = []

    for item in items:
        quality = item.get("quality")
        compiled = str(item.get("compiled") or item.get("raw") or "")
        if not isinstance(quality, dict):
            missing += 1
            continue

        total += 1
        score_raw = quality.get("score")
        try:
            score = float(score_raw)
        except (TypeError, ValueError):
            score = 0.0
        scores.append(score)

        if bool(quality.get("passed")):
            passed += 1
        else:
            failed += 1
            failed_files.append({
                "path": compiled,
                "score": score,
                "issues": quality.get("issues") if isinstance(quality.get("issues"), list) else [],
            })

    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "missing": missing,
        "avg_score": round(sum(scores) / len(scores), 2) if scores else 0.0,
        "min_score": min(scores) if scores else 0.0,
        "max_score": max(scores) if scores else 0.0,
        "failed_files": failed_files,
    }


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _dict_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]
