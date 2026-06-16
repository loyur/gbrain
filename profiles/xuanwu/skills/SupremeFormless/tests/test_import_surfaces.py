from __future__ import annotations

import subprocess
import sys
import os
from pathlib import Path


WORKSPACE = Path(__file__).resolve().parents[3]
SF_ROOT = WORKSPACE / "skills" / "SupremeFormless"


def run_import(module: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(WORKSPACE), env["PYTHONPATH"]]
        if env.get("PYTHONPATH")
        else [str(WORKSPACE)]
    )
    return subprocess.run(
        [sys.executable, "-c", f"import {module}; print('ok')"],
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
    )


def run_script_help(script: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, script, "--help"],
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
    )


def test_evening_report_imports_from_supremeformless_cwd():
    result = run_import(
        "skills.SupremeFormless.sentiment.evening_report_fused",
        SF_ROOT,
    )
    assert result.returncode == 0, result.stderr


def test_cron_entrypoint_scripts_bootstrap_from_supremeformless_cwd_without_pythonpath():
    scripts = [
        "sentiment/evening_report_fused.py",
        "scripts/crawling/sync_news_to_candidate_pool.py",
        "scripts/scoring/run_trending_promote.py",
        "scripts/scoring/three_dimension_report.py",
    ]
    for script in scripts:
        result = run_script_help(script, SF_ROOT)
        assert result.returncode == 0, f"{script}\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"


def test_candidate_sync_imports_from_supremeformless_cwd():
    result = run_import(
        "skills.SupremeFormless.scripts.crawling.sync_news_to_candidate_pool",
        SF_ROOT,
    )
    assert result.returncode == 0, result.stderr


def test_trending_promote_imports_from_supremeformless_cwd():
    result = run_import(
        "skills.SupremeFormless.scripts.scoring.run_trending_promote",
        SF_ROOT,
    )
    assert result.returncode == 0, result.stderr
