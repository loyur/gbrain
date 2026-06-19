from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_auto_evolution_no_agent_script_paths_exist() -> None:
    jobs = json.loads((ROOT / "cron" / "jobs.json").read_text(encoding="utf-8"))["jobs"]
    scripts = []
    for job in jobs:
        payload = job.get("payload") or {}
        skills = job.get("skills") or []
        if "auto-evolution" in skills and payload.get("kind") == "noAgentScript":
            scripts.append(payload.get("script"))

    assert scripts, "auto-evolution no_agent cron job not found"
    for script in scripts:
        assert script
        assert (ROOT / script).is_file(), script


def test_auto_evolution_dispatcher_preserves_child_exit_code() -> None:
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    # Dispatcher uses timeout helper shape: local rc=$? → QINGSHE_EXIT=$rc
    # (not bare QINGSHE_EXIT=$?), so accept either form.
    assert "QINGSHE_EXIT=" in text
    assert "2>>\"$QINGSHE_LOG\" || true" not in text


def test_auto_evolution_dispatchers_have_valid_shell_syntax() -> None:
    scripts = [
        ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh",
        ROOT / "cron" / "no_agent" / "auto_evolution_dispatcher.sh",
    ]
    for script in scripts:
        subprocess.run(["bash", "-n", str(script)], check=True)


def test_auto_evolution_dispatcher_returns_nonzero_for_blocked_child(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    # Fake curl: prewarm_27b calls curl -sf --max-time 10 http://127.0.0.1:18085/health
    # Must succeed (exit 0) so prewarm passes and dispatcher reaches the hermes call.
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        "# Fake curl — always succeed for /health and /v1/chat/completions\n"
        'echo \'{"status":"ok"}\'\n'
        "exit 0\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    # Fake hermes: prints BLOCKED and exits with code 7
    fake_hermes = fake_bin / "hermes"
    fake_hermes.write_text(
        "#!/usr/bin/env bash\n"
        "echo 'BLOCKED fake child failure'\n"
        "exit 7\n",
        encoding="utf-8",
    )
    fake_hermes.chmod(0o755)

    env = os.environ.copy()
    env["HOME"] = str(tmp_path / "home")
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"

    result = subprocess.run(
        [str(ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh")],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    assert result.returncode == 1
    # Dispatcher prints uppercase status via print_status: first line "BLOCKED",
    # then "Outcome: BLOCKED". Check the uppercase stdout form.
    assert "Outcome: BLOCKED" in result.stdout

    # Wiki record uses lowercase outcome (semantic convention)
    wiki_files = list((tmp_path / "home" / ".hermes").glob("**/自动进化/*.md"))
    assert wiki_files
    wiki_text = wiki_files[0].read_text(encoding="utf-8")
    assert "outcome: blocked" in wiki_text
    assert "exit_code=7" in wiki_text


def test_auto_evolution_dispatcher_prompt_carries_review_path_contract() -> None:
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    required = [
        "CODEX_REVIEW_PATHS",
        "CODEX_REVIEW_AUTO_COMMIT_PATHS",
        "fresh verification + scripts/review_gate.sh",
        "wiki/knowledge/memory/runtime record",
        "next_run_at / last_run_at / last_status / last_error",
        "updated_at / paused_at / paused_reason / state",
    ]
    missing = [phrase for phrase in required if phrase not in text]
    assert not missing, f"dispatcher prompt missing auto-evolution gate terms: {missing}"


def test_auto_evolution_skill_defines_structured_evaluation_and_trace() -> None:
    """The skill must codify the three-stage evaluation and the trace schema,
    grounded in Anthropic skill-creator (quick_validate/grader/comparator) and
    Meta-Harness (arXiv 2603.28052: full trace > summary)."""
    skill = ROOT / "skills" / "local-imports" / "auto-evolution" / "SKILL.md"
    text = skill.read_text(encoding="utf-8")

    required_sections = [
        "## Structured Evaluation",
        "## Execution Trace Capture",
        "quick_validate",
        "grader",
        "comparator",
        "trace_<NN>.json",
        "raw_output_log",
        "Meta-Harness",
        "2603.28052",
    ]
    missing = [phrase for phrase in required_sections if phrase not in text]
    assert not missing, f"auto-evolution SKILL.md missing evaluation/trace terms: {missing}"


def test_auto_evolution_dispatcher_captures_full_trace() -> None:
    """The dispatcher must persist qingshe's full stdout untruncated and emit a
    trace_dir pointer — never a head-only summary. Static contract check."""
    script = ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh"
    text = script.read_text(encoding="utf-8")

    # raw log must be written untruncated from the full output
    assert "RAW_LOG=" in text
    assert 'printf \'%s\\n\' "$QINGSHE_OUTPUT" > "$RAW_LOG"' in text
    # wiki record must point at the trace rather than inlining a summary
    assert "trace_dir:" in text
    assert "raw_log:" in text
    # the next run's brief must be told to read recent traces (proposer memory)
    assert "trace_*.json" in text
    assert "quick_validate" in text and "grader" in text and "comparator" in text
