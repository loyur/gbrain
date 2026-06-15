from __future__ import annotations

import json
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

    assert "QINGSHE_EXIT=$?" in text
    assert "2>>\"$QINGSHE_LOG\" || true" not in text


def test_auto_evolution_dispatchers_have_valid_shell_syntax() -> None:
    scripts = [
        ROOT / "scripts" / "cron" / "no_agent" / "auto_evolution_dispatcher.sh",
        ROOT / "cron" / "no_agent" / "auto_evolution_dispatcher.sh",
    ]
    for script in scripts:
        subprocess.run(["bash", "-n", str(script)], check=True)
