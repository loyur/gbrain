from __future__ import annotations

from pathlib import Path
import sys

from skills.rainevo import cli as rainevo
from skills.rainevo.wiki_manager import quality as wiki_quality


ROOT = Path(__file__).resolve().parents[1]


def test_recall_command_uses_rainevo_query() -> None:
    args = rainevo.parse_args(["recall", "runtime guardrails", "--limit", "3"])

    cmd = rainevo.build_recall_command(args)

    assert cmd[1:3] == ["query", "runtime guardrails"]
    assert "--limit" in cmd
    assert "3" in cmd


def test_write_command_uses_rainevo_fusion_path() -> None:
    args = rainevo.parse_args(
        [
            "write",
            "stable note",
            "--source-memory-id",
            "manual:test",
            "--dry-run",
        ]
    )

    cmd = rainevo.build_write_command(args)

    assert cmd[:3] == [sys.executable, "skills/rainevo/scripts/memory_consolidation/fusion_write.py", "write"]
    assert "stable note" in cmd
    assert "--source-memory-id" in cmd
    assert "manual:test" in cmd
    assert "--dry-run" in cmd


def test_crystallize_command_uses_auto_crystallize() -> None:
    args = rainevo.parse_args(
        [
            "crystallize",
            "--task",
            "task",
            "--verdict",
            "pass",
            "--conclusions",
            "one",
            "--domain",
            "infra",
        ]
    )

    cmd = rainevo.build_crystallize_command(args)

    assert cmd[:2] == [sys.executable, "skills/rainevo/scripts/memory_consolidation/auto_crystallize.py"]
    assert "--verdict" in cmd
    assert "pass" in cmd


def test_wiki_quality_index_pass_throughs() -> None:
    wiki = rainevo.parse_args(["wiki", "compile", "--domain", "ai"])
    quality = rainevo.parse_args(["quality", "check", "--domain", "all", "--json"])
    index = rainevo.parse_args(["index", "--domain", "all", "--incremental"])

    assert rainevo.build_wiki_command(wiki) == [
        sys.executable,
        "-m",
        "skills.rainevo.wiki_manager",
        "compile",
        "--domain",
        "ai",
    ]
    assert rainevo.build_quality_command(quality) == [
        sys.executable,
        "-m",
        "skills.rainevo.wiki_manager.quality",
        "check",
        "--domain",
        "all",
        "--json",
    ]
    assert rainevo.build_index_command(index) == [
        sys.executable,
        "skills/rainevo/scripts/index_memory.py",
        "--domain",
        "all",
        "--user-id",
        "shared",
        "--since-hours",
        "24",
        "--incremental",
    ]


def test_quality_subcommand_uses_package_module_for_check() -> None:
    assert wiki_quality.build_subcommand_args("check", ["--domain", "all", "--json"]) == [
        sys.executable,
        "-m",
        "skills.rainevo.wiki_manager.wiki_consistency_check",
        "--domain",
        "all",
        "--json",
    ]


def test_evolve_audit_and_seed_commands() -> None:
    audit = rainevo.parse_args(["evolve", "audit", "--domain", "all", "--write-report", "--json"])
    seed = rainevo.parse_args(["evolve", "seed", "--task", "wiki", "--query", "rainevo"])
    seed_no_active = rainevo.parse_args(["evolve", "seed", "--task", "wiki", "--no-active-recall"])

    assert rainevo.build_evolve_command(audit) == [
        sys.executable,
        "skills/rainevo/scripts/rainevo_evolution_audit.py",
        "--domain",
        "all",
        "--write-report",
        "--json",
    ]
    assert rainevo.build_evolve_command(seed) == [
        sys.executable,
        "skills/rainevo/scripts/dispatch_seed.py",
        "--task",
        "wiki",
        "--query",
        "rainevo",
    ]
    assert rainevo.build_evolve_command(seed_no_active) == [
        sys.executable,
        "skills/rainevo/scripts/dispatch_seed.py",
        "--task",
        "wiki",
        "--no-active-recall",
    ]


def test_evolve_active_recall_and_recall_eval_commands() -> None:
    active = rainevo.parse_args(
        ["evolve", "active-recall", "--task", "wiki", "--query", "extra", "--limit", "3", "--timeout", "4", "--json"]
    )
    recall_eval = rainevo.parse_args(
        ["evolve", "recall-eval", "--cases", "cases.jsonl", "--k", "2", "--timeout", "6", "--json"]
    )

    assert rainevo.build_evolve_command(active) == [
        sys.executable,
        "skills/rainevo/scripts/active_recall.py",
        "--task",
        "wiki",
        "--query",
        "extra",
        "--limit",
        "3",
        "--timeout",
        "4",
        "--json",
    ]
    assert rainevo.build_evolve_command(recall_eval) == [
        sys.executable,
        "skills/rainevo/scripts/rainevo_recall_eval.py",
        "--cases",
        "cases.jsonl",
        "--k",
        "2",
        "--timeout",
        "6",
        "--json",
    ]


def test_evolve_manifest_and_lifecycle_commands() -> None:
    manifest = rainevo.parse_args(
        ["evolve", "manifest", "--domain", "ai", "--scope", "compiled", "--limit", "3", "--output", "m.json", "--json"]
    )
    lifecycle = rainevo.parse_args(
        [
            "evolve",
            "lifecycle",
            "--domain",
            "ai",
            "--manifest",
            "m.json",
            "--output",
            "l.json",
            "--raw-stale-days",
            "30",
            "--compiled-stale-days",
            "14",
            "--limit",
            "5",
            "--write-report",
            "--json",
        ]
    )

    assert rainevo.build_evolve_command(manifest) == [
        sys.executable,
        "skills/rainevo/scripts/entity_manifest.py",
        "--domain",
        "ai",
        "--scope",
        "compiled",
        "--limit",
        "3",
        "--output",
        "m.json",
        "--json",
    ]
    assert rainevo.build_evolve_command(lifecycle) == [
        sys.executable,
        "skills/rainevo/scripts/lifecycle_governance.py",
        "--domain",
        "ai",
        "--raw-stale-days",
        "30",
        "--compiled-stale-days",
        "14",
        "--limit",
        "5",
        "--manifest",
        "m.json",
        "--output",
        "l.json",
        "--write-report",
        "--json",
    ]


def test_heal_commands() -> None:
    maintain = rainevo.parse_args(["heal", "maintain"])
    wiki = rainevo.parse_args(["heal", "wiki", "--dry-run"])

    assert rainevo.build_heal_command(maintain) == ["bash", "skills/rainevo/cron/maintain.sh"]
    assert rainevo.build_heal_command(wiki) == [
        sys.executable,
        "skills/rainevo/heal/wiki_heal_watcher.py",
        "--dry-run",
    ]


def test_ops_commands_use_rainevo_agent_ops_module() -> None:
    interface = rainevo.parse_args(["ops", "interface"])
    checklist = rainevo.parse_args(["ops", "checklist"])
    doctor = rainevo.parse_args(["ops", "doctor", "--json"])

    assert rainevo.build_ops_command(interface) == [
        sys.executable,
        "skills/rainevo/agent_ops/ops.py",
        "interface",
    ]
    assert rainevo.build_ops_command(checklist) == [
        sys.executable,
        "skills/rainevo/agent_ops/ops.py",
        "checklist",
    ]
    assert rainevo.build_ops_command(doctor) == [
        sys.executable,
        "skills/rainevo/agent_ops/ops.py",
        "doctor",
        "--json",
    ]


def test_agent_ops_is_registered_only_through_rainevo_module() -> None:
    manifest = ROOT / "skills" / "manifest.json"
    if manifest.exists():
        manifest_text = manifest.read_text(encoding="utf-8")
        assert '"name": "agent-ops"' not in manifest_text
        assert "skills/agent-ops" not in manifest_text
    assert (ROOT / "skills" / "rainevo" / "agent_ops" / "SKILL.md").exists()
    assert (ROOT / "skills" / "rainevo" / "agent_ops" / "references" / "interface.md").exists()
    assert (ROOT / "skills" / "rainevo" / "agent_ops" / "references" / "checklist.md").exists()


def test_active_rainevo_surfaces_do_not_use_legacy_memory_names() -> None:
    scan_roots = [
        ROOT / "AGENTS.md",
        ROOT / "rules",
        ROOT / "scripts",
        ROOT / "skills" / "rainevo",
        ROOT / "templates",
        ROOT / "任务管理.md",
        Path.home() / ".hermes" / "cron" / "jobs.json",
        Path.home() / ".hermes" / "config.yaml",
    ]
    suffixes = {".json", ".md", ".py", ".sh"}
    banned = (
        "skills/memevo",
        "skills.memevo",
        "state/memevo",
        "reports/memevo",
        "scripts/memevo",
        "memevo",
        "Memevo",
        "gbrain__",
        "index_wiki_to_gbrain",
        "to_gbrain",
        "skills/agent-ops",
        "agent-ops",
    )
    allowed_paths = {
        ROOT / "tests" / "test_rainevo_cli.py",
    }

    offenders: list[str] = []
    for root in scan_roots:
        paths = [root] if root.is_file() else sorted(root.rglob("*")) if root.exists() else []
        for path in paths:
            if path in allowed_paths or not path.is_file() or path.suffix not in suffixes:
                continue
            rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
            rel_text = str(rel)
            if (
                "__pycache__" in rel_text
                or "/memory/" in rel_text
                or "/archive_reports/" in rel_text
                or rel_text.startswith("docs/")
                or rel_text.startswith("skills/rainevo/gbrain/")
            ):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for token in banned:
                if token in text or token in rel_text:
                    offenders.append(f"{rel_text}: {token}")
                    break

    assert offenders == []
