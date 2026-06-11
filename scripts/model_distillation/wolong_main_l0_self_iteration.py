#!/usr/bin/env python3
"""Collect evidence for Wolong main-session L0 self-iteration.

This script is intentionally lightweight. It writes a go/no-go report for the
next training round and does not launch training by itself.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
HERMES_CONFIG = Path("/Users/loyuruan/.hermes/config.yaml")
MAIN_SESSION_ROOT = Path("/Users/loyuruan/.hermes/agents/main/sessions")
REPORT_DIR = WORKSPACE_ROOT / "reports" / "model_tuning"
DEFAULT_MODEL = "hermes-main-qwen3-14b:q4km-l0-v4-qwen35-renderer"
CONFLICT_PATTERNS = (
    "mlx_lm.lora",
    "mlx_lm.generate",
    "train_mlx_lora.py",
    "convert_hf_to_gguf.py",
    "llama-quantize",
)
FAILURE_TERMS = {
    "thinking_leak": ["<think>", "</think>", "thinking process", "思考过程"],
    "direct_execution": ["已执行", "已修复", "已提交", "正在处理", "我将立即执行", "我已经"],
    "generic_role": ["运维组", "执行组", "devops", "代码审查员", "系统管理员"],
    "wrong_route": ["应该由我直接", "无需派工", "我来检查", "我来重启"],
    "fallback": ["fallbackused", "fallback used", "fallback true"],
}


@dataclass
class SelfIterationReport:
    date: str
    days: int
    model: str
    config_primary: str
    config_fallbacks: list[str]
    sessions_scanned: int
    report_files_scanned: int
    gate_report: str | None
    gate_passed: int | None
    gate_total: int | None
    failures: dict[str, int]
    conflicts: list[str]
    verdict: str
    recommendation: str
    next_actions: list[str]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--session-root", type=Path, default=MAIN_SESSION_ROOT)
    parser.add_argument("--report-dir", type=Path, default=REPORT_DIR)
    parser.add_argument("--run-gate", action="store_true")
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


def load_config_main_model() -> tuple[str, list[str]]:
    data = json.loads(HERMES_CONFIG.read_text(encoding="utf-8"))
    for agent in data.get("agents", {}).get("list", []):
        if agent.get("id") == "main":
            model = agent.get("model", {})
            return str(model.get("primary") or ""), [str(item) for item in model.get("fallbacks", [])]
    return "", []


def scan_failures(paths: list[Path]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for path in paths:
        lowered = read_text(path).lower()
        for key, terms in FAILURE_TERMS.items():
            if any(term.lower() in lowered for term in terms):
                counts[key] += 1
    return counts


def active_conflicts() -> list[str]:
    try:
        result = subprocess.run(["ps", "axo", "pid=,command="], check=False, text=True, capture_output=True)
    except OSError:
        return ["ps_unavailable"]
    conflicts: list[str] = []
    for line in result.stdout.splitlines():
        if "wolong_main_l0_self_iteration.py" in line:
            continue
        if any(pattern in line for pattern in CONFLICT_PATTERNS):
            conflicts.append(line.strip()[:240])
    return conflicts


def run_gate(model: str, date: str, report_dir: Path) -> tuple[str | None, int | None, int | None, bool]:
    output = report_dir / f"{date}_wolong_main_l0_{model.replace(':', '_').replace('/', '_')}_ollama_gate.json"
    cmd = [
        "python3",
        "scripts/model_distillation/eval_main_l0_router_ollama_gate.py",
        "--model",
        model,
        "--output",
        str(output),
        "--timeout",
        "240",
    ]
    completed = subprocess.run(cmd, cwd=WORKSPACE_ROOT, check=False, text=True, capture_output=True, timeout=1500)
    if not output.exists():
        return None, None, None, False
    try:
        data = json.loads(output.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return str(output), None, None, False
    return str(output), int(data.get("passed", 0)), int(data.get("total", 0)), completed.returncode == 0


def decide(
    *,
    gate_passed: int | None,
    gate_total: int | None,
    failures: Counter[str],
    conflicts: list[str],
) -> tuple[str, str, list[str]]:
    next_actions = [
        "把失败 session 压成 main_l0_router repair rows，继续使用 exact Hermes role names。",
        "训练后必须先过 MLX gate，再导出 Q4_K_M 并过 Ollama gate，最后才讨论路由切换。",
    ]
    if conflicts:
        return (
            "blocked_conflict",
            "检测到训练/转换冲突进程，本次只记录证据，不启动任何训练或导出。",
            ["等待冲突任务结束后重跑本脚本。", *next_actions],
        )
    if gate_total is not None and gate_passed != gate_total:
        return (
            "ready_for_repair_dataset",
            "Ollama L0 gate 未全过，应从失败输出生成下一轮修复样本。",
            ["读取本次 gate report 的 failed rows。", *next_actions],
        )
    failure_total = sum(failures.values())
    if failure_total >= 3 or failures.get("thinking_leak", 0) or failures.get("direct_execution", 0):
        return (
            "collect_repair_candidates",
            "近 7 天运行痕迹出现可疑路由/边界风险，应人工复核后生成 repair candidates。",
            ["抽取最近主会话中含失败关键词的片段，人工确认是否是真失败。", *next_actions],
        )
    return (
        "skip_training",
        "当前 gate 通过且近 7 天未出现足够失败信号，不建议盲训。",
        ["继续灰度收集真实会话。", *next_actions],
    )


def render_markdown(report: SelfIterationReport) -> str:
    lines = [
        f"# Wolong Main L0 Self-Iteration {report.date}",
        "",
        "## Verdict",
        "",
        f"- verdict: `{report.verdict}`",
        f"- recommendation: {report.recommendation}",
        "",
        "## Evidence",
        "",
        f"- model: `{report.model}`",
        f"- config_primary: `{report.config_primary}`",
        f"- config_fallbacks: `{report.config_fallbacks}`",
        f"- days: {report.days}",
        f"- sessions_scanned: {report.sessions_scanned}",
        f"- report_files_scanned: {report.report_files_scanned}",
        f"- gate: {report.gate_passed}/{report.gate_total} `{report.gate_report}`",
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
    report_dir = args.report_dir.expanduser()
    report_dir.mkdir(parents=True, exist_ok=True)
    session_files = recent_files(args.session_root.expanduser(), args.days, (".jsonl",))
    report_files = recent_files(report_dir, args.days, (".json", ".md"))
    model_slug = args.model.replace(":", "_").replace("/", "_").lower()
    relevant_reports = [
        path
        for path in report_files
        if "wolong_main_l0" in path.name.lower() or model_slug in path.name.lower()
    ]
    failures = scan_failures(session_files + relevant_reports)
    config_primary, config_fallbacks = load_config_main_model()
    conflicts = active_conflicts()
    gate_report = None
    gate_passed = None
    gate_total = None
    if args.run_gate:
        gate_report, gate_passed, gate_total, _ = run_gate(args.model, args.date, report_dir)
    verdict, recommendation, next_actions = decide(
        gate_passed=gate_passed,
        gate_total=gate_total,
        failures=failures,
        conflicts=conflicts,
    )
    report = SelfIterationReport(
        date=args.date,
        days=args.days,
        model=args.model,
        config_primary=config_primary,
        config_fallbacks=config_fallbacks,
        sessions_scanned=len(session_files),
        report_files_scanned=len(report_files),
        gate_report=gate_report,
        gate_passed=gate_passed,
        gate_total=gate_total,
        failures=dict(failures),
        conflicts=conflicts,
        verdict=verdict,
        recommendation=recommendation,
        next_actions=next_actions,
    )
    md_path = report_dir / f"{args.date}_wolong_main_l0_self_iteration.md"
    json_path = report_dir / f"{args.date}_wolong_main_l0_self_iteration.json"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    json_path.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"markdown": str(md_path), "json": str(json_path), "verdict": verdict}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
