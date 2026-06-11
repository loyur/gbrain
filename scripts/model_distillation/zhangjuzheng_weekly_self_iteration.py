#!/usr/bin/env python3
"""Weekly safe self-iteration check for the Zhangjuzheng 27B route.

This script collects evidence and writes a go/no-go report. It intentionally
does not launch a heavy training run unless a future caller adds a reviewed
training step around its JSON verdict.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
SESSION_ROOT = Path("/Users/loyuruan/.hermes/agents/zhangjuzheng/sessions")
REPORT_DIR = WORKSPACE_ROOT / "reports" / "model_tuning"
DISTILL_ACCEPTED = Path("/Users/loyuruan/.hermes/models_tuning/distill/accepted")
CONFLICT_PATTERNS = (
    "mlx_lm.lora",
    "mlx_lm.generate",
    "train_mlx_lora.py",
    "run_8b",
    "llm_preprocess",
    "fxbaogao_crawler.py",
)
FAILURE_TERMS = {
    "context_overflow": ["context overflow", "prompt too long", "maximum context", "54000", "54k"],
    "fallback": ["fallbackused", "fallback used", "fallback true", "fallback cloud", "used fallback"],
    "tool_error": ["tool_error", "tool error", "error executing", "failed", "exception"],
    "quality": ["duplicate", "重复", "待核实过多", "missing source", "hallucinated", "gate failed"],
}


@dataclass
class WeeklyReport:
    date: str
    days: int
    sessions_scanned: int
    report_files_scanned: int
    accepted_27b_rows: int
    failures: dict[str, int]
    conflicts: list[str]
    verdict: str
    recommendation: str
    next_actions: list[str]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--session-root", type=Path, default=SESSION_ROOT)
    parser.add_argument("--report-dir", type=Path, default=REPORT_DIR)
    parser.add_argument("--distill-accepted", type=Path, default=DISTILL_ACCEPTED)
    parser.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    return parser.parse_args()


def recent_files(root: Path, days: int, suffixes: tuple[str, ...]) -> list[Path]:
    if not root.exists():
        return []
    cutoff = datetime.now().timestamp() - days * 86400
    files = [
        path
        for path in root.rglob("*")
        if path.is_file() and path.name.endswith(suffixes) and path.stat().st_mtime >= cutoff
    ]
    files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return files


def read_text(path: Path, max_chars: int = 300_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    except OSError:
        return ""


def scan_failures(paths: list[Path]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for path in paths:
        lowered = read_text(path).lower()
        for key, terms in FAILURE_TERMS.items():
            if any(term.lower() in lowered for term in terms):
                counts[key] += 1
    return counts


def count_accepted_rows(root: Path, days: int) -> int:
    if not root.exists():
        return 0
    cutoff = datetime.now() - timedelta(days=days)
    total = 0
    for path in root.glob("*27b*zhangjuzheng*.jsonl"):
        mtime = datetime.fromtimestamp(path.stat().st_mtime)
        if mtime < cutoff:
            continue
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                total += sum(1 for line in handle if line.strip())
        except OSError:
            continue
    return total


def active_conflicts() -> list[str]:
    try:
        result = subprocess.run(["ps", "axo", "pid=,command="], check=False, text=True, capture_output=True)
    except OSError:
        return ["ps_unavailable"]
    conflicts: list[str] = []
    for line in result.stdout.splitlines():
        if "zhangjuzheng_weekly_self_iteration.py" in line:
            continue
        if any(pattern in line for pattern in CONFLICT_PATTERNS):
            conflicts.append(line.strip()[:240])
    return conflicts


def decide(failures: Counter[str], accepted_rows: int, conflicts: list[str]) -> tuple[str, str, list[str]]:
    failure_total = sum(failures.values())
    next_actions = [
        "先用 prefilter_zhangjuzheng_archive.py 把长 session 压成 3K-12K 候选包，再交给 27B 张居正最终提炼。",
        "训练前继续强制 no-think 评估，不从 thinking-enabled 输出晋级。",
    ]
    if conflicts:
        return (
            "blocked_conflict",
            "检测到 MLX/8B/预处理类任务正在运行，本周只生成报告，不启动训练。",
            ["等待冲突任务结束后重跑本脚本。", *next_actions],
        )
    if accepted_rows >= 30 or failures.get("quality", 0) >= 5 or failures.get("context_overflow", 0) >= 3:
        return (
            "ready_for_training_review",
            "数据量或失败信号已达到训练评审阈值；建议由张良生成下一轮 repair dataset 和小步 LoRA 方案后再训练。",
            ["构建下一轮 repair rows。", "先跑 5-10 iters smoke，再跑真实 Wiki body gate。", *next_actions],
        )
    if failure_total > 0:
        return (
            "collect_more_data",
            "已有失败信号，但样本量不足；本周优先沉淀候选包和人工/云端基线对照。",
            ["把本周失败 session 转为候选包。", "补齐 cloud-vs-local 对照输出。", *next_actions],
        )
    return (
        "skip_training",
        "近 7 天没有足够失败信号或新增样本，不建议盲训。",
        ["继续收集真实 Wiki 编译和归档提炼任务。", *next_actions],
    )


def render_markdown(report: WeeklyReport) -> str:
    lines = [
        f"# Zhangjuzheng 27B Weekly Self-Iteration {report.date}",
        "",
        "## Verdict",
        "",
        f"- verdict: `{report.verdict}`",
        f"- recommendation: {report.recommendation}",
        "",
        "## Evidence",
        "",
        f"- days: {report.days}",
        f"- sessions_scanned: {report.sessions_scanned}",
        f"- report_files_scanned: {report.report_files_scanned}",
        f"- accepted_27b_rows: {report.accepted_27b_rows}",
        f"- failures: `{report.failures}`",
        f"- conflicts: {len(report.conflicts)}",
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {action}" for action in report.next_actions)
    if report.conflicts:
        lines.extend(["", "## Active Conflicts", ""])
        lines.extend(f"- `{item}`" for item in report.conflicts[:20])
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    args = parse_args()
    session_files = recent_files(args.session_root.expanduser(), args.days, (".jsonl",))
    report_files = recent_files(args.report_dir.expanduser(), args.days, (".json", ".md"))
    failures = scan_failures(session_files + [path for path in report_files if "27b" in path.name.lower()])
    accepted_rows = count_accepted_rows(args.distill_accepted.expanduser(), args.days)
    conflicts = active_conflicts()
    verdict, recommendation, next_actions = decide(failures, accepted_rows, conflicts)
    report = WeeklyReport(
        date=args.date,
        days=args.days,
        sessions_scanned=len(session_files),
        report_files_scanned=len(report_files),
        accepted_27b_rows=accepted_rows,
        failures=dict(failures),
        conflicts=conflicts,
        verdict=verdict,
        recommendation=recommendation,
        next_actions=next_actions,
    )
    output_dir = args.report_dir.expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_dir / f"{args.date}_27b_zhangjuzheng_weekly_self_iteration.md"
    json_path = output_dir / f"{args.date}_27b_zhangjuzheng_weekly_self_iteration.json"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    json_path.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"markdown": str(md_path), "json": str(json_path), "verdict": verdict}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
