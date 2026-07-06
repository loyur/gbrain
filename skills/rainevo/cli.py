#!/usr/bin/env python3
"""Rainevo unified CLI for memory, evolution, and knowledge-base operations."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Sequence

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.scripts.engine import engine_bin


def runtime_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("HERMES_HOME", str(WORKSPACE_ROOT))
    env.setdefault("WORKSPACE_ROOT", str(WORKSPACE_ROOT))
    env.setdefault("GBRAIN_SKILLS_DIR", str(WORKSPACE_ROOT / "skills"))

    real_home = Path.home()
    if (real_home / ".gbrain").exists():
        env["HOME"] = str(real_home)
    return env


def run_command(cmd: Sequence[str], *, json_output: bool = False) -> int:
    proc = subprocess.run(
        list(cmd),
        cwd=WORKSPACE_ROOT,
        text=True,
        capture_output=json_output,
        check=False,
        env=runtime_env(),
    )
    if json_output:
        payload = {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "command": list(cmd),
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return int(proc.returncode)


def build_recall_command(args: argparse.Namespace) -> list[str]:
    cmd = [engine_bin(), "query", args.query, "--limit", str(args.limit), "--detail", args.detail]
    if args.no_expand:
        cmd.append("--no-expand")
    return cmd


def build_write_command(args: argparse.Namespace) -> list[str]:
    cmd = [
        sys.executable,
        "skills/rainevo/scripts/memory_consolidation/fusion_write.py",
        "write",
        args.text,
        "--source-memory-id",
        args.source_memory_id,
        "--source-file",
        args.source_file,
        "--source-type",
        args.source_type,
        "--user-id",
        args.user_id,
    ]
    if args.agent_id:
        cmd.extend(["--agent-id", args.agent_id])
    if args.dry_run:
        cmd.append("--dry-run")
    return cmd


def build_crystallize_command(args: argparse.Namespace) -> list[str]:
    cmd = [
        sys.executable,
        "skills/rainevo/scripts/memory_consolidation/auto_crystallize.py",
        "--task",
        args.task,
        "--verdict",
        args.verdict,
        "--conclusions",
        args.conclusions,
        "--domain",
        args.domain,
    ]
    if args.task_id:
        cmd.extend(["--task-id", args.task_id])
    if args.trajectory_file:
        cmd.extend(["--trajectory-file", args.trajectory_file])
    return cmd


def build_wiki_command(args: argparse.Namespace) -> list[str]:
    return [sys.executable, "-m", "skills.rainevo.wiki_manager", *args.wiki_args]


def build_quality_command(args: argparse.Namespace) -> list[str]:
    return [sys.executable, "-m", "skills.rainevo.wiki_manager.quality", *args.quality_args]


def _compile_script(script: str) -> str:
    """返回 rainevo/scripts/ 下编译管道脚本的绝对路径。"""
    return str(Path(__file__).resolve().parent / "scripts" / script)


def build_compile_command(args: argparse.Namespace) -> list[str]:
    """rainevo compile <subcommand> — 编译管道统一入口。

    子命令转发到 skills/rainevo/scripts/ 下的对应脚本。
    核心编译管道 (cron 调度): refine / route / daily / daily-preprocess。
    手动重编工具: stock / batch-recompile / batch-daemon / recompile-full /
    recompile-summaries / refined-batch / window。
    编译管道脚本全部整合在 rainevo 模块内（详见整合 plan 阶段 3）。
    """
    sub = getattr(args, "compile_command", None)
    script_map = {
        # 核心编译管道 (cron 调度)
        "refine": "postcrawl_refine.py",
        "route": "wiki_compile_router.py",
        "daily": "daily_info_daily_cron.py",
        "daily-preprocess": "daily_info_preprocess.py",
        # 手动重编工具 (无 cron, 手动触发)
        "stock": "stock_compiler_v3.py",
        "batch-recompile": "batch_recompile_v3.py",
        "batch-daemon": "batch_recompile_v3_daemon.py",
        "recompile-full": "compiled_recompile_full.py",
        "recompile-summaries": "llm_recompile_summaries.py",
        "refined-batch": "refined_compile_batch.py",
        "window": "wiki_compile_window.py",
    }
    if sub in script_map:
        return [sys.executable, _compile_script(script_map[sub]), *args.compile_args]
    return [sys.executable, "false"]  # 不应到达，argparse 已限定 choices


def build_index_command(args: argparse.Namespace) -> list[str]:
    cmd = [
        sys.executable,
        "skills/rainevo/scripts/index_memory.py",
        "--domain",
        args.domain,
        "--user-id",
        args.user_id,
        "--since-hours",
        str(args.since_hours),
    ]
    if args.dry_run:
        cmd.append("--dry-run")
    if args.incremental:
        cmd.append("--incremental")
    return cmd


def build_evolve_command(args: argparse.Namespace) -> list[str]:
    if args.evolve_command == "audit":
        cmd = [sys.executable, "skills/rainevo/scripts/rainevo_evolution_audit.py", "--domain", args.domain]
        if args.write_report:
            cmd.append("--write-report")
        if args.json:
            cmd.append("--json")
        return cmd
    if args.evolve_command == "seed":
        cmd = [sys.executable, "skills/rainevo/scripts/dispatch_seed.py", "--task", args.task]
        if args.output:
            cmd.extend(["--output", args.output])
        for query in args.query or []:
            cmd.extend(["--query", query])
        if args.no_recall:
            cmd.append("--no-recall")
        if args.no_active_recall:
            cmd.append("--no-active-recall")
        return cmd
    if args.evolve_command == "active-recall":
        cmd = [sys.executable, "skills/rainevo/scripts/active_recall.py", "--task", args.task]
        for query in args.query or []:
            cmd.extend(["--query", query])
        cmd.extend(["--limit", str(args.limit), "--timeout", str(args.timeout)])
        if args.json:
            cmd.append("--json")
        return cmd
    if args.evolve_command == "recall-eval":
        cmd = [
            sys.executable,
            "skills/rainevo/scripts/rainevo_recall_eval.py",
            "--cases",
            args.cases,
            "--k",
            str(args.k),
            "--timeout",
            str(args.timeout),
        ]
        if args.json:
            cmd.append("--json")
        return cmd
    if args.evolve_command == "manifest":
        cmd = [
            sys.executable,
            "skills/rainevo/scripts/entity_manifest.py",
            "--domain",
            args.domain,
            "--scope",
            args.scope,
        ]
        if args.limit is not None:
            cmd.extend(["--limit", str(args.limit)])
        if args.output:
            cmd.extend(["--output", args.output])
        if args.dry_run:
            cmd.append("--dry-run")
        if args.json:
            cmd.append("--json")
        return cmd
    if args.evolve_command == "lifecycle":
        cmd = [
            sys.executable,
            "skills/rainevo/scripts/lifecycle_governance.py",
            "--domain",
            args.domain,
            "--raw-stale-days",
            str(args.raw_stale_days),
            "--compiled-stale-days",
            str(args.compiled_stale_days),
            "--limit",
            str(args.limit),
        ]
        if args.manifest:
            cmd.extend(["--manifest", args.manifest])
        if args.output:
            cmd.extend(["--output", args.output])
        if args.write_report:
            cmd.append("--write-report")
        if args.json:
            cmd.append("--json")
        return cmd
    raise ValueError(f"unsupported evolve command: {args.evolve_command}")


def build_heal_command(args: argparse.Namespace) -> list[str]:
    if args.heal_target == "maintain":
        return ["bash", "skills/rainevo/cron/maintain.sh"]
    if args.heal_target == "cron":
        return ["bash", "skills/rainevo/heal/cron_heal_light.sh"]
    if args.heal_target == "system":
        return ["bash", "skills/rainevo/heal/system_heal.sh"]
    if args.heal_target == "wiki":
        return [sys.executable, "skills/rainevo/heal/wiki_heal_watcher.py", *args.heal_args]
    raise ValueError(f"unsupported heal target: {args.heal_target}")


def build_ops_command(args: argparse.Namespace) -> list[str]:
    cmd = [sys.executable, "skills/rainevo/agent_ops/ops.py", args.ops_command]
    if getattr(args, "json", False):
        cmd.append("--json")
    return cmd


def doctor(_args: argparse.Namespace) -> int:
    checks = [
        ("memory_health", [engine_bin(), "health"]),
        ("memory_doctor", [engine_bin(), "doctor", "--json", "--fast"]),
        ("rainevo_stats", [sys.executable, "skills/rainevo/scripts/rainevo_jobs_stats.py"]),
        ("agent_consistency", [sys.executable, "scripts/agents_consistency_check.py", "--json"]),
    ]
    results = []
    ok = True
    for name, cmd in checks:
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env=runtime_env(),
        )
        ok = ok and proc.returncode == 0
        results.append(
            {
                "name": name,
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": proc.stdout.strip()[:8000],
                "stderr": proc.stderr.strip()[:2000],
            }
        )
    print(json.dumps({"ok": ok, "checks": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


# ── REMAINDER passthrough fix ────────────────────────────────────────────────
# argparse.REMAINDER silently swallows leading "--flag" args into the *parent*
# parser's unknown-args path, producing "unrecognized arguments: --window".
# This bit three subcommands (compile/wiki/quality/heal) whose cron wrappers
# pass flags like `compile daily --window midday`.
# Fix: strip the passthrough tail from argv *before* argparse sees it, stash
# it on the namespace, and let builders consume the stash directly.
_PASSTHROUGH_SUBS = {"wiki", "quality"}
_PASSTHROUGH_COMPILE_SUBS = {
    "refine", "route", "daily", "daily-preprocess",
    "stock", "batch-recompile", "batch-daemon",
    "recompile-full", "recompile-summaries",
    "refined-batch", "window",
}
_PASSTHROUGH_HEAL_TARGETS = {"maintain", "cron", "system", "wiki"}


def _split_passthrough(argv: list[str]) -> tuple[list[str], list[str]]:
    """Return (head_for_argparse, passthrough_tail) for REMAINDER subcommands.

    argv must be the args *after* the top-level program name.
    Returns argv unchanged when no passthrough subcommand is present.
    """
    if not argv:
        return argv, []
    cmd = argv[0]
    if cmd in _PASSTHROUGH_SUBS:
        return argv[:1], argv[1:]
    if cmd == "compile" and len(argv) > 1 and argv[1] in _PASSTHROUGH_COMPILE_SUBS:
        return argv[:2], argv[2:]
    if cmd == "heal" and len(argv) > 1 and argv[1] in _PASSTHROUGH_HEAL_TARGETS:
        return argv[:2], argv[2:]
    return argv, []


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    head_argv, passthrough = _split_passthrough(raw_argv)
    parser = argparse.ArgumentParser(description="Rainevo unified memory, evolution, and knowledge-base CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    recall = sub.add_parser("recall", help="Recall from Rainevo memory")
    recall.add_argument("query")
    recall.add_argument("--limit", type=int, default=5)
    recall.add_argument("--detail", default="low", choices=["low", "medium", "high"])
    recall.add_argument("--no-expand", action="store_true", default=True)
    recall.set_defaults(builder=build_recall_command)

    write = sub.add_parser("write", help="Write a memory through the Rainevo fusion path")
    write.add_argument("text")
    write.add_argument("--source-memory-id", required=True)
    write.add_argument("--source-file", default="manual")
    write.add_argument("--source-type", default="manual")
    write.add_argument("--user-id", default="shared")
    write.add_argument("--agent-id", default="")
    write.add_argument("--dry-run", action="store_true")
    write.set_defaults(builder=build_write_command)

    crystallize = sub.add_parser("crystallize", help="Crystallize task conclusions")
    crystallize.add_argument("--task", required=True)
    crystallize.add_argument("--verdict", required=True, choices=["pass", "pass-with-note"])
    crystallize.add_argument("--conclusions", required=True)
    crystallize.add_argument("--domain", required=True, choices=["supremeformless", "process", "infra"])
    crystallize.add_argument("--task-id")
    crystallize.add_argument("--trajectory-file")
    crystallize.set_defaults(builder=build_crystallize_command)

    wiki = sub.add_parser("wiki", help="Run Rainevo wiki workflows")
    wiki.add_argument("wiki_args", nargs=argparse.REMAINDER)
    wiki.set_defaults(builder=build_wiki_command)

    quality = sub.add_parser("quality", help="Run Rainevo quality workflows")
    quality.add_argument("quality_args", nargs=argparse.REMAINDER)
    quality.set_defaults(builder=build_quality_command)

    compile_cmd = sub.add_parser("compile", help="Run compile pipeline (refine/route/daily + manual recompile tools)")
    compile_sub = compile_cmd.add_subparsers(dest="compile_command", required=True)
    for name, help_text in [
        ("refine", "postcrawl refine (macraw summary)"),
        ("route", "wiki compile router (tiered model dispatch)"),
        ("daily", "daily_info daily cron orchestration"),
        ("daily-preprocess", "daily_info preprocess (LLM triage)"),
        ("stock", "stock_compiler_v3 — individual stock V3 template compile"),
        ("batch-recompile", "batch_recompile_v3 — batch recompile from stock list"),
        ("batch-daemon", "batch_recompile_v3_daemon — background daemon for bulk stock recompile"),
        ("recompile-full", "compiled_recompile_full — full recompile of all compiled pages"),
        ("recompile-summaries", "llm_recompile_summaries — fill missing 摘要/关键信息 placeholders"),
        ("refined-batch", "refined_compile_batch — refined batch compile"),
        ("window", "wiki_compile_window — single bounded compile window with tiered routing"),
    ]:
        sp = compile_sub.add_parser(name, help=help_text)
        sp.add_argument("compile_args", nargs=argparse.REMAINDER)
        sp.set_defaults(builder=build_compile_command)

    index = sub.add_parser("index", help="Index compiled wiki pages into Rainevo memory")
    index.add_argument("--domain", choices=["ai", "finance", "reading", "all"], default="all")
    index.add_argument("--user-id", default="shared")
    index.add_argument("--dry-run", action="store_true")
    index.add_argument("--incremental", action="store_true")
    index.add_argument("--since-hours", type=float, default=24)
    index.set_defaults(builder=build_index_command)

    evolve = sub.add_parser("evolve", help="Run evolution workflows")
    evolve_sub = evolve.add_subparsers(dest="evolve_command", required=True)
    audit = evolve_sub.add_parser("audit")
    audit.add_argument("--domain", default="all")
    audit.add_argument("--write-report", action="store_true")
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(builder=build_evolve_command)
    seed = evolve_sub.add_parser("seed")
    seed.add_argument("--task", required=True)
    seed.add_argument("--output")
    seed.add_argument("--query", action="append", default=[])
    seed.add_argument("--no-recall", action="store_true")
    seed.add_argument("--no-active-recall", action="store_true")
    seed.set_defaults(builder=build_evolve_command)
    active_recall = evolve_sub.add_parser("active-recall")
    active_recall.add_argument("--task", required=True)
    active_recall.add_argument("--query", action="append", default=[])
    active_recall.add_argument("--limit", type=int, default=5)
    active_recall.add_argument("--timeout", type=int, default=12)
    active_recall.add_argument("--json", action="store_true")
    active_recall.set_defaults(builder=build_evolve_command)
    recall_eval = evolve_sub.add_parser("recall-eval")
    recall_eval.add_argument("--cases", default="tests/fixtures/rainevo_recall_cases.jsonl")
    recall_eval.add_argument("--k", type=int, default=5)
    recall_eval.add_argument("--timeout", type=int, default=12)
    recall_eval.add_argument("--json", action="store_true")
    recall_eval.set_defaults(builder=build_evolve_command)
    manifest = evolve_sub.add_parser("manifest")
    manifest.add_argument("--domain", choices=["ai", "finance", "reading", "all"], default="all")
    manifest.add_argument("--scope", choices=["raw", "compiled", "all"], default="all")
    manifest.add_argument("--limit", type=int)
    manifest.add_argument("--output")
    manifest.add_argument("--dry-run", action="store_true")
    manifest.add_argument("--json", action="store_true")
    manifest.set_defaults(builder=build_evolve_command)
    lifecycle = evolve_sub.add_parser("lifecycle")
    lifecycle.add_argument("--domain", choices=["ai", "finance", "reading", "all"], default="all")
    lifecycle.add_argument("--manifest")
    lifecycle.add_argument("--output")
    lifecycle.add_argument("--raw-stale-days", type=int, default=90)
    lifecycle.add_argument("--compiled-stale-days", type=int, default=60)
    lifecycle.add_argument("--limit", type=int, default=50)
    lifecycle.add_argument("--write-report", action="store_true")
    lifecycle.add_argument("--json", action="store_true")
    lifecycle.set_defaults(builder=build_evolve_command)

    heal = sub.add_parser("heal", help="Run conservative heal workflows")
    heal.add_argument("heal_target", choices=["maintain", "cron", "system", "wiki"])
    heal.add_argument("heal_args", nargs=argparse.REMAINDER)
    heal.set_defaults(builder=build_heal_command)

    ops = sub.add_parser("ops", help="Run Rainevo agent_ops workflows")
    ops_sub = ops.add_subparsers(dest="ops_command", required=True)
    ops_interface = ops_sub.add_parser("interface")
    ops_interface.set_defaults(builder=build_ops_command)
    ops_checklist = ops_sub.add_parser("checklist")
    ops_checklist.set_defaults(builder=build_ops_command)
    ops_doctor = ops_sub.add_parser("doctor")
    ops_doctor.add_argument("--json", action="store_true")
    ops_doctor.set_defaults(builder=build_ops_command)

    doctor_p = sub.add_parser("doctor", help="Aggregate Rainevo health")
    doctor_p.set_defaults(func=doctor)

    args = parser.parse_args(head_argv)
    # Inject passthrough tail captured pre-argparse into the matching REMAINDER
    # slot, so builders receive the flags argparse would have rejected.
    if passthrough:
        slot_map = {
            "wiki": "wiki_args",
            "quality": "quality_args",
            "heal": "heal_args",
        }
        if args.command == "compile":
            slot = "compile_args"
        elif args.command in slot_map:
            slot = slot_map[args.command]
        else:
            slot = None
        if slot:
            setattr(args, slot, passthrough)
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if hasattr(args, "func"):
        return int(args.func(args))
    cmd = args.builder(args)
    return run_command(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
